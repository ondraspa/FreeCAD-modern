# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated headless round-trip tests for Phase 17 Universal Import/Export Hub."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
import zipfile

import FreeCAD
import Part

from interop_modern.format_2d_fab import (
    discover_dwg_converters,
    export_clean_2d_dxf,
    export_clean_2d_svg,
)
from interop_modern.format_3mf import (
    discover_installed_slicers,
    export_3mf,
    import_3mf_into_document,
    parse_3mf,
    send_to_slicer,
)
from interop_modern.format_gltf_usdz import export_glb, export_usdz
from interop_modern.import_doctor import (
    diagnose_import_file,
    heal_imported_shape,
    smart_import_file,
)
from interop_modern.normal_tessellator import tessellate_shape_with_exact_normals
from interop_modern.release_pack import export_release_pack


class TestInteropModern(unittest.TestCase):
    """Verify multi-color 3MF, exact-normal GLB, 64-byte aligned USDZ, 1:1 DXF/SVG, Import Doctor & Release Pack."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("InteropModernTest")
        # Multi-body colored test assembly: filleted Aluminum bracket + Brass cylinder pin
        box = Part.makeBox(80.0, 45.0, 12.0)
        hole = Part.makeCylinder(6.0, 20.0, FreeCAD.Vector(20.0, 22.5, -2.0))
        plate = box.cut(hole)
        self.p1 = self.doc.addObject("Part::Feature", "BracketPlate")
        self.p1.Label = "Aluminum Mounting Plate"
        self.p1.Shape = plate
        self.p1.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
        self.p1.addProperty("App::PropertyFloat", "ModernDensityKgM3", "Appearance", "")
        self.p1.ModernMaterialName = "Aluminum 6061-T6"
        self.p1.ModernDensityKgM3 = 2700.0

        pin = Part.makeCylinder(5.8, 30.0, FreeCAD.Vector(20.0, 22.5, 0.0))
        self.p2 = self.doc.addObject("Part::Feature", "BrassPin")
        self.p2.Label = "Brass Dowel Pin"
        self.p2.Shape = pin
        self.p2.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
        self.p2.addProperty("App::PropertyFloat", "ModernDensityKgM3", "Appearance", "")
        self.p2.ModernMaterialName = "Brass C360"
        self.p2.ModernDensityKgM3 = 8500.0
        self.doc.recompute()

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_analytical_normals_on_curved_cylinder(self):
        pos, nrm, uvs, idx = tessellate_shape_with_exact_normals(self.p2.Shape, linear_deflection=0.1)
        self.assertGreater(len(pos), 20)
        self.assertEqual(pos.shape, nrm.shape)
        self.assertEqual(len(idx) % 3, 0)
        # All analytical normals must be unit length
        import numpy as np

        norms = np.linalg.norm(nrm, axis=1)
        self.assertAlmostEqual(float(np.min(norms)), 1.0, places=3)
        self.assertAlmostEqual(float(np.max(norms)), 1.0, places=3)

    def test_02_multicolor_3mf_export_import_roundtrip_and_slicer_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            p_3mf = os.path.join(tmp, "assembly.3mf")
            info = export_3mf([self.p1, self.p2], p_3mf, linear_deflection=0.15)
            self.assertEqual(info["part_count"], 2)
            self.assertEqual(info["material_count"], 2)
            self.assertTrue(os.path.isfile(p_3mf))

            parsed = parse_3mf(p_3mf)
            self.assertEqual(len(parsed), 2)
            names = {p["name"] for p in parsed}
            self.assertIn("Aluminum Mounting Plate", names)
            self.assertIn("Brass Dowel Pin", names)

            # Import back into a fresh document
            doc2 = FreeCAD.newDocument("Import3MFTarget")
            try:
                created = import_3mf_into_document(doc2, p_3mf)
                self.assertEqual(len(created), 2)
                self.assertGreater(len(created[0].Shape.Faces), 10)
            finally:
                FreeCAD.closeDocument(doc2.Name)

            # Slicer handoff dry-run (launch=False)
            _ = discover_installed_slicers()
            s_info = send_to_slicer([self.p1, self.p2], launch=False)
            self.assertTrue(os.path.isfile(str(s_info["path"])))
            self.assertFalse(s_info["launched"])

    def test_03_enhanced_glb_and_64byte_aligned_usdz(self):
        with tempfile.TemporaryDirectory() as tmp:
            p_glb = os.path.join(tmp, "assembly.glb")
            g_info = export_glb([self.p1, self.p2], p_glb, linear_deflection=0.15)
            self.assertEqual(g_info["part_count"], 2)
            raw = open(p_glb, "rb").read()
            magic, ver, total_len = struct.unpack("<4sII", raw[:12])
            self.assertEqual(magic, b"glTF")
            self.assertEqual(ver, 2)
            self.assertEqual(total_len, len(raw))
            json_len, json_type = struct.unpack("<II", raw[12:20])
            self.assertEqual(json_type, 0x4E4F534A)
            gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
            self.assertEqual(len(gltf["meshes"]), 2)
            self.assertEqual(len(gltf["materials"]), 2)
            # Aluminum & Brass must map to high PBR metallic factor (>0.85)
            self.assertGreater(gltf["materials"][0]["pbrMetallicRoughness"]["metallicFactor"], 0.85)
            self.assertIn("NORMAL", gltf["meshes"][0]["primitives"][0]["attributes"])

            # USDZ 64-byte alignment verification
            p_usdz = os.path.join(tmp, "assembly.usdz")
            u_info = export_usdz([self.p1, self.p2], p_usdz, linear_deflection=0.15)
            self.assertEqual(u_info["part_count"], 2)
            with zipfile.ZipFile(p_usdz, "r") as zf:
                zinfo = zf.getinfo("scene.usda")
                self.assertEqual(zinfo.compress_type, zipfile.ZIP_STORED)
                # Verify 64-byte alignment of stored payload inside ZIP!
                raw_z = open(p_usdz, "rb").read()
                fname_len, extra_len = struct.unpack("<HH", raw_z[26:30])
                payload_offset = 30 + fname_len + extra_len
                self.assertEqual(payload_offset % 64, 0, f"USDZ payload offset {payload_offset} not 64-byte aligned!")
                usda_txt = zf.read("scene.usda").decode("utf-8")
                self.assertIn("UsdPreviewSurface", usda_txt)
                self.assertIn('upAxis = "Y"', usda_txt)

    def test_04_clean_2d_dxf_svg_and_dwg_discovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            p_dxf = os.path.join(tmp, "plate_1to1.dxf")
            p_svg = os.path.join(tmp, "plate_1to1.svg")
            d_info = export_clean_2d_dxf(self.p1, p_dxf)
            s_info = export_clean_2d_svg(self.p1, p_svg)
            self.assertAlmostEqual(d_info["width_mm"], 80.0, delta=0.2)
            self.assertAlmostEqual(d_info["height_mm"], 45.0, delta=0.2)
            dxf_txt = open(p_dxf, "r", encoding="utf-8").read()
            self.assertIn("CUT_OUTER", dxf_txt)
            self.assertIn("CUT_INNER", dxf_txt)
            # True analytical CIRCLE emitted for the 6mm bore hole (no exploded segments!)
            self.assertIn("\nCIRCLE\n", dxf_txt)

            svg_txt = open(p_svg, "r", encoding="utf-8").read()
            self.assertIn('id="CUT_OUTER"', svg_txt)
            self.assertIn('id="CUT_INNER"', svg_txt)
            self.assertIn("<circle ", svg_txt)

            # DWG discovery runs safely without throwing even if tools aren't installed
            _ = discover_dwg_converters()

    def test_05_smart_import_doctor_and_release_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = export_release_pack(self.doc, tmp, preset="full_manufacturing", create_zip=True)
            self.assertEqual(len(pack["errors"]), 0, f"Release pack errors: {pack['errors']}")
            for key in ("step", "3mf", "glb", "usdz", "dxf", "svg", "bom", "manifest"):
                self.assertIn(key, pack["files"])
                self.assertTrue(os.path.isfile(pack["files"][key]))
            self.assertTrue(os.path.isfile(pack["zip_path"]))

            # Test Smart Import Doctor diagnosis + healing on exported STEP and GLB
            step_diag = diagnose_import_file(pack["files"]["step"])
            self.assertTrue(step_diag.needs_step_healing)
            glb_diag = diagnose_import_file(pack["files"]["glb"])
            self.assertTrue(glb_diag.likely_y_up)
            self.assertAlmostEqual(glb_diag.recommended_scale, 1000.0)

            doc_imp = FreeCAD.newDocument("SmartImportDoc")
            try:
                res_imp = smart_import_file(doc_imp, pack["files"]["step"], heal_shells=True)
                self.assertGreaterEqual(res_imp["object_count"], 1)
                res_3mf = smart_import_file(doc_imp, pack["files"]["3mf"])
                self.assertEqual(res_3mf["object_count"], 2)
            finally:
                FreeCAD.closeDocument(doc_imp.Name)
