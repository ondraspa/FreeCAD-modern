# SPDX-License-Identifier: LGPL-2.1-or-later

"""Unit tests for smooth NURBS membrane surfaces, hidden calculation mesh, and live parametric recompute."""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD

from tensile_core import (
    build_smooth_membrane_surface,
    build_stretch_tent_scene,
    create_or_update_tensile_study,
    create_stretch_preset_config,
    generate_from_custom_boundary,
    generate_preset,
    set_calculation_mesh_visibility,
    set_smooth_surface_mode,
    solve_form_finding,
    solve_stretch_form_finding,
)


class TestParametricMembraneSurface(unittest.TestCase):
    """Verify smooth analytical NURBS canopy, hidden calculation mesh default, and live parametric recompute."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TensileParamTestDoc")

    def tearDown(self):
        if self.doc and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_smooth_nurbs_surface_all_architectural_presets(self):
        presets = [
            "hypar",
            "star_sail",
            "conic",
            "ridge_valley",
            "arch_vault",
            "pneumatic_cushion",
            "bending_active_tent",
        ]
        for key in presets:
            with self.subTest(preset=key):
                mesh = generate_preset(key)
                ff = solve_form_finding(mesh)
                shape, desc = build_smooth_membrane_surface(ff.mesh)
                self.assertFalse(shape.isNull(), f"{key}: smooth NURBS shape is null")
                self.assertTrue(shape.isValid(), f"{key}: smooth NURBS shape invalid")
                self.assertIn("Smooth NURBS", desc)
                self.assertLessEqual(len(shape.Faces), 2, f"{key}: expected 1-2 smooth BSpline faces")
                # Smooth analytical NURBS area should closely match equilibrium calculation mesh area
                nurbs_area_m2 = shape.Area / 1.0e6
                mesh_area_m2 = ff.surface_area_m2
                rel_err = abs(nurbs_area_m2 - mesh_area_m2) / max(mesh_area_m2, 1e-6)
                self.assertLess(
                    rel_err,
                    0.04,
                    f"{key}: NURBS area {nurbs_area_m2:.2f} m2 diverged from mesh area {mesh_area_m2:.2f} m2",
                )

        # Custom arbitrary polygon boundary
        pts = [
            (-4.0, -3.5, 4.2),
            (4.0, -3.0, 2.2),
            (5.0, 2.5, 4.5),
            (0.0, 4.8, 2.1),
            (-4.5, 2.0, 3.6),
        ]
        cmesh = generate_from_custom_boundary(pts)
        cff = solve_form_finding(cmesh)
        cshape, cdesc = build_smooth_membrane_surface(cff.mesh)
        self.assertFalse(cshape.isNull())
        self.assertTrue(cshape.isValid())
        self.assertIn("Smooth NURBS", cdesc)
        self.assertLessEqual(len(cshape.Faces), 2)

    def test_smooth_nurbs_surface_stretch_presets(self):
        for preset_id in ("modular_medium_10_5x15", "octa_286", "manta_110", "joined_twin_gutter"):
            with self.subTest(stretch_preset=preset_id):
                cfg = create_stretch_preset_config(preset_id)
                res = solve_stretch_form_finding(cfg)
                shape, desc = build_smooth_membrane_surface(res.mesh)
                self.assertFalse(shape.isNull())
                self.assertTrue(shape.isValid())
                self.assertIn("Smooth NURBS", desc)
                self.assertLessEqual(len(shape.Faces), 2)

    def test_live_parametric_recompute_updates_surface_mesh_and_hardware(self):
        mesh = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.2, low_z_m=2.0)
        ff = solve_form_finding(mesh)
        study = create_or_update_tensile_study(self.doc, ff.mesh, ff_result=ff)

        # Default display state: Smooth NURBS ON, Calculation Mesh HIDDEN
        self.assertTrue(study.SmoothNurbsSurface)
        self.assertFalse(study.ShowCalculationMesh)
        self.assertTrue(study.AutoFormFind)
        self.assertIn("Smooth NURBS", study.SurfaceRepresentation)

        surf_obj = self.doc.getObject(f"{study.Name}_MembraneSurface")
        shell_obj = self.doc.getObject(f"{study.Name}_MembraneShell")
        poles_obj = self.doc.getObject(f"{study.Name}_MastsAndPoles")
        self.assertIsNotNone(surf_obj)
        self.assertIsNotNone(shell_obj)
        self.assertIsNotNone(poles_obj)
        self.assertEqual(len(surf_obj.Shape.Faces), 1)
        self.assertGreater(len(shell_obj.Shape.Faces), 50)

        area_before = float(study.SurfaceAreaM2)
        zmax_before = float(surf_obj.Shape.BoundBox.ZMax)
        self.assertAlmostEqual(zmax_before, 4200.0, delta=60.0)

        # Edit live parametric Data properties directly and recompute document!
        study.SpanX = 12000.0
        study.SpanY = 10000.0
        study.HighPointZ = 6000.0
        study.CableSagPct = 11.0
        study.MeshResolution = 16
        self.doc.recompute()

        self.assertGreater(float(study.SurfaceAreaM2), area_before * 1.55)
        self.assertEqual(int(study.CalculationTriangles), 2 * 16 * 16)
        self.assertEqual(len(surf_obj.Shape.Faces), 1)
        self.assertTrue(surf_obj.Shape.isValid())
        self.assertAlmostEqual(surf_obj.Shape.BoundBox.XLength, 12000.0, delta=120.0)
        self.assertAlmostEqual(surf_obj.Shape.BoundBox.YLength, 10000.0, delta=120.0)
        self.assertAlmostEqual(surf_obj.Shape.BoundBox.ZMax, 6000.0, delta=80.0)
        # Hardware masts also updated automatically to the new 6.0 m peak!
        self.assertAlmostEqual(poles_obj.Shape.BoundBox.ZMax, 6000.0, delta=120.0)

    def test_live_parametric_conic_and_stretch_recompute(self):
        # Conic peak height & diameter live update
        cmesh = generate_preset("conic", radius_m=6.0, peak_z_m=5.8, eave_z_m=2.5)
        cff = solve_form_finding(cmesh)
        cstudy = create_or_update_tensile_study(self.doc, cff.mesh, ff_result=cff, study_name="ConicStudy")
        csurf = self.doc.getObject("ConicStudy_MembraneSurface")
        self.assertEqual(len(csurf.Shape.Faces), 1)
        cstudy.SpanX = 16000.0
        cstudy.HighPointZ = 7500.0
        self.doc.recompute()
        self.assertAlmostEqual(csurf.Shape.BoundBox.ZMax, 7500.0, delta=120.0)
        self.assertAlmostEqual(csurf.Shape.BoundBox.XLength, 16000.0, delta=350.0)

        # Stretch tent smooth surface + hidden calculation mesh default
        scfg = create_stretch_preset_config("modular_medium_10_5x15")
        sstudy, _sres, _srig = build_stretch_tent_scene(self.doc, scfg, study_name="StretchStudy")
        self.assertTrue(sstudy.SmoothNurbsSurface)
        self.assertFalse(sstudy.ShowCalculationMesh)
        ssurf = self.doc.getObject("StretchStudy_MembraneSurface")
        self.assertIsNotNone(ssurf)
        self.assertEqual(len(ssurf.Shape.Faces), 1)
        self.assertTrue(ssurf.Shape.isValid())

    def test_visibility_helpers_and_fcstd_save_reload_parametric_roundtrip(self):
        mesh = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.0, low_z_m=2.0)
        ff = solve_form_finding(mesh)
        study = create_or_update_tensile_study(self.doc, ff.mesh, ff_result=ff)

        set_calculation_mesh_visibility(study, True)
        self.assertTrue(study.ShowCalculationMesh)
        set_calculation_mesh_visibility(study, False)
        self.assertFalse(study.ShowCalculationMesh)

        set_smooth_surface_mode(study, False)
        self.assertFalse(study.SmoothNurbsSurface)
        set_smooth_surface_mode(study, True)
        self.assertTrue(study.SmoothNurbsSurface)

        # Save to .FCStd, reload, and verify live parametric proxy still recomputes!
        with tempfile.TemporaryDirectory() as tmpdir:
            fcstd_path = os.path.join(tmpdir, "parametric_tent.FCStd")
            self.doc.saveAs(fcstd_path)
            doc_name = self.doc.Name
            FreeCAD.closeDocument(doc_name)
            self.doc = None

            reloaded = FreeCAD.openDocument(fcstd_path)
            self.doc = reloaded
            rstudy = reloaded.getObject("TensileStudy")
            self.assertIsNotNone(rstudy)
            self.assertIsNotNone(rstudy.Proxy)
            self.assertTrue(rstudy.SmoothNurbsSurface)
            self.assertFalse(rstudy.ShowCalculationMesh)

            rstudy.HighPointZ = 5600.0
            reloaded.recompute()
            rsurf = reloaded.getObject("TensileStudy_MembraneSurface")
            self.assertIsNotNone(rsurf)
            self.assertAlmostEqual(rsurf.Shape.BoundBox.ZMax, 5600.0, delta=80.0)
