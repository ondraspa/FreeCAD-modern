# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 30 unit tests: Official Freeform® Sketchfab 3D rigging hardware suite & unlimited center poles."""

import unittest

import FreeCAD

from tensile_core.freeform_rigging_catalog import FREEFORM_POLE_SOCK_COLORS, FREEFORM_RIGGING_CATALOG
from tensile_core.stretch_tent import (
    STRETCH_PRESETS,
    StretchPoleSpec,
    StretchTentConfig,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    generate_center_pole_grid,
    solve_stretch_form_finding,
)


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


