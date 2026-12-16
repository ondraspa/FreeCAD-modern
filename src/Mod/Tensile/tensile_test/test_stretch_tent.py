# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated tests for Freeform Stretch Tent Workspace: presets, adjusted elastic mushroom-dome
form-finding, authentic rigging hardware builder, and downstream EU/CZ/ES compliance integration.
"""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD

from tensile_core.compliance_report import generate_normative_compliance_report
from tensile_core.stretch_tent import (
    STRETCH_PRESETS,
    STRETCH_RIGGING_STYLES,
    StretchPoleSpec,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    decompose_modular_pole_sections,
    solve_stretch_form_finding,
)
from tensile_core.wind_normatives import WindSnowCalcInput, calculate_tent_wind_snow_loads


class TestStretchTentWorkspace(unittest.TestCase):
    """Verify Freeform Stretch Tent presets, adjusted elastic form-finding, 3D rigging, and compliance."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("StretchTentTestDoc")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_all_stretch_presets_and_rigging_styles_adjusted_form_finding(self):
        # Verify ALL 7 stretch tent presets converge cleanly with realistic elastic stretch & dome lift
        self.assertGreaterEqual(len(STRETCH_PRESETS), 7)
        for pid in STRETCH_PRESETS:
            style_test = "flying_canopy" if pid in ("custom_9_2x3_3_keder_wall", "drifter_42") else "corners_down"
            cfg = create_stretch_preset_config(pid, rigging_style=style_test)
            res = solve_stretch_form_finding(cfg)
            footprint_nom = cfg.width_m * cfg.length_m
            if footprint_nom >= 65.0:
                self.assertGreater(res.ff_result.surface_area_m2, 50.0, f"{pid} area too small")
                self.assertGreater(res.seated_dinner_pax, 25)
            else:
                self.assertGreater(res.ff_result.surface_area_m2, 0.72 * footprint_nom, f"{pid} area too small")
                self.assertGreaterEqual(res.seated_dinner_pax, 10)
            self.assertGreater(res.peak_stretch_pct, 1.5, f"{pid} expected real finite biaxial stretch > 1.5%")
            self.assertLess(res.peak_stretch_pct, 32.0, f"{pid} unrealistic over-stretch: {res.peak_stretch_pct}%")
            # Peak Z must match tallest King pole smooth mushroom dome crown!
            tallest = max(p.height_m for p in cfg.poles)
            z_max = float(res.mesh.nodes[:, 2].max())
            self.assertAlmostEqual(z_max, tallest, delta=0.22, msg=f"{pid} peak Z mismatch")
            self.assertGreater(res.max_pole_load_kn, 1.0)
            self.assertGreater(res.max_peg_pullout_kgf, 100.0)
            self.assertGreater(res.plot_width_m, cfg.width_m)

        # Verify all 6 rigging styles produce distinct perimeter boundary profiles
        z_mins = {}
        for style_id in STRETCH_RIGGING_STYLES:
            cfg = create_stretch_preset_config("modular_small_7_5x10", rigging_style=style_id)
            res = solve_stretch_form_finding(cfg)
            z_mins[style_id] = float(res.mesh.nodes[:, 2].min())
        self.assertGreater(z_mins["flying_canopy"], 1.5)
        self.assertLess(z_mins["corners_down"], 0.45)
        self.assertLess(z_mins["one_side_down"], 0.30)

        # Verify modular aluminum 6005-T6 pole breakdown into 3.0 / 2.0 / 1.5 m rental sections
        secs_47 = decompose_modular_pole_sections(4.7)
        self.assertGreaterEqual(sum(secs_47), 4.7 - 0.05)
        self.assertTrue(all(s in (1.5, 2.0, 3.0) for s in secs_47))

    def test_02_stretch_3d_rigging_systems_gutter_sidewalls_and_custom_poles(self):
        # 1. Twin Joined Modular Stretch Tents with Waterproof Joining Gutter + Aluminum 6005-T6 Poles
        cfg_twin = create_stretch_preset_config(
            "joined_twin_gutter",
            rigging_style="corners_down",
            pole_system="alu_6005_t6",
            anchor_system="rebar_pegs_y25",
        )
        cfg_twin.include_storm_belts = True
        study, res, rig = build_stretch_tent_scene(self.doc, cfg_twin)
        self.assertIsNotNone(study)
        self.assertTrue(hasattr(study, "StretchConfigJSON"))
        self.assertTrue(hasattr(study, "RiggingPlanJSON"))
        self.assertGreater(rig.objects_created, 25)
        self.assertIsNotNone(self.doc.getObject("Stretch_JoiningGutter"))
        self.assertIsNotNone(self.doc.getObject("Stretch_AluMushroomTops"))
        self.assertIsNotNone(self.doc.getObject("Stretch_Connectors"))
        self.assertIsNotNone(self.doc.getObject("Stretch_BasePlatesCups"))
        self.assertFalse(self.doc.getObject("Stretch_Poles").Shape.isNull())

        # 2. Octa 286 Enclosed with Laced Clear PVC Sidewalls + Square Laminated Pine Poles + Concrete Ballast
        cfg_octa = create_stretch_preset_config(
            "octa_286",
            rigging_style="enclosed_sidewalls",
            pole_system="square_pine",
            anchor_system="ballast_concrete",
        )
        # Add an extra custom push-up Queen pole dynamically (simulating 2D Plan Canvas click!)
        cfg_octa.poles.append(StretchPoleSpec("Q_Custom", "queen", 2.8, -1.5, 3.7, "rubber_dome_150", "rubber_foot"))
        study2, res2, rig2 = build_stretch_tent_scene(self.doc, cfg_octa, color_mode="stretch_strain")
        self.assertIsNotNone(self.doc.getObject("Stretch_Sidewalls"))
        self.assertGreater(rig2.total_ballast_mass_kg, 5000.0)
        self.assertTrue(all(pc.ok for pc in res2.pole_checks))

    def test_03_stretch_tent_wind_calculix_and_es_compliance_dossier(self):
        # Verify Manta 110 Stretch Tent integrates end-to-end with Spain CTE Wind + CalculiX *NLGEOM + Report!
        cfg = create_stretch_preset_config(
            "manta_110",
            rigging_style="flying_canopy",
            pole_system="alu_6005_t6",
            anchor_system="ballast_concrete",
            fabric_id="stretch_m2pro_730",
        )
        study, res, rig = build_stretch_tent_scene(self.doc, cfg)
        wc_es = calculate_tent_wind_snow_loads(
            res.mesh,
            WindSnowCalcInput(
                country="ES",
                wind_zone="ES_B",
                snow_zone="ES_Z5",
                terrain_category="III",
                altitude_m=20.0,
                structure_use="temporary_en13782",
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            rep = generate_normative_compliance_report(
                res.mesh,
                wc_es,
                output_dir=tmp,
                project_name="Barcelona Beach Manta Stretch",
                site_location="Barcelona, ES",
                rigging=rig,
                auto_run_fea=True,
                export_pdf=False,
            )
            self.assertTrue(rep.fea_used)
            self.assertEqual(rep.total_checks, 6)
            self.assertTrue(os.path.isfile(rep.html_path))
            self.assertTrue(os.path.isfile(rep.json_path))
            html_txt = open(rep.html_path, "r", encoding="utf-8").read()
            self.assertIn("Barcelona Beach Manta Stretch", html_txt)
            self.assertIn("250 mm Aluminum Mushroom Pole Top", html_txt)
