# SPDX-License-Identifier: LGPL-2.1-or-later

"""Headless unit tests for Stretch Tent Sun-Path & Real-Time 3D Shade Simulator
and Printable Crew Field Rigging Sheet & Stakeout Plan (Phase 26).
"""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD
import numpy as np

from tensile_core.stretch_physics import SiteTerrainConfig, eval_terrain_z_array
from tensile_core.stretch_sun_and_field import (
    SITE_LOCATIONS,
    clear_3d_shade_overlay,
    compute_solar_position,
    export_crew_field_sheet_html,
    simulate_daily_shade_profile,
    simulate_shade_at_time,
    update_3d_shade_overlay,
)
from tensile_core.stretch_tent import (
    build_stretch_tent_scene,
    create_stretch_preset_config,
    solve_stretch_form_finding,
)


class TestStretchSunAndField(unittest.TestCase):
    """Verify solar astronomy, flat/sloped shade projection, 3D mesh shadow & Crew Field Sheet export."""

    def setUp(self):
        self._docs = []

    def tearDown(self):
        for name in list(self._docs):
            try:
                FreeCAD.closeDocument(name)
            except Exception:
                pass

    def _new_doc(self, name: str):
        doc = FreeCAD.newDocument(name)
        self._docs.append(doc.Name)
        return doc

    def test_01_solar_position_spain_and_czechia_astronomy(self):
        madrid = SITE_LOCATIONS["madrid_es"]
        prague = SITE_LOCATIONS["prague_cz"]

        # Madrid summer midday (~13:45-14:15 CEST): high altitude (> 65 deg), southern azimuth
        noon_es = compute_solar_position(
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=14.0,
            utc_offset_h=madrid.utc_offset_h,
            north_rotation_deg=0.0,
        )
        self.assertTrue(noon_es.daylight)
        self.assertGreater(noon_es.altitude_deg, 65.0)
        self.assertGreater(noon_es.azimuth_deg, 130.0)
        self.assertLess(noon_es.azimuth_deg, 230.0)

        # Madrid late afternoon (19:00 CEST): lower sun from west
        aft_es = compute_solar_position(
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=19.0,
            utc_offset_h=madrid.utc_offset_h,
            north_rotation_deg=0.0,
        )
        self.assertTrue(aft_es.daylight)
        self.assertLess(aft_es.altitude_deg, 35.0)
        self.assertGreater(aft_es.azimuth_deg, 245.0)

        # Prague has lower solar altitude at midday than Madrid
        noon_cz = compute_solar_position(
            lat_deg=prague.lat_deg,
            lon_deg=prague.lon_deg,
            month=7,
            day=15,
            local_hour=13.5,
            utc_offset_h=prague.utc_offset_h,
        )
        self.assertTrue(noon_cz.daylight)
        self.assertLess(noon_cz.altitude_deg, noon_es.altitude_deg)

        # Midnight is below horizon
        night = compute_solar_position(
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=1.0,
            utc_offset_h=madrid.utc_offset_h,
        )
        self.assertFalse(night.daylight)
        self.assertLess(night.altitude_deg, 0.0)

        # Clockwise North rotation by 90 deg rotates sun_vec_local orthogonally while preserving sz
        rot90 = compute_solar_position(
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=19.0,
            utc_offset_h=madrid.utc_offset_h,
            north_rotation_deg=90.0,
        )
        sx0, sy0, sz0 = aft_es.sun_vec_local
        sx1, sy1, sz1 = rot90.sun_vec_local
        self.assertAlmostEqual(sz0, sz1, delta=1.0e-6)
        self.assertAlmostEqual(sx0 * sx1 + sy0 * sy1, 0.0, delta=1.0e-5)

    def test_02_shade_projection_flat_and_sloped_terrain_and_drop_side(self):
        cfg = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        res = solve_stretch_form_finding(cfg)
        madrid = SITE_LOCATIONS["madrid_es"]

        # Midday 14:00 -> strong guest floor shade (> 70%)
        snap_noon = simulate_shade_at_time(
            cfg,
            res,
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=14.0,
            utc_offset_h=madrid.utc_offset_h,
        )
        self.assertGreater(snap_noon.guest_floor_shaded_pct, 70.0)
        self.assertGreater(snap_noon.shaded_ground_area_m2, 150.0)

        # Golden hour 20:00 in Madrid July -> low 17.6 deg western sun casts shadow far east, drops shade < 75%, recommends dropping WEST
        snap_late = simulate_shade_at_time(
            cfg,
            res,
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=20.0,
            utc_offset_h=madrid.utc_offset_h,
        )
        self.assertLess(snap_late.guest_floor_shaded_pct, 75.0)
        self.assertLess(snap_late.guest_floor_shaded_pct, snap_noon.guest_floor_shaded_pct)
        self.assertGreater(snap_late.shadow_centroid_xy_m[0], 5.0)
        self.assertEqual(snap_late.recommended_drop_side, "west")

        # Sloped hillside terrain projects shadow onto actual sloped ground Z(x, y) + 0.035
        cfg_slope = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        cfg_slope.terrain = SiteTerrainConfig(mode="sloped_hill", slope_x_pct=10.0, slope_y_pct=5.0)
        res_slope = solve_stretch_form_finding(cfg_slope)
        snap_slope = simulate_shade_at_time(
            cfg_slope,
            res_slope,
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=16.5,
            utc_offset_h=madrid.utc_offset_h,
        )
        sv = snap_slope.shadow_vertices_m
        self.assertGreater(len(sv), 20)
        z_expected = eval_terrain_z_array(sv[:, :2], cfg_slope.terrain, cfg_slope.obstacles) + 0.035
        max_z_err = float(np.max(np.abs(sv[:, 2] - z_expected)))
        self.assertLess(max_z_err, 1.0e-6)
        self.assertGreater(float(np.max(sv[:, 2]) - np.min(sv[:, 2])), 0.8)

    def test_03_daily_shade_profile_3d_overlay_and_crew_field_sheet_export(self):
        doc = self._new_doc("ShadeCrewDoc")
        cfg = create_stretch_preset_config("classic_15x20", rigging_style="corners_down")
        study, res, rig = build_stretch_tent_scene(doc, cfg, study_name="ShadeStudy")
        madrid = SITE_LOCATIONS["madrid_es"]

        daily = simulate_daily_shade_profile(
            cfg,
            res,
            location_label=madrid.label,
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            utc_offset_h=madrid.utc_offset_h,
        )
        self.assertEqual(len(daily.points), 6)
        self.assertGreater(daily.mean_daytime_shade_pct, 30.0)

        snap = simulate_shade_at_time(
            cfg,
            res,
            lat_deg=madrid.lat_deg,
            lon_deg=madrid.lon_deg,
            month=7,
            day=15,
            local_hour=17.5,
            utc_offset_h=madrid.utc_offset_h,
        )
        sh_obj = update_3d_shade_overlay(doc, study, snap, config=cfg)
        self.assertIsNotNone(sh_obj)
        shadow_o = doc.getObject("Stretch_ShadeShadow")
        self.assertIsNotNone(shadow_o)
        self.assertIsNotNone(doc.getObject("Stretch_SunRayVector"))
        self.assertIsNotNone(doc.getObject("Stretch_FlatSitePad"))
        if hasattr(shadow_o, "Mesh"):
            self.assertGreater(shadow_o.Mesh.CountFacets, 50)
        else:
            self.assertGreater(len(shadow_o.Shape.Faces), 50)

        with tempfile.TemporaryDirectory() as tmp:
            html_path = os.path.join(tmp, "crew_field_sheet.html")
            export_crew_field_sheet_html(
                cfg,
                res,
                rig,
                html_path,
                shade_snapshot=snap,
                daily_profile=daily,
            )
            self.assertTrue(os.path.isfile(html_path))
            html_body = open(html_path, "r", encoding="utf-8").read()
            self.assertIn("<svg", html_body)
            self.assertIn("DATUM (0.0, 0.0)", html_body)
            self.assertIn("2.0m", html_body)
            self.assertIn("Stage 1", html_body)
            self.assertIn("Stage 3", html_body)
            self.assertIn("Solar Shade Profile", html_body)

        clear_3d_shade_overlay(doc)
        self.assertIsNone(doc.getObject("Stretch_ShadeShadow"))
        self.assertIsNone(doc.getObject("Stretch_SunRayVector"))
        self.assertIsNone(doc.getObject("Stretch_FlatSitePad"))
