# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for the Dual Workbench Split specs: 12 Gmail Stretch/RHI/Custom-Fit presets,
2-Page CMT 1500 mm roll-strip nesting, Keder/Doorway/Coupling 3D builders, and 4 K3-Tent macros.
"""

from __future__ import annotations

import math
import os
import tempfile
import unittest

import FreeCAD
import numpy as np

from tensile_core import (
    FREEFORM_RIGGING_CATALOG,
    K3_MACRO_CATALOG,
    STRETCH_POLE_SYSTEMS,
    STRETCH_PRESETS,
    StretchTentConfig,
    build_k3_tent_macro,
    build_stretch_tent_scene,
    compute_cmt_specification,
    create_stretch_preset_config,
    export_cmt_drawing_svg_and_html,
    generate_tensile_analysis_mesh,
    get_pole_material,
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
        self.assertEqual(skus["LB115610"].qty, 218)
        self.assertIn("LB115215", skus)
        self.assertEqual(skus["LB115215"].qty, 4)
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

    def test_05_hf_welded_surface_conforming_patches_cmt_counts_and_truss_rigging(self):
        # 1. Surface-conforming 3D patch frame on sloped/curved border (corners_down)
        cfg = create_stretch_preset_config("modular_medium_10_5x15", rigging_style="corners_down", apply_preset_defaults=True)
        res = solve_stretch_form_finding(cfg)
        self.assertGreater(len(res.perimeter_patches), 60)

        # Compute canopy triangle centroids & skyward unit normals to compare against patch frames
        tris = res.mesh.triangles
        nodes = res.mesh.nodes
        p0 = nodes[tris[:, 0]]
        p1 = nodes[tris[:, 1]]
        p2 = nodes[tris[:, 2]]
        t_centers = (p0 + p1 + p2) / 3.0
        t_nrms = np.cross(p1 - p0, p2 - p0)
        t_lens = np.linalg.norm(t_nrms, axis=1, keepdims=True)
        t_nrms = t_nrms / np.maximum(t_lens, 1.0e-9)
        flip_mask = t_nrms[:, 2] < 0.0
        t_nrms[flip_mask] *= -1.0

        sloped_inw = 0
        min_nrm_z = 1.0
        for ptch in res.perimeter_patches:
            iv = np.asarray(ptch.inward_xyz, dtype=float)
            tv = np.asarray(ptch.tangent_xyz, dtype=float)
            nv = np.asarray(ptch.surface_normal_xyz, dtype=float)
            self.assertAlmostEqual(float(np.linalg.norm(iv)), 1.0, delta=0.02)
            self.assertAlmostEqual(float(np.linalg.norm(tv)), 1.0, delta=0.02)
            self.assertAlmostEqual(float(np.linalg.norm(nv)), 1.0, delta=0.02)
            self.assertLess(abs(float(np.dot(iv, tv))), 0.02)
            self.assertLess(abs(float(np.dot(iv, nv))), 0.02)
            min_nrm_z = min(min_nrm_z, float(nv[2]))
            if abs(float(iv[2])) > 0.08:
                sloped_inw += 1
            if ptch.role in ("lug", "bridle_patch", "ground_tie"):
                # Surface normal along smooth border & bridle spans must match nearest canopy triangle directly
                q = np.array([ptch.x_m, ptch.y_m, ptch.z_m], dtype=float)
                ni = int(np.argmin(np.sum((t_centers - q) ** 2, axis=1)))
                dot_align = float(np.dot(nv, t_nrms[ni]))
                self.assertGreater(dot_align, 0.88, f"Patch {ptch.patch_id} normal diverged from canopy surface: {dot_align:.3f}")
            elif ptch.role in ("pole_patch", "coupled_seam"):
                # Pole crests kink symmetrically between left/right wings; patch tangent plane matches local average normal
                q = np.array([ptch.x_m, ptch.y_m, ptch.z_m], dtype=float)
                near_d = np.linalg.norm(t_centers - q, axis=1)
                idx_near = np.argsort(near_d)[:4]
                v_avg = np.mean(t_nrms[idx_near], axis=0)
                v_avg = v_avg / max(1.0e-9, float(np.linalg.norm(v_avg)))
                dot_align = float(np.dot(nv, v_avg))
                self.assertGreater(dot_align, 0.90, f"Pole patch {ptch.patch_id} normal diverged from crest mean: {dot_align:.3f}")
        self.assertGreater(sloped_inw, 10, "Patches on sloped borders must follow inward Z slope of fabric")
        self.assertLess(min_nrm_z, 0.94, "Patches on pitched borders must tilt with the fabric surface normal")

        # Serialization round-trip preserves 3D local patch frames
        rt_patch = res.perimeter_patches[0].from_dict(res.perimeter_patches[0].to_dict())
        self.assertAlmostEqual(rt_patch.edge_offset_mm, 500.0, places=1)
        self.assertAlmostEqual(rt_patch.surface_normal_xyz[2], res.perimeter_patches[0].surface_normal_xyz[2], places=3)

        # Build scene & check 3D patch object + authentic 290x290 mm truss & RHI 6061 pole systems
        _, _, rig_std = build_stretch_tent_scene(self.doc, cfg, stretch_res=res)
        patch_obj = self.doc.getObject("Stretch_PerimeterPatches")
        self.assertIsNotNone(patch_obj)
        self.assertFalse(patch_obj.Shape.isNull())
        self.assertEqual({e.corner_setback_mm for e in compute_cmt_specification(cfg, res).edges}, {500.0})

        # 2. Exact Freeform CMT lug counts & setbacks across Modular & Custom presets
        for pid, expected_lugs, expected_sb in (
            ("modular_small_7_5x10", 66, 500.0),
            ("modular_medium_10_5x15", 98, 500.0),
            ("zizkov_27x30_8_custom", 218, 425.0),
            ("zizkov_37x30_8_5pt_custom", 255, 425.0),
        ):
            c_t = create_stretch_preset_config(pid, apply_preset_defaults=True)
            cmt_t = compute_cmt_specification(c_t)
            sk_t = {r.sku: r for r in cmt_t.sku_rows}
            lug_k = "LB115610" if "LB115610" in sk_t else "LB115580"
            self.assertEqual(sk_t[lug_k].qty, expected_lugs, f"{pid} expected {expected_lugs} lugs, got {sk_t[lug_k].qty}")
            self.assertAlmostEqual(cmt_t.edges[0].corner_setback_mm, expected_sb, places=1)

        # 3. Verify Freeform 2024-2026 & RHI 11629 SKUs, pole wall thicknesses & 290x290 mm box truss
        for req_sku in (
            "LB115580", "LB115610", "LB115215", "LB115750", "LB113950", "LA110400",
            "FB110580", "FB110590", "FD113030", "FC110160", "FC110190", "TRUSS_BASE_290",
            "ALUAN50803/3", "ALUAN76003/4", "PTS0010", "PC76009", "PT0044", "PT0076",
            "STY25", "EF3200", "PBC001", "C0010", "RSB80013", "RAT500", "RAC002",
        ):
            self.assertIn(req_sku, FREEFORM_RIGGING_CATALOG)

        self.assertIn("alu_truss_290", STRETCH_POLE_SYSTEMS)
        self.assertIn("rhi_alu_6061", STRETCH_POLE_SYSTEMS)
        self.assertAlmostEqual(get_pole_material("alu6005_76x6_0").wall_mm, 6.0, places=2)
        self.assertAlmostEqual(get_pole_material("alu6061_76_2x3_18").outer_diam_mm, 76.2, places=2)
        self.assertAlmostEqual(get_pole_material("alu6061_50_8x3_18").outer_diam_mm, 50.8, places=2)
        self.assertAlmostEqual(get_pole_material("alu_box_truss_290").outer_diam_mm, 290.0, places=1)

        doc_truss = FreeCAD.newDocument("TrussTest")
        try:
            cfg_tr = create_stretch_preset_config("modular_medium_10_5x15", pole_system="alu_truss_290")
            _, _, rig_tr = build_stretch_tent_scene(doc_truss, cfg_tr)
            tr_skus = {b.part_id for b in rig_tr.bom}
            self.assertIn("TRUSS_BASE_290", tr_skus)
            self.assertIsNotNone(doc_truss.getObject("Stretch_Poles"))
        finally:
            FreeCAD.closeDocument(doc_truss.Name)

