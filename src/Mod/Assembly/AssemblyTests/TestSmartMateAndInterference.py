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

"""Unit tests for SolidWorks-style Smart Mate, Interference Detection, and View Mates."""

import unittest

import FreeCAD as App
import Part

import CommandCreateSmartMate
import CommandInterference
import JointObject
import UtilsAssembly


class TestSmartMateAndInterference(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("AssemblySmartMateTest")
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

    def test_mate_inference_matrix(self):
        default, compat = CommandCreateSmartMate.infer_mate_modes("plane", "plane")
        self.assertEqual(default, "Coincident")
        self.assertIn("Parallel", compat)
        self.assertIn("Distance", compat)

        default, compat = CommandCreateSmartMate.infer_mate_modes("cylinder", "cylinder")
        self.assertEqual(default, "Concentric")
        self.assertIn("Tangent", compat)

        default, compat = CommandCreateSmartMate.infer_mate_modes("cylinder", "plane")
        self.assertEqual(default, "Tangent")
        self.assertIn("Distance", compat)

        default, compat = CommandCreateSmartMate.infer_mate_modes("point", "plane")
        self.assertEqual(default, "Coincident")
        self.assertEqual(compat, ["Coincident", "Fastened", "Distance"])

        jtype, props = CommandCreateSmartMate.mate_mode_to_joint_spec(
            "Concentric", lock_rotation=False
        )
        self.assertEqual(jtype, "Cylindrical")
        self.assertEqual(props, {})

        jtype_locked, _ = CommandCreateSmartMate.mate_mode_to_joint_spec(
            "Concentric", lock_rotation=True
        )
        self.assertEqual(jtype_locked, "Slider")

    def test_smart_mate_coincident_and_concentric_solve(self):
        base = self.assembly.newObject("Part::Cylinder", "BaseCyl")
        base.Radius = 10.0
        base.Height = 10.0

        pin = self.assembly.newObject("Part::Cylinder", "PinCyl")
        pin.Radius = 10.0
        pin.Height = 20.0
        pin.Placement = App.Placement(App.Vector(45.0, 30.0, 25.0), App.Rotation())
        self.doc.recompute()

        # Ground base component
        self._ground_part(base)

        # Find cylindrical side face on each cylinder
        def find_cyl_face(obj):
            for idx, face in enumerate(obj.Shape.Faces, start=1):
                if isinstance(face.Surface, Part.Cylinder):
                    return f"Face{idx}"
            return ""

        cyl1 = find_cyl_face(base)
        cyl2 = find_cyl_face(pin)
        self.assertTrue(cyl1 and cyl2)

        ref1 = [base, [cyl1, cyl1]]
        ref2 = [pin, [cyl2, cyl2]]
        self.assertEqual(CommandCreateSmartMate.classify_mate_entity(ref1), "cylinder")
        self.assertEqual(CommandCreateSmartMate.classify_mate_entity(ref2), "cylinder")

        joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            ref1,
            ref2,
            mode=None,  # auto-infer Concentric
            lock_rotation=True,
            solve=True,
        )
        self.assertIsNotNone(joint)
        self.assertEqual(joint.JointType, "Slider")
        self.assertEqual(joint.Label, "Concentric")

        # After Concentric solve, pin's axis X and Y must align with base's axis (0, 0)
        self.assertAlmostEqual(pin.Placement.Base.x, 0.0, places=3)
        self.assertAlmostEqual(pin.Placement.Base.y, 0.0, places=3)

    def test_interference_detection_ignores_flush_and_finds_overlap(self):
        box1 = self.assembly.newObject("Part::Box", "PlateA")
        box1.Length = 10.0
        box1.Width = 10.0
        box1.Height = 10.0

        box2 = self.assembly.newObject("Part::Box", "PlateB")
        box2.Length = 10.0
        box2.Width = 10.0
        box2.Height = 10.0
        # Flush contact on z = 10.0 (zero overlap volume)
        box2.Placement = App.Placement(App.Vector(0.0, 0.0, 10.0), App.Rotation())
        self.doc.recompute()

        clashes_flush = CommandInterference.compute_assembly_interferences(self.assembly)
        self.assertEqual(len(clashes_flush), 0)

        # Push PlateB 2 mm into PlateA -> 10 x 10 x 2 = 200 mm^3 clash
        box2.Placement = App.Placement(App.Vector(0.0, 0.0, 8.0), App.Rotation())
        self.doc.recompute()

        clashes = CommandInterference.compute_assembly_interferences(self.assembly)
        self.assertEqual(len(clashes), 1)
        self.assertAlmostEqual(clashes[0].volume_mm3, 200.0, places=2)

    def test_view_mates_lists_component_mates_and_missing_ref(self):
        b1 = self.assembly.newObject("Part::Box", "BoxA")
        b2 = self.assembly.newObject("Part::Box", "BoxB")
        b2.Placement = App.Placement(App.Vector(30.0, 0.0, 0.0), App.Rotation())
        self.doc.recompute()

        self._ground_part(b1)
        joint = CommandCreateSmartMate.create_smart_mate(
            self.assembly,
            [b1, ["Face6", "Face6"]],
            [b2, ["Face5", "Face5"]],
            mode="Coincident",
            solve=True,
        )
        self.assertIsNotNone(joint)

        mates_b2 = CommandInterference.collect_component_mates(self.assembly, b2)
        self.assertEqual(len(mates_b2), 1)
        self.assertEqual(mates_b2[0]["joint"], joint)
        self.assertFalse(mates_b2[0]["missing"])

        # Simulate a missing reference marker ("?Face99")
        self.assertTrue(
            CommandInterference._ref_has_missing_element([b2, ["?Face99", "?Face99"]])
        )
