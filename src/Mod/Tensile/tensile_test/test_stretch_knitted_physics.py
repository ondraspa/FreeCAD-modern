# SPDX-License-Identifier: LGPL-2.1-or-later

"""Headless unit tests for semi-elastic knitted stretch-tent physics, pole overflow/slip,
wind-gust pole unload, coupled rain ponding FSI, 3-stage rigging, and non-flat site terrain."""

import math
import unittest

import FreeCAD
import numpy as np

from tensile_core.stretch_physics import (
    SiteObstacleSpec,
    SiteTerrainConfig,
    eval_terrain_z,
    evaluate_knitted_1d_curve,
    get_knitted_fabric_model,
    recommended_max_pole_height_m,
)
from tensile_core.stretch_tent import (
    StretchPoleSpec,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    solve_stretch_form_finding,
)


class TestStretchKnittedPhysics(unittest.TestCase):
    """Verify realistic knitted stretch fabric physics, pole slip, wind gust, ponding & terrain."""

    def test_knitted_j_curve_stiffness_lockup_and_wrinkling(self):
        m4 = get_knitted_fabric_model("stretch_v3_720")
        m2 = get_knitted_fabric_model("stretch_2way_740")
        eps = np.array([-0.05, 0.0, 0.05, 0.14, 0.19, 0.24], dtype=np.float64)
        n4, et4 = evaluate_knitted_1d_curve(
            eps, m4.e_soft_warp_kn_m, m4.e_lock_warp_kn_m, m4.lock_strain_warp, m4.knee_width, m4.prestress_min_kn_m
        )
        # Compression wrinkles cleanly toward zero tension
        self.assertLess(float(n4[0]), 0.05)
        # Soft compliant loop-uncurling at 5% stretch
        self.assertLess(float(et4[2]), 30.0)
        # Massive 10x+ stiffness jump past ~19% stitch lock-up
        self.assertGreater(float(et4[5]), 12.0 * float(et4[2]))
        # 2-way knit locks earlier in warp than weft
        self.assertLess(m2.lock_strain_warp, m2.lock_strain_weft)

    def test_classic_15x20_field_rules_and_realistic_geometry(self):
        # Field rigger height-to-border rule: ~3.5 m @ 5.0 m edge, ~5.0 m @ 7.5 m center
        self.assertAlmostEqual(recommended_max_pole_height_m(5.0), 3.5, places=2)
        self.assertAlmostEqual(recommended_max_pole_height_m(7.5), 5.0, places=2)

        cfg = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        res = solve_stretch_form_finding(cfg)
        z_max = float(np.max(res.mesh.nodes[:, 2]))
        self.assertAlmostEqual(z_max, 5.0, delta=0.22)
        self.assertFalse(res.any_pole_slip_risk)
        for pc in res.pole_checks:
            if pc.role in ("king", "queen"):
                self.assertGreaterEqual(pc.nearest_edge_dist_m, 4.85)
                self.assertGreaterEqual(pc.nearest_pole_dist_m, 4.95)
                self.assertEqual(pc.stability_status, "LOCKED")
        self.assertIsNotNone(res.ponding)
        self.assertTrue(res.ponding.safe)

    def test_too_close_center_poles_trigger_slip_and_inward_lean(self):
        # Case A: Two 4.6 m center poles placed ONLY 2.4 m apart -> zero inward overflow, poles lean/slip into each other!
        cfg_close = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg_close.poles = [
            StretchPoleSpec("K1", "king", -1.2, 0.0, 4.6, "alu_mushroom_250", "universal_slider"),
            StretchPoleSpec("K2", "king", 1.2, 0.0, 4.6, "alu_mushroom_250", "universal_slider"),
        ]
        res_close = solve_stretch_form_finding(cfg_close)
        self.assertTrue(res_close.any_pole_slip_risk)
        ps1 = res_close.pole_stability["K1"]
        ps2 = res_close.pole_stability["K2"]
        self.assertEqual(ps1.status, "SLIP RISK")
        self.assertEqual(ps2.status, "SLIP RISK")
        self.assertLess(ps1.nearest_pole_dist_m, 2.5)
        self.assertLess(ps1.min_overflow_deg, 10.0)
        self.assertGreaterEqual(ps1.slip_ratio, 1.0)
        self.assertGreater(ps1.predicted_lean_deg, 4.0)
        # K1 at x=-1.2 slips +X toward K2; K2 at x=+1.2 slips -X toward K1!
        self.assertGreater(ps1.slip_vec_xy_m[0], 0.15)
        self.assertLess(ps2.slip_vec_xy_m[0], -0.15)

        # Verify 3D scene builds leaning red poles and crimson 3D slip arrows
        doc = FreeCAD.newDocument("StretchSlipTest")
        try:
            _study, _res, _rig = build_stretch_tent_scene(doc, cfg_close, stretch_res=res_close)
            self.assertIsNotNone(doc.getObject("Stretch_SlippingPoles"))
            self.assertIsNotNone(doc.getObject("Stretch_PoleSlipVectors"))
        finally:
            FreeCAD.closeDocument(doc.Name)

        # Case B: Properly spaced 6.0 m apart -> both poles LOCKED with healthy overflow!
        cfg_ok = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg_ok.poles = [
            StretchPoleSpec("K1", "king", -3.0, 0.0, 4.4, "alu_mushroom_250", "universal_slider"),
            StretchPoleSpec("K2", "king", 3.0, 0.0, 4.4, "alu_mushroom_250", "universal_slider"),
        ]
        res_ok = solve_stretch_form_finding(cfg_ok)
        self.assertFalse(res_ok.any_pole_slip_risk)
        self.assertEqual(res_ok.pole_stability["K1"].status, "LOCKED")
        self.assertEqual(res_ok.pole_stability["K2"].status, "LOCKED")
        self.assertGreaterEqual(res_ok.pole_stability["K1"].min_overflow_deg, 10.0)

    def test_three_stage_rigging_sequence_progression(self):
        cfg1 = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg1.rigging_stage = 1
        r1 = solve_stretch_form_finding(cfg1)

        cfg2 = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg2.rigging_stage = 2
        r2 = solve_stretch_form_finding(cfg2)

        cfg3 = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg3.rigging_stage = 3
        r3 = solve_stretch_form_finding(cfg3)

        self.assertLess(float(np.max(r1.mesh.nodes[:, 2])), 1.0)
        self.assertGreater(float(np.max(r2.mesh.nodes[:, 2])), 4.5)
        self.assertLess(r1.mean_stretch_pct, r2.mean_stretch_pct)
        self.assertLess(r2.mean_stretch_pct, r3.mean_stretch_pct)
        self.assertGreater(r3.knit_zone_summary["locked_pct"], r2.knit_zone_summary["locked_pct"])

    def test_wind_gust_slack_vs_knit_locked(self):
        cfg_slack = create_stretch_preset_config("classic_15x20", rigging_style="flying_canopy")
        cfg_slack.pre_stretch_pct = 2.0
        cfg_slack.wind_gust_kmh = 95.0
        r_slack = solve_stretch_form_finding(cfg_slack)

        cfg_locked = create_stretch_preset_config("classic_15x20", rigging_style="flying_canopy")
        cfg_locked.pre_stretch_pct = 15.0
        cfg_locked.wind_gust_kmh = 95.0
        r_locked = solve_stretch_form_finding(cfg_locked)

        self.assertIsNotNone(r_slack.wind_gust)
        self.assertIsNotNone(r_locked.wind_gust)
        # Properly knit-locked tent deflects substantially less in a 95 km/h wind gust than a slack tent!
        self.assertLess(r_locked.wind_gust.max_gust_deflection_mm, r_slack.wind_gust.max_gust_deflection_mm)
        self.assertGreater(
            r_locked.wind_gust.pole_gust_loads_kn["K1"],
            r_slack.wind_gust.pole_gust_loads_kn["K1"],
        )

    def test_coupled_rainwater_ponding_fsi_flat_vs_pitched(self):
        # Depressed flat bowl: high eave (3.2 m), low interior pole (2.5 m), slack ratchet -> catches pond!
        cfg_bowl = create_stretch_preset_config("modular_medium_10_5x15", rigging_style="flying_canopy")
        cfg_bowl.eave_height_m = 3.2
        cfg_bowl.pre_stretch_pct = 3.0
        cfg_bowl.poles = [
            StretchPoleSpec("K1", "king", -3.0, 0.0, 2.5, "alu_mushroom_250", "universal_slider"),
            StretchPoleSpec("K2", "king", 3.0, 0.0, 2.5, "alu_mushroom_250", "universal_slider"),
        ]
        r_bowl = solve_stretch_form_finding(cfg_bowl)
        self.assertIsNotNone(r_bowl.ponding)
        self.assertFalse(r_bowl.ponding.safe)
        self.assertGreater(r_bowl.ponding.pond_volume_liters, 40.0)
        self.assertGreater(r_bowl.ponding.max_pond_depth_mm, 20.0)
        self.assertGreater(r_bowl.ponding.sag_increase_mm, 0.0)

        # Well-pitched corners-down tent sheds rain cleanly
        cfg_good = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        r_good = solve_stretch_form_finding(cfg_good)
        self.assertIsNotNone(r_good.ponding)
        self.assertTrue(r_good.ponding.safe)

    def test_rough_ground_sloped_terrain_and_obstacles(self):
        cfg = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg.terrain = SiteTerrainConfig(mode="rough_ground", slope_x_pct=10.0, slope_y_pct=4.0, roughness_m=0.35)
        cfg.obstacles = [
            SiteObstacleSpec("Tree1", "tree", -3.8, 2.8, radius_m=0.35, height_m=6.0, width_m=2.0, crown_base_z_m=2.6),
            SiteObstacleSpec("Wall1", "wall", 4.0, -3.5, radius_m=2.5, height_m=2.3, width_m=0.35, wall_axis="x"),
            SiteObstacleSpec("Rock1", "boulder", -4.5, -2.5, radius_m=1.1, height_m=0.8),
        ]
        res = solve_stretch_form_finding(cfg)
        # Pole base rides on terrain elevation
        p_k1 = [p for p in cfg.poles if p.pole_id == "K1"][0]
        pc_k1 = [pc for pc in res.pole_checks if pc.pole_id == "K1"][0]
        zg_k1 = eval_terrain_z(p_k1.x_m, p_k1.y_m, cfg.terrain, cfg.obstacles)
        self.assertAlmostEqual(pc_k1.terrain_base_z_m, round(zg_k1, 2), delta=0.05)

        # Canopy nodes directly over Wall1 clear the wall top
        w_nodes = res.mesh.nodes[
            (np.abs(res.mesh.nodes[:, 0] - 4.0) <= 2.3) & (np.abs(res.mesh.nodes[:, 1] + 3.5) <= 0.30)
        ]
        if len(w_nodes):
            zg_wall = eval_terrain_z(4.0, -3.5, cfg.terrain, None)
            self.assertGreaterEqual(float(np.min(w_nodes[:, 2])), zg_wall + 2.25)

        # Tree trunk / branch warning triggered
        self.assertTrue(any("Tree1" in w for w in res.obstacle_warnings))

        # 3D scene builds terrain + all obstacle solids cleanly
        doc = FreeCAD.newDocument("StretchRoughTerrainTest")
        try:
            _study, _res, _rig = build_stretch_tent_scene(doc, cfg, stretch_res=res)
            self.assertIsNotNone(doc.getObject("StretchSiteTerrain"))
            self.assertIsNotNone(doc.getObject("SiteGroundSurface"))
            self.assertIsNotNone(doc.getObject("SiteTreeTrunks"))
            self.assertIsNotNone(doc.getObject("SiteTreeCrowns"))
            self.assertIsNotNone(doc.getObject("SiteWalls"))
            self.assertIsNotNone(doc.getObject("SiteBoulders"))
            self.assertGreater(doc.getObject("SiteGroundSurface").Shape.Area, 1.0e8)
        finally:
            FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
