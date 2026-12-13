# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated headless tests for Phase 18 Live Two-Way Blender <-> FreeCAD Bridge."""

from __future__ import annotations

import ast
import os
import struct
import tempfile
import unittest
import zipfile

import numpy as np

import FreeCAD
import Part

from blender_bridge.bridge_server import BlenderBridgeServer
from blender_bridge.installer import (
    export_blender_addon_zip,
    get_bundled_addon_dir,
    install_blender_addon,
)
from blender_bridge.protocol import rpc_call


class TestBlenderBridge(unittest.TestCase):
    """Verify TCP live bridge, exact OCCT normals, single-object refacet, SubD->NURBS pull, and Blender 4.2+ ZIP."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("BlenderBridgeTest")
        # Create an assembly-like group with a filleted aluminum part & brass cylinder
        grp = self.doc.addObject("App::DocumentObjectGroup", "Chassis")
        grp.Label = "Chassis"

        box = Part.makeBox(100.0, 60.0, 20.0)
        filleted = box.makeFillet(4.0, box.Edges[:4])
        self.part1 = self.doc.addObject("Part::Feature", "Housing")
        self.part1.Label = "Aluminum Housing"
        self.part1.Shape = filleted
        self.part1.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
        self.part1.ModernMaterialName = "Aluminum 6061"
        grp.addObject(self.part1)

        cyl = Part.makeCylinder(15.0, 50.0, FreeCAD.Vector(50.0, 30.0, 20.0))
        self.part2 = self.doc.addObject("Part::Feature", "Spindle")
        self.part2.Label = "Brass Spindle"
        self.part2.Shape = cyl
        self.part2.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
        self.part2.ModernMaterialName = "Brass C360"
        self.doc.recompute()

        self.server = BlenderBridgeServer(host="127.0.0.1", port=0)
        self.host, self.port = self.server.start()

    def tearDown(self):
        self.server.stop()
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_ping_and_live_sync_scene_with_exact_normals(self):
        hdr, _ = rpc_call("ping", {}, host=self.host, port=self.port)
        self.assertTrue(hdr["ok"])
        self.assertEqual(hdr["object_count"], 2)
        rev_initial = int(hdr["revision"])

        # Pull full scene in meters with exact OCCT analytical normals
        sc_hdr, sc_bin = rpc_call(
            "get_scene",
            {"quality": "standard", "include_camera": True},
            host=self.host,
            port=self.port,
        )
        self.assertTrue(sc_hdr["ok"])
        self.assertEqual(len(sc_hdr["objects"]), 2)
        self.assertIn("camera", sc_hdr)

        by_name = {o["name"]: o for o in sc_hdr["objects"]}
        self.assertIn("Housing", by_name)
        self.assertEqual(by_name["Housing"]["collection_path"], ["Chassis"])
        self.assertGreater(by_name["Housing"]["material"]["metallic"], 0.85)

        # Decode binary positions (must be scaled mm -> m, ~0.10m wide) and normals (unit length)
        h_desc = by_name["Housing"]
        p_off, p_len = h_desc["buffers"]["positions"]
        n_off, n_len = h_desc["buffers"]["normals"]
        pos = np.frombuffer(sc_bin[p_off : p_off + p_len], dtype=np.float32).reshape((-1, 3))
        nrm = np.frombuffer(sc_bin[n_off : n_off + n_len], dtype=np.float32).reshape((-1, 3))
        span_x = float(np.max(pos[:, 0]) - np.min(pos[:, 0]))
        self.assertAlmostEqual(span_x, 0.100, delta=0.002)
        norms = np.linalg.norm(nrm, axis=1)
        self.assertAlmostEqual(float(np.min(norms)), 1.0, places=3)
        self.assertAlmostEqual(float(np.max(norms)), 1.0, places=3)

        # Modify geometry and recompute -> DocumentObserver must bump revision automatically!
        self.part2.Shape = Part.makeCylinder(18.0, 55.0, FreeCAD.Vector(50.0, 30.0, 20.0))
        self.doc.recompute()
        st_hdr, _ = rpc_call("get_status", {}, host=self.host, port=self.port)
        self.assertTrue(st_hdr["ok"])
        self.assertGreater(int(st_hdr["revision"]), rev_initial)

    def test_02_on_demand_refacet_increases_curve_resolution(self):
        sc_hdr, _ = rpc_call("get_scene", {"quality": "draft"}, host=self.host, port=self.port)
        spindle = [o for o in sc_hdr["objects"] if o["name"] == "Spindle"][0]
        draft_tris = spindle["index_count"] // 3

        ref_hdr, _ = rpc_call(
            "refacet_object",
            {"uuid": spindle["uuid"], "quality": "hero"},
            host=self.host,
            port=self.port,
        )
        self.assertTrue(ref_hdr["ok"])
        self.assertEqual(len(ref_hdr["objects"]), 1)
        hero_tris = ref_hdr["objects"][0]["index_count"] // 3
        self.assertGreater(hero_tris, draft_tris)

    def test_03_two_way_push_context_mesh_and_subd_cage_to_nurbs_solid(self):
        # 1. Context mesh push: 1m x 1m sloped terrain patch in Blender meters -> 1000mm in FreeCAD
        terrain_verts = np.array(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.1],
                [1.0, 1.0, 0.2],
                [0.0, 1.0, 0.05],
            ],
            dtype=np.float32,
        )
        terrain_tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.uint32)
        resp_m, _ = rpc_call(
            "push_mesh_to_freecad",
            {
                "name": "SiteTerrain",
                "mode": "mesh",
                "scale_to_mm": 1000.0,
                "vertex_count": 4,
                "triangle_count": 2,
            },
            payload=terrain_verts.tobytes() + terrain_tris.tobytes(),
            host=self.host,
            port=self.port,
        )
        self.assertTrue(resp_m["ok"])
        t_obj = self.doc.getObject(resp_m["object_name"])
        self.assertIsNotNone(t_obj)
        self.assertEqual(len(t_obj.Shape.Faces), 2)
        self.assertAlmostEqual(t_obj.Shape.BoundBox.XLength, 1000.0, delta=1.0)

        # 2. SubD quad cube control cage (0.2 m cube) -> smooth stitched Catmull-Clark OCCT NURBS Solid!
        s = 0.1
        cube_verts = np.array(
            [
                [-s, -s, -s],
                [s, -s, -s],
                [s, s, -s],
                [-s, s, -s],
                [-s, -s, s],
                [s, -s, s],
                [s, s, s],
                [-s, s, s],
            ],
            dtype=np.float32,
        )
        cube_quads = np.array(
            [
                [0, 3, 2, 1],
                [4, 5, 6, 7],
                [0, 1, 5, 4],
                [1, 2, 6, 5],
                [2, 3, 7, 6],
                [3, 0, 4, 7],
            ],
            dtype=np.uint32,
        )
        resp_s, _ = rpc_call(
            "push_mesh_to_freecad",
            {
                "name": "ErgonomicShell",
                "mode": "subd_nurbs",
                "scale_to_mm": 1000.0,
                "subd_levels": 2,
                "vertex_count": 8,
                "face_sizes": [4, 4, 4, 4, 4, 4],
            },
            payload=cube_verts.tobytes() + cube_quads.tobytes(),
            host=self.host,
            port=self.port,
        )
        self.assertTrue(resp_s["ok"])
        self.assertEqual(resp_s["meta"]["nurbs_face_count"], 6)
        self.assertTrue(resp_s["meta"]["is_solid"], f"Expected watertight NURBS solid, got: {resp_s['meta']}")
        self.assertGreater(resp_s["meta"]["volume_mm3"], 100000.0)
        nurbs_obj = self.doc.getObject(resp_s["object_name"])
        self.assertIsNotNone(nurbs_obj)
        self.assertEqual(len(nurbs_obj.Shape.Solids), 1)
        # Verify faces are genuine B-Spline NURBS surfaces (not flat facets!)
        self.assertEqual(type(nurbs_obj.Shape.Faces[0].Surface).__name__, "BSplineSurface")

    def test_04_blender_extension_zip_install_and_syntax_validity(self):
        addon_dir = get_bundled_addon_dir()
        init_py = os.path.join(addon_dir, "__init__.py")
        manifest = os.path.join(addon_dir, "blender_manifest.toml")
        self.assertTrue(os.path.isfile(init_py))
        self.assertTrue(os.path.isfile(manifest))

        # Parse bundled Blender extension Python AST to guarantee zero syntax errors
        with open(init_py, "r", encoding="utf-8") as fh:
            ast.parse(fh.read(), filename=init_py)
        with open(manifest, "r", encoding="utf-8") as fh:
            m_txt = fh.read()
        self.assertIn('id = "freecad_modern_bridge"', m_txt)
        self.assertIn('blender_version_min = "4.2.0"', m_txt)

        with tempfile.TemporaryDirectory() as tmp:
            zpath = os.path.join(tmp, "freecad_modern_bridge.zip")
            zinfo = export_blender_addon_zip(zpath)
            self.assertTrue(os.path.isfile(zpath))
            with zipfile.ZipFile(zpath, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("freecad_modern_bridge/blender_manifest.toml", names)
                self.assertIn("freecad_modern_bridge/__init__.py", names)

            # Test installer targeting a custom local directory
            fake_ext_dir = os.path.join(tmp, "blender_4_2_ext")
            res = install_blender_addon(fake_ext_dir)
            self.assertTrue(os.path.isfile(os.path.join(res["installed_path"], "__init__.py")))
            self.assertTrue(os.path.isfile(os.path.join(res["installed_path"], "blender_manifest.toml")))
