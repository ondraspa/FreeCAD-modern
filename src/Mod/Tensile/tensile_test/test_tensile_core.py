# SPDX-License-Identifier: LGPL-2.1-or-later

"""Headless unit tests for Phase 19 Tensile presets, FDM+DR form-finding, and 3D CAD builder."""

from __future__ import annotations

import unittest

import FreeCAD
import numpy as np

from tensile_core.cad_builder import (
    create_or_update_tensile_study,
    get_active_tensile_study,
    load_mesh_from_study,
)
from tensile_core.form_finding import solve_fdm, solve_form_finding
from tensile_core.materials import (
    CABLE_MATERIALS,
    MEMBRANE_MATERIALS,
    POLE_MATERIALS,
    get_cable_material,
    get_membrane_material,
    get_pole_material,
)
from tensile_core.mesh_model import TensileMesh
from tensile_core.presets import (
    generate_from_custom_boundary,
    generate_preset,
)


class TestTensileCore(unittest.TestCase):
    """Verify all 5 tent structure families, hybrid FDM+DR solver, diagnostics, and CAD builder."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("TensileCoreTestDoc")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_material_library_completeness(self):
        self.assertGreaterEqual(len(MEMBRANE_MATERIALS), 10)
        self.assertGreaterEqual(len(CABLE_MATERIALS), 6)
        self.assertGreaterEqual(len(POLE_MATERIALS), 6)

        pvc = get_membrane_material("pvc_type3_1002")
        self.assertGreater(pvc.tensile_strength_warp_kn_m, 70.0)
        self.assertGreater(pvc.roll_width_m, 2.0)

        gfrp = get_pole_material("gfrp_pole_9_5")
        self.assertGreater(gfrp.ei_n_m2, 1.0)
        self.assertGreater(gfrp.min_bend_radius_mm, 100.0)

        cable = get_cable_material("cable_ss_12")
        self.assertGreater(cable.breaking_load_kn, 80.0)

    def test_hypar_and_star_sail_form_finding(self):
        hypar = generate_preset("hypar", span_x_m=8.0, span_y_m=8.0, high_z_m=4.5, low_z_m=2.0, cable_sag_pct=8.5)
        res = solve_form_finding(hypar)
        self.assertTrue(res.converged, f"Hypar did not converge: {res.diagnostics}")
        self.assertTrue(res.fdm_used)
        self.assertGreater(res.surface_area_m2, 40.0)
        self.assertGreater(res.anticlastic_fraction, 0.85)
        self.assertFalse(res.ponding_warning)
        # All 4 edge cables should exhibit real inward scallop sag near target (4%..15%)
        for name, sag in res.cable_sags_pct.items():
            self.assertGreater(sag, 3.5, f"Cable {name} failed to scallop: {sag}%")
            self.assertLess(sag, 16.0, f"Cable {name} sag too large: {sag}%")

        sail = generate_preset("star_sail", n_points=6, radius_m=5.0, high_z_m=3.8, low_z_m=2.0)
        res_sail = solve_form_finding(sail)
        self.assertTrue(res_sail.converged, f"Star sail failed: {res_sail.diagnostics}")
        self.assertGreater(res_sail.surface_area_m2, 35.0)
        self.assertFalse(res_sail.ponding_warning)

    def test_conic_and_arch_and_ridge_valley_form_finding(self):
        conic = generate_preset("conic", radius_m=6.0, peak_z_m=5.8, eave_z_m=2.5, n_perimeter_masts=8)
        res_c = solve_form_finding(conic)
        self.assertTrue(res_c.converged, f"Conic failed: {res_c.diagnostics}")
        self.assertGreater(res_c.surface_area_m2, 75.0)
        self.assertFalse(res_c.ponding_warning)
        # Conic peak bale ring must stay at peak_z_m while outer eaves stay at eave_z_m
        self.assertAlmostEqual(float(np.max(res_c.mesh.nodes[:, 2])), 5.8, places=2)

        arch = generate_preset("arch_vault", span_x_m=9.0, length_y_m=12.0, arch_height_m=4.5, n_arches=3)
        res_a = solve_form_finding(arch)
        self.assertTrue(res_a.converged, f"Arch vault failed: {res_a.diagnostics}")
        self.assertGreater(res_a.surface_area_m2, 100.0)
        self.assertFalse(res_a.ponding_warning)

        rv = generate_preset("ridge_valley", n_bays=2, bay_width_m=4.0, span_y_m=8.0)
        res_rv = solve_form_finding(rv)
        self.assertTrue(res_rv.converged, f"Ridge-valley failed: {res_rv.diagnostics}")
        self.assertGreater(res_rv.surface_area_m2, 45.0)

    def test_pneumatic_etfe_cushion_and_air_hall(self):
        cushion = generate_preset(
            "pneumatic_cushion",
            span_x_m=6.0,
            span_y_m=4.0,
            rise_m=0.8,
            internal_pressure_pa=350.0,
            double_layer=True,
        )
        res = solve_form_finding(cushion)
        self.assertTrue(res.converged, f"Pneumatic cushion failed: {res.diagnostics}")
        # Double-layer cushion must inflate both upward (+Z) and downward (-Z)
        z_max = float(np.max(res.mesh.nodes[:, 2]))
        z_min = float(np.min(res.mesh.nodes[:, 2]))
        self.assertGreater(z_max, 0.25, "Upper cushion foil failed to inflate")
        self.assertLess(z_min, -0.20, "Lower cushion foil failed to inflate downward")

    def test_bending_active_dome_and_tunnel_poles(self):
        dome = generate_preset(
            "bending_active_tent",
            style="dome",
            span_x_m=3.2,
            span_y_m=3.2,
            arch_height_m=1.55,
            pole_id="gfrp_pole_12_7",
        )
        res_d = solve_form_finding(dome)
        self.assertFalse(res_d.fdm_used)
        self.assertTrue(res_d.converged, f"Bending-active dome failed: {res_d.diagnostics}")
        self.assertGreater(float(np.max(res_d.mesh.nodes[:, 2])), 1.0, "Dome collapsed flat!")
        self.assertEqual(len(res_d.pole_checks), 2)
        for pc in res_d.pole_checks:
            self.assertGreater(pc.min_radius_mm, 500.0)
            self.assertTrue(pc.ok, f"Dome pole over-bent: {pc}")

        tunnel = generate_preset(
            "bending_active_tent",
            style="tunnel",
            span_x_m=2.6,
            span_y_m=4.2,
            arch_height_m=1.45,
            n_hoops=3,
            pole_id="alu7001_pole_9_5",
        )
        res_t = solve_form_finding(tunnel)
        self.assertTrue(res_t.converged, f"Bending-active tunnel failed: {res_t.diagnostics}")
        self.assertGreater(float(np.max(res_t.mesh.nodes[:, 2])), 0.95)
        self.assertEqual(len(res_t.pole_checks), 3)

    def test_custom_boundary_and_cad_builder_roundtrip(self):
        pts = [
            (-4.0, -3.5, 4.2),
            (4.0, -3.0, 2.0),
            (4.5, 3.0, 4.4),
            (0.0, 4.6, 2.0),
            (-4.2, 2.4, 3.8),
        ]
        custom = generate_from_custom_boundary(
            pts, edge_roles=["edge_cable", "rigid_beam", "edge_cable", "edge_cable", "edge_cable"]
        )
        res = solve_form_finding(custom)
        self.assertTrue(res.converged)

        study = create_or_update_tensile_study(self.doc, res.mesh, ff_result=res, build_cad_hardware=True)
        self.assertIsNotNone(study)
        self.assertEqual(get_active_tensile_study(self.doc), study)

        # Verify CAD objects were generated with valid geometry
        shell_obj = self.doc.getObject(f"{study.Name}_MembraneShell")
        self.assertIsNotNone(shell_obj)
        self.assertGreater(len(shell_obj.Shape.Faces), 50)
        cables_obj = self.doc.getObject(f"{study.Name}_Cables")
        self.assertIsNotNone(cables_obj)
        self.assertGreater(cables_obj.Shape.Volume, 1.0)

        # Verify JSON persistence round-trip
        reloaded = load_mesh_from_study(study)
        self.assertIsNotNone(reloaded)
        self.assertEqual(len(reloaded.nodes), len(res.mesh.nodes))
        self.assertEqual(len(reloaded.triangles), len(res.mesh.triangles))
        self.assertAlmostEqual(reloaded.total_area_m2(), res.surface_area_m2, places=3)
