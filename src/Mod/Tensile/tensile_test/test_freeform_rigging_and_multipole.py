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
