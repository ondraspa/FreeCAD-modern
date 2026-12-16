# SPDX-License-Identifier: LGPL-2.1-or-later

"""Comprehensive tests for Geodesic Dome Workbench (Event Domes, Double-Layered Houses & 4-Sheet Drawings)."""

from __future__ import annotations

import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

import FreeCAD

from tensile_core.geodesic_dome import (
    DOME_APPROACHES,
    DOME_PRESETS,
    build_geodesic_dome_scene,
    create_geodesic_preset_config,
    geodesic_result_to_tensile_mesh,
    solve_geodesic_dome,
)
from tensile_core.geodesic_drawings import (
    build_dome_sheet1_assembly_map_svg,
    build_dome_sheet2_struts_svg,
    build_dome_sheet3_panels_svg,
    build_dome_sheet4_wall_and_hubs_svg,
    create_geodesic_techdraw_sheets,
    export_dome_drawings_package,
)


class TestGeodesicDomeWorkbench(unittest.TestCase):
    """Verify geodesic dome mathematics, all 12 presets, double-layer thermal envelope, 3D scene & 4-sheet drawings."""

    def test_01_all_12_presets_and_7_approaches_solve_accurately(self):
        self.assertGreaterEqual(len(DOME_PRESETS), 12)
        self.assertGreaterEqual(len(DOME_APPROACHES), 7)

        for pid in DOME_PRESETS:
            cfg = create_geodesic_preset_config(pid)
            res = solve_geodesic_dome(cfg)
            self.assertGreater(len(res.outer_vertices_m), 10, f"{pid} vertex count too low")
            self.assertGreater(len(res.faces), 10, f"{pid} face count too low")
            self.assertGreater(len(res.strut_groups), 0, f"{pid} missing strut groups")
            self.assertGreater(len(res.hub_groups), 0, f"{pid} missing hub groups")
            self.assertGreater(len(res.panel_groups), 0, f"{pid} missing panel groups")
            self.assertGreater(res.floor_area_m2, 10.0)
            self.assertGreater(res.interior_volume_m3, 15.0)
            self.assertGreater(res.total_shell_weight_kg, 40.0)

            # Verify flat-base alignment when enabled (all base hubs lie on Z == stem_wall_height_m!)
            if cfg.align_flat_base and cfg.sphere_fraction != "1/1" and res.base_vertex_indices:
                z_base = res.outer_vertices_m[res.base_vertex_indices, 2]
                self.assertAlmostEqual(float(z_base.min()), cfg.stem_wall_height_m, places=3, msg=f"{pid} base min Z")
                self.assertAlmostEqual(float(z_base.max()), cfg.stem_wall_height_m, places=3, msg=f"{pid} base max Z")

            # Verify 2V classic icosahedron hemisphere chord ratio (B / A == 0.61803 / 0.54653 ≈ 1.1308)
            if pid == "greenhouse_5m_2v_timber":
                outer_g = [g for g in res.strut_groups if g.layer == "outer"]
                self.assertGreaterEqual(len(outer_g), 2)
                lens = sorted(g.center_to_center_mm for g in outer_g)
                self.assertAlmostEqual(lens[0] / (0.5 * cfg.diameter_m * 1000.0), 0.54653, delta=0.015)
                self.assertAlmostEqual(lens[-1] / (0.5 * cfg.diameter_m * 1000.0), 0.61803, delta=0.015)

    def test_02_double_layer_insulated_house_vs_single_layer_event_thermal_and_3d_scene(self):
        cfg_house = create_geodesic_preset_config("house_9m_4v_double_layer")
        res_house = solve_geodesic_dome(cfg_house)

        # Double-layer must produce outer struts, inner offset struts (A', B'...), and radial web spacers (W1)
        layers_present = {g.layer for g in res_house.strut_groups}
        self.assertEqual(layers_present, {"outer", "inner", "spacer"})
        outer_g = [g for g in res_house.strut_groups if g.layer == "outer"]
        inner_g = [g for g in res_house.strut_groups if g.layer == "inner"]
        self.assertEqual(len(outer_g), len(inner_g))
        # Inner offset struts must be shorter than outer struts by ~(R_out - cavity) / R_out
        self.assertLess(inner_g[0].center_to_center_mm, outer_g[0].center_to_center_mm)

        # Panel groups must include outer_shell, glazing, and inner_shell
        p_layers = {p.layer for p in res_house.panel_groups}
        self.assertIn("outer_shell", p_layers)
        self.assertIn("inner_shell", p_layers)
        self.assertIn("glazing", p_layers)

        # ISO 6946 thermal check: 240 mm double-layer wood-fiber house achieves low U-value (<= 0.20 W/m²K)
        self.assertLessEqual(res_house.thermal.u_wall_w_m2k, 0.20)
        self.assertGreaterEqual(res_house.thermal.r_wall_effective_m2k_w, 5.0)
        self.assertIn("LOW", res_house.thermal.condensation_risk)
        self.assertGreater(res_house.mezzanine_area_m2, 10.0)

        # Compare against uninsulated temporary event dome
        cfg_event = create_geodesic_preset_config("event_10m_4v_festival")
        res_event = solve_geodesic_dome(cfg_event)
        self.assertEqual({g.layer for g in res_event.strut_groups}, {"outer"})
        self.assertGreater(res_event.thermal.u_wall_w_m2k, 3.0)
        # Flattened-tube steel cut length must exceed C-to-C hole distance by 2 * flat_extension
        self.assertGreater(res_event.strut_groups[0].cut_length_mm, res_event.strut_groups[0].center_to_center_mm + 40.0)

        # Build 3D FreeCAD scene and verify live parametric recompute + TensileMesh export
        doc = FreeCAD.newDocument("TestGeoDomeHouse3D")
        try:
            study, _ = build_geodesic_dome_scene(doc, cfg_house, dome_res=res_house)
            self.assertIsNotNone(study)
            self.assertTrue(hasattr(study, "GeodesicDomeConfigJSON"))
            self.assertTrue(study.TensileStudyType.startswith("geodesic_dome_"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_OuterCladding"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_InsulationLayer"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_InnerLiner"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_StemWall"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_EntrancePortal"))
            self.assertIsNotNone(doc.getObject("GeodesicDomeStudy_MezzanineLoft"))
            # Verify color-coded per-type strut objects exist
            strut_objs = [o for o in doc.Objects if o.Name.startswith("GeodesicDomeStudy_StrutType_")]
            self.assertGreaterEqual(len(strut_objs), len(res_house.strut_groups))

            # Parametric live recompute check: resize diameter to 10.5 m via SpanX property
            study.SpanX = 10500.0
            doc.recompute()
            self.assertGreater(float(study.SurfaceAreaM2), res_house.outer_surface_area_m2 * 1.2)

            # Shared Wind / FEA / CFD bridge mesh
            t_mesh = geodesic_result_to_tensile_mesh(res_house)
            self.assertGreater(len(t_mesh.triangles), 40)
            self.assertGreater(len(t_mesh.fixed_nodes), 5)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_03_all_4_output_drawings_svg_html_dxf_csv_and_techdraw(self):
        cfg = create_geodesic_preset_config("house_9m_4v_double_layer")
        res = solve_geodesic_dome(cfg)

        # All 4 SVG drawing sheets must be well-formed XML with solid white paper background
        for fn in (
            build_dome_sheet1_assembly_map_svg,
            build_dome_sheet2_struts_svg,
            build_dome_sheet3_panels_svg,
            build_dome_sheet4_wall_and_hubs_svg,
        ):
            svg = fn(res)
            self.assertIn('fill="#ffffff"', svg)
            root = ET.fromstring(svg)
            self.assertTrue(root.tag.endswith("svg"))

        # Export full multi-file package (4 SVGs, HTML, CNC DXF, CSV BOM)
        with tempfile.TemporaryDirectory(prefix="fc_geodome_") as tmpdir:
            paths = export_dome_drawings_package(res, tmpdir)
            for key, fpath in paths.items():
                self.assertTrue(os.path.isfile(fpath), f"Missing exported file {key}: {fpath}")
                self.assertGreater(os.path.getsize(fpath), 200, f"Empty exported file {key}")
            with open(paths["dxf"], "r", encoding="utf-8") as fh:
                dxf_txt = fh.read()
            self.assertIn("STRUTS_OUTER", dxf_txt)
            self.assertIn("STRUTS_INNER", dxf_txt)
            self.assertIn("PANELS_OUTER", dxf_txt)
            self.assertIn("PANELS_INNER", dxf_txt)
            with open(paths["csv"], "r", encoding="utf-8") as fh:
                csv_txt = fh.read()
            self.assertIn("STRUT", csv_txt)
            self.assertIn("HUB", csv_txt)
            self.assertIn("PANEL", csv_txt)
            self.assertIn("WALL_LAYER", csv_txt)

        # Native FreeCAD TechDraw sheets check
        doc = FreeCAD.newDocument("TestGeoDomeTechDraw")
        try:
            pages = create_geodesic_techdraw_sheets(doc, res)
            self.assertEqual(len(pages), 4)
            for pg in pages:
                self.assertEqual(pg.TypeId, "TechDraw::DrawPage")
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_04_dual_honeycomb_and_class2_triacon_and_octahedron(self):
        # Test Dual Fullerene Hex-Pent Double-Layer House
        cfg_dual = create_geodesic_preset_config("house_9m_4v_honeycomb_dual")
        res_dual = solve_geodesic_dome(cfg_dual)
        sides_set = {p.n_sides for p in res_dual.panel_groups}
        self.assertTrue(5 in sides_set or 6 in sides_set, "Dual honeycomb must yield pentagon/hexagon panels")
        self.assertIn("inner", {g.layer for g in res_dual.strut_groups})

        # Test Class II Triacon Event Aluminum Star-Hub Dome
        cfg_c2 = create_geodesic_preset_config("event_8m_3v_alu_hub")
        res_c2 = solve_geodesic_dome(cfg_c2)
        self.assertGreater(len(res_c2.strut_groups), 0)
        # Star-hub cut length must be shorter than C-to-C by hub socket deduction
        self.assertLess(res_c2.strut_groups[0].cut_length_mm, res_c2.strut_groups[0].center_to_center_mm)

        # Test Octahedron 4-fold symmetry
        cfg_oct = create_geodesic_preset_config("event_6m_3v_glamping")
        cfg_oct.polyhedron = "octahedron"
        cfg_oct.frequency = 3
        res_oct = solve_geodesic_dome(cfg_oct)
        self.assertGreater(len(res_oct.faces), 20)
        self.assertGreater(len(res_oct.strut_groups), 1)
