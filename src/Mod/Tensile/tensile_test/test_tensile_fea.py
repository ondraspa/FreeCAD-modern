# SPDX-License-Identifier: LGPL-2.1-or-later

"""Real-solver unit tests for Phase 20 CalculiX *NLGEOM Tensile FEA & OpenFOAM Wind CFD coupling."""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD

from tensile_core.cad_builder import create_or_update_tensile_study
from tensile_core.form_finding import solve_form_finding
from tensile_core.presets import generate_preset
from tensile_core.tensile_fea import (
    export_tensile_fea_report_html,
    run_tensile_fea,
    run_tensile_fea_for_study,
    run_tensile_wind_cfd_and_fea,
)


class TestTensileFea(unittest.TestCase):
    """Verify real CalculiX *NLGEOM membrane/cable/mast solves and OpenFOAM CFD wind coupling."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TensileFeaTestDoc")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_hypar_eurocode_snow_and_wind_uplift_calculix(self):
        hypar = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.5, low_z_m=2.0, nx=10, ny=10)
        ff = solve_form_finding(hypar)
        self.assertTrue(ff.converged)

        res_snow = run_tensile_fea(ff.mesh, load_case="ec1_snow")
        self.assertTrue(res_snow.converged, f"EC1 snow failed: {res_snow.diagnostics}")
        self.assertGreater(res_snow.peak_membrane_kn_m, ff.mesh.prestress_warp_kn_m)
        self.assertGreater(res_snow.membrane_fos, 1.5)
        self.assertGreater(res_snow.max_displacement_mm, 1.0)
        self.assertGreater(res_snow.peak_cable_kn, 5.0)
        self.assertGreater(len(res_snow.anchor_reactions), 0)
        self.assertGreater(len(res_snow.pole_checks), 0)

        res_wind = run_tensile_fea(ff.mesh, load_case="ec1_wind_uplift")
        self.assertTrue(res_wind.converged, f"EC1 wind uplift failed: {res_wind.diagnostics}")
        self.assertGreater(res_wind.peak_membrane_kn_m, ff.mesh.prestress_warp_kn_m)

        # Verify HTML engineering report generation
        with tempfile.TemporaryDirectory() as tmp:
            rpt = os.path.join(tmp, "tensile_report.html")
            export_tensile_fea_report_html(ff.mesh, res_snow, rpt)
            self.assertTrue(os.path.isfile(rpt))
            content = open(rpt, "r", encoding="utf-8").read()
            self.assertIn("Tensile Membrane Structural Engineering Report", content)
            self.assertIn("Anchor Foundation Reactions", content)

    def test_02_bending_active_dome_and_conic_fea(self):
        conic = generate_preset("conic", radius_m=5.5, peak_z_m=5.4, eave_z_m=2.4, n_perimeter_masts=6, ring_segs=6, sub_per_bay=3)
        ff_c = solve_form_finding(conic)
        res_c = run_tensile_fea(ff_c.mesh, load_case="asce7_wind_uplift")
        self.assertTrue(res_c.converged, f"Conic ASCE 7 failed: {res_c.diagnostics}")
        self.assertGreater(res_c.peak_membrane_kn_m, 1.0)

        dome = generate_preset("bending_active_tent", style="dome", span_x_m=3.2, span_y_m=3.2, arch_height_m=1.55, nx=8, ny=8)
        ff_d = solve_form_finding(dome)
        res_d = run_tensile_fea(ff_d.mesh, load_case="ec1_wind_uplift", wind_speed_m_s=15.0)
        self.assertTrue(res_d.converged, f"Dome FEA failed: {res_d.diagnostics}")
        self.assertGreater(len(res_d.pole_checks), 0)

    def test_03_openfoam_cfd_wind_pressure_coupling_to_calculix(self):
        hypar = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.4, low_z_m=2.0, nx=8, ny=8)
        ff = solve_form_finding(hypar)
        study = create_or_update_tensile_study(self.doc, ff.mesh, ff_result=ff)

        res_cfd_fea = run_tensile_wind_cfd_and_fea(
            study,
            wind_speed_m_s=24.0,
            cfd_iterations=60,
            cfd_mesh_quality=1,
        )
        self.assertTrue(res_cfd_fea.converged, f"CFD-FEA coupling failed: {res_cfd_fea.diagnostics}")
        self.assertGreater(res_cfd_fea.peak_membrane_kn_m, 0.5)
        self.assertNotEqual(res_cfd_fea.cfd_cp_range, (0.0, 0.0))
        # Verify study persisted FeaSummaryJson
        self.assertTrue(bool(study.FeaSummaryJson))
