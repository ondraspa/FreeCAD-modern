# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 30 unit tests: Official Freeform® Sketchfab 3D rigging hardware suite & unlimited center poles."""

import math
import unittest

import FreeCAD
import numpy as np

from tensile_core.freeform_rigging_catalog import FREEFORM_POLE_SOCK_COLORS, FREEFORM_RIGGING_CATALOG
from tensile_core.stretch_tent import (
    STRETCH_PRESETS,
    StretchPoleSpec,
    StretchTentConfig,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    generate_center_pole_grid,
    move_stretch_ground_anchor,
    move_stretch_internal_pole,
    move_stretch_outer_pole_to_patch,
    reset_stretch_rigging_overrides,
    set_stretch_outer_pole_base_xy,
    set_stretch_pole_height,
    solve_stretch_form_finding,
)
from tensile_gui.stretch_live_dragger import build_rig_handles


class TestFreeformRiggingAndMultipole(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("FreeformRiggingTest")

    def tearDown(self):
        if self.doc is not None:
            try:
                FreeCAD.closeDocument(self.doc.Name)
            except Exception:
                pass

    def test_01_catalog_and_nextgen_presets_f600_f1000_octa380_custom(self):
        # Verify complete official Freeform SKU catalog coverage
        self.assertGreaterEqual(len(FREEFORM_RIGGING_CATALOG), 40)
        for required_sku in (
            "4AP40004",
            "4AP40011",
            "4AR00065",
            "4AR00015",
            "4FS00007",
            "4FS00155",
            "4FS00242",
            "4FS00250",
            "4FS00265",
            "4FS00260",
            "4FS00020",
            "4FS00043",
            "4FS00052",
            "4FS00074",
            "4FS00207",
            "PEGC0001",
            "GL114800",
            "4FS00225",
            "4FS00227",
            "FR100285",
            "GUTTER_V3",
            "SIDEWALL_V3_CLEAR",
            "4FS00221",
            "4FS00223",
            "TENT_BAG_BOX",
        ):
            self.assertIn(required_sku, FREEFORM_RIGGING_CATALOG)
        self.assertIn("black", FREEFORM_POLE_SOCK_COLORS)

        # Verify all new Sketchfab Next-Gen & multi-pole presets solve cleanly
        for pid, min_poles in (
            ("octa_380", 1),
            ("f_600", 12),
            ("f_1000", 16),
            ("custom_multi_pole", 6),
        ):
            self.assertIn(pid, STRETCH_PRESETS)
            cfg = create_stretch_preset_config(pid, rigging_style="corners_down")
            self.assertGreaterEqual(len(cfg.poles), min_poles, f"{pid} pole count")
            res = solve_stretch_form_finding(cfg)
            self.assertGreater(res.ff_result.surface_area_m2, 180.0, pid)
            self.assertLess(res.peak_stretch_pct, 32.0, f"{pid} peak stretch={res.peak_stretch_pct}")
            z_max = float(res.mesh.nodes[:, 2].max())
            tallest = max(p.height_m for p in cfg.poles)
            self.assertLess(abs(z_max - tallest), 0.22, f"{pid} peak z={z_max} vs {tallest}")

    def test_02_unlimited_center_poles_grid_and_manual_expansion(self):
        # Generate 15-pole (5x3) ridge_plus_queens layout AND append 5 more manual center poles -> 20 center poles!
        poles_15 = generate_center_pole_grid(
            width_m=36.0,
            length_m=24.0,
            cols=5,
            rows=3,
            king_height_m=6.4,
            queen_height_m=4.9,
            pattern="ridge_plus_queens",
        )
        self.assertEqual(len(poles_15), 15)
        self.assertEqual(sum(1 for p in poles_15 if p.role == "king"), 5)
        self.assertEqual(sum(1 for p in poles_15 if p.role == "queen"), 10)

        # Also test staggered (4 + 3 + 4 = 11 poles) & standard grid patterns
        poles_stagger = generate_center_pole_grid(28.0, 18.0, cols=4, rows=3, pattern="staggered")
        self.assertEqual(len(poles_stagger), 11)

        cfg = create_stretch_preset_config("custom_multi_pole", rigging_style="flying_canopy")
        cfg.width_m = 36.0
        cfg.length_m = 24.0
        cfg.poles = list(poles_15)
        # Append 5 additional custom center poles anywhere -> 20 center poles total (no artificial cap!)
        for idx, (px, py) in enumerate(((-12.0, 0.0), (-6.0, 0.0), (0.0, -7.2), (6.0, 0.0), (12.0, 0.0)), start=11):
            cfg.poles.append(StretchPoleSpec(f"Q{idx}", "queen", px, py, 4.4, "rubber_dome_150", "rubber_foot"))
        self.assertEqual(len(cfg.poles), 20)

        # Config roundtrip preserves all 20 poles and all Phase 30 Freeform hardware options
        cfg.pole_sock_color = "black"
        cfg.include_groundsheet_deck = "timber_deck"
        cfg.use_v_peg_straps = True
        cfg.use_outer_swivel_bases = True
        cfg2 = StretchTentConfig.from_dict(cfg.to_dict())
        self.assertEqual(len(cfg2.poles), 20)
        self.assertEqual(cfg2.pole_sock_color, "black")
        self.assertEqual(cfg2.include_groundsheet_deck, "timber_deck")
        self.assertTrue(cfg2.use_outer_swivel_bases)

        study, res, rig = build_stretch_tent_scene(self.doc, cfg2)
        self.assertIsNotNone(study)
        self.assertEqual(len([pc for pc in res.pole_checks if pc.role in ("king", "queen")]), 20)
        self.assertGreater(res.ff_result.surface_area_m2, 700.0)
        self.assertIsNotNone(self.doc.getObject("Stretch_Poles"))
        self.assertFalse(self.doc.getObject("Stretch_Poles").Shape.isNull())
        self.assertIsNotNone(self.doc.getObject("Stretch_GroundSheet"))
        self.assertIsNotNone(self.doc.getObject("Stretch_ScaleFigure"))

    def test_03_all_freeform_3d_rigging_components_on_tent_and_sku_bom(self):
        # Test F-600 with Clear PVC framed sidewalls + Black pole socks + Timber deck + V-pegs + Swivel bases
        cfg_f600 = create_stretch_preset_config("f_600", rigging_style="enclosed_sidewalls")
        cfg_f600.pole_sock_color = "black"
        cfg_f600.include_groundsheet_deck = "groundsheet"
        cfg_f600.use_v_peg_straps = True
        cfg_f600.use_outer_swivel_bases = True
        cfg_f600.include_peg_and_ratchet_covers = True
        cfg_f600.show_scale_figure = True
        cfg_f600.sidewall_style = "clear_pvc"

        _, res_f, rig_f = build_stretch_tent_scene(self.doc, cfg_f600)
        for obj_name in (
            "Stretch_Poles",
            "Stretch_AluMushroomTops",
            "Stretch_MushroomCovers",
            "Stretch_OuterCapsApex",
            "Stretch_BasePlatesCups",
            "Stretch_GuyWebbing",
            "Stretch_VPegStraps",
            "Stretch_RatchetCovers",
            "Stretch_GroundAnchors",
            "Stretch_PegCovers",
            "Stretch_SidewallFrames",
            "Stretch_Sidewalls",
            "Stretch_SidewallJPegs",
            "Stretch_GroundSheet",
            "Stretch_ScaleFigure",
        ):
            obj = self.doc.getObject(obj_name)
            self.assertIsNotNone(obj, f"Missing 3D Freeform rigging object: {obj_name}")
            self.assertFalse(obj.Shape.isNull(), f"Empty shape on {obj_name}")

        # Verify authentic Freeform SKUs appear in BOM
        bom_txt = " | ".join(item.name for item in rig_f.bom)
        for sku_tag in (
            "[4AR00065]",
            "[GL114800]",
            "[4AR00015 / 4FS00007 / 4FS00155]",
            "[4FS00242 / 4FS00250]",
            "[4FS00242 / 4FS00265]",
            "[4FS00043]",
            "[4FS00052]",
            "[4FS00207",
            "[SIDEWALL_V3_CLEAR]",
            "[4FS00225]",
            "[FR100285]",
            "[POLE_SOCK_76]",
            "[4FS00223",
            "[TENT_BAG_BOX",
        ):
            self.assertIn(sku_tag, bom_txt, f"Missing SKU {sku_tag} in BOM")

        # Also test corners_down F-600 for 4-peg Corner Anchor Base Plates (4FS00260)
        cfg_arch = create_stretch_preset_config("f_600", rigging_style="corners_down")
        _, _, rig_a = build_stretch_tent_scene(self.doc, cfg_arch)
        anc_plates = self.doc.getObject("Stretch_AnchorBasePlates")
        self.assertIsNotNone(anc_plates, "Missing 4FS00260 Anchor Base Plates on F-600 corners_down")
        self.assertFalse(anc_plates.Shape.isNull())
        self.assertTrue(any("[4FS00260]" in item.name for item in rig_a.bom))

        # Also test Joined Twin for curved half-pipe Joining Gutter V3 & Modular 3-Leg Window V-Bridles
        cfg_twin = create_stretch_preset_config("joined_twin_gutter", rigging_style="three_sides_down")
        _, _, rig_t = build_stretch_tent_scene(self.doc, cfg_twin)
        self.assertIsNotNone(self.doc.getObject("Stretch_JoiningGutter"))
        self.assertIsNotNone(self.doc.getObject("Stretch_WindowBridles"))
        self.assertTrue(any("[GUTTER_V3]" in item.name for item in rig_t.bom))
        self.assertTrue(any("[4FS00020" in item.name for item in rig_t.bom))
        self.assertTrue(any("[4FS00227]" in item.name for item in rig_t.bom))

    def test_04_fabric_weight_720gsm_and_vbridle_border_droop_physics(self):
        # 1. Standard Freeform F3 Pro 720 g/m² self-weight + V-Bridle OFF vs ON on 12x15m Flying Canopy
        cfg_off = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_off.use_window_v_bridles = False
        cfg_off.fabric_weight_g_m2 = 720.0
        cfg_rt = StretchTentConfig.from_dict(cfg_off.to_dict())
        self.assertFalse(cfg_rt.use_window_v_bridles)
        self.assertAlmostEqual(cfg_rt.fabric_weight_g_m2, 720.0, places=2)

        _, res_off, rig_off = build_stretch_tent_scene(self.doc, cfg_rt)
        self.assertAlmostEqual(res_off.fabric_weight_g_m2, 720.0, places=1)
        # Canopy area (~200+ m²) * 0.72 kg/m² + ~54 m 3-ply hem (~30 kg) -> > 165 kg
        self.assertGreater(res_off.fabric_mass_kg, 165.0)
        self.assertAlmostEqual(res_off.fabric_weight_kn, res_off.fabric_mass_kg * 9.81 / 1000.0, delta=0.05)
        # Explicit F3 Pro 720 g/m² BOM item without double-counting total system mass
        self.assertTrue(any("[F3PRO_720]" in item.name for item in rig_off.bom))
        sum_bom_kg = sum(item.total_mass_kg for item in rig_off.bom)
        self.assertAlmostEqual(rig_off.total_system_mass_kg, sum_bom_kg, delta=0.5)

        # Without V-Bridles, the heavy 720 g/m² border visibly hangs down between outer poles!
        self.assertGreater(res_off.border_eave_droop_mm, 120.0)
        b_idx = res_off.mesh.edge_cables[0].node_indices
        min_hem_z_off = float(res_off.mesh.nodes[b_idx, 2].min())
        self.assertLess(min_hem_z_off, cfg_off.eave_height_m - 0.10)
        self.assertIsNone(self.doc.getObject("Stretch_WindowBridles"))

        # 2. Enable 3-Leg Window V-Bridles [4FS00020] -> pulls border taut, slashing gravity droop >= 65%!
        cfg_on = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_on.use_window_v_bridles = True
        cfg_on.fabric_weight_g_m2 = 720.0
        _, res_on, rig_on = build_stretch_tent_scene(self.doc, cfg_on)
        self.assertLess(res_on.border_eave_droop_mm, 55.0)
        self.assertLess(res_on.border_eave_droop_mm, 0.35 * res_off.border_eave_droop_mm)
        self.assertGreater(res_on.max_peg_pullout_kgf, res_off.max_peg_pullout_kgf)
        self.assertIsNotNone(self.doc.getObject("Stretch_WindowBridles"))
        self.assertTrue(any("[4FS00020" in item.name for item in rig_on.bom))

        # 3. Fabric weight sensitivity: 900 g/m² hangs deeper and puts more dead-load on poles than 560 g/m²
        cfg_light = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_light.use_window_v_bridles = False
        cfg_light.fabric_weight_g_m2 = 560.0
        res_light = solve_stretch_form_finding(cfg_light)

        cfg_heavy = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_heavy.use_window_v_bridles = False
        cfg_heavy.fabric_weight_g_m2 = 900.0
        res_heavy = solve_stretch_form_finding(cfg_heavy)

        self.assertGreater(res_heavy.fabric_mass_kg, res_light.fabric_mass_kg * 1.45)
        self.assertGreater(res_heavy.border_eave_droop_mm, res_light.border_eave_droop_mm * 1.35)
        self.assertGreater(res_heavy.max_pole_load_kn, res_light.max_pole_load_kn)

    def test_05_border_insets_little_arches_and_internal_tension_rope(self):
        # Verify BORDER_ROPE_12MM SKU registered in official Freeform catalog
        self.assertIn("BORDER_ROPE_12MM", FREEFORM_RIGGING_CATALOG)

        # Configure 12x15 m F3 Pro 720 g/m² tent with Scalloped Border Insets + Adjustable Internal Border Rope
        cfg_tight = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_tight.catenary_boundary_rope = True
        cfg_tight.border_inset_pct = 9.0
        cfg_tight.border_rope_tension_kn = 3.2
        cfg_tight.fabric_weight_g_m2 = 720.0

        cfg_rt = StretchTentConfig.from_dict(cfg_tight.to_dict())
        self.assertTrue(cfg_rt.catenary_boundary_rope)
        self.assertAlmostEqual(cfg_rt.border_inset_pct, 9.0, places=2)
        self.assertAlmostEqual(cfg_rt.border_rope_tension_kn, 3.2, places=2)

        _, res_tight, rig_tight = build_stretch_tent_scene(self.doc, cfg_rt)
        # Little arches visibly rise between outer poles above eave_height_m and curve inward in plan
        self.assertGreater(res_tight.border_inset_arch_rise_mm, 180.0)
        self.assertGreater(res_tight.border_inset_depth_mm, 220.0)
        self.assertGreater(res_tight.border_rope_length_m, 48.0)
        self.assertAlmostEqual(res_tight.border_rope_tension_kn, 3.2, places=2)
        b_idx = res_tight.mesh.edge_cables[0].node_indices
        max_hem_z = float(res_tight.mesh.nodes[b_idx, 2].max())
        self.assertGreater(max_hem_z, cfg_tight.eave_height_m + 0.16)

        # 3D Internal Border Tension Rope object & BOM item present; redundant V-Bridles absent
        rope_obj = self.doc.getObject("Stretch_BorderInsetRope")
        self.assertIsNotNone(rope_obj, "Missing 3D Stretch_BorderInsetRope object")
        self.assertFalse(rope_obj.Shape.isNull())
        self.assertIsNone(self.doc.getObject("Stretch_WindowBridles"))
        self.assertTrue(any("[BORDER_ROPE_12MM]" in item.name for item in rig_tight.bom))

        # Tightening vs loosening internal border rope directly controls gravity sag, arch lift & guy tension!
        cfg_loose = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_loose.catenary_boundary_rope = True
        cfg_loose.border_inset_pct = 9.0
        cfg_loose.border_rope_tension_kn = 0.5
        cfg_loose.fabric_weight_g_m2 = 720.0
        res_loose = solve_stretch_form_finding(cfg_loose)

        self.assertGreater(res_loose.border_eave_droop_mm, 75.0)
        self.assertLess(res_tight.border_eave_droop_mm, 25.0)
        self.assertLess(res_tight.border_eave_droop_mm, 0.30 * res_loose.border_eave_droop_mm)
        self.assertGreater(res_tight.border_inset_arch_rise_mm, res_loose.border_inset_arch_rise_mm + 45.0)
        self.assertGreater(res_tight.max_peg_pullout_kgf, res_loose.max_peg_pullout_kgf)

    def test_06_interactive_rigging_dragging_overrides_and_live_warm_solver(self):
        cfg = create_stretch_preset_config("tentbook_12x15", rigging_style="corners_down")
        cfg.site_anchor_points = [{"id": "WALL_BOLLARD", "x_m": 0.0, "y_m": -8.2}]
        res0 = solve_stretch_form_finding(cfg)

        # 1a. Incremental single-frame live drag (+0.35 m King pole) matches full equilibrium within < 6 cm
        p0 = cfg.poles[0]
        h0 = float(p0.height_m)
        set_stretch_pole_height(cfg, p0.pole_id, h0 + 0.35, res=res0)
        res_inc_live = solve_stretch_form_finding(cfg, warm_nodes=res0.mesh.nodes, live_preview=True)
        res_inc_full = solve_stretch_form_finding(cfg)
        self.assertIsNone(res_inc_live.wind_gust)
        self.assertIsNone(res_inc_live.ponding)
        self.assertLessEqual(res_inc_live.ff_result.dr_iterations, 28)
        mean_inc_diff = float(np.mean(np.linalg.norm(res_inc_live.mesh.nodes - res_inc_full.mesh.nodes, axis=1)))
        self.assertLess(mean_inc_diff, 0.06, f"Incremental warm live solve drifted {mean_inc_diff:.3f} m from full")

        # 1b. Larger asymmetric King pole resize & XY reposition
        applied_king_h = set_stretch_pole_height(cfg, p0.pole_id, h0 + 1.15, res=res0)
        self.assertAlmostEqual(applied_king_h, round(h0 + 1.15, 3), places=2)
        new_px, new_py = move_stretch_internal_pole(cfg, p0.pole_id, p0.x_m + 0.65, p0.y_m - 0.45)
        self.assertNotAlmostEqual(new_px, 0.0, places=2)
        res_warm1 = solve_stretch_form_finding(cfg, warm_nodes=res_inc_full.mesh.nodes, live_preview=True)
        self.assertIsNone(res_warm1.wind_gust)
        self.assertIsNone(res_warm1.ponding)
        self.assertLessEqual(res_warm1.ff_result.dr_iterations, 28)

        # 2. Lift low SW touchdown corner ("corner_sw") into an active outer corner pole
        set_stretch_pole_height(cfg, "corner_sw", 2.35, res=res0)

        # 3. Slide an outer south pole along 500 mm perimeter patches, resize it taller, and change foot rake
        south_sps = [
            sd for sd in (res0.mesh.params or {}).get("side_poles", [])
            if str(sd.get("station_id", "")).startswith("south_")
        ]
        self.assertTrue(south_sps, "Expected at least one south outer pole on corners_down 12x15 tent")
        sp_s0 = south_sps[0]
        st_side = str(sp_s0["station_id"])
        orig_sx = float(sp_s0["x_m"])
        target_sx = orig_sx + (2.0 if orig_sx <= 0.0 else -2.0)
        u_new, patch_lbl = move_stretch_outer_pole_to_patch(cfg, st_side, (target_sx, float(sp_s0["y_m"])), res=res0)
        self.assertGreater(u_new, 0.0)
        self.assertTrue(patch_lbl)
        set_stretch_pole_height(cfg, st_side, 3.35, res=res0)
        nrm = sp_s0["normal_xy"]
        tilt_deg = set_stretch_outer_pole_base_xy(
            cfg,
            st_side,
            (target_sx - float(nrm[0]) * 1.15, float(sp_s0["y_m"]) - float(nrm[1]) * 1.15),
            (target_sx, float(sp_s0["y_m"])),
            3.35,
            (float(nrm[0]), float(nrm[1])),
        )
        self.assertGreater(tilt_deg, 15.0)

        # 4. Drag two un-slid side-guy ground anchors: one snaps magnetically onto peer anchor, another onto site_anchor_points
        side_acs = [
            ac for ac in res0.anchor_checks
            if ac.anchor_kind == "side_guy" and ac.override_key and ac.station_id != st_side
        ]
        self.assertGreaterEqual(len(side_acs), 3)
        ac_src, ac_dst = side_acs[0], side_acs[1]
        fx, fy, snap_id = move_stretch_ground_anchor(
            cfg,
            ac_src.override_key,
            (ac_dst.ground_xyz_m[0] + 0.14, ac_dst.ground_xyz_m[1] - 0.12),
            res=res0,
            snap_radius_m=0.45,
        )
        self.assertEqual(snap_id, ac_dst.anchor_id)
        self.assertAlmostEqual(fx, ac_dst.ground_xyz_m[0], places=2)
        self.assertAlmostEqual(fy, ac_dst.ground_xyz_m[1], places=2)

        ac_site = side_acs[2]
        sx_b, sy_b, snap_site = move_stretch_ground_anchor(
            cfg,
            ac_site.override_key,
            (0.18, -8.05),
            res=res0,
            snap_radius_m=0.45,
        )
        self.assertEqual(snap_site, "WALL_BOLLARD")
        self.assertAlmostEqual(sx_b, 0.0, places=2)
        self.assertAlmostEqual(sy_b, -8.2, places=2)

        # 5. Chained multi-jump live warm-started solver vs full solver (< 12 cm over 15 m canopy)
        res_live = solve_stretch_form_finding(cfg, warm_nodes=res_warm1.mesh.nodes, live_preview=True)
        res_full = solve_stretch_form_finding(cfg)
        self.assertIsNone(res_live.wind_gust)
        self.assertIsNone(res_live.ponding)
        self.assertLessEqual(res_live.ff_result.dr_iterations, 28)
        mean_diff_m = float(np.mean(np.linalg.norm(res_live.mesh.nodes - res_full.mesh.nodes, axis=1)))
        self.assertLess(mean_diff_m, 0.12, f"Warm live preview drifted {mean_diff_m:.3f} m from full solve")

        # Verify deformed overrides propagated into 3D side_poles & anchor_checks
        self.assertGreater(float(np.max(res_full.mesh.nodes[:, 2])), h0 + 0.75)
        full_sp_map = {sd.get("station_id"): sd for sd in (res_full.mesh.params or {}).get("side_poles", [])}
        self.assertIn("corner_sw", full_sp_map)
        self.assertAlmostEqual(float(full_sp_map["corner_sw"]["height_m"]), 2.35, places=2)
        sw_kinds = {ac.anchor_kind for ac in res_full.anchor_checks if ac.station_id == "corner_sw"}
        self.assertIn("corner_ortho_x", sw_kinds)
        self.assertIn("corner_ortho_y", sw_kinds)
        self.assertIn(st_side, full_sp_map)
        self.assertGreater(abs(float(full_sp_map[st_side]["x_m"]) - orig_sx), 0.35)
        self.assertAlmostEqual(float(full_sp_map[st_side]["height_m"]), 3.35, places=2)
        self.assertAlmostEqual(float(full_sp_map[st_side]["tilt_out_deg"]), tilt_deg, places=1)

        ac_by_okey = {ac.override_key: ac for ac in res_full.anchor_checks}
        self.assertAlmostEqual(ac_by_okey[ac_src.override_key].ground_xyz_m[0], ac_by_okey[ac_dst.override_key].ground_xyz_m[0], places=2)
        self.assertAlmostEqual(ac_by_okey[ac_src.override_key].ground_xyz_m[1], ac_by_okey[ac_dst.override_key].ground_xyz_m[1], places=2)

        # 6. Config JSON round-trip, headless 3D handle generation, and reset_stretch_rigging_overrides
        cfg_rt = StretchTentConfig.from_dict(cfg.to_dict())
        self.assertEqual(cfg_rt.perimeter_overrides, cfg.perimeter_overrides)
        self.assertEqual(cfg_rt.ground_anchor_overrides, cfg.ground_anchor_overrides)
        self.assertEqual(len(cfg_rt.site_anchor_points), 1)

        handles = build_rig_handles(cfg_rt, res_full)
        h_kinds = {h.kind for h in handles}
        for req_k in (
            "center_pole_height",
            "center_pole_move",
            "outer_pole_height",
            "outer_pole_patch",
            "outer_pole_base",
            "ground_anchor",
        ):
            self.assertIn(req_k, h_kinds, f"Missing 3D rig handle kind {req_k}")

        reset_stretch_rigging_overrides(cfg_rt)
        self.assertEqual(cfg_rt.perimeter_overrides, {})
        self.assertEqual(cfg_rt.ground_anchor_overrides, {})
        self.assertEqual(cfg_rt.soldier_overrides, {})

    def test_07_all_23_stretch_presets_and_signature_configs(self):
        self.assertGreaterEqual(len(STRETCH_PRESETS), 23)
        expected_ids = {
            "modular_small_7_5x10",
            "modular_medium_10_5x15",
            "tentbook_12x15",
            "classic_15x20",
            "modular_large_15x21",
            "inset_arches_12x15",
            "inset_arches_15x20",
            "vbridle_taut_15x20",
            "unbridled_hanging_15x20",
            "manta_110",
            "octa_286",
            "octa_380",
            "grand_f450",
            "f_600",
            "f_1000",
            "joined_twin_gutter",
            "tentbook_12x30_coupled",
            "zizkov_custom_venue_28x20",
            "stage_canopy_15x20",
            "enclosed_winter_12x15",
            "asymmetric_rigged_15x20",
            "hillside_courtyard_15x20",
            "custom_multi_pole",
        }
        self.assertTrue(expected_ids.issubset(set(STRETCH_PRESETS.keys())))

        for pid in STRETCH_PRESETS:
            cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)
            self.assertEqual(cfg.preset_id, pid)
            self.assertGreaterEqual(len(cfg.poles), 1, f"{pid} must have at least 1 internal pole")

        # Verify signature properties of newly integrated showcase presets
        cfg_inset = create_stretch_preset_config("inset_arches_12x15", apply_preset_defaults=True)
        self.assertTrue(cfg_inset.catenary_boundary_rope)
        self.assertAlmostEqual(cfg_inset.border_inset_pct, 8.5, places=1)
        self.assertFalse(cfg_inset.use_window_v_bridles)
        self.assertEqual(cfg_inset.rigging_style, "flying_canopy")

        cfg_vb = create_stretch_preset_config("vbridle_taut_15x20", apply_preset_defaults=True)
        self.assertTrue(cfg_vb.use_window_v_bridles)
        self.assertAlmostEqual(cfg_vb.fabric_weight_g_m2, 720.0, places=1)

        cfg_unb = create_stretch_preset_config("unbridled_hanging_15x20", apply_preset_defaults=True)
        self.assertFalse(cfg_unb.use_window_v_bridles)
        self.assertAlmostEqual(cfg_unb.fabric_weight_g_m2, 720.0, places=1)

        cfg_ziz = create_stretch_preset_config("zizkov_custom_venue_28x20", apply_preset_defaults=True)
        self.assertEqual(len(cfg_ziz.poles), 12)
        self.assertEqual(sum(1 for p in cfg_ziz.poles if p.role == "king"), 4)
        self.assertEqual(sum(1 for p in cfg_ziz.poles if p.role == "queen"), 8)
        self.assertTrue(cfg_ziz.include_storm_belts)
        self.assertEqual(cfg_ziz.include_groundsheet_deck, "timber_deck")

        cfg_stage = create_stretch_preset_config("stage_canopy_15x20", apply_preset_defaults=True)
        self.assertEqual(cfg_stage.rigging_style, "one_side_down")
        self.assertIn("south_1", cfg_stage.perimeter_overrides)

        cfg_win = create_stretch_preset_config("enclosed_winter_12x15", apply_preset_defaults=True)
        self.assertEqual(cfg_win.rigging_style, "enclosed_sidewalls")
        self.assertEqual(cfg_win.sidewall_style, "clear_pvc")

        cfg_asym = create_stretch_preset_config("asymmetric_rigged_15x20", apply_preset_defaults=True)
        self.assertIn("corner_sw", cfg_asym.perimeter_overrides)
        self.assertIn("south_1", cfg_asym.ground_anchor_overrides)
        self.assertGreaterEqual(len(cfg_asym.site_anchor_points), 2)

        cfg_hill = create_stretch_preset_config("hillside_courtyard_15x20", apply_preset_defaults=True)
        self.assertEqual(cfg_hill.terrain.mode, "sloped_hill")
        self.assertEqual(len(cfg_hill.obstacles), 2)

        # Solve signature site presets to confirm full 3D convergence
        for sig_cfg in (cfg_ziz, cfg_asym, cfg_hill):
            res = solve_stretch_form_finding(sig_cfg)
            self.assertGreater(res.ff_result.surface_area_m2, 180.0)
            self.assertGreater(res.peak_stretch_pct, 1.5)
            self.assertLess(res.peak_stretch_pct, 32.0)

    def test_08_parametric_stretch_recompute_and_verbose_progress_callbacks(self):
        import json
        from tensile_core.form_finding import solve_form_finding
        from tensile_core.patterning import generate_cutting_patterns
        from tensile_core.presets import generate_preset
        from tensile_core.wind_normatives import WindSnowCalcInput, calculate_tent_wind_snow_loads

        # 1. Stretch tent parametric recompute must update BOTH canopy AND StretchRiggingAssembly
        cfg = create_stretch_preset_config("vbridle_taut_15x20", apply_preset_defaults=True)
        build_events = []
        study, res0, _rig0 = build_stretch_tent_scene(
            self.doc,
            cfg,
            study_name="TensileStudy",
            progress_cb=lambda p, m: build_events.append((int(p), str(m))),
        )
        self.assertTrue(build_events, "Expected verbose progress events from build_stretch_tent_scene")
        self.assertEqual(build_events[-1][0], 100)
        self.assertGreaterEqual(len(build_events), 5)

        surf0 = self.doc.getObject("TensileStudy_MembraneSurface")
        poles0 = self.doc.getObject("Stretch_Poles")
        self.assertIsNotNone(surf0)
        self.assertIsNotNone(poles0)
        area0 = float(json.loads(study.FormFindingSummaryJson)["surface_area_m2"])
        self.assertGreater(area0, 300.0)

        # Edit SpanX & SpanY directly on the FreeCAD study and recompute
        study.SpanX = 24000.0
        study.SpanY = 18000.0
        self.doc.recompute()

        surf1 = self.doc.getObject("TensileStudy_MembraneSurface")
        poles1 = self.doc.getObject("Stretch_Poles")
        self.assertIsNotNone(surf1)
        self.assertIsNotNone(poles1)
        # Canopy and 3D poles must scale together (never tiny canopy inside stale rigging!)
        self.assertGreater(surf1.Shape.BoundBox.XLength, 22500.0)
        self.assertGreater(poles1.Shape.BoundBox.XLength, 22000.0)
        self.assertLess(abs(surf1.Shape.BoundBox.XLength - poles1.Shape.BoundBox.XLength), 3500.0)
        area1 = float(json.loads(study.FormFindingSummaryJson)["surface_area_m2"])
        self.assertGreater(area1, area0 + 80.0, "FormFindingSummaryJson area must refresh on stretch recompute")
        cfg_after = StretchTentConfig.from_dict(json.loads(study.StretchConfigJSON))
        self.assertAlmostEqual(cfg_after.width_m, 24.0, places=2)
        self.assertAlmostEqual(cfg_after.length_m, 18.0, places=2)

        # 2. Verify monotonic verbose progress callbacks across Wind/Snow, FDM+DR, Stretch DR, and Patterning
        wind_events = []
        w_res = calculate_tent_wind_snow_loads(
            res0.mesh,
            WindSnowCalcInput(country="CZ", wind_zone="CZ_II", snow_zone="CZ_II"),
            progress_cb=lambda p, m: wind_events.append((int(p), str(m))),
        )
        self.assertGreater(w_res.qp_kn_m2, 0.2)
        self.assertGreaterEqual(len(wind_events), 6)
        self.assertEqual(wind_events[-1][0], 100)
        self.assertTrue(all(wind_events[i][0] <= wind_events[i + 1][0] for i in range(len(wind_events) - 1)))

        hypar = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, nx=10, ny=10)
        ff_events = []
        ff = solve_form_finding(hypar, progress_cb=lambda p, m: ff_events.append((int(p), str(m))))
        self.assertGreater(ff.surface_area_m2, 45.0)
        self.assertGreaterEqual(len(ff_events), 4)
        self.assertEqual(ff_events[-1][0], 100)

        pat_events = []
        pat = generate_cutting_patterns(ff.mesh, seam_mode="geodesic", progress_cb=lambda p, m: pat_events.append((int(p), str(m))))
        self.assertGreaterEqual(len(pat.panels), 2)
        self.assertGreaterEqual(len(pat_events), 4)
        self.assertEqual(pat_events[-1][0], 100)
