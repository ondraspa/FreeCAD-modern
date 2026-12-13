# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated headless tests for Phase 21 Geodesic/Planar/Radial Patterning, LSCM+ARAP Flattening & CNC DXF/SVG Export."""

from __future__ import annotations

import csv
import os
import tempfile
import unittest

import FreeCAD
import numpy as np

from tensile_core.cad_builder import create_or_update_tensile_study
from tensile_core.flattening import flatten_strip_lscm_arap
from tensile_core.form_finding import solve_form_finding
from tensile_core.patterning import (
    SeamAllowanceConfig,
    generate_cutting_patterns,
    generate_patterns_for_study,
)
from tensile_core.plotter_export import (
    export_cnc_fabrication_pack,
    export_hardware_cut_list_csv,
    export_patterns_dxf,
    export_patterns_svg,
)
from tensile_core.presets import generate_preset


class TestTensilePatterning(unittest.TestCase):
    """Verify flattening accuracy, biaxial compensation, roll nesting, and 1:1 CNC DXF/SVG output."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TensilePatternTestDoc")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_flattening_isometry_and_exact_biaxial_compensation(self):
        # Curved hypar strip: verify ARAP flattening preserves area within <0.5% and applies exact compensation %
        hypar = generate_preset("hypar", span_x_m=6.0, span_y_m=6.0, high_z_m=3.8, low_z_m=2.0, nx=10, ny=10)
        ff = solve_form_finding(hypar)
        # Take a single strip (first 2 rows of triangles)
        pat = generate_cutting_patterns(
            ff.mesh,
            seam_mode="geodesic",
            allowance=SeamAllowanceConfig(comp_warp_pct=2.0, comp_weft_pct=3.5),
        )
        self.assertGreaterEqual(len(pat.panels), 3)
        self.assertTrue(pat.all_fit_roll_width, f"Panels exceeded roll width: {pat.diagnostics}")
        self.assertLess(pat.max_area_error_pct, 0.5, f"Flattening area error too high: {pat.max_area_error_pct}%")

        # Verify exact biaxial warp/weft compensation ratio on every flattened panel
        expected_area_ratio = (1.0 - 0.020) * (1.0 - 0.035)
        for p in pat.panels:
            actual_ratio = p.flattened.area_2d_comp_m2 / max(p.flattened.area_2d_nominal_m2, 1.0e-8)
            self.assertAlmostEqual(actual_ratio, expected_area_ratio, places=4)
            # Every panel cut outline must be strictly larger than nominal seam outline (weld + pocket allowances)
            self.assertGreater(p.cut_area_m2, p.net_area_m2)

    def test_02_geodesic_planar_and_radial_modes_and_notches(self):
        # 1. Conic circus tent -> Radial gores
        conic = generate_preset("conic", radius_m=5.5, peak_z_m=5.2, eave_z_m=2.4, n_perimeter_masts=8, ring_segs=6, sub_per_bay=3)
        ff_c = solve_form_finding(conic)
        pat_rad = generate_cutting_patterns(ff_c.mesh, seam_mode="radial", num_strips=8)
        self.assertEqual(len(pat_rad.panels), 8)
        self.assertGreater(pat_rad.total_roll_length_m, 5.0)
        self.assertLess(pat_rad.waste_pct, 75.0)
        # Internal radial seams must have alignment V-notches
        total_notches = sum(len(p.notches_mm) for p in pat_rad.panels)
        self.assertGreater(total_notches, 10)

        # 2. Barrel-vault arch tent -> Planar parallel strips
        arch = generate_preset("arch_vault", span_x_m=8.0, length_y_m=10.0, arch_height_m=4.0, n_arches=3)
        ff_a = solve_form_finding(arch)
        pat_pl = generate_cutting_patterns(ff_a.mesh, seam_mode="planar")
        self.assertGreaterEqual(len(pat_pl.panels), 4)
        self.assertTrue(pat_pl.all_fit_roll_width)
        self.assertLess(pat_pl.max_area_error_pct, 0.5)

    def test_03_cnc_dxf_svg_and_hardware_cut_list_export(self):
        hypar = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.2, low_z_m=2.0, nx=10, ny=10)
        ff = solve_form_finding(hypar)
        study = create_or_update_tensile_study(self.doc, ff.mesh, ff_result=ff)
        pat = generate_patterns_for_study(study, seam_mode="geodesic")

        # Verify 3D seam lines object was created in FreeCAD document
        seam_obj = self.doc.getObject(f"{study.Name}_SeamLines")
        self.assertIsNotNone(seam_obj)
        self.assertGreater(len(seam_obj.Shape.Edges), 5)
        self.assertTrue(bool(study.PatternSummaryJson))

        with tempfile.TemporaryDirectory() as tmp:
            pack = export_cnc_fabrication_pack(study, tmp, pattern_result=pat)
            dxf_path = str(pack["dxf_path"])
            svg_path = str(pack["svg_path"])
            csv_path = str(pack["csv_path"])
            html_path = str(pack["html_path"])

            for p in (dxf_path, svg_path, csv_path, html_path):
                self.assertTrue(os.path.isfile(p), f"Missing exported file: {p}")
                self.assertGreater(os.path.getsize(p), 500)

            # Verify DXF contains all 6 CNC fabrication layers & closed POLYLINEs
            dxf_txt = open(dxf_path, "r", encoding="utf-8").read()
            for layer in ("ROLL_BOUNDARY", "SEAM_LINE", "CUT_LINE", "NOTCH", "PATCH_CUT", "TEXT_MARK"):
                self.assertIn(layer, dxf_txt, f"DXF missing layer {layer}")
            self.assertIn("POLYLINE", dxf_txt)
            self.assertIn("EOF", dxf_txt)

            # Verify SVG contains grouped layers
            svg_txt = open(svg_path, "r", encoding="utf-8").read()
            self.assertIn('id="SEAM_LINE"', svg_txt)
            self.assertIn('id="CUT_LINE"', svg_txt)
            self.assertIn('id="NOTCH"', svg_txt)

            # Verify Hardware Cut-List CSV includes Membrane Panels, Structural Cables, Guy Cables & Masts
            with open(csv_path, "r", encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            cats = {r[0] for r in rows[1:] if r}
            self.assertIn("Membrane Panel", cats)
            self.assertIn("Structural Cable", cats)
            self.assertIn("Guy Cable", cats)
            self.assertIn("Pole / Mast / Arch", cats)
