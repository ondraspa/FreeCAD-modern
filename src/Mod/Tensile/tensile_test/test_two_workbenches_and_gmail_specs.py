# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the Dual Workbench Split specs: 12 Gmail Stretch/RHI/Custom-Fit presets,
2-Page CMT 1500 mm roll-strip nesting, Keder/Doorway/Coupling 3D builders, and 4 K3-Tent macros.
"""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD

from tensile_core import (
    K3_MACRO_CATALOG,
    STRETCH_PRESETS,
    StretchTentConfig,
    build_k3_tent_macro,
    build_stretch_tent_scene,
    compute_cmt_specification,
    create_stretch_preset_config,
    export_cmt_drawing_svg_and_html,
    generate_tensile_analysis_mesh,
    solve_stretch_form_finding,
    TensileMeshConfig,
)


class TestTwoWorkbenchesAndGmailSpecs(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TwoWBTest")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_all_12_gmail_presets_and_zizkov_custom_fit_geometry(self):
        gmail_ids = {
            "zizkov_27x30_8_custom",
            "zizkov_37x30_8_5pt_custom",
            "skp_30x16_catenaries",
            "skp_18_5x13_5_custom",
            "custom_12x17_82_insets",
            "custom_9_2x3_3_keder_wall",
            "custom_10x36_tribune",
            "f200_series175",
            "f450_open3sides",
            "f1000_open",
            "drifter_42",
            "rhi_sf50_21x10_5",
        }
        self.assertTrue(gmail_ids.issubset(set(STRETCH_PRESETS.keys())))

        # 1. Žižkov 27 × 30.8 m 4-pt trapezoid: 8 alu domes, Platinum, Grey lugs, 4 storm belts
        cfg_z4 = create_stretch_preset_config("zizkov_27x30_8_custom", apply_preset_defaults=True)
        self.assertEqual(len(cfg_z4.custom_polygon_pts_m), 4)
        self.assertEqual(len(cfg_z4.poles), 8)
        self.assertEqual(cfg_z4.fabric_color, "platinum")
        self.assertEqual(cfg_z4.lug_color, "grey")
        self.assertEqual(cfg_z4.storm_belt_count, 4)
        res_z4 = solve_stretch_form_finding(cfg_z4)
        self.assertGreater(res_z4.ff_result.surface_area_m2, 650.0)
        self.assertEqual(res_z4.mesh.params["surface_grid"]["kind"], "rect")
        self.assertEqual(len(res_z4.storm_belts), 4)

        # 2. Žižkov 37 × 30.8 m 5-pt pentagon: polar_disc polygon topology
        cfg_z5 = create_stretch_preset_config("zizkov_37x30_8_5pt_custom", apply_preset_defaults=True)
        self.assertEqual(cfg_z5.shape, "polygon")
        self.assertEqual(len(cfg_z5.custom_polygon_pts_m), 5)
        self.assertEqual(len(cfg_z5.poles), 10)
        res_z5 = solve_stretch_form_finding(cfg_z5)
        self.assertEqual(res_z5.mesh.params["surface_grid"]["kind"], "polar_disc")
        self.assertGreater(res_z5.ff_result.surface_area_m2, 950.0)
        self.assertGreater(res_z5.peak_stretch_pct, 2.0)
        self.assertLess(res_z5.peak_stretch_pct, 32.0)

        # 3. F-1000 Big Top & F-200 & Tribune 6-peak & 12x17.82 Insets
        cfg_f1k = create_stretch_preset_config("f1000_open", apply_preset_defaults=True)
        self.assertEqual(len(cfg_f1k.poles), 19)
        self.assertAlmostEqual(max(p.height_m for p in cfg_f1k.poles), 7.0, places=1)
        self.assertEqual(cfg_f1k.storm_belt_count, 6)

        cfg_trib = create_stretch_preset_config("custom_10x36_tribune", apply_preset_defaults=True)
        self.assertEqual(len(cfg_trib.poles), 6)
        self.assertTrue(cfg_trib.catenary_boundary_rope)

        cfg_1217 = create_stretch_preset_config("custom_12x17_82_insets", apply_preset_defaults=True)
        self.assertEqual(len(cfg_1217.poles), 5)
        self.assertEqual(cfg_1217.pole_top_type, "alu_mushroom_250")

    def test_02_keder_rails_doorway_sidewalls_76mm_cap_and_coupled_tents(self):
        # Test 9.2x3.3 m Keder Wall canopy + 76 mm rubber cap + coupled companion tent + V3 Door sidewall
        cfg = create_stretch_preset_config("custom_9_2x3_3_keder_wall", apply_preset_defaults=True)
        cfg.side_modes["south"] = "sidewall"
        cfg.sidewall_style = "v3_canopy_door_1"
        cfg.coupled_tents = [{"preset_id": "modular_small_7_5x10", "side": "east"}]

        # Round-trip serialization check for all new fields
        rt = StretchTentConfig.from_dict(cfg.to_dict())
        self.assertEqual(rt.keder_edges, ["north"])
        self.assertEqual(rt.pole_top_type, "rubber_cap_76")
        self.assertEqual(len(rt.coupled_tents), 1)

        study, res, grp = build_stretch_tent_scene(self.doc, rt, study_name="TensileStudy")
        self.assertTrue(bool(getattr(study, "StretchConfigJSON", "")))
        self.assertIsNotNone(self.doc.getObject("Stretch_KederRails"))
        self.assertIsNotNone(self.doc.getObject("Stretch_RubberDomeTops"))
        self.assertIsNotNone(self.doc.getObject("Stretch_CoupledCanopy"))
        self.assertIsNotNone(self.doc.getObject("Stretch_CoupledPoles"))
        self.assertIsNotNone(self.doc.getObject("Stretch_JoiningGutter"))
        self.assertIsNotNone(self.doc.getObject("Stretch_Sidewalls"))
        self.assertGreater(res.ff_result.surface_area_m2, 24.0)
        self.assertIsNotNone(grp)

    def test_03_cmt_2page_1500mm_roll_strip_and_svg_html_export(self):
        cfg = create_stretch_preset_config("zizkov_27x30_8_custom", apply_preset_defaults=True)
        res = solve_stretch_form_finding(cfg)
        cmt = compute_cmt_specification(cfg, res)

        # Match exact extracted Freeform Žižkov CMT values (~108.55 m perimeter, 719.6 m² actual, 18 strips at 1500 mm)
        self.assertAlmostEqual(cmt.perimeter_mm, 108552.0, delta=120.0)
        self.assertAlmostEqual(cmt.actual_size_m2, 719.6, delta=2.0)
        self.assertGreater(cmt.used_fabric_m2, cmt.actual_size_m2)
        self.assertEqual(len(cmt.strips), 18)
        self.assertEqual(cmt.strips[0].strip_width_mm, 1500.0)

        skus = {r.sku: r for r in cmt.sku_rows}
        self.assertIn("LB115610", skus)  # Grey lugs on Platinum
        self.assertGreaterEqual(skus["LB115610"].qty, 210)
        self.assertIn("FB110590", skus)
        self.assertEqual(skus["FB110590"].qty, 8)
        self.assertIn("FC110160", skus)
        self.assertEqual(skus["FC110160"].qty, 4)
        self.assertIn("LC116000", skus)

        with tempfile.TemporaryDirectory() as tmpd:
            svg1_p, html_p = export_cmt_drawing_svg_and_html(cmt, tmpd)
            self.assertTrue(os.path.exists(svg1_p))
            self.assertTrue(os.path.exists(html_p))
            with open(html_p, "r", encoding="utf-8") as f:
                txt = f.read()
            self.assertIn("1500 mm", txt)
            self.assertIn("LB115610", txt)

    def test_04_k3_tent_all_4_macros_parametric_and_mesher(self):
        for idx, macro_id in enumerate(K3_MACRO_CATALOG.keys(), start=1):
            doc_m = FreeCAD.newDocument(f"K3Doc_{idx}")
            try:
                study, ff_res, frame_obj = build_k3_tent_macro(
                    doc_m,
                    macro_id=macro_id,
                    pure_parametric=True,
                )
                self.assertEqual(str(study.TensileStudyType), macro_id)
                self.assertTrue(bool(getattr(study, "K3TentSpecJSON", "")))
                self.assertGreater(ff_res.surface_area_m2, 28.0)
                self.assertIsNotNone(doc_m.getObject(f"{study.Name}_MembraneSurface"))
                self.assertIsNotNone(frame_obj)
                self.assertGreater(frame_obj.Shape.Volume, 100.0)

                if macro_id in ("k3_keder_hall", "k3_geodesic_dome"):
                    rep = generate_tensile_analysis_mesh(
                        doc_m,
                        study,
                        TensileMeshConfig(target_mode="tensile_fea", target_edge_mm=900.0),
                    )
                    self.assertGreater(rep.triangle_count, 40)
                    self.assertIsNotNone(doc_m.getObject(f"{study.Name}_AnalysisMesh"))
            finally:
                FreeCAD.closeDocument(doc_m.Name)
