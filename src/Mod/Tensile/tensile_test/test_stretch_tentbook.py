# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 28 unit tests: stretch tent perimeter patches, 3-leg V-bridle guys,
perpendicular/45/dual-corner guy directions, soldier poles, storm belts, and
EN 13782 Tentbook dossier + multi-view SVG generation.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import unittest

import FreeCAD

from tensile_core.stretch_tent import (
    build_stretch_tent_scene,
    create_stretch_preset_config,
    solve_stretch_form_finding,
)
from tensile_core.stretch_tentbook import generate_en13782_tentbook


class TestStretchTentbookAndPatchRigging(unittest.TestCase):
    """Verify authentic stretch tent perimeter hardware, guy vectors & EN 13782 Tentbooks."""

    def test_01_side_patches_perpendicular_guys_and_vbridles(self):
        cfg = create_stretch_preset_config("tentbook_12x15", rigging_style="corners_down")
        res = solve_stretch_form_finding(cfg)

        canopy_w = float(res.mesh.nodes[:, 0].max() - res.mesh.nodes[:, 0].min())
        canopy_l = float(res.mesh.nodes[:, 1].max() - res.mesh.nodes[:, 1].min())
        self.assertAlmostEqual(res.plot_width_m, canopy_w + 2.0 * cfg.guy_offset_m, delta=0.10)
        self.assertAlmostEqual(res.plot_length_m, canopy_l + 2.0 * cfg.guy_offset_m, delta=0.10)
        self.assertGreaterEqual(res.plot_width_m, 21.0)
        self.assertGreaterEqual(res.plot_length_m, 18.0)
        self.assertGreaterEqual(len(res.perimeter_patches), 80)

        side_guys = [ac for ac in res.anchor_checks if ac.anchor_kind == "side_guy"]
        self.assertGreaterEqual(len(side_guys), 6)
        for ac in side_guys:
            self.assertIsNotNone(ac.o_ring_xyz_m)
            self.assertIsNotNone(ac.bridle_left_xyz_m)
            self.assertIsNotNone(ac.bridle_right_xyz_m)
            dx = ac.ground_xyz_m[0] - ac.top_xyz_m[0]
            dy = ac.ground_xyz_m[1] - ac.top_xyz_m[1]
            if ac.side in ("north", "south"):
                self.assertLess(abs(dx), 1e-3, f"North/South side guy {ac.anchor_id} skewed dx={dx}")
                self.assertGreater(abs(dy), 2.0)
            else:
                self.assertLess(abs(dy), 1e-3, f"East/West side guy {ac.anchor_id} skewed dy={dy}")
                self.assertGreater(abs(dx), 2.0)

        corner_45 = [ac for ac in res.anchor_checks if ac.anchor_kind == "corner_45"]
        self.assertEqual(len(corner_45), 4)
        for ac in corner_45:
            dx = abs(ac.ground_xyz_m[0] - ac.top_xyz_m[0])
            dy = abs(ac.ground_xyz_m[1] - ac.top_xyz_m[1])
            self.assertAlmostEqual(dx, dy, delta=0.15, msg=f"Corner {ac.anchor_id} must pull at 45 deg")

    def test_02_dual_orthogonal_corner_guys_soldier_poles_and_3d_shapes(self):
        # Flying canopy (4 raised corners) must emit 2 orthogonal guys per corner = 8
        cfg_fly = create_stretch_preset_config("tentbook_12x15", rigging_style="flying_canopy")
        res_fly = solve_stretch_form_finding(cfg_fly)
        ortho_x = [ac for ac in res_fly.anchor_checks if ac.anchor_kind == "corner_ortho_x"]
        ortho_y = [ac for ac in res_fly.anchor_checks if ac.anchor_kind == "corner_ortho_y"]
        self.assertEqual(len(ortho_x), 4)
        self.assertEqual(len(ortho_y), 4)
        for ac in ortho_x:
            self.assertLess(abs(ac.ground_xyz_m[1] - ac.top_xyz_m[1]), 1e-3)
            self.assertGreater(abs(ac.ground_xyz_m[0] - ac.top_xyz_m[0]), 2.0)
        for ac in ortho_y:
            self.assertLess(abs(ac.ground_xyz_m[0] - ac.top_xyz_m[0]), 1e-3)
            self.assertGreater(abs(ac.ground_xyz_m[1] - ac.top_xyz_m[1]), 2.0)

        # Three sides down + storm belts: short ground ties, 1.5m-inset soldier poles, 3D hardware
        cfg_closed = create_stretch_preset_config("tentbook_12x15", rigging_style="three_sides_down")
        cfg_closed.include_storm_belts = True
        doc = FreeCAD.newDocument("TestPhase28Stretch")
        try:
            study, res_closed, rig = build_stretch_tent_scene(
                doc, cfg_closed, study_name="Phase28Study", color_mode="fabric"
            )
            ground_ties = [ac for ac in res_closed.anchor_checks if ac.anchor_kind == "ground_tie"]
            self.assertGreaterEqual(len(ground_ties), 12)
            for ac in ground_ties:
                horiz = math.hypot(
                    ac.ground_xyz_m[0] - ac.top_xyz_m[0],
                    ac.ground_xyz_m[1] - ac.top_xyz_m[1],
                )
                self.assertLessEqual(horiz, 0.55)

            self.assertGreaterEqual(len(res_closed.soldier_poles), 6)
            for sp in res_closed.soldier_poles:
                self.assertEqual(sp.role, "soldier")
                d_edge = min(
                    0.5 * cfg_closed.width_m - abs(sp.x_m),
                    0.5 * cfg_closed.length_m - abs(sp.y_m),
                )
                self.assertAlmostEqual(d_edge, 1.50, delta=0.15)

            self.assertGreaterEqual(len(res_closed.storm_belts), 2)
            for obj_name in (
                "Stretch_PerimeterPatches",
                "Stretch_WindowBridles",
                "Stretch_RatchetCovers",
                "Stretch_StormBelts",
            ):
                obj = doc.getObject(obj_name)
                self.assertIsNotNone(obj, f"Missing 3D hardware object {obj_name}")
                self.assertFalse(obj.Shape.isNull())
                self.assertGreater(len(obj.Shape.Faces), 0)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_03_coupled_12x30_and_en13782_tentbook_dossier(self):
        cfg_twin = create_stretch_preset_config("tentbook_12x30_coupled", rigging_style="corners_down")
        res_twin = solve_stretch_form_finding(cfg_twin)
        self.assertEqual(len(cfg_twin.poles), 4)
        coupled_anchors = [ac for ac in res_twin.anchor_checks if ac.anchor_kind == "coupled_seam"]
        self.assertGreaterEqual(len(coupled_anchors), 2)
        for ac in coupled_anchors:
            self.assertLess(abs(ac.top_xyz_m[0]), 0.25)
        self.assertGreaterEqual(len(res_twin.storm_belts), 3)

        cfg_open = create_stretch_preset_config("tentbook_12x15", rigging_style="corners_down")
        res_open = solve_stretch_form_finding(cfg_open)
        cfg_closed = create_stretch_preset_config("tentbook_12x15", rigging_style="three_sides_down")
        cfg_closed.include_storm_belts = True
        res_closed = solve_stretch_form_finding(cfg_closed)

        with tempfile.TemporaryDirectory() as tmpdir:
            for idx, (country, cfg, res, exp_cp, exp_closed) in enumerate(
                [
                    ("EU", cfg_open, res_open, -0.70, 0),
                    ("CZ", cfg_closed, res_closed, -1.30, 3),
                    ("ES", cfg_twin, res_twin, -0.70, 0),
                ]
            ):
                tb = generate_en13782_tentbook(
                    cfg,
                    res,
                    output_dir=tmpdir,
                    country=country,
                    project_name=f"Tentbook Check {idx}_{country}",
                    export_pdf=False,
                )
                self.assertAlmostEqual(tb.pw_kn_m2, 0.50, places=2)
                self.assertAlmostEqual(tb.cp_suction, exp_cp, places=2)
                self.assertEqual(tb.closed_sides_count, exp_closed)
                self.assertEqual(len(tb.wind_table), 5)
                self.assertAlmostEqual(tb.wind_table[0].mean_10m_ms, 17.7, delta=0.2)
                self.assertAlmostEqual(tb.wind_table[-1].mean_10m_ms, 26.1, delta=0.2)
                self.assertEqual(len(tb.combinations), 4)
                self.assertEqual(len(tb.unity_checks), 10)
                self.assertTrue(tb.overall_ok, f"{country} Tentbook failed UC check: {tb.unity_checks}")
                self.assertLessEqual(tb.max_uc, 1.0)
                self.assertEqual(len(tb.stake_table), 4)
                self.assertAlmostEqual(tb.stake_table[0].rd_sand_kn, 7.14, places=2)
                self.assertAlmostEqual(tb.stake_table[0].rd_clay_kn, 4.20, places=2)
                bs = tb.ballast_summary
                self.assertGreater(bs["ballast_mu_0_2_kg"], bs["ballast_mu_0_4_kg"])
                self.assertGreater(bs["ballast_mu_0_4_kg"], bs["ballast_mu_0_6_kg"])
                self.assertGreater(bs["ballast_mu_0_6_kg"], 0.0)
                self.assertGreaterEqual(len(tb.node_reactions), 10)
                self.assertIn("<svg", tb.multiview_svg)
                self.assertTrue(os.path.isfile(tb.html_path))
                self.assertTrue(os.path.isfile(tb.json_path))
                with open(tb.html_path, "r", encoding="utf-8") as fh:
                    html_txt = fh.read()
                self.assertIn("<svg", html_txt)
                self.assertIn("EN 13782", html_txt)
                with open(tb.json_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                self.assertEqual(data["country"], country)
                self.assertTrue(data["overall_ok"])
