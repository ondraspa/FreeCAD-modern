# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 37 unit tests: Formfinder Parametric Membrane Studio, Pure CAD-First Parametric Mode
(for both Membranes & Stretch Tents), and On-Demand Analysis Mesher -> FEA / Modern FEM / Open- & Closed-CFD."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

import FreeCAD
import numpy as np

from tensile_core.formfinder_studio import (
    FORMFINDER_TEMPLATES,
    FormfinderSpec,
    add_formfinder_interior_point,
    build_formfinder_scene,
    create_formfinder_from_polygon,
    create_formfinder_template,
    delete_formfinder_point,
    move_formfinder_point,
    set_formfinder_edge_properties,
    set_formfinder_point_height,
    set_formfinder_point_role,
    solve_formfinder_membrane,
    split_formfinder_edge,
)
from tensile_core.stretch_tent import build_stretch_tent_scene, create_stretch_preset_config
from tensile_core.tensile_mesher import (
    TensileMeshConfig,
    clear_tensile_analysis_mesh,
    generate_tensile_analysis_mesh,
)
from tensile_gui.formfinder_live_dragger import build_formfinder_handles


class TestFormfinderAndMesher(unittest.TestCase):
    """Verify Formfinder parametric membrane design, zero-mesh pure CAD mode, and on-demand FEA/FEM/CFD meshing."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("FormfinderMesherTest")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_all_7_formfinder_templates_pure_nurbs_zero_mesh(self):
        self.assertGreaterEqual(len(FORMFINDER_TEMPLATES), 7)
        for tid in FORMFINDER_TEMPLATES:
            with self.subTest(template=tid):
                spec = create_formfinder_template(tid)
                study, res = build_formfinder_scene(
                    self.doc,
                    spec,
                    study_name=f"FF_{tid}",
                    pure_parametric=True,
                )
                self.assertTrue(study.PureParametricMode)
                self.assertEqual(study.TensileStudyType, "formfinder_membrane")
                self.assertIn("Not Meshed", study.AnalysisMeshStatus)

                # Smooth analytical NURBS surface ONLY — ZERO calculation/export mesh objects during design!
                surf = self.doc.getObject(f"FF_{tid}_MembraneSurface")
                self.assertIsNotNone(surf, f"{tid} missing smooth NURBS MembraneSurface")
                self.assertTrue(surf.Shape.isValid(), f"{tid} NURBS surface invalid")
                self.assertLessEqual(len(surf.Shape.Faces), 2, f"{tid} should have 1-2 smooth BSpline faces")
                self.assertIsNone(self.doc.getObject(f"FF_{tid}_MembraneShell"), f"{tid} must NOT build MembraneShell in pure parametric mode")
                self.assertIsNone(self.doc.getObject(f"FF_{tid}_MembraneMesh"), f"{tid} must NOT build MembraneMesh in pure parametric mode")
                self.assertIsNone(self.doc.getObject(f"FF_{tid}_AnalysisMesh"))

                # 3D structural masts / cables / anchors present and non-null
                self.assertIsNotNone(self.doc.getObject(f"FF_{tid}_MastsAndPoles"))
                self.assertIsNotNone(self.doc.getObject(f"FF_{tid}_Anchors"))
                self.assertGreater(res.area_m2, 30.0)
                self.assertGreater(len(res.reactions), 0)
                self.assertTrue(all(r.resultant_kn > 0.0 for r in res.reactions))

    def test_02_formfinder_sculpting_split_edge_interior_mast_per_edge_sag_and_roundtrip(self):
        # 1. Sketch custom 5-point closed velaria polygon from scratch
        poly = [
            (-5.0, -4.0, 4.5),
            (5.0, -4.2, 2.2),
            (6.0, 1.8, 4.8),
            (0.0, 5.4, 2.1),
            (-5.5, 2.5, 4.2),
        ]
        spec = create_formfinder_from_polygon(poly, default_sag_pct=8.5, name="Sketched Velaria")
        self.assertEqual(len(spec.points), 5)
        self.assertEqual(len(spec.edges), 5)

        # 2. Drag point XY, change height & role, split an edge (5 -> 6 corners), add & edit interior mast
        self.assertTrue(move_formfinder_point(spec, "P1", -5.8, -4.5))
        self.assertTrue(set_formfinder_point_height(spec, "P1", 5.2))
        self.assertTrue(set_formfinder_point_role(spec, "P4", "wall_pin"))
        new_pid = split_formfinder_edge(spec, 0)
        self.assertEqual(len(spec.points), 6)
        self.assertEqual(len(spec.edges), 6)
        self.assertTrue(new_pid.startswith("P"))

        mid = add_formfinder_interior_point(spec, 0.2, 0.3, z_m=6.1, role="conic_ring", ring_radius_m=0.50)
        self.assertEqual(len(spec.interior_points), 1)
        self.assertEqual(mid, "M1")

        # 3. Independent per-edge controls: Edge 0 rigid beam, Edge 1 parabolic arch, Edge 2 deep 15% cable scallop
        set_formfinder_edge_properties(spec, 0, edge_type="fixed_beam")
        set_formfinder_edge_properties(spec, 1, edge_type="arch", arch_rise_m=1.8)
        set_formfinder_edge_properties(spec, 2, edge_type="cable", sag_pct=15.0)
        set_formfinder_edge_properties(spec, 3, edge_type="cable", sag_pct=4.5)

        # 4. Anisotropic warp:weft prestress & weave angle rotation measurably alters equilibrium
        spec.prestress_warp_kn_m = 5.0
        spec.prestress_weft_kn_m = 1.5
        spec.weave_angle_deg = 0.0
        res_0 = solve_formfinder_membrane(spec, live_preview=True)
        spec.weave_angle_deg = 90.0
        res_90 = solve_formfinder_membrane(spec, live_preview=True)
        diff_weave = float(np.max(np.linalg.norm(res_0.mesh.nodes - res_90.mesh.nodes, axis=1)))
        self.assertGreater(diff_weave, 0.02, "Rotating anisotropic warp/weft weave angle by 90° must shift membrane shape")

        # 5. Verify 3D Formfinder drag handle generation (2 handles XY+Z per perimeter & interior point)
        handles = build_formfinder_handles(spec)
        self.assertEqual(len(handles), 2 * (len(spec.points) + len(spec.interior_points)))

        # 6. JSON round-trip & FreeCAD .FCStd save/reload + live Data-tab parametric recompute!
        spec_rt = FormfinderSpec.from_dict(json.loads(json.dumps(spec.to_dict())))
        self.assertEqual(len(spec_rt.points), 6)
        self.assertEqual(spec_rt.edges[0].edge_type, "fixed_beam")
        self.assertEqual(spec_rt.edges[1].edge_type, "arch")
        self.assertAlmostEqual(spec_rt.edges[2].sag_pct, 15.0, places=1)

        study, _ = build_formfinder_scene(self.doc, spec_rt, study_name="CustomFF", pure_parametric=True)
        surf = self.doc.getObject("CustomFF_MembraneSurface")
        self.assertIsNotNone(surf)
        self.assertIsNone(self.doc.getObject("CustomFF_MembraneShell"))
        area_before = float(study.SurfaceAreaM2)

        with tempfile.TemporaryDirectory() as tmpdir:
            fcstd = os.path.join(tmpdir, "formfinder_velaria.FCStd")
            self.doc.saveAs(fcstd)
            dname = self.doc.Name
            FreeCAD.closeDocument(dname)
            self.doc = FreeCAD.openDocument(fcstd)

            st_re = self.doc.getObject("CustomFF")
            self.assertIsNotNone(st_re)
            self.assertEqual(st_re.TensileStudyType, "formfinder_membrane")
            st_re.SpanX = float(st_re.SpanX.Value) * 1.35
            st_re.HighPointZ = 7500.0
            self.doc.recompute()

            surf_re = self.doc.getObject("CustomFF_MembraneSurface")
            self.assertGreater(float(st_re.SurfaceAreaM2), area_before * 1.20)
            self.assertAlmostEqual(float(surf_re.Shape.BoundBox.ZMax), 7500.0, delta=150.0)
            # Still pure parametric — zero mesh clutter after recompute!
            self.assertIsNone(self.doc.getObject("CustomFF_MembraneShell"))

        # Delete point helper works cleanly
        self.assertTrue(delete_formfinder_point(spec_rt, "M1"))
        self.assertEqual(len(spec_rt.interior_points), 0)
        self.assertTrue(delete_formfinder_point(spec_rt, new_pid))
        self.assertEqual(len(spec_rt.points), 5)

    def test_03_stretch_tent_pure_parametric_then_mesher_for_fea_fem_and_open_closed_cfd(self):
        # 1. Build 15x20m Freeform Stretch Tent in default Pure Parametric CAD mode (ZERO mesh objects!)
        cfg = create_stretch_preset_config("vbridle_taut_15x20", apply_preset_defaults=True)
        study, sres, _rig = build_stretch_tent_scene(self.doc, cfg, study_name="StretchPure")

        self.assertTrue(study.PureParametricMode)
        self.assertIn("Not Meshed", study.AnalysisMeshStatus)
        surf = self.doc.getObject("StretchPure_MembraneSurface")
        self.assertIsNotNone(surf)
        self.assertTrue(surf.Shape.isValid())
        self.assertEqual(len(surf.Shape.Faces), 1)
        self.assertIsNone(self.doc.getObject("StretchPure_MembraneShell"), "Stretch tent pure parametric mode must not create MembraneShell")
        self.assertIsNone(self.doc.getObject("StretchPure_MembraneMesh"), "Stretch tent pure parametric mode must not create MembraneMesh")
        self.assertIsNone(self.doc.getObject("StretchPure_AnalysisMesh"))

        # 2. On-demand Mesher Target 1: Tensile Nonlinear FEA
        ev_fea = []
        rep_fea = generate_tensile_analysis_mesh(
            self.doc,
            study,
            TensileMeshConfig(target_mode="tensile_fea", target_edge_mm=650.0),
            progress_cb=lambda p, m: ev_fea.append((int(p), str(m))),
        )
        self.assertEqual(ev_fea[-1][0], 100)
        self.assertGreater(rep_fea.node_count, 200)
        self.assertGreater(rep_fea.triangle_count, 400)
        self.assertGreater(rep_fea.min_angle_deg, 15.0)
        self.assertLess(rep_fea.max_aspect_ratio, 4.5)
        self.assertAlmostEqual(rep_fea.surface_area_m2, sres.ff_result.surface_area_m2, delta=15.0)
        self.assertIsNotNone(self.doc.getObject("StretchPure_AnalysisMesh"))
        self.assertIsNotNone(self.doc.getObject("StretchPure_MembraneShell"))
        self.assertIn("Meshed (tensile_fea", study.AnalysisMeshStatus)

        # 3. On-demand Mesher Target 2: FreeCAD Modern FEM Study (2nd-order Tri6 FemMesh + Material + Supports + Pressure + CalculiX)
        rep_fem = generate_tensile_analysis_mesh(
            self.doc,
            study,
            TensileMeshConfig(
                target_mode="modern_fem",
                target_edge_mm=900.0,
                second_order=True,
                design_pressure_pa=-750.0,
            ),
        )
        self.assertTrue(rep_fem.fem_analysis_name)
        fem_an = self.doc.getObject(rep_fem.fem_analysis_name)
        fem_mesh = self.doc.getObject(rep_fem.fem_mesh_name)
        self.assertIsNotNone(fem_an)
        self.assertIsNotNone(fem_mesh)
        self.assertGreater(fem_mesh.FemMesh.FaceCount, 200)
        self.assertGreater(fem_mesh.FemMesh.NodeCount, rep_fem.node_count)  # 2nd-order Tri6 adds midside nodes!

        # 4. On-demand Mesher Target 3: Open Wind-Tunnel Fluid CFD
        rep_open = generate_tensile_analysis_mesh(
            self.doc,
            study,
            TensileMeshConfig(
                target_mode="cfd_open",
                target_edge_mm=950.0,
                canopy_thickness_mm=80.0,
                wind_direction_deg=0.0,
                include_ground_wall=True,
            ),
        )
        self.assertTrue(rep_open.cfd_fluid_name)
        wt_obj = self.doc.getObject(rep_open.cfd_fluid_name)
        self.assertIsNotNone(wt_obj)
        self.assertFalse(wt_obj.Shape.isNull())
        self.assertEqual(getattr(wt_obj, "CfdFlowMode", ""), "open")
        self.assertGreaterEqual(rep_open.cfd_patches.get("inlet", 0), 1)
        self.assertGreaterEqual(rep_open.cfd_patches.get("outlet", 0), 1)
        self.assertGreaterEqual(rep_open.cfd_patches.get("body", 0), 1)

        # 5. On-demand Mesher Target 4: Closed Interior Enclosure Fluid CFD
        rep_closed = generate_tensile_analysis_mesh(
            self.doc,
            study,
            TensileMeshConfig(target_mode="cfd_closed", target_edge_mm=950.0, wind_direction_deg=0.0),
        )
        self.assertTrue(rep_closed.cfd_fluid_name)
        cav_obj = self.doc.getObject(rep_closed.cfd_fluid_name)
        self.assertIsNotNone(cav_obj)
        self.assertTrue(cav_obj.Shape.isClosed(), "Closed interior CFD cavity must be watertight")
        self.assertGreater(cav_obj.Shape.Volume * 1e-9, 150.0, "15x20m enclosed cavity must exceed 150 m³")
        self.assertEqual(getattr(cav_obj, "CfdFlowMode", ""), "closed")
        self.assertGreaterEqual(rep_closed.cfd_patches.get("inlet", 0), 1)
        self.assertGreaterEqual(rep_closed.cfd_patches.get("outlet", 0), 1)

        # 6. Parametric edit flags existing analysis mesh as out-of-date; Clear Mesh returns cleanly to pure CAD!
        study.SpanX = 22000.0
        self.doc.recompute()
        self.assertIn("Out of Date", study.AnalysisMeshStatus)

        removed = clear_tensile_analysis_mesh(self.doc, study)
        self.assertGreaterEqual(removed, 2)
        self.assertIsNone(self.doc.getObject("StretchPure_AnalysisMesh"))
        self.assertIsNone(self.doc.getObject("StretchPure_MembraneShell"))
        self.assertIn("Not Meshed", study.AnalysisMeshStatus)

    def test_04_formfinder_membrane_mesher_to_modern_fem_and_open_closed_cfd(self):
        # Verify on-demand mesher on BOTH rectangular (hypar_4pt) AND periodic polar (conic_peak) Formfinder membranes!
        for tid in ("hypar_4pt", "conic_peak"):
            with self.subTest(template=tid):
                spec = create_formfinder_template(tid)
                study, res = build_formfinder_scene(self.doc, spec, study_name=f"M_{tid}", pure_parametric=True)

                rep_fem = generate_tensile_analysis_mesh(
                    self.doc,
                    study,
                    TensileMeshConfig(target_mode="modern_fem", target_edge_mm=650.0),
                )
                self.assertGreater(rep_fem.triangle_count, 80)
                self.assertAlmostEqual(rep_fem.surface_area_m2, res.area_m2, delta=max(6.0, 0.08 * res.area_m2))
                self.assertIsNotNone(self.doc.getObject(rep_fem.fem_analysis_name))

                rep_open = generate_tensile_analysis_mesh(
                    self.doc,
                    study,
                    TensileMeshConfig(target_mode="cfd_open", target_edge_mm=700.0, canopy_thickness_mm=60.0),
                )
                wt = self.doc.getObject(rep_open.cfd_fluid_name)
                self.assertIsNotNone(wt)
                self.assertEqual(getattr(wt, "CfdFlowMode", ""), "open")
                self.assertGreaterEqual(rep_open.cfd_patches.get("body", 0), 1)

                rep_closed = generate_tensile_analysis_mesh(
                    self.doc,
                    study,
                    TensileMeshConfig(target_mode="cfd_closed", target_edge_mm=700.0),
                )
                cav = self.doc.getObject(rep_closed.cfd_fluid_name)
                self.assertIsNotNone(cav)
                self.assertTrue(cav.Shape.isClosed())
                self.assertEqual(getattr(cav, "CfdFlowMode", ""), "closed")
                self.assertGreater(cav.Shape.Volume * 1e-9, 25.0)
