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

        # 2. Enable 3-Leg Window V-Bridles [4FS00020] -> stretches flanking border fabric OUTWARD & DOWNWARD
        # directly in the direction of the V-bridle ropes toward the O-ring AND slashes gravity droop >= 65%!
        cfg_on = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        cfg_on.use_window_v_bridles = True
        cfg_on.fabric_weight_g_m2 = 720.0
        _, res_on, rig_on = build_stretch_tent_scene(self.doc, cfg_on)
        self.assertEqual(res_off.v_bridle_rope_stretch_mm, 0.0)
        self.assertGreater(res_on.v_bridle_rope_stretch_mm, 120.0, "V-bridles must physically stretch adjacent ±500mm rim patch along ropes")
        self.assertLess(res_on.border_eave_droop_mm, 55.0)
        self.assertLess(res_on.border_eave_droop_mm, 0.35 * res_off.border_eave_droop_mm)
        self.assertGreater(res_on.max_peg_pullout_kgf, res_off.max_peg_pullout_kgf)
        self.assertIsNotNone(self.doc.getObject("Stretch_WindowBridles"))
        self.assertTrue(any("[4FS00020" in item.name for item in rig_on.bom))

        # Check actual 3D geometry of V-bridled flanking border attachment points (±500 mm patch right next to pole):
        # must pull OUTWARD along the rope direction (relative to unbridled OFF!) AND DOWNWARD toward the O-ring!
        vb_anchors = [ac for ac in res_on.anchor_checks if ac.o_ring_xyz_m is not None and ac.bridle_left_xyz_m is not None]
        self.assertGreaterEqual(len(vb_anchors), 4)
        hw = 0.5 * cfg_on.width_m
        hl = 0.5 * cfg_on.length_m
        outward_pulls = []
        outward_vs_off = []
        downward_pulls = []
        for ac in vb_anchors:
            top_z = float(ac.top_xyz_m[2])
            px, py = float(ac.top_xyz_m[0]), float(ac.top_xyz_m[1])
            ox, oy = float(ac.o_ring_xyz_m[0]), float(ac.o_ring_xyz_m[1])
            r2d = math.hypot(ox - px, oy - py) or 1.0
            ux, uy = (ox - px) / r2d, (oy - py) / r2d
            for flank_pt in (ac.bridle_left_xyz_m, ac.bridle_right_xyz_m):
                if flank_pt is None:
                    continue
                fx, fy, fz = float(flank_pt[0]), float(flank_pt[1]), float(flank_pt[2])
                if ac.side == "south":
                    outward_pulls.append(-fy - hl)
                elif ac.side == "north":
                    outward_pulls.append(fy - hl)
                elif ac.side == "west":
                    outward_pulls.append(-fx - hw)
                elif ac.side == "east":
                    outward_pulls.append(fx - hw)
                ni = int(np.argmin(np.sum((res_on.mesh.nodes - np.array([fx, fy, fz])) ** 2, axis=1)))
                p_on = res_on.mesh.nodes[ni]
                p_off = res_off.mesh.nodes[ni]
                outward_vs_off.append((p_on[0] - p_off[0]) * ux + (p_on[1] - p_off[1]) * uy)
                downward_pulls.append(top_z - fz)
        self.assertGreater(min(outward_pulls), 0.12, f"V-bridle ropes must stretch border outward (>0.12m), got {min(outward_pulls):.3f}m")
        self.assertGreater(min(outward_vs_off), 0.11, f"V-bridle ropes must pull ±500mm flanking patch >=0.11m further outward than OFF, got {min(outward_vs_off):.3f}m")
        self.assertGreater(float(np.mean(outward_vs_off)), 0.14, f"Mean V-bridle outward pull vs OFF must exceed 0.14m, got {float(np.mean(outward_vs_off)):.3f}m")
        self.assertGreater(min(downward_pulls), 0.20, f"V-bridle ropes must pull flanking border downward toward O-ring (>0.20m), got {min(downward_pulls):.3f}m")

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
        self.assertEqual(len(cfg_vb.poles), 5, "15x20 must use authentic 5-pole Freeform quincunx (1K + 4Q)")

        for pid_15x20 in (
            "classic_15x20",
            "modular_large_15x21",
            "inset_arches_15x20",
            "unbridled_hanging_15x20",
            "stage_canopy_15x20",
            "asymmetric_rigged_15x20",
            "hillside_courtyard_15x20",
        ):
            c5 = create_stretch_preset_config(pid_15x20, apply_preset_defaults=True)
            self.assertEqual(len(c5.poles), 5, f"{pid_15x20} must have 5 internal poles (1K + 4Q)")
            self.assertEqual(sum(1 for p in c5.poles if p.role == "king"), 1)
            self.assertEqual(sum(1 for p in c5.poles if p.role == "queen"), 4)

        cfg_f450 = create_stretch_preset_config("grand_f450", apply_preset_defaults=True)
        self.assertEqual(len(cfg_f450.poles), 9, "Grand F-450 must use 9 internal poles (3K + 6Q)")
        cfg_cmp = create_stretch_preset_config("custom_multi_pole", apply_preset_defaults=True)
        self.assertEqual(len(cfg_cmp.poles), 12, "Custom 30x22 multi-pole must start with 12 internal poles (4K + 8Q)")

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

    def test_09_tent_smart_snapping_engine(self):
        from tensile_core.stretch_tent import StretchPoleSpec
        from tensile_core.tent_snap import (
            TentSnapConfig,
            TentStickySnapState,
            compute_tent_height_snap,
            compute_tent_patch_alignment_snap,
            compute_tent_rake_snap,
            compute_tent_xy_snap,
        )

        cfg = create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)
        cfg.poles = [
            StretchPoleSpec("K1", "king", -3.0, 2.0, 4.8, "alu_mushroom_250", "universal_slider"),
            StretchPoleSpec("K2", "king", 3.0, 2.0, 4.8, "alu_mushroom_250", "universal_slider"),
        ]
        cfg.site_anchor_points = [{"id": "WALL_BOLLARD", "x_m": 0.0, "y_m": -10.0}]
        res = solve_stretch_form_finding(cfg)
        scfg = TentSnapConfig(capture_radius_m=0.40)
        sticky = TentStickySnapState()

        # 1. Origin (0, 0) capture + sticky hysteresis release
        s0 = compute_tent_xy_snap((0.18, -0.14), "add_pole", cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s0.kind, "origin")
        self.assertEqual(s0.pos_xy, (0.0, 0.0))
        self.assertGreaterEqual(len(s0.guides), 2)
        # Move slightly past capture radius (0.52m > 0.47m) -> sticky lock keeps origin until release radius (0.73m)
        s0_hold = compute_tent_xy_snap((0.52, 0.0), "add_pole", cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s0_hold.kind, "origin")
        self.assertEqual(s0_hold.pos_xy, (0.0, 0.0))

        # 2. Midpoint between K1 (-3, 2) and K2 (3, 2) -> (0, 2) with golden guide
        sticky.reset()
        s_mid = compute_tent_xy_snap((0.15, 2.12), "add_pole", cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_mid.kind, "midpoint")
        self.assertAlmostEqual(s_mid.pos_xy[0], 0.0, places=2)
        self.assertAlmostEqual(s_mid.pos_xy[1], 2.0, places=2)
        self.assertIn("MID", s_mid.badge)
        self.assertTrue(any(g.kind == "midpoint" for g in s_mid.guides))

        # 3. Mirror symmetry across Y centerline: K1 (-3, 2) -> (-3, -2)
        sticky.reset()
        s_sym = compute_tent_xy_snap((-2.88, -2.14), "add_pole", cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_sym.kind, "symmetry")
        self.assertAlmostEqual(s_sym.pos_xy[0], -3.0, places=2)
        self.assertAlmostEqual(s_sym.pos_xy[1], -2.0, places=2)
        self.assertIn("MIRROR", s_sym.badge)

        # 4. Equal-bay continuation: add K3 at (-3, -1) & K4 at (0, -1) -> snaps to (3, -1)
        cfg_eq = create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)
        cfg_eq.poles = [
            StretchPoleSpec("K1", "king", -4.0, -1.0, 4.8, "alu_mushroom_250", "universal_slider"),
            StretchPoleSpec("K2", "king", 0.0, -1.0, 4.8, "alu_mushroom_250", "universal_slider"),
        ]
        sticky.reset()
        s_eq = compute_tent_xy_snap((3.92, -1.08), "add_pole", cfg_eq, None, snap_cfg=scfg, sticky=sticky)
        self.assertIn(s_eq.kind, ("equal_step", "symmetry"))
        self.assertAlmostEqual(s_eq.pos_xy[0], 4.0, places=2)
        self.assertAlmostEqual(s_eq.pos_xy[1], -1.0, places=2)

        # 5. 5.0 m safe pole-spacing clearance ring + Circle ∩ H-guide intersection!
        cfg_c = create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)
        cfg_c.poles = [StretchPoleSpec("K1", "king", -3.5, 1.5, 4.8, "alu_mushroom_250", "universal_slider")]
        sticky.reset()
        # Cursor near y=1.5 (aligned with K1) and x = -3.5 + 5.05 = 1.55 (right on 5.0m ring!)
        s_clr = compute_tent_xy_snap((1.58, 1.54), "add_pole", cfg_c, None, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_clr.kind, "clearance")
        self.assertAlmostEqual(math.hypot(s_clr.pos_xy[0] - (-3.5), s_clr.pos_xy[1] - 1.5), 5.0, places=2)
        self.assertAlmostEqual(s_clr.pos_xy[1], 1.5, places=2)
        self.assertTrue(any(c.kind == "clearance_5m" for c in s_clr.circles))

        # 6. Ground Anchor smart snap: Site Anchor, Shared Peer Anchor, and 90° Perpendicular Guy Ray
        side_acs = [ac for ac in res.anchor_checks if ac.override_key and ac.anchor_kind == "side_guy"]
        self.assertGreaterEqual(len(side_acs), 2)
        ac0, ac1 = side_acs[0], side_acs[1]
        sticky.reset()
        s_site = compute_tent_xy_snap((0.15, -9.85), "ground_anchor", cfg, res, exclude_id=ac0.override_key, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_site.kind, "site_anchor")
        self.assertEqual(s_site.pos_xy, (0.0, -10.0))

        sticky.reset()
        s_sh = compute_tent_xy_snap(
            (ac1.ground_xyz_m[0] + 0.12, ac1.ground_xyz_m[1] - 0.10),
            "ground_anchor",
            cfg,
            res,
            exclude_id=ac0.override_key,
            snap_cfg=scfg,
            sticky=sticky,
        )
        self.assertEqual(s_sh.kind, "shared_anchor")
        self.assertAlmostEqual(s_sh.pos_xy[0], ac1.ground_xyz_m[0], places=2)
        self.assertAlmostEqual(s_sh.pos_xy[1], ac1.ground_xyz_m[1], places=2)

        # 7. Patch alignment annotation with internal pole K1 (x=-3.0)
        s_pat = compute_tent_patch_alignment_snap("south_1", (-2.95, -7.5), "S-12", cfg, res, snap_cfg=scfg)
        self.assertEqual(s_pat.kind, "patch")
        self.assertIn("ALIGN K1", s_pat.badge)

        # 8. Vertical Height smart snap: Peer Pole Match (with 3D elevation guide), Eave, & 0.25m Modular
        sticky.reset()
        s_hm = compute_tent_height_snap(4.74, "center_pole_height", "K2", (3.0, 2.0), 0.0, cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_hm.kind, "height_match")
        self.assertAlmostEqual(s_hm.height_m, 4.80, places=2)
        self.assertEqual(len(s_hm.guides_3d), 1)

        sticky.reset()
        s_mod = compute_tent_height_snap(5.22, "center_pole_height", "K2", (3.0, 2.0), 0.0, cfg, res, snap_cfg=scfg, sticky=sticky)
        self.assertEqual(s_mod.kind, "height_modular")
        self.assertAlmostEqual(s_mod.height_m, 5.25, places=2)

        # 9. Outer Pole Rake Angle smart snap (12° Freeform standard)
        s_rk = compute_tent_rake_snap(11.3, snap_cfg=scfg)
        self.assertEqual(s_rk.kind, "rake")
        self.assertAlmostEqual(s_rk.rake_deg, 12.0, places=1)
        self.assertIn("STD", s_rk.badge)

        # 10. Alt bypass disables all snapping cleanly
        s_free = compute_tent_xy_snap((0.18, -0.14), "add_pole", cfg, res, snap_cfg=scfg, sticky=sticky, bypass=True)
        self.assertEqual(s_free.kind, "none")
        self.assertEqual(s_free.pos_xy, (0.18, -0.14))

    def test_10_scanned_terrain_coreldraw_rescale_and_autofit(self):
        import json
        import os
        import struct
        import tempfile
        import numpy as np

        from tensile_core.stretch_physics import SiteTerrainConfig, eval_terrain_z
        from tensile_core.terrain_scan import (
            ScannedTerrainData,
            TerrainFitOptions,
            auto_fit_tent_to_terrain,
            eval_scanned_z,
            generate_sample_scanned_terrain,
            load_scanned_terrain_file,
            rescale_terrain_by_target_dimension,
            rescale_terrain_by_two_points,
        )

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Raw uncalibrated OBJ terrain scan (120 × 100 raw units, slope + hill bump)
            obj_path = os.path.join(tmp, "site_raw.obj")
            xs = np.linspace(0.0, 120.0, 25)
            ys = np.linspace(0.0, 100.0, 21)
            with open(obj_path, "w", encoding="utf-8") as f:
                for y in ys:
                    for x in xs:
                        z = 0.08 * x + 0.03 * y + 1.2 * math.sin(0.06 * x)
                        f.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")

            load_ev = []
            scan = load_scanned_terrain_file(
                obj_path,
                up_axis="z",
                progress_cb=lambda p, m: load_ev.append((int(p), str(m))),
            )
            self.assertEqual(load_ev[-1][0], 100)
            self.assertAlmostEqual(scan.width_m, 120.0, places=1)
            self.assertAlmostEqual(scan.length_m, 100.0, places=1)
            relief_raw = scan.relief_m
            self.assertGreater(relief_raw, 8.0)

            # 2. CorelDRAW 2-Point Known Distance Scale: span (-20, 0) -> (+20, 0) = 40 raw units is really 12.0 m!
            fac = rescale_terrain_by_two_points(scan, (-20.0, 0.0), (20.0, 0.0), 12.0, include_z_in_measure=False, scale_z=True)
            self.assertAlmostEqual(fac, 0.30, places=4)
            self.assertAlmostEqual(scan.width_m, 36.0, places=2)
            self.assertAlmostEqual(scan.length_m, 30.0, places=2)
            self.assertAlmostEqual(scan.relief_m, relief_raw * 0.30, places=2)
            self.assertAlmostEqual(scan.total_scale_x, 0.30, places=4)
            self.assertAlmostEqual(scan.total_scale_z, 0.30, places=4)

            # 3. CorelDRAW Object Size Box: proportional lock (Width X -> 54.0 m => ×1.5 all axes)
            fx, fy, fz = rescale_terrain_by_target_dimension(scan, "x", 54.0, lock_aspect=True)
            self.assertAlmostEqual(fx, 1.5, places=3)
            self.assertAlmostEqual(fy, 1.5, places=3)
            self.assertAlmostEqual(fz, 1.5, places=3)
            self.assertAlmostEqual(scan.width_m, 54.0, places=2)
            self.assertAlmostEqual(scan.length_m, 45.0, places=2)

            # Unlocked Relief Z edit scales ONLY Z, leaving X and Y untouched
            w_before, l_before = scan.width_m, scan.length_m
            fx2, fy2, fz2 = rescale_terrain_by_target_dimension(scan, "z", 2.40, lock_aspect=False)
            self.assertAlmostEqual(fx2, 1.0, places=4)
            self.assertAlmostEqual(fy2, 1.0, places=4)
            self.assertAlmostEqual(scan.width_m, w_before, places=3)
            self.assertAlmostEqual(scan.length_m, l_before, places=3)
            self.assertAlmostEqual(scan.relief_m, 2.40, places=2)

            # 4. Verify multi-format parsers: Binary STL, ASCII PLY, XYZ, and ESRI ASC DEM
            stl_path = os.path.join(tmp, "patch_bin.stl")
            tris = [
                ((0.0, 0.0, 0.0), (20.0, 0.0, 1.5), (20.0, 16.0, 2.0)),
                ((0.0, 0.0, 0.0), (20.0, 16.0, 2.0), (0.0, 16.0, 0.5)),
            ]
            with open(stl_path, "wb") as f:
                f.write(b"Binary STL test" + b"\x00" * 65)
                f.write(struct.pack("<I", len(tris)))
                for v0, v1, v2 in tris:
                    f.write(struct.pack("<12fH", 0, 0, 1, *v0, *v1, *v2, 0))
            sc_stl = load_scanned_terrain_file(stl_path, up_axis="z")
            self.assertAlmostEqual(sc_stl.width_m, 20.0, places=1)
            self.assertAlmostEqual(sc_stl.length_m, 16.0, places=1)

            ply_path = os.path.join(tmp, "patch.ply")
            with open(ply_path, "w", encoding="utf-8") as f:
                f.write("ply\nformat ascii 1.0\nelement vertex 4\nproperty float x\nproperty float y\nproperty float z\nend_header\n")
                f.write("0 0 0\n18 0 1.2\n18 14 1.8\n0 14 0.4\n")
            sc_ply = load_scanned_terrain_file(ply_path, up_axis="z")
            self.assertAlmostEqual(sc_ply.width_m, 18.0, places=1)
            self.assertAlmostEqual(sc_ply.length_m, 14.0, places=1)

            asc_path = os.path.join(tmp, "dem.asc")
            with open(asc_path, "w", encoding="utf-8") as f:
                f.write("ncols 4\nnrows 3\nxllcorner 0\nyllcorner 0\ncellsize 5.0\nnodata_value -9999\n")
                f.write("2.0 2.2 2.4 2.6\n1.0 1.2 1.4 1.6\n0.0 0.2 0.4 0.6\n")
            sc_asc = load_scanned_terrain_file(asc_path)
            self.assertAlmostEqual(sc_asc.width_m, 15.0, places=1)
            self.assertAlmostEqual(sc_asc.length_m, 10.0, places=1)
            self.assertAlmostEqual(sc_asc.relief_m, 2.6, places=2)

            xyz_path = os.path.join(tmp, "cloud.xyz")
            with open(xyz_path, "w", encoding="utf-8") as f:
                f.write("# x, y, z\n-10, -8, 0.0\n10, -8, 1.0\n10, 8, 1.5\n-10, 8, 0.5\n")
            sc_xyz = load_scanned_terrain_file(xyz_path, up_axis="z")
            self.assertAlmostEqual(sc_xyz.width_m, 20.0, places=1)

        # 5. JSON round-trip inside StretchTentConfig + unified eval_terrain_z evaluation
        demo_scan = generate_sample_scanned_terrain("vineyard_hillside")
        cfg = create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)
        cfg.terrain = SiteTerrainConfig(mode="scanned", scanned_terrain=demo_scan.to_dict())
        rt_cfg = StretchTentConfig.from_dict(json.loads(json.dumps(cfg.to_dict())))
        self.assertEqual(rt_cfg.terrain.mode, "scanned")
        self.assertIsNotNone(rt_cfg.terrain.scanned_terrain)
        self.assertAlmostEqual(
            eval_terrain_z(4.0, 2.0, rt_cfg.terrain),
            eval_scanned_z(4.0, 2.0, demo_scan),
            places=3,
        )

        # 6. Automatic Fit Tent to Terrain ('level_horizon' + best-spot search)
        fit_ev = []
        res_lvl, fit_lvl = auto_fit_tent_to_terrain(
            rt_cfg,
            options=TerrainFitOptions(
                eave_strategy="level_horizon",
                min_headroom_m=2.25,
                auto_find_best_footprint=True,
                auto_adjust_guy_offsets=True,
                snap_modular_poles=True,
            ),
            progress_cb=lambda p, m: fit_ev.append((int(p), str(m))),
        )
        self.assertEqual(fit_ev[-1][0], 100)
        self.assertGreater(fit_lvl.outer_poles_adjusted, 0)
        self.assertGreater(fit_lvl.center_poles_adjusted, 0)
        self.assertGreaterEqual(fit_lvl.min_canopy_headroom_m, 2.0)

        # Downhill outer poles must be taller than uphill outer poles in level_horizon mode!
        outer_sched = [ps for ps in fit_lvl.pole_schedule if ps["role"] == "outer"]
        low_gnd = min(outer_sched, key=lambda d: d["ground_z_m"])
        high_gnd = max(outer_sched, key=lambda d: d["ground_z_m"])
        self.assertGreater(
            low_gnd["pole_height_m"],
            high_gnd["pole_height_m"] + 0.2,
            f"Downhill outer pole ({low_gnd}) must be taller than uphill pole ({high_gnd}) for level horizon eaves",
        )

        # 7. Automatic Fit ('follow_terrain') keeps outer pole lengths close to nominal eave height
        cfg_f = create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)
        cfg_f.terrain = SiteTerrainConfig(mode="scanned", scanned_terrain=generate_sample_scanned_terrain("courtyard_terrace").to_dict())
        res_fol, fit_fol = auto_fit_tent_to_terrain(
            cfg_f,
            options=TerrainFitOptions(eave_strategy="follow_terrain", min_headroom_m=2.20),
        )
        self.assertGreaterEqual(fit_fol.min_canopy_headroom_m, 2.0)

        # 8. 3D FreeCAD scene builder generates valid SiteGroundSurface BSpline for scanned terrain
        study, _res3d, _rig3d = build_stretch_tent_scene(
            self.doc,
            rt_cfg,
            stretch_res=res_lvl,
            study_name="TensileStudy",
        )
        self.assertIsNotNone(study)
        gnd_obj = self.doc.getObject("SiteGroundSurface")
        self.assertIsNotNone(gnd_obj)
        self.assertFalse(gnd_obj.Shape.isNull())
        self.assertGreater(gnd_obj.Shape.BoundBox.ZLength, 800.0, "Scanned 3D terrain surface must have >0.8 m vertical relief")

    def test_11_500mm_rim_patches_adjacent_vbridle_spacing_and_peg_options(self):
        import json

        # 1. Outer poles sit directly ON a 500 mm rim patch & V-bridle legs clip onto the VERY NEXT (±1) patch!
        for pid, style in (
            ("tentbook_12x15", "flying_canopy"),
            ("vbridle_taut_15x20", "flying_canopy"),
            ("classic_15x20", "corners_down"),
        ):
            cfg = create_stretch_preset_config(pid, rigging_style=style)
            cfg.use_window_v_bridles = True
            res = solve_stretch_form_finding(cfg)
            patches = res.perimeter_patches
            self.assertGreaterEqual(len(patches), 100, f"{pid} should have >=100 500mm rim patches")

            patch_pts = np.array([[p.x_m, p.y_m, p.z_m] for p in patches], dtype=float)
            # Median consecutive rim patch spacing matches 500 mm unstretched (~500-600 mm stretched)
            p_steps_mm = np.linalg.norm(np.roll(patch_pts, -1, axis=0) - patch_pts, axis=1) * 1000.0
            med_step = float(np.median(p_steps_mm))
            self.assertGreater(med_step, 460.0, f"{pid} median rim patch spacing too small: {med_step:.1f}mm")
            self.assertLess(med_step, 620.0, f"{pid} median rim patch spacing too large: {med_step:.1f}mm")

            # Every outer pole top sits directly ON a rim patch (< 2 mm)
            sps = (res.mesh.params or {}).get("side_poles", [])
            self.assertGreaterEqual(len(sps), 8)
            for sd in sps:
                p_xyz = np.array([sd["x_m"], sd["y_m"], sd["height_m"]], dtype=float)
                dists = np.linalg.norm(patch_pts - p_xyz, axis=1)
                idx_near = int(np.argmin(dists))
                self.assertLess(
                    float(dists[idx_near]) * 1000.0,
                    2.0,
                    f"{pid} outer pole {sd['pole_id']} not on rim patch (err={dists[idx_near]*1000.0:.2f}mm)",
                )
                self.assertIn(patches[idx_near].role, ("pole_patch", "corner_patch", "coupled_seam"))

            # Every V-bridle flanking leg clips onto the exact immediately adjacent patch (±1 step!)
            vb_acs = [
                ac for ac in res.anchor_checks
                if ac.o_ring_xyz_m is not None and ac.bridle_left_xyz_m is not None
            ]
            self.assertGreaterEqual(len(vb_acs), 4)
            n_p = len(patches)
            for ac in vb_acs:
                p_idx = int(np.argmin(np.linalg.norm(patch_pts - np.array(ac.top_xyz_m), axis=1)))
                for fp in (ac.bridle_left_xyz_m, ac.bridle_right_xyz_m):
                    self.assertIsNotNone(fp)
                    d_arr = np.linalg.norm(patch_pts - np.array(fp), axis=1)
                    b_idx = int(np.argmin(d_arr))
                    self.assertLess(float(d_arr[b_idx]) * 1000.0, 2.0, "V-bridle must clip directly onto a rim patch")
                    step = min((b_idx - p_idx) % n_p, (p_idx - b_idx) % n_p)
                    self.assertEqual(step, 1, f"{pid} V-bridle must attach to ±1 adjacent patch, got step={step}")
                    self.assertEqual(patches[b_idx].role, "bridle_patch")
                    dist_m = float(np.linalg.norm(np.array(fp) - np.array(ac.top_xyz_m)))
                    self.assertGreater(dist_m, 0.40)
                    self.assertLess(dist_m, 0.65)

        # 2. Configurable outer pole spacing within 3.5-6.0 m (quantized cleanly onto 500 mm rim patches)
        cfg_4m = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
        cfg_4m.outer_pole_spacing_m = 4.0
        res_4m = solve_stretch_form_finding(cfg_4m)

        cfg_5m = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
        cfg_5m.outer_pole_spacing_m = 5.0
        res_5m = solve_stretch_form_finding(cfg_5m)

        sps_4m = (res_4m.mesh.params or {}).get("side_poles", [])
        sps_5m = (res_5m.mesh.params or {}).get("side_poles", [])
        self.assertGreater(len(sps_4m), len(sps_5m), "4.0m spacing must place more outer poles than 5.0m spacing")

        # On 18x24m tent, 3.5m vs 4.5m vs 6.0m spacing produces three distinct outer-pole densities
        counts_18x24 = []
        for bay_m in (3.5, 4.5, 6.0):
            c_big = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
            c_big.width_m = 24.0
            c_big.length_m = 18.0
            c_big.outer_pole_spacing_m = bay_m
            r_big = solve_stretch_form_finding(c_big)
            counts_18x24.append(len((r_big.mesh.params or {}).get("side_poles", [])))
        self.assertGreater(counts_18x24[0], counts_18x24[1])
        self.assertGreater(counts_18x24[1], counts_18x24[2])

        # 3. 1 Peg vs 2 Pegs per guy rope + 1 Peg & 1 Rope corners (flying_canopy AND f_600 corners_down)
        cfg_1p = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
        cfg_1p.outer_pole_spacing_m = 4.0
        cfg_1p.pegs_per_guy = "one_peg"
        cfg_1p.corner_guy_mode = "single_rope_1peg"
        cfg_1p.ground_anchor_overrides = {"south_1": {"x_m": -4.0, "y_m": -10.0, "pegs": 2}}

        # Verify JSON round-trip preserves all new Phase 36 config fields & per-anchor peg override
        cfg_rt = StretchTentConfig.from_dict(json.loads(json.dumps(cfg_1p.to_dict())))
        self.assertAlmostEqual(cfg_rt.outer_pole_spacing_m, 4.0, places=2)
        self.assertEqual(cfg_rt.pegs_per_guy, "one_peg")
        self.assertEqual(cfg_rt.corner_guy_mode, "single_rope_1peg")
        self.assertEqual(cfg_rt.ground_anchor_overrides["south_1"]["pegs"], 2)

        # Clear per-anchor override to verify pure 1-peg scene first
        cfg_pure_1p = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
        cfg_pure_1p.outer_pole_spacing_m = 4.0
        cfg_pure_1p.pegs_per_guy = "one_peg"
        cfg_pure_1p.corner_guy_mode = "single_rope_1peg"
        _, res_1p, rig_1p = build_stretch_tent_scene(self.doc, cfg_pure_1p)
        crn_1p = [ac for ac in res_1p.anchor_checks if ac.station_id.startswith("corner_")]
        self.assertEqual(len(crn_1p), 4, "single_rope_1peg must put exactly 1 diagonal rope at each of the 4 corners")
        self.assertEqual({ac.anchor_kind for ac in crn_1p}, {"corner_45"})
        self.assertEqual({ac.pegs_used for ac in res_1p.anchor_checks}, {1})
        self.assertIsNone(self.doc.getObject("Stretch_VPegStraps"))
        self.assertIsNone(self.doc.getObject("Stretch_AnchorBasePlates"))
        rebar_1p = sum(it.quantity for it in rig_1p.bom if "PEGC0001" in it.name)

        # Compare against 2 pegs + dual 90° orthogonal raised corners
        cfg_2p = create_stretch_preset_config("vbridle_taut_15x20", rigging_style="flying_canopy")
        cfg_2p.outer_pole_spacing_m = 4.0
        cfg_2p.pegs_per_guy = "two_pegs"
        cfg_2p.corner_guy_mode = "dual_ortho"
        _, res_2p, rig_2p = build_stretch_tent_scene(self.doc, cfg_2p)
        crn_2p = [ac for ac in res_2p.anchor_checks if ac.station_id.startswith("corner_")]
        self.assertEqual(len(crn_2p), 8, "dual_ortho flying canopy must place 2 orthogonal ropes per corner (8 total)")
        self.assertEqual({ac.anchor_kind for ac in crn_2p}, {"corner_ortho_x", "corner_ortho_y"})
        self.assertEqual({ac.pegs_used for ac in res_2p.anchor_checks}, {2})
        self.assertIsNotNone(self.doc.getObject("Stretch_VPegStraps"))
        rebar_2p = sum(it.quantity for it in rig_2p.bom if "PEGC0001" in it.name)
        self.assertGreater(rebar_2p, rebar_1p + 18, "2-peg dual-ortho BOM must require significantly more rebar pegs")

        # Verify single_rope_1peg also overrides 4-peg base plates on F-600 corners_down
        cfg_f600_1p = create_stretch_preset_config("f_600", rigging_style="corners_down")
        cfg_f600_1p.pegs_per_guy = "one_peg"
        cfg_f600_1p.corner_guy_mode = "single_rope_1peg"
        _, res_f600_1p, _ = build_stretch_tent_scene(self.doc, cfg_f600_1p)
        crn_f = [ac for ac in res_f600_1p.anchor_checks if ac.station_id.startswith("corner_")]
        self.assertEqual(len(crn_f), 4)
        self.assertEqual({ac.pegs_used for ac in crn_f}, {1})
        self.assertIsNone(self.doc.getObject("Stretch_AnchorBasePlates"))



