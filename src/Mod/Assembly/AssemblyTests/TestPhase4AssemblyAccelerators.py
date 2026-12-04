# SPDX-License-Identifier: LGPL-2.1-or-later

################################################################################
#                                                                              #
#   Copyright (c) 2026 FreeCAD Contributors                                    #
#                                                                              #
#   This file is part of FreeCAD.                                              #
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation; either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see <https://www.gnu.org/licenses/>.   #
#                                                                              #
################################################################################

"""Unit tests for Phase 4 Assembly Accelerators: Fastened, Flip Z, Rotate 90°, Triad, Replicate."""

import unittest

import FreeCAD as App
import Part

import CommandCreateSmartMate
import CommandReplicate
import JointObject


def _find_planar_face_at_z(obj, target_z, tol=1e-3):
    for idx, face in enumerate(obj.Shape.Faces, start=1):
        surf = getattr(face, "Surface", None)
        if isinstance(surf, Part.Plane) and abs(face.CenterOfGravity.z - target_z) < tol:
            if abs(abs(surf.Axis.z) - 1.0) < 1e-3:
                return f"Face{idx}"
    return ""


def _find_cylinder_face_at_xy(obj, x, y, radius, tol=0.2):
    for idx, face in enumerate(obj.Shape.Faces, start=1):
        surf = getattr(face, "Surface", None)
        if not isinstance(surf, Part.Cylinder):
            continue
        if abs(surf.Radius - radius) > 0.05:
            continue
        if abs(surf.Center.x - x) < tol and abs(surf.Center.y - y) < tol:
            return f"Face{idx}"
    return ""


def _find_circle_edge_at_xyz(obj, x, y, z, radius, tol=0.2):
    for idx, edge in enumerate(obj.Shape.Edges, start=1):
        circ = getattr(edge, "Curve", None)
        if not isinstance(circ, Part.Circle):
            continue
        if abs(circ.Radius - radius) > 0.05:
            continue
        loc = circ.Location
        if abs(loc.x - x) < tol and abs(loc.y - y) < tol and abs(loc.z - z) < tol:
            return f"Edge{idx}"
    return ""


class TestPhase4AssemblyAccelerators(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("AssemblyPhase4Test")
        self.doc.UndoMode = 1
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.joint_group = self.assembly.newObject("Assembly::JointGroup", "Joints")
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _ground_part(self, obj):
        ground = self.joint_group.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, obj)
        if App.GuiUp and ground.ViewObject:
            JointObject.ViewProviderGroundedJoint(ground.ViewObject)
        self.doc.recompute()
        return ground

    def _make_4hole_plate(self, name="FlangePlate"):
        """80x60x10 plate with four R=4 holes at corners + one mismatched R=7 center bore."""
        base = Part.makeBox(80.0, 60.0, 10.0)
        holes = [
            (15.0, 15.0, 4.0),
            (65.0, 15.0, 4.0),
            (15.0, 45.0, 4.0),
            (65.0, 45.0, 4.0),
            (40.0, 30.0, 7.0),  # mismatched radius
        ]
        shape = base
        for hx, hy, hr in holes:
            cyl = Part.makeCylinder(hr, 14.0, App.Vector(hx, hy, -2.0), App.Vector(0, 0, 1))
            shape = shape.cut(cyl)

        plate = self.assembly.newObject("Part::Feature", name)
        plate.Shape = shape
        self.doc.recompute()
        return plate

    def _make_bolt_master(self, name="BoltMaster"):
        """Simple fastener solid: R=4 shank from z=-10..0, R=6.5 head from z=0..5."""
        shank = Part.makeCylinder(4.0, 10.0, App.Vector(0, 0, -10.0), App.Vector(0, 0, 1))
        head = Part.makeCylinder(6.5, 5.0, App.Vector(0, 0, 0.0), App.Vector(0, 0, 1))
        bolt = self.doc.addObject("Part::Feature", name)
        bolt.Shape = shank.fuse(head).removeSplitter()
        self.doc.recompute()
        return bolt

    def test_fastened_preserves_geometric_defaults_and_locks_6dof(self):
        # Geometric defaults MUST remain Coincident / Concentric, with Fastened offered alongside
        d_pp, c_pp = CommandCreateSmartMate.infer_mate_modes("plane", "plane")
        self.assertEqual(d_pp, "Coincident")
        self.assertIn("Fastened", c_pp)

        d_cc, c_cc = CommandCreateSmartMate.infer_mate_modes("cylinder", "cylinder")
        self.assertEqual(d_cc, "Concentric")
        self.assertIn("Fastened", c_cc)

        self.assertEqual(
            CommandCreateSmartMate.mate_mode_to_joint_spec("Fastened"),
            ("Fixed", {}),
        )

        plate = self.assembly.newObject("Part::Box", "BasePlate")
        plate.Length = 40.0
        plate.Width = 40.0
        plate.Height = 10.0

        block = self.assembly.newObject("Part::Box", "TopBlock")
        block.Length = 20.0
        block.Width = 10.0
        block.Height = 8.0
        block.Placement = App.Placement(App.Vector(75.0, -30.0, 42.0), App.Rotation(35, 15, 20))
        self.doc.recompute()

        self._ground_part(plate)

        top_plate = _find_planar_face_at_z(plate, 10.0)
        bot_block = _find_planar_face_at_z(block, 42.0)  # not world-aligned after rotation -> search local
        # Use Face5 (z=0 in local Part::Box coordinates)
        bot_block = "Face5"
        self.assertTrue(top_plate)

        joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, [top_plate, top_plate]],
            [block, [bot_block, bot_block]],
            mode="Fastened",
            solve=True,
        )
        self.assertIsNotNone(joint)
        self.assertEqual(joint.JointType, "Fixed")
        self.assertEqual(joint.Label, "Fastened")

        # Block's bottom face center (local 10, 5, 0) must coincide with plate top center (20, 20, 10)
        block_bot_center_world = block.Placement.multVec(App.Vector(10.0, 5.0, 0.0))
        self.assertAlmostEqual(block_bot_center_world.x, 20.0, places=2)
        self.assertAlmostEqual(block_bot_center_world.y, 20.0, places=2)
        self.assertAlmostEqual(block_bot_center_world.z, 10.0, places=2)

    def test_flip_mate_z_and_rotate_mate_90(self):
        plate = self.assembly.newObject("Part::Box", "BasePlate")
        plate.Length = 40.0
        plate.Width = 40.0
        plate.Height = 10.0

        block = self.assembly.newObject("Part::Box", "AsymBlock")
        block.Length = 24.0
        block.Width = 8.0
        block.Height = 6.0
        block.Placement = App.Placement(App.Vector(50.0, 10.0, 20.0), App.Rotation())
        self.doc.recompute()

        self._ground_part(plate)

        joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, ["Face6", "Face6"]],
            [block, ["Face5", "Face5"]],
            mode="Fastened",
            solve=True,
        )
        self.assertIsNotNone(joint)

        # Record initial X and Z axes of block in world space
        x0 = block.Placement.Rotation.multVec(App.Vector(1, 0, 0))
        z0 = block.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        same0 = joint.Proxy.areJcsSameDir(joint)

        # Rotate +90° -> X axis must become orthogonal to x0 while Z stays parallel
        self.assertTrue(CommandCreateSmartMate.rotate_mate_90(joint, self.assembly, degrees=90.0))
        x1 = block.Placement.Rotation.multVec(App.Vector(1, 0, 0))
        z1 = block.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        self.assertAlmostEqual(abs(x0.dot(x1)), 0.0, places=3)
        self.assertAlmostEqual(z0.dot(z1), 1.0, places=3)

        # Rotate 3 more times (total 360°) -> returns to original x0
        for _ in range(3):
            CommandCreateSmartMate.rotate_mate_90(joint, self.assembly, degrees=90.0)
        x4 = block.Placement.Rotation.multVec(App.Vector(1, 0, 0))
        self.assertAlmostEqual(x0.dot(x4), 1.0, places=3)

        # Flip Z -> areJcsSameDir flips and block's world Z axis inverts
        self.assertTrue(CommandCreateSmartMate.flip_mate_z(joint, self.assembly))
        same_flipped = joint.Proxy.areJcsSameDir(joint)
        z_flipped = block.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        self.assertNotEqual(same0, same_flipped)
        self.assertAlmostEqual(z0.dot(z_flipped), -1.0, places=3)

    def test_compute_mate_connector_world_placement(self):
        plate = self._make_4hole_plate("TriadPlate")
        plate.Placement = App.Placement(App.Vector(10.0, 20.0, 5.0), App.Rotation())
        self.doc.recompute()

        top_face = _find_planar_face_at_z(plate, 15.0)
        self.assertTrue(top_face)
        plc_face = CommandCreateSmartMate.compute_mate_connector_world_placement(
            self.assembly, [plate, [top_face, top_face]]
        )
        self.assertIsNotNone(plc_face)
        self.assertAlmostEqual(plc_face.Base.z, 15.0, places=2)
        z_axis = plc_face.Rotation.multVec(App.Vector(0, 0, 1))
        self.assertAlmostEqual(abs(z_axis.z), 1.0, places=3)

        # Circular hole edge at local (15, 15, 10) -> world (25, 35, 15)
        hole_edge = _find_circle_edge_at_xyz(plate, 25.0, 35.0, 15.0, 4.0)
        self.assertTrue(hole_edge)
        plc_edge = CommandCreateSmartMate.compute_mate_connector_world_placement(
            self.assembly, [plate, [hole_edge, hole_edge]]
        )
        self.assertIsNotNone(plc_edge)
        self.assertAlmostEqual(plc_edge.Base.x, 25.0, places=2)
        self.assertAlmostEqual(plc_edge.Base.y, 35.0, places=2)
        self.assertAlmostEqual(plc_edge.Base.z, 15.0, places=2)

    def test_replicate_4hole_plate_fastened_and_single_undo(self):
        plate = self._make_4hole_plate("Plate4H")
        self._ground_part(plate)
        bolt_master = self._make_bolt_master("BoltMaster")

        seed_bolt = self.assembly.newObject("App::Link", "SeedBolt")
        seed_bolt.LinkedObject = bolt_master
        seed_bolt.Placement = App.Placement(App.Vector(15.0, 15.0, 30.0), App.Rotation())
        self.doc.recompute()

        # Mate SeedBolt into hole (15, 15) at z=10 using Fastened on circular hole edges
        hole1_edge = _find_circle_edge_at_xyz(plate, 15.0, 15.0, 10.0, 4.0)
        bolt_neck_edge = _find_circle_edge_at_xyz(seed_bolt, 15.0, 15.0, 30.0, 4.0)
        self.assertTrue(hole1_edge and bolt_neck_edge)

        seed_joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, [hole1_edge, hole1_edge]],
            [seed_bolt, [bolt_neck_edge, bolt_neck_edge]],
            mode="Fastened",
            solve=True,
        )
        self.assertIsNotNone(seed_joint)
        self.assertEqual(seed_joint.JointType, "Fixed")
        self.assertAlmostEqual(seed_bolt.Placement.Base.x, 15.0, places=2)
        self.assertAlmostEqual(seed_bolt.Placement.Base.y, 15.0, places=2)
        self.assertAlmostEqual(seed_bolt.Placement.Base.z, 10.0, places=2)

        top_face = _find_planar_face_at_z(plate, 10.0)
        self.assertTrue(top_face)

        # Discover matching holes on the top face -> must find 3 (skip seed + skip R=7 center hole)
        candidates = CommandReplicate.discover_matching_holes(
            self.assembly, seed_bolt, plate, target_sub=top_face
        )
        self.assertEqual(len(candidates), 3)
        discovered_xy = sorted((round(c.center_world.x, 1), round(c.center_world.y, 1)) for c in candidates)
        self.assertEqual(discovered_xy, [(15.0, 45.0), (65.0, 15.0), (65.0, 45.0)])

        # Replicate inside ONE single undoable transaction
        objs_before = len(self.doc.Objects)
        self.doc.openTransaction("Replicate Fastener")
        links, joints = CommandReplicate.replicate_fastener(
            self.assembly, seed_bolt, candidates, solve=True
        )
        self.doc.commitTransaction()

        self.assertEqual(len(links), 3)
        self.assertEqual(len(joints), 3)
        for link in links:
            self.assertEqual(link.TypeId, "App::Link")
            self.assertEqual(link.LinkedObject, bolt_master)
        for j in joints:
            self.assertEqual(j.JointType, "Fixed")

        # Verify all 4 bolts solved onto the exact 4 corner holes at z=10
        all_bolts = [seed_bolt] + links
        bolt_positions = sorted(
            (round(b.Placement.Base.x, 1), round(b.Placement.Base.y, 1), round(b.Placement.Base.z, 1))
            for b in all_bolts
        )
        self.assertEqual(
            bolt_positions,
            [
                (15.0, 15.0, 10.0),
                (15.0, 45.0, 10.0),
                (65.0, 15.0, 10.0),
                (65.0, 45.0, 10.0),
            ],
        )

        # Re-running discovery now must return 0 (all 4 holes already occupied!)
        remaining = CommandReplicate.discover_matching_holes(
            self.assembly, seed_bolt, plate, target_sub=top_face
        )
        self.assertEqual(len(remaining), 0)

        # Single-step Undo must cleanly remove all 3 links + 3 joints at once
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(len(self.doc.Objects), objs_before)

    def test_replicate_concentric_plus_coincident_whole_component(self):
        plate = self._make_4hole_plate("PlateTwoMate")
        self._ground_part(plate)
        bolt_master = self._make_bolt_master("BoltMaster2")

        seed_bolt = self.assembly.newObject("App::Link", "SeedBolt2")
        seed_bolt.LinkedObject = bolt_master
        seed_bolt.Placement = App.Placement(App.Vector(15.0, 15.0, 25.0), App.Rotation())
        self.doc.recompute()

        hole1_cyl = _find_cylinder_face_at_xy(plate, 15.0, 15.0, 4.0)
        bolt_shank_cyl = _find_cylinder_face_at_xy(seed_bolt, 15.0, 15.0, 4.0)
        plate_top = _find_planar_face_at_z(plate, 10.0)
        bolt_underhead = _find_planar_face_at_z(seed_bolt, 25.0)
        self.assertTrue(hole1_cyl and bolt_shank_cyl and plate_top and bolt_underhead)

        # Mate 1: Concentric (Cylindrical) on bore wall
        j_conc = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, [hole1_cyl, hole1_cyl]],
            [seed_bolt, [bolt_shank_cyl, bolt_shank_cyl]],
            mode="Concentric",
            solve=True,
        )
        # Mate 2: Coincident (Distance=0) seating under-head onto plate top face
        j_seat = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, [plate_top, plate_top]],
            [seed_bolt, [bolt_underhead, bolt_underhead]],
            mode="Coincident",
            solve=True,
        )
        self.assertIsNotNone(j_conc)
        self.assertIsNotNone(j_seat)
        self.assertAlmostEqual(seed_bolt.Placement.Base.x, 15.0, places=2)
        self.assertAlmostEqual(seed_bolt.Placement.Base.y, 15.0, places=2)
        self.assertAlmostEqual(seed_bolt.Placement.Base.z, 10.0, places=2)

        # Discover across WHOLE component (no target_sub) -> must still find the 3 other R=4 bores
        candidates = CommandReplicate.discover_matching_holes(
            self.assembly, seed_bolt, plate, target_sub="", match_all_on_component=True
        )
        self.assertEqual(len(candidates), 3)

        links, joints = CommandReplicate.replicate_fastener(
            self.assembly, seed_bolt, candidates, solve=True
        )
        self.assertEqual(len(links), 3)
        # Each replica receives BOTH primary Concentric + companion Coincident = 6 joints
        self.assertEqual(len(joints), 6)

        bolt_positions = sorted(
            (round(b.Placement.Base.x, 1), round(b.Placement.Base.y, 1), round(b.Placement.Base.z, 1))
            for b in ([seed_bolt] + links)
        )
        self.assertEqual(
            bolt_positions,
            [
                (15.0, 15.0, 10.0),
                (15.0, 45.0, 10.0),
                (65.0, 15.0, 10.0),
                (65.0, 45.0, 10.0),
            ],
        )

    def test_replicate_preserves_flip_rotate90_and_partial_selection(self):
        plate = self._make_4hole_plate("PlateFlipped")
        self._ground_part(plate)
        bolt_master = self._make_bolt_master("BoltMaster3")

        seed_bolt = self.assembly.newObject("App::Link", "SeedBolt3")
        seed_bolt.LinkedObject = bolt_master
        seed_bolt.Placement = App.Placement(App.Vector(15.0, 15.0, 25.0), App.Rotation())
        self.doc.recompute()

        hole1_edge = _find_circle_edge_at_xyz(plate, 15.0, 15.0, 10.0, 4.0)
        bolt_neck_edge = _find_circle_edge_at_xyz(seed_bolt, 15.0, 15.0, 25.0, 4.0)
        seed_joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [plate, [hole1_edge, hole1_edge]],
            [seed_bolt, [bolt_neck_edge, bolt_neck_edge]],
            mode="Fastened",
            solve=True,
        )
        # Apply both Flip Z and Rotate 90° to the seed fastener before replicating
        self.assertTrue(CommandCreateSmartMate.flip_mate_z(seed_joint, self.assembly))
        self.assertTrue(CommandCreateSmartMate.rotate_mate_90(seed_joint, self.assembly, 90.0))
        seed_z = seed_bolt.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        seed_x = seed_bolt.Placement.Rotation.multVec(App.Vector(1, 0, 0))

        top_face = _find_planar_face_at_z(plate, 10.0)
        candidates = CommandReplicate.discover_matching_holes(
            self.assembly, seed_bolt, plate, target_sub=top_face
        )
        self.assertEqual(len(candidates), 3)

        # Exclude the middle candidate (simulate unchecking 1 hole in the Replicate checklist)
        candidates[1].included = False

        links, joints = CommandReplicate.replicate_fastener(
            self.assembly, seed_bolt, candidates, solve=True
        )
        self.assertEqual(len(links), 2)
        self.assertEqual(len(joints), 2)

        # Every replicated fastener must match the seed's exact flipped Z and rotated X axes!
        for link in links:
            rep_z = link.Placement.Rotation.multVec(App.Vector(0, 0, 1))
            rep_x = link.Placement.Rotation.multVec(App.Vector(1, 0, 0))
            self.assertAlmostEqual(rep_z.dot(seed_z), 1.0, places=3)
            self.assertAlmostEqual(rep_x.dot(seed_x), 1.0, places=3)
            self.assertAlmostEqual(link.Placement.Base.z, 10.0, places=2)

