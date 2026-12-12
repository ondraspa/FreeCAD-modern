# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated headless regression tests for Phases 11-15:
  - Modern FEM Core (solver discovery, Phase 10 material sync, auto-contacts,
    auto-mesh, real CalculiX static & modal solves, HTML reporting)
  - Reverse Topology & Compliant Mechanism Synthesis (`mono1`-style piezo
    amplifier role tagging, interface detection, Norton piezo physics, 2.5D
    adjoint SIMP compliant mechanism gain synthesis, smooth CAD Sketch+Solid
    reconstruction, and 3D CalculiX validation)
  - Modern Fluids / CFD (Closed internal pipe auto-lids + watertight fluid
    extraction + OpenFOAM simpleFoam solve, Open external wind-tunnel domain +
    OpenFOAM simpleFoam drag solve, VTK goal extraction & streamlines)
"""

from __future__ import annotations

import os
import tempfile
import unittest

import FreeCAD
import Part

from femmodern.auto_contacts import detect_touching_face_pairs
from femmodern.material_presets import get_material_preset, resolve_material_for_object
from femmodern.solver_discovery import ensure_configured_solvers, get_solver_health
from femmodern.study_manager import (
    create_modern_study,
    export_study_report_html,
    run_modern_fem_study,
    validate_study_readiness,
)
from femtopopt.baseline_eval import evaluate_mechanism_calculix
from femtopopt.cad_reconstruct import reconstruct_25d_cad_solid
from femtopopt.compliant_simp import (
    build_25d_problem_from_study,
    solve_25d_topology_optimization,
)
from femtopopt.mechanism_roles import (
    create_demo_piezo_amplifier_doc,
    detect_mechanism_interfaces,
    load_role_assignments,
)
from femtopopt.piezo_model import PiezoSpec, evaluate_piezo_operating_point
from femcfd.fluid_domain import (
    create_demo_pipe_doc,
    create_demo_wind_tunnel_doc,
    create_planar_lids,
    create_wind_tunnel_domain,
    extract_internal_fluid_volume,
)
from femcfd.openfoam_case import CfdStudyConfig
from femcfd.openfoam_runner import run_openfoam_cfd_study


class TestModernSimulation(unittest.TestCase):
    """End-to-end tests for Modern FEM, Reverse Topology, and Open/Closed CFD."""

    def setUp(self):
        self.docs_to_close = []
        ensure_configured_solvers()

    def tearDown(self):
        for name in self.docs_to_close:
            try:
                if name in FreeCAD.listDocuments():
                    FreeCAD.closeDocument(name)
            except Exception:
                pass

    def _new_doc(self, name: str):
        doc = FreeCAD.newDocument(name)
        self.docs_to_close.append(doc.Name)
        return doc

    # ------------------------------------------------------------------
    # Phase 11: Solver Discovery, Material Sync, Assembly Contacts & CCX
    # ------------------------------------------------------------------
    def test_01_solver_discovery_and_material_swatch_sync(self):
        health = get_solver_health()
        self.assertTrue(health["calculix"].available, "CalculiX (ccx) should be auto-discovered")
        self.assertTrue(health["gmsh"].available, "Gmsh should be auto-discovered")

        doc = self._new_doc("TestMatSync")
        box = doc.addObject("Part::Feature", "Bracket")
        box.Shape = Part.makeBox(20, 10, 5)
        box.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
        box.addProperty("App::PropertyFloat", "ModernDensityKgM3", "Appearance", "")
        box.ModernMaterialName = "Brass"
        box.ModernDensityKgM3 = 8500.0

        preset = resolve_material_for_object(box)
        self.assertEqual(preset.name, "Brass C360")
        self.assertAlmostEqual(preset.density_kg_m3, 8500.0, delta=10.0)

        # Density-only fallback
        box2 = doc.addObject("Part::Feature", "Part2")
        box2.Shape = Part.makeBox(10, 10, 10)
        box2.addProperty("App::PropertyFloat", "ModernDensityKgM3", "Appearance", "")
        box2.ModernDensityKgM3 = 4430.0
        self.assertEqual(resolve_material_for_object(box2).name, "Titanium Ti-6Al-4V")

    def test_02_assembly_auto_contacts_and_calculix_static_solve(self):
        import ObjectsFem

        doc = self._new_doc("TestAssemblyFem")
        # Two touching cantilever blocks: BlockA [0..30] and BlockB [30..60]
        a = doc.addObject("Part::Feature", "BlockA")
        a.Shape = Part.makeBox(30, 12, 12, FreeCAD.Vector(0, 0, 0))
        b = doc.addObject("Part::Feature", "BlockB")
        b.Shape = Part.makeBox(30, 12, 12, FreeCAD.Vector(30, 0, 0))
        doc.recompute()

        pairs = detect_touching_face_pairs([a, b], tolerance_mm=0.05)
        self.assertEqual(len(pairs), 1, f"Expected 1 touching assembly face pair, got {len(pairs)}")
        self.assertAlmostEqual(pairs[0].overlap_area_mm2, 144.0, delta=1.0)

        analysis = create_modern_study(
            doc,
            study_type="static",
            name="CantileverAsm",
            solids=[a, b],
            material_name="Aluminum 6061-T6",
            auto_contacts=True,
            contact_type="bonded",
            quality_level=2,
        )

        # Before adding fixtures/loads, traffic-light checklist should flag both
        pre_checks = {item.key: item.status for item in validate_study_readiness(doc, analysis)}
        self.assertEqual(pre_checks["fixtures"], "error")
        self.assertEqual(pre_checks["loads"], "error")

        # Apply Fixed support on X=0 face of mesh source, and downward Force on X=60 face
        mesh_src = analysis.ModernMeshSource
        fix_faces = [
            f"Face{i}"
            for i, f in enumerate(mesh_src.Shape.Faces, start=1)
            if abs(f.BoundBox.XMax) < 0.1
        ]
        load_faces = [
            f"Face{i}"
            for i, f in enumerate(mesh_src.Shape.Faces, start=1)
            if abs(f.BoundBox.XMin - 60.0) < 0.1
        ]
        self.assertTrue(fix_faces and load_faces)

        fix = ObjectsFem.makeConstraintFixed(doc, "FixRoot")
        fix.References = [(mesh_src, tuple(fix_faces))]
        analysis.addObject(fix)

        force = ObjectsFem.makeConstraintForce(doc, "TipLoad")
        force.References = [(mesh_src, tuple(load_faces))]
        force.Force = "250 N"
        force.Reversed = False
        analysis.addObject(force)
        doc.recompute()

        summary = run_modern_fem_study(doc, analysis, auto_mesh_quality=2, create_pipeline=True)
        self.assertTrue(summary.converged, f"CalculiX failed: {summary.diagnostics}")
        self.assertGreater(summary.max_stress_mpa, 0.5)
        self.assertGreater(summary.max_disp_mm, 1e-4)
        self.assertGreater(summary.min_fos, 1.0)
        self.assertIsNotNone(summary.pipeline_object)

        # Verify HTML report generation
        with tempfile.TemporaryDirectory() as tmpdir:
            report_path = export_study_report_html(summary, os.path.join(tmpdir, "report.html"))
            self.assertTrue(os.path.isfile(report_path))
            with open(report_path, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn("Minimum Factor of Safety", content)
            self.assertIn("CantileverAsm", content)

    # ------------------------------------------------------------------
    # Phases 12 & 13: Reverse Topology & Compliant Mechanism Workflow
    # ------------------------------------------------------------------
    def test_03_piezo_norton_physics_and_preload_check(self):
        spec = PiezoSpec(
            free_stroke_um=40.0,
            blocking_force_n=800.0,
            preload_force_n=120.0,
            preload_stiffness_n_mm=10.0,
        )
        self.assertAlmostEqual(spec.axial_stiffness_n_mm, 20000.0, delta=1.0)
        op = evaluate_piezo_operating_point(spec, mechanism_stiffness_n_mm=2000.0)
        self.assertTrue(op.preload_safe)
        self.assertGreater(op.loaded_stroke_um, 30.0)
        self.assertLess(op.loaded_stroke_um, 40.0)

        # Zero preload must trigger tensile warning
        unsafe = evaluate_piezo_operating_point(
            PiezoSpec(free_stroke_um=40.0, blocking_force_n=800.0, preload_force_n=0.0),
            mechanism_stiffness_n_mm=2000.0,
        )
        self.assertFalse(unsafe.preload_safe)

    def test_04_reverse_topology_mono1_workflow_and_calculix_validation(self):
        doc, study, parts = create_demo_piezo_amplifier_doc()
        self.docs_to_close.append(doc.Name)

        roles = load_role_assignments(study)
        self.assertEqual(len(roles), 5)
        ifaces = detect_mechanism_interfaces(doc, study)
        self.assertGreaterEqual(len(ifaces), 3, "Expected Piezo/Preload/Multiplier/Stylus interfaces")

        # 1. Baseline 3D CalculiX evaluation on un-optimized solid blank
        baseline_sc = evaluate_mechanism_calculix(
            doc, study, label="Baseline Blank", mesh_quality=1, run_modal=False
        )
        self.assertTrue(baseline_sc.converged, f"Baseline CCX failed: {baseline_sc.diagnostics}")
        self.assertGreater(baseline_sc.input_stroke_um, 5.0)

        # 2. Reverse Topology Adjoint SIMP optimization for max stylus output stroke
        prob = build_25d_problem_from_study(doc, study, nx=44)
        opt_res = solve_25d_topology_optimization(prob, max_iters=45)
        self.assertGreater(len(opt_res.history), 10)
        self.assertGreater(
            opt_res.output_stroke_um,
            0.5,
            f"Expected positive amplified stylus stroke, got {opt_res.output_stroke_um:.3f} um",
        )
        self.assertGreater(
            opt_res.gain,
            abs(baseline_sc.amplification_gain),
            f"Optimized gain ({opt_res.gain:.2f}x) should beat solid blank ({baseline_sc.amplification_gain:.2f}x)",
        )
        self.assertLess(opt_res.achieved_volume_fraction, 0.50)

        # 3. Smooth 2.5D CAD reconstruction (BREP Solid + editable Sketch)
        cad = reconstruct_25d_cad_solid(
            doc,
            opt_res,
            cutoff=0.45,
            create_sketch=True,
            solid_name="OptimizedFlexure",
            study=study,
        )
        self.assertIsNotNone(cad.solid_object)
        self.assertGreater(cad.volume_mm3, 500.0)
        self.assertLess(cad.volume_mm3, parts["multiplier"].Shape.Volume * 0.85)
        self.assertIsNotNone(cad.sketch_object)

        # 4. Re-validate reconstructed smooth CAD solid in 3D CalculiX!
        opt_sc = evaluate_mechanism_calculix(
            doc,
            study,
            domain_override_obj=cad.solid_object,
            label="Optimized Flexure CCX",
            mesh_quality=1,
            run_modal=False,
        )
        self.assertTrue(opt_sc.converged, f"Optimized CCX failed: {opt_sc.diagnostics}")
        self.assertGreater(opt_sc.node_count, 50)

    # ------------------------------------------------------------------
    # Phase 14: Modern Open & Closed Fluids / CFD (OpenFOAM + VTK)
    # ------------------------------------------------------------------
    def test_05_closed_internal_pipe_flow_openfoam(self):
        doc, pipe = create_demo_pipe_doc()
        self.docs_to_close.append(doc.Name)

        lids = create_planar_lids(doc, pipe)
        self.assertEqual(len(lids), 2, "Flanged pipe should auto-generate 2 planar end lids")

        dom = extract_internal_fluid_volume(doc, pipe, lid_objs=lids)
        self.assertTrue(dom.watertight, "Extracted internal cavity must be watertight")
        # Theoretical bore volume = pi * 14^2 * 120 = 73890.26 mm^3
        self.assertAlmostEqual(dom.volume_mm3, 73890.26, delta=800.0)
        self.assertEqual(len(dom.patch_faces["inlet"]), 1)
        self.assertEqual(len(dom.patch_faces["outlet"]), 1)
        self.assertGreaterEqual(len(dom.patch_faces["walls"]), 1)

        if not get_solver_health()["openfoam"].available:
            self.skipTest("OpenFOAM not installed in this environment")

        cfg = CfdStudyConfig(
            case_name="TestClosedPipe",
            flow_mode="closed",
            fluid_name="Water (20 °C)",
            inlet_velocity_m_s=1.5,
            outlet_pressure_pa=0.0,
            turbulence_model="kOmegaSST",
            max_iterations=80,
            mesh_quality=1,
            flow_direction=dom.flow_direction,
            frontal_area_m2=dom.frontal_area_m2,
            char_length_m=dom.char_length_m,
        )
        summary = run_openfoam_cfd_study(
            doc, dom.fluid_object, cfg, patch_faces=dom.patch_faces, import_results=True
        )
        self.assertTrue(summary.converged, f"Closed pipe OpenFOAM failed: {summary.diagnostics}")
        self.assertGreater(summary.cell_count, 100)
        self.assertGreater(summary.goals.pressure_drop_pa, 1.0, "Pipe flow must exhibit positive dP > 0")
        self.assertGreater(summary.goals.max_velocity_m_s, 1.4)
        self.assertGreater(summary.goals.inlet_flow_l_min, 20.0)
        self.assertIsNotNone(summary.pipeline_object)
        self.assertIsNotNone(summary.streamlines_object)

    def test_06_open_external_wind_tunnel_openfoam(self):
        doc, pod = create_demo_wind_tunnel_doc()
        self.docs_to_close.append(doc.Name)

        dom = create_wind_tunnel_domain(
            doc,
            [pod],
            flow_direction=(1.0, 0.0, 0.0),
            upstream_mult=1.5,
            downstream_mult=3.0,
            side_mult=1.5,
            ground_wall=False,
        )
        self.assertTrue(dom.watertight)
        self.assertEqual(len(dom.patch_faces["inlet"]), 1)
        self.assertEqual(len(dom.patch_faces["outlet"]), 1)
        self.assertGreaterEqual(len(dom.patch_faces["body"]), 2)
        self.assertGreaterEqual(len(dom.patch_faces["symmetry"]), 4)

        if not get_solver_health()["openfoam"].available:
            self.skipTest("OpenFOAM not installed in this environment")

        cfg = CfdStudyConfig(
            case_name="TestWindTunnel",
            flow_mode="open",
            fluid_name="Air (20 °C)",
            inlet_velocity_m_s=15.0,
            outlet_pressure_pa=0.0,
            turbulence_model="kOmegaSST",
            max_iterations=80,
            mesh_quality=1,
            flow_direction=dom.flow_direction,
            frontal_area_m2=dom.frontal_area_m2,
            char_length_m=dom.char_length_m,
        )
        summary = run_openfoam_cfd_study(
            doc, dom.fluid_object, cfg, patch_faces=dom.patch_faces, import_results=True
        )
        self.assertTrue(summary.converged, f"Open flow OpenFOAM failed: {summary.diagnostics}")
        self.assertGreater(summary.cell_count, 100)
        self.assertGreater(summary.goals.drag_n, 1e-4, "External flow must produce positive drag Fd > 0")
        self.assertGreater(summary.goals.max_velocity_m_s, 14.0)
        self.assertIsNotNone(summary.pipeline_object)
        self.assertIsNotNone(summary.streamlines_object)
