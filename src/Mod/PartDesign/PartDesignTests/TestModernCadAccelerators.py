# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated headless tests for all 7 Phase 16 Forum-Requested Core CAD Accelerators."""

from __future__ import annotations

import math
import os
import struct
import tempfile
import unittest

import FreeCAD
import Part

from modern_cad.direct_edit import (
    direct_delete_face_heal,
    direct_offset_face,
    direct_split_body,
)
from modern_cad.mesh_to_cad import convert_mesh_to_cad_solid, extract_cross_section_sketch
from modern_cad.sheet_metal import (
    add_edge_flange,
    compute_bend_allowance,
    create_base_flange,
    unfold_sheet_metal,
)
from modern_cad.sketch3d_tube import create_3d_sketch_wire, sweep_tube_frame
from modern_cad.smart_features import smart_extrude, smart_revolve
from modern_cad.surface_decal import apply_surface_decal
from modern_cad.threads_fasteners import (
    apply_cosmetic_thread,
    create_standard_fastener,
    detect_spec_from_diameter,
)


def _add_rect_sketch(doc, name: str, x0: float, y0: float, w: float, h: float, z: float = 0.0):
    sk = doc.addObject("Sketcher::SketchObject", name)
    sk.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, z), FreeCAD.Rotation())
    p0 = FreeCAD.Vector(x0, y0, 0)
    p1 = FreeCAD.Vector(x0 + w, y0, 0)
    p2 = FreeCAD.Vector(x0 + w, y0 + h, 0)
    p3 = FreeCAD.Vector(x0, y0 + h, 0)
    sk.addGeometry(Part.LineSegment(p0, p1), False)
    sk.addGeometry(Part.LineSegment(p1, p2), False)
    sk.addGeometry(Part.LineSegment(p2, p3), False)
    sk.addGeometry(Part.LineSegment(p3, p0), False)
    doc.recompute()
    return sk


class TestModernCadAccelerators(unittest.TestCase):
    """End-to-end verification for Phase 16.1 through 16.7."""

    def setUp(self):
        self.doc = FreeCAD.newDocument("ModernCadAccelTest")

    def tearDown(self):
        if self.doc is not None and self.doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(self.doc.Name)

    def test_01_smart_extrude_and_revolve_auto_body_join_cut_new_body(self):
        # 1. No Body exists yet -> auto-creates Body and extrudes 50x40x20 = 40,000 mm^3
        sk1 = _add_rect_sketch(self.doc, "BaseSk", 0, 0, 50, 40, z=0)
        r1 = smart_extrude(self.doc, sk1, length_mm=20.0, mode="auto")
        self.assertIsNotNone(r1["body"])
        self.assertEqual(r1["resolved_mode"], "new_body")
        self.assertAlmostEqual(r1["volume_mm3"], 40000.0, delta=10.0)

        # 2. Sketch on top face (z=20) extruding downward (-Z) into solid -> auto-infers CUT!
        sk2 = _add_rect_sketch(self.doc, "PocketSk", 15, 10, 20, 20, z=20)
        r1["body"].addObject(sk2)
        self.doc.recompute()
        r2 = smart_extrude(self.doc, sk2, length_mm=10.0, mode="auto", reversed_dir=True)
        self.assertEqual(r2["resolved_mode"], "cut")
        # 40,000 - (20*20*10) = 36,000 mm^3
        self.assertAlmostEqual(r2["volume_mm3"], 36000.0, delta=15.0)

        # 3. Disjoint sketch far away -> auto-infers NEW BODY (no multi-solid error!)
        sk3 = _add_rect_sketch(self.doc, "DisjointSk", 120, 0, 20, 20, z=0)
        r3 = smart_extrude(self.doc, sk3, length_mm=15.0, mode="auto")
        self.assertEqual(r3["resolved_mode"], "new_body")
        self.assertNotEqual(r3["body"].Name, r1["body"].Name)
        self.assertAlmostEqual(r3["volume_mm3"], 6000.0, delta=10.0)

        # 4. Smart Revolve (offset rectangle revolved 360 deg around V_Axis -> hollow ring)
        sk4 = _add_rect_sketch(self.doc, "RevSk", 20, 0, 10, 15, z=0)
        r4 = smart_revolve(self.doc, sk4, angle_deg=360.0, axis_name="V_Axis", mode="new_body")
        # Expected volume = pi * (30^2 - 20^2) * 15 = pi * 500 * 15 = 23561.94 mm^3
        self.assertAlmostEqual(r4["volume_mm3"], math.pi * 500.0 * 15.0, delta=50.0)

    def test_02_direct_edit_delete_face_offset_face_and_split_body(self):
        box = Part.makeBox(80.0, 50.0, 15.0)
        hole = Part.makeCylinder(5.0, 25.0, FreeCAD.Vector(40.0, 25.0, -5.0))
        plate = box.cut(hole)
        obj = self.doc.addObject("Part::Feature", "ImportedPlate")
        obj.Shape = plate
        self.doc.recompute()

        # Find cylindrical hole face & top Z=15 planar face
        cyl_face = next(f"Face{i+1}" for i, f in enumerate(obj.Shape.Faces) if type(f.Surface).__name__ == "Cylinder")
        top_face = next(
            f"Face{i+1}"
            for i, f in enumerate(obj.Shape.Faces)
            if type(f.Surface).__name__ == "Plane" and abs(f.CenterOfMass.z - 15.0) < 0.05
        )

        # 1. Delete Face & Heal removes the through-hole completely -> restores 60,000 mm^3!
        del_res = direct_delete_face_heal(self.doc, obj, [cyl_face])
        self.assertLess(del_res["faces_after"], del_res["faces_before"])
        self.assertAlmostEqual(del_res["volume_after"], 60000.0, delta=5.0)

        # 2. Direct Offset Face: push top planar face +5 mm AND resize hole radius +2 mm (5 -> 7 mm)
        off_p = direct_offset_face(self.doc, del_res["object"], ["Face6" if len(del_res["object"].Shape.Faces) >= 6 else "Face1"], 5.0)
        self.assertGreater(off_p["volume_after"], 60000.0)

        off_h = direct_offset_face(self.doc, obj, [cyl_face], 2.0)
        # Larger hole (r=7) means smaller plate volume: 60000 - pi*49*15 = 57690.9
        self.assertAlmostEqual(off_h["volume_after"], 60000.0 - math.pi * 49.0 * 15.0, delta=15.0)

        # 3. Direct Split Body across X = 40 mm
        sp = direct_split_body(self.doc, del_res["object"], (40.0, 0.0, 0.0), (1.0, 0.0, 0.0))
        self.assertEqual(sp["count"], 2)
        self.assertAlmostEqual(sum(sp["volumes_mm3"]), 60000.0, delta=10.0)

    def test_03_3d_sketch_wire_and_structural_tube_sweep(self):
        pts = [
            [0.0, 0.0, 0.0],
            [120.0, 0.0, 0.0],
            [120.0, 80.0, 0.0],
            [120.0, 80.0, 90.0],
        ]
        w_res = create_3d_sketch_wire(self.doc, pts, corner_radius_mm=15.0, name="FramePath3D")
        self.assertGreater(w_res["length_mm"], 250.0)
        self.assertEqual(w_res["edge_count"], 5)  # 3 straight + 2 bend arcs

        # Round hollow tube OD=20 wall=2 vs solid rod OD=20
        tube = sweep_tube_frame(self.doc, w_res["object"], profile="round_tube", outer_mm=20.0, wall_mm=2.0)
        rod = sweep_tube_frame(self.doc, w_res["object"], profile="round_bar", outer_mm=20.0, wall_mm=0.0)
        self.assertTrue(tube["hollow"])
        self.assertGreater(tube["volume_mm3"], 10000.0)
        self.assertLess(tube["volume_mm3"], 0.5 * rod["volume_mm3"])

        # Smooth 3D B-Spline + Square Hollow Tube
        bs_res = create_3d_sketch_wire(self.doc, pts, smooth_bspline=True, name="CableBSpline")
        shs = sweep_tube_frame(self.doc, bs_res["object"], profile="square_tube", outer_mm=18.0, wall_mm=2.0)
        self.assertGreater(shs["volume_mm3"], 10000.0)

    def test_04_cosmetic_and_physical_threads_plus_iso_fasteners(self):
        self.assertEqual(detect_spec_from_diameter(5.0), "M6")
        self.assertEqual(detect_spec_from_diameter(8.0), "M8")

        # Plate with M6 tap drill hole (D=5.0 mm -> R=2.5 mm)
        block = Part.makeBox(40, 40, 12).cut(Part.makeCylinder(2.5, 20, FreeCAD.Vector(20, 20, -4)))
        b_obj = self.doc.addObject("Part::Feature", "TappedBlock")
        b_obj.Shape = block
        self.doc.recompute()
        hole_face = next(f"Face{i+1}" for i, f in enumerate(b_obj.Shape.Faces) if type(f.Surface).__name__ == "Cylinder")

        c_res = apply_cosmetic_thread(self.doc, b_obj, hole_face, thread_spec="auto", thread_class="6H", physical_3d_print=False)
        self.assertEqual(c_res["spec"], "M6")
        self.assertIn("M6x1", c_res["callout"])
        self.assertTrue(b_obj.Threaded)
        self.assertEqual(b_obj.ThreadClass, "6H")

        # External M8 shaft -> Physical 3D-print helical thread!
        shaft = self.doc.addObject("Part::Feature", "M8Shaft")
        shaft.Shape = Part.makeCylinder(4.0, 15.0)
        self.doc.recompute()
        cyl_f = next(f"Face{i+1}" for i, f in enumerate(shaft.Shape.Faces) if type(f.Surface).__name__ == "Cylinder")
        p_res = apply_cosmetic_thread(self.doc, shaft, cyl_f, thread_spec="M8", thread_class="6g", physical_3d_print=True)
        self.assertTrue(p_res["physical"])
        self.assertLess(abs(p_res["created_object"].Shape.Volume), abs(shaft.Shape.Volume))

        # Built-in ISO/DIN/ANSI fasteners & 608 ball bearing
        for kind in ("iso4762_shcs", "iso4017_hex_bolt", "iso4032_hex_nut", "iso7089_washer", "iso2338_dowel", "bearing_608"):
            f_res = create_standard_fastener(self.doc, kind=kind, spec="M6", length_mm=20.0)
            self.assertGreater(f_res["volume_mm3"], 10.0)
            self.assertTrue(f_res["object"].Shape.isValid())

    def test_05_smart_mesh_to_cad_solid_wizard_and_section_sketch(self):
        # Write a binary STL cube (12 triangles, 36 duplicate vertices) -> must unify into 6 BREP faces + solid!
        cube = Part.makeBox(30.0, 20.0, 10.0)
        verts, tris = cube.tessellate(0.5)
        with tempfile.TemporaryDirectory() as tmp:
            stl_path = os.path.join(tmp, "scanned_block.stl")
            with open(stl_path, "wb") as fh:
                fh.write(b"Binary STL Test".ljust(80, b"\x00"))
                fh.write(struct.pack("<I", len(tris)))
                for i0, i1, i2 in tris:
                    v0, v1, v2 = verts[i0], verts[i1], verts[i2]
                    fh.write(struct.pack("<12fH", 0, 0, 0, v0.x, v0.y, v0.z, v1.x, v1.y, v1.z, v2.x, v2.y, v2.z, 0))

            res = convert_mesh_to_cad_solid(self.doc, stl_path, unify_coplanar=True)
            self.assertTrue(res["is_solid"])
            self.assertEqual(res["faces_after_unify"], 6)
            self.assertEqual(res["planar_regions"], 6)
            self.assertAlmostEqual(res["volume_mm3"], 6000.0, delta=5.0)

            sk_res = extract_cross_section_sketch(self.doc, res["object"], z_height_mm=5.0)
            self.assertGreaterEqual(sk_res["edge_count"], 4)

    def test_06_sheet_metal_flanges_kfactor_unfold_and_layered_dxf(self):
        ba = compute_bend_allowance(90.0, 1.5, 1.5, 0.38)
        self.assertAlmostEqual(ba, 0.5 * math.pi * (1.5 + 0.38 * 1.5), places=4)

        b_res = create_base_flange(self.doc, width_mm=120.0, length_mm=80.0, thickness_mm=1.5, material="Aluminum 5052-H32")
        sm = b_res["object"]
        add_edge_flange(self.doc, sm, side="+X", flange_len_mm=25.0, bend_angle_deg=90.0)
        add_edge_flange(self.doc, sm, side="-X", flange_len_mm=25.0, bend_angle_deg=90.0)

        with tempfile.TemporaryDirectory() as tmp:
            dxf_path = os.path.join(tmp, "bracket_flat_1to1.dxf")
            u_res = unfold_sheet_metal(self.doc, sm, export_dxf_path=dxf_path)
            self.assertEqual(u_res["bend_count"], 2)
            expected_flat_w = 120.0 + 2.0 * (ba + (25.0 - 3.0))
            self.assertAlmostEqual(u_res["flat_width_mm"], expected_flat_w, delta=0.2)
            self.assertTrue(os.path.isfile(dxf_path))
            txt = open(dxf_path, "r", encoding="utf-8").read()
            self.assertIn("CUT_OUTER", txt)
            self.assertIn("BEND_UP", txt)

    def test_07_surface_decal_planar_cylindrical_and_glb_embed(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "logo_badge.png")
            img = Image.new("RGBA", (128, 64), (20, 120, 220, 255))
            img.save(png_path)

            # 1. Planar decal on box top face
            box_obj = self.doc.addObject("Part::Feature", "Panel")
            box_obj.Shape = Part.makeBox(80.0, 50.0, 10.0)
            self.doc.recompute()
            top_f = next(
                f"Face{i+1}"
                for i, f in enumerate(box_obj.Shape.Faces)
                if type(f.Surface).__name__ == "Plane" and abs(f.CenterOfMass.z - 10.0) < 0.05
            )
            d1 = apply_surface_decal(self.doc, box_obj, top_f, png_path)
            self.assertEqual(d1["mapping"], "planar")
            self.assertEqual(box_obj.DecalImagePath, os.path.abspath(png_path))

            # 2. Cylindrical decal on bottle/tube face
            cyl_obj = self.doc.addObject("Part::Feature", "Canister")
            cyl_obj.Shape = Part.makeCylinder(25.0, 80.0)
            self.doc.recompute()
            cyl_f = next(f"Face{i+1}" for i, f in enumerate(cyl_obj.Shape.Faces) if type(f.Surface).__name__ == "Cylinder")
            d2 = apply_surface_decal(self.doc, cyl_obj, cyl_f, png_path)
            self.assertEqual(d2["mapping"], "cylindrical")
            self.assertGreater(d2["decal_object"].Shape.Area, 50.0)

            # 3. Cross-phase integration: Phase 17 GLB exporter must embed the decal texture automatically!
            from interop_modern.format_gltf_usdz import export_glb

            glb_path = os.path.join(tmp, "panel_with_decal.glb")
            g_info = export_glb([box_obj], glb_path)
            self.assertGreater(g_info["bytes"], 200)
            raw = open(glb_path, "rb").read()
            self.assertIn(b"image/png", raw)

    def test_08_dfm_draft_thickness_undercut_and_overhang_analyzer(self):
        from modern_cad.dfm_analyzer import analyze_solid_dfm, export_dfm_report_html

        # Realistic housing with deliberate DFM issues:
        # - Vertical 0 deg walls (low draft)
        # - Thin 0.7 mm web/fin (< 1.2 mm limit)
        # - Thick 10.0 mm solid boss (> 4.5 mm sink-mark limit)
        # - Elevated side snap-hook ledge at z=12..16 mm (undercut + 90 deg overhang!)
        outer = Part.makeBox(60.0, 40.0, 20.0)
        cavity = Part.makeBox(55.0, 35.0, 17.5, FreeCAD.Vector(2.5, 2.5, 2.5))
        shell = outer.cut(cavity)
        thin_fin = Part.makeBox(0.7, 24.0, 14.0, FreeCAD.Vector(20.0, 8.0, 2.5))
        thick_boss = Part.makeBox(12.0, 12.0, 15.0, FreeCAD.Vector(36.0, 14.0, 2.5))
        hook_ledge = Part.makeBox(8.0, 14.0, 4.0, FreeCAD.Vector(60.0, 13.0, 12.0))
        part_shape = shell.fuse([thin_fin, thick_boss, hook_ledge]).removeSplitter()

        obj = self.doc.addObject("Part::Feature", "MoldedHousing")
        obj.Shape = part_shape
        self.doc.recompute()

        rep = analyze_solid_dfm(
            obj,
            pull_direction=(0.0, 0.0, 1.0),
            min_draft_deg=2.0,
            min_wall_mm=1.2,
            max_wall_mm=4.5,
            max_overhang_deg=45.0,
        )
        self.assertGreaterEqual(rep.undercut_face_count, 1)
        self.assertGreaterEqual(rep.insufficient_draft_count, 4)
        self.assertGreaterEqual(rep.thin_wall_face_count, 2)
        self.assertGreaterEqual(rep.thick_wall_face_count, 1)
        self.assertGreaterEqual(rep.support_face_count, 1)
        self.assertAlmostEqual(rep.global_min_wall_mm, 0.7, delta=0.12)
        self.assertEqual(rep.molding_status, "FAIL")
        self.assertEqual(rep.print3d_status, "FAIL")
        self.assertLess(rep.overall_score_pct, 80)

        with tempfile.TemporaryDirectory() as tmp:
            html_path = os.path.join(tmp, "dfm_scorecard.html")
            export_dfm_report_html(rep, html_path)
            self.assertTrue(os.path.isfile(html_path))
            body = open(html_path, "r", encoding="utf-8").read()
            self.assertIn("DFM Manufacturability Scorecard", body)
            self.assertIn("Injection Molding: FAIL", body)

    def test_09_dfm_well_drafted_part_passes_all_processes(self):
        from modern_cad.dfm_analyzer import analyze_solid_dfm

        # Real hollow positively-drafted injection-molded cup:
        # Outer wall narrows upward (R_bot=28 -> R_top=25, H=20 => +8.5 deg positive draft along +Z!)
        # Inner cavity opens upward (R_bot=20 -> R_top=22.5, z=2.5..20 => +8.1 deg positive draft along +Z!)
        # Wall thickness ~2.5-3.0 mm everywhere -> PASS for Injection Molding, CNC, and 3D Print!
        outer_c = Part.makeCone(28.0, 25.0, 20.0)
        inner_c = Part.makeCone(20.0, 22.5, 18.0, FreeCAD.Vector(0.0, 0.0, 2.5))
        cup = outer_c.cut(inner_c)
        obj = self.doc.addObject("Part::Feature", "DraftedCup")
        obj.Shape = cup
        self.doc.recompute()

        rep = analyze_solid_dfm(
            obj,
            pull_direction=(0.0, 0.0, 1.0),
            min_draft_deg=2.0,
            min_wall_mm=1.2,
            max_wall_mm=7.5,
            max_overhang_deg=45.0,
        )
        self.assertEqual(rep.undercut_face_count, 0)
        self.assertEqual(rep.insufficient_draft_count, 0)
        self.assertEqual(rep.thin_wall_face_count, 0)
        self.assertEqual(rep.support_face_count, 0)
        self.assertGreaterEqual(rep.positive_draft_count, 2)
        self.assertEqual(rep.molding_status, "PASS")
        self.assertEqual(rep.cnc_status, "PASS")
        self.assertEqual(rep.print3d_status, "PASS")
        self.assertEqual(rep.overall_score_pct, 100)

    def test_10_weldment_frame_miters_gussets_baseplates_and_nesting(self):
        from modern_cad.weldments import build_weldment_frame, export_cutlist_csv, export_cutlist_html

        grp, rep = build_weldment_frame(
            self.doc,
            profile_id="SHS_40x40x3",
            trim_mode="auto",
            add_gussets=True,
            add_end_caps=True,
            stock_bar_mm=6000.0,
            saw_kerf_mm=3.0,
            frame_name="WorkbenchSHS",
            preset="workbench",
            length_mm=1400.0,
            width_mm=750.0,
            height_mm=820.0,
            add_mid_braces=True,
        )
        self.assertIsNotNone(grp)
        # Workbench with mid braces: 4 top rails + 4 legs + 3 lower stretchers + 2 mid braces = 13 members
        self.assertEqual(rep.member_count, 13)
        self.assertGreaterEqual(rep.gusset_count, 4)
        # 4 open leg bottoms at Z=0 receive bolted floor baseplates
        self.assertEqual(rep.endcap_count, 4)
        self.assertGreater(rep.total_steel_mass_kg, 20.0)
        # Top perimeter rails must have 45 deg bisector miters on both ends
        mitered = [m for m in rep.members if m.start_cut_deg == 45.0 and m.end_cut_deg == 45.0]
        self.assertEqual(len(mitered), 4)
        # FFD stock-bar nesting packs all cuts into valid 6000 mm bars with positive utilization
        self.assertGreaterEqual(rep.bars_required, 2)
        self.assertGreater(rep.overall_utilization_pct, 65.0)
        for bar in rep.stock_bars:
            self.assertLessEqual(bar.used_length_mm, bar.stock_length_mm + 0.1)
        # Every generated solid inside the group must have positive volume
        self.assertEqual(len(grp.Group), rep.member_count + rep.gusset_count + rep.endcap_count)
        for child in grp.Group:
            self.assertGreater(child.Shape.Volume, 100.0)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "cutlist.csv")
            html_path = os.path.join(tmp, "cutlist.html")
            export_cutlist_csv(rep, csv_path)
            export_cutlist_html(rep, html_path)
            self.assertTrue(os.path.isfile(csv_path))
            self.assertTrue(os.path.isfile(html_path))
            self.assertIn("SHS 40×40×3", open(csv_path, "r", encoding="utf-8").read())
            html_body = open(html_path, "r", encoding="utf-8").read()
            self.assertIn("<svg", html_body)
            self.assertIn("45° / 45°", html_body)

    def test_11_weldment_tslot_extrusion_and_custom_wire_cutlist(self):
        from modern_cad.weldments import build_weldment_frame, extract_segments_from_objects

        # Build a custom L-bracket wireframe from edges and frame it in T-Slot 4040 aluminum!
        wire_obj = self.doc.addObject("Part::Feature", "CustomWire")
        wire_obj.Shape = Part.makePolygon([
            FreeCAD.Vector(0, 0, 0),
            FreeCAD.Vector(600, 0, 0),
            FreeCAD.Vector(600, 450, 0),
            FreeCAD.Vector(600, 450, 400),
        ])
        self.doc.recompute()

        segs = extract_segments_from_objects([wire_obj])
        self.assertEqual(len(segs), 3)

        grp, rep = build_weldment_frame(
            self.doc,
            segments=segs,
            profile_id="TSLOT_4040",
            trim_mode="miter",
            add_gussets=True,
            add_end_caps=True,
            frame_name="RoboticsTSlot4040",
        )
        self.assertEqual(rep.member_count, 3)
        self.assertEqual(rep.stock_bar_mm, 3000.0)
        self.assertEqual(rep.bars_required, 1)
        self.assertIn("Aluminum", rep.material)
        self.assertGreaterEqual(rep.gusset_count, 2)
        self.assertEqual(rep.endcap_count, 2)
        # Verify real T-slot cross-section geometry has many faces (T-channels + central bore)
        first_member = grp.Group[0]
        self.assertGreater(len(first_member.Shape.Faces), 20)

    def test_12_vdi2230_bolted_joint_torque_preload_and_safety_factors(self):
        from modern_cad.bolted_connection import evaluate_bolted_joint_vdi2230

        ok = evaluate_bolted_joint_vdi2230(
            spec="M8",
            bolt_count=8,
            grade="8.8",
            head_type="iso4762_shcs",
            thread_engagement_mm=12.0,
            axial_load_kn=10.0,
            shear_load_kn=4.0,
        )
        self.assertAlmostEqual(ok.stress_area_mm2, 36.61, delta=0.2)
        self.assertGreaterEqual(ok.preload_per_bolt_kn, 13.0)
        self.assertLessEqual(ok.preload_per_bolt_kn, 17.0)
        self.assertGreaterEqual(ok.tightening_torque_nm, 21.0)
        self.assertLessEqual(ok.tightening_torque_nm, 27.0)
        self.assertEqual(ok.status, "PASS")
        self.assertGreater(ok.sf_yield, 1.15)
        self.assertGreater(ok.sf_clamp, 1.5)
        self.assertGreater(ok.sf_slip, 1.5)

        fail = evaluate_bolted_joint_vdi2230(
            spec="M8",
            bolt_count=8,
            grade="8.8",
            head_type="iso4762_shcs",
            thread_engagement_mm=12.0,
            axial_load_kn=400.0,
            shear_load_kn=4.0,
        )
        self.assertEqual(fail.status, "FAIL")
        self.assertLess(fail.sf_clamp, 1.0)

    def test_13_bolted_connection_flange_counterbore_blind_tap_hole_series(self):
        from modern_cad.bolted_connection import build_bolted_connection

        grp, rep = build_bolted_connection(
            self.doc,
            preset="flange_blind_tapped",
            spec="M8",
            grade="10.9",
            head_type="iso4762_shcs",
            head_recess="counterbore",
            termination="blind_tapped",
            bolt_count=8,
            pcd_mm=110.0,
            section_cutaway=True,
        )
        self.assertIsNotNone(grp)
        self.assertEqual(len(rep.layers), 2)
        self.assertIn(rep.bolt_length_mm, (25.0, 30.0))
        self.assertIsNotNone(rep.vdi_check)
        self.assertEqual(rep.vdi_check.status, "PASS")

        plates = [o for o in grp.Group if "_Plate_" in o.Name]
        bolts = [o for o in grp.Group if "_Bolt_" in o.Name]
        washers = [o for o in grp.Group if "_TopWasher_" in o.Name]
        cos_threads = [o for o in grp.Group if "_CosmeticThreads" in o.Name]

        self.assertEqual(len(plates), 2)
        self.assertEqual(len(bolts), 8)
        self.assertEqual(len(washers), 8)
        self.assertEqual(len(cos_threads), 1)
        for o in plates + bolts + washers:
            self.assertGreater(o.Shape.Volume, 10.0)

        tapped_plate = plates[-1]
        self.assertTrue(getattr(tapped_plate, "Threaded", False))
        self.assertIn("8X M8x1.25 6H", getattr(tapped_plate, "CosmeticThreadCallout", ""))

    def test_14_bolted_connection_selected_plates_through_nut_and_exports(self):
        from modern_cad.bolted_connection import (
            build_bolted_connection,
            export_bolted_joint_csv,
            export_bolted_joint_html,
        )

        bot_p = self.doc.addObject("Part::Feature", "LowerPlate")
        bot_p.Shape = Part.makeBox(160.0, 100.0, 12.0, FreeCAD.Vector(-80.0, -50.0, 0.0))
        top_p = self.doc.addObject("Part::Feature", "UpperPlate")
        top_p.Shape = Part.makeBox(160.0, 100.0, 12.0, FreeCAD.Vector(-80.0, -50.0, 12.0))
        self.doc.recompute()

        grp, rep = build_bolted_connection(
            self.doc,
            preset="selected_solids",
            solids=[top_p, bot_p],
            spec="M10",
            head_type="iso4017_hex_bolt",
            head_recess="flush",
            termination="through_nut",
            pattern_mode="rect_array",
            rect_nx=2,
            rect_ny=2,
            pitch_x_mm=100.0,
            pitch_y_mm=56.0,
            connection_name="LapJoint",
        )
        self.assertIsNotNone(grp)
        self.assertEqual(rep.bolt_count, 4)
        self.assertGreaterEqual(rep.bolt_length_mm, 35.0)
        self.assertEqual(len(rep.layers), 2)

        expected_vol = 160.0 * 100.0 * 12.0 - 4.0 * math.pi * (5.5 ** 2) * 12.0
        plates = [o for o in grp.Group if "_Plate_" in o.Name]
        self.assertEqual(len(plates), 2)
        for p in plates:
            self.assertAlmostEqual(p.Shape.Volume, expected_vol, delta=10.0)

        bolts = [o for o in grp.Group if "_Bolt_" in o.Name]
        top_w = [o for o in grp.Group if "_TopWasher_" in o.Name]
        bot_w = [o for o in grp.Group if "_BotWasher_" in o.Name]
        nuts = [o for o in grp.Group if "_HexNut_" in o.Name]
        self.assertEqual(len(bolts), 4)
        self.assertEqual(len(top_w), 4)
        self.assertEqual(len(bot_w), 4)
        self.assertEqual(len(nuts), 4)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "joint.csv")
            html_path = os.path.join(tmp, "joint.html")
            export_bolted_joint_csv(rep, csv_path)
            export_bolted_joint_html(rep, html_path)
            csv_txt = open(csv_path, "r", encoding="utf-8").read()
            html_txt = open(html_path, "r", encoding="utf-8").read()
            self.assertIn("ISO 4017", csv_txt)
            self.assertIn("VDI 2230", csv_txt)
            self.assertIn("<svg", html_txt)
            self.assertIn("VDI 2230", html_txt)
            self.assertIn("ISO 4017", html_txt)

    def test_15_iso6336_gear_stress_and_spur_helical_planetary_3d(self):
        from modern_cad.power_transmission import (
            build_power_transmission_drive,
            din6885_keyway_dims,
            evaluate_gear_pair_iso6336,
        )

        self.assertEqual(din6885_keyway_dims(12.0), (4.0, 1.8))
        self.assertEqual(din6885_keyway_dims(25.0), (8.0, 3.3))

        chk_ok = evaluate_gear_pair_iso6336(
            z1=18,
            z2=42,
            module_mm=2.0,
            face_width_mm=16.0,
            mat1_id="steel_16mncr5",
            mat2_id="steel_c45",
            power_kw=1.5,
            rpm_in=1450.0,
        )
        self.assertEqual(chk_ok.status, "PASS")
        self.assertGreater(chk_ok.sf_1, 1.4)
        self.assertGreater(chk_ok.sh, 1.1)
        self.assertGreater(chk_ok.contact_ratio_alpha, 1.4)

        chk_fail = evaluate_gear_pair_iso6336(
            z1=18,
            z2=42,
            module_mm=2.0,
            face_width_mm=12.0,
            mat1_id="pa12_nylon",
            mat2_id="pa12_nylon",
            power_kw=25.0,
            rpm_in=1450.0,
        )
        self.assertEqual(chk_fail.status, "FAIL")

        grp_spur, rep_spur = build_power_transmission_drive(
            self.doc,
            mode="spur_pair",
            z1=18,
            z2=42,
            module_mm=2.0,
            face_width_mm=15.0,
            bore1_mm=12.0,
            bore2_mm=16.0,
            drive_name="SpurStage",
        )
        self.assertEqual(len(grp_spur.Group), 2)
        self.assertEqual(len(rep_spur.parts), 2)
        for o in grp_spur.Group:
            self.assertTrue(o.Shape.isValid())
            self.assertGreater(o.Shape.Volume, 100.0)
        # Meshing involute spur pinion & wheel must have zero tooth clash
        clash_vol = grp_spur.Group[0].Shape.common(grp_spur.Group[1].Shape).Volume
        self.assertLess(clash_vol, 1.0, f"Unexpected spur mesh interference volume={clash_vol}")

        grp_hel, rep_hel = build_power_transmission_drive(
            self.doc,
            mode="helical_pair",
            z1=18,
            z2=36,
            module_mm=2.0,
            helix_angle_deg=18.0,
            face_width_mm=18.0,
            drive_name="HelicalStage",
        )
        self.assertEqual(len(grp_hel.Group), 2)
        self.assertGreater(rep_hel.gear_check.total_contact_ratio, 2.0)
        for o in grp_hel.Group:
            self.assertTrue(o.Shape.isValid())
            self.assertGreater(o.Shape.Volume, 100.0)

        grp_pl, rep_pl = build_power_transmission_drive(
            self.doc,
            mode="planetary_stage",
            z1=18,
            z2=18,
            module_mm=2.0,
            face_width_mm=14.0,
            planet_count=3,
            drive_name="PlanetaryStage",
        )
        # 1 Sun + 3 Planets + 1 Internal Ring + 1 Carrier = 6 objects
        self.assertEqual(len(grp_pl.Group), 6)
        for o in grp_pl.Group:
            self.assertTrue(o.Shape.isValid())
            self.assertGreater(o.Shape.Volume, 100.0)

    def test_16_synchronous_timing_pulley_and_wrapped_3d_belt_drive(self):
        from modern_cad.power_transmission import (
            build_power_transmission_drive,
            export_power_transmission_csv,
            export_power_transmission_html,
        )

        grp_belt, rep_belt = build_power_transmission_drive(
            self.doc,
            mode="timing_belt_drive",
            z1=20,
            z2=44,
            belt_profile="HTD_5M",
            belt_width_mm=15.0,
            nominal_center_mm=140.0,
            bore1_mm=8.0,
            bore2_mm=14.0,
            bore_type="d_flat",
            power_kw=0.75,
            rpm_in=1450.0,
            drive_name="HtdBeltDrive",
        )
        self.assertEqual(len(grp_belt.Group), 3)
        self.assertIsNotNone(rep_belt.belt_check)
        self.assertEqual(rep_belt.belt_check.status, "PASS")
        self.assertGreaterEqual(rep_belt.belt_check.teeth_in_mesh, 6)
        self.assertGreater(rep_belt.belt_check.belt_teeth, 50)
        for o in grp_belt.Group:
            self.assertTrue(o.Shape.isValid())
            self.assertGreater(o.Shape.Volume, 100.0)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "drive.csv")
            html_path = os.path.join(tmp, "drive.html")
            export_power_transmission_csv(rep_belt, csv_path)
            export_power_transmission_html(rep_belt, html_path)
            csv_txt = open(csv_path, "r", encoding="utf-8").read()
            html_txt = open(html_path, "r", encoding="utf-8").read()
            self.assertIn("HTD 5M", csv_txt)
            self.assertIn("<svg", html_txt)
            self.assertIn("HTD 5M", html_txt)




