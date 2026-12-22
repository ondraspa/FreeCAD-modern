# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

import FreeCAD as App
import Part
import Sketcher
from PySide import QtCore
from SketcherTests.GuiTestCase import FreeCADGui as Gui, SketcherGuiTestCase


class TestConstraintCommandsGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        Gui.activateWorkbench("SketcherWorkbench")
        self.params = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Sketcher")
        self.saved_params = {
            key: self.params.GetBool(key, True)
            for key in ("ContinuousConstraintMode", "ShowDialogOnDistanceConstraint")
        }
        self.params.SetBool("ContinuousConstraintMode", True)
        self.params.SetBool("ShowDialogOnDistanceConstraint", False)
        self.doc = App.newDocument("ConstraintCommands")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.sketch.addGeometry(
            Part.LineSegment(App.Vector(50, 45, 0), App.Vector(10, 15, 0)), False
        )
        self.doc.recompute()
        Gui.activeDocument().setEdit(self.sketch.Name)
        self.flush_gui(50)
        self.view = Gui.activeDocument().activeView()
        self.view.viewTop()
        self.flush_gui(50)
        self.view.fitAll()
        self.flush_gui(150)
        self.viewport = self.view.graphicsView().viewport()

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            for key, value in getattr(self, "saved_params", {}).items():
                self.params.SetBool(key, value)

    def select(self, *names):
        Gui.Selection.clearSelection()
        for name in names:
            Gui.Selection.addSelection(self.sketch, name)

    def assert_distance(self, axis, value, driving=True):
        self.assertEqual(self.sketch.ConstraintCount, 1)
        constraint = self.sketch.Constraints[0]
        self.assertEqual(constraint.Type, "Distance" + axis)
        self.assertAlmostEqual(constraint.Value, value, places=6)
        self.assertEqual(self.sketch.getDriving(0), driving)
        self.assertEqual(self.sketch.solve(), 0)
        self.assertEqual(Gui.Selection.getSelectionEx(), [])
        self.doc.undo()
        self.assertEqual(self.sketch.ConstraintCount, 0)
        self.doc.redo()
        self.assertEqual(self.sketch.ConstraintCount, 1)
        self.assertEqual(self.sketch.getDriving(0), driving)
        self.doc.undo()

    def click_world(self, point):
        pos = self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(point))
        self.move(self.viewport, pos)
        self.click(self.viewport, pos)

    def test_coordinate_distances_from_selection(self):
        for axis, value in (("X", 40), ("Y", 30)):
            for selection in (("Edge1",), ("Vertex1", "Vertex2")):
                with self.subTest(axis=axis, selection=selection):
                    self.select(*selection)
                    Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                    self.assert_distance(axis, value)

    def test_coordinate_distances_from_continuous_picking(self):
        for axis, value in (("X", 40), ("Y", 30)):
            for points in (
                (App.Vector(30, 30, 0),),
                (App.Vector(50, 45, 0), App.Vector(10, 15, 0)),
            ):
                with self.subTest(axis=axis, points=points):
                    Gui.Selection.clearSelection()
                    Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                    for point in points:
                        self.click_world(point)
                    self.assert_distance(axis, value)

    def test_reference_coordinate_distances(self):
        Gui.runCommand("Sketcher_ToggleDrivingConstraint")
        try:
            for axis, value in (("X", 40), ("Y", 30)):
                with self.subTest(axis=axis):
                    self.select("Edge1")
                    Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                    self.assert_distance(axis, value, driving=False)
        finally:
            Gui.runCommand("Sketcher_ToggleDrivingConstraint")

    def test_fixed_geometry_produces_reference_datum(self):
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        self.select("Edge1")
        Gui.runCommand("Sketcher_ConstrainDistanceX")
        self.assertEqual(self.sketch.ConstraintCount, 2)
        self.assertFalse(self.sketch.getDriving(1))
        self.assertEqual(self.sketch.solve(), 0)

    def test_single_vertex_coordinates(self):
        for axis, value in (("X", 50), ("Y", 45)):
            with self.subTest(axis=axis):
                self.select("Vertex1")
                Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                self.assert_distance(axis, value)

    def test_fixed_vertex_coordinates_are_reference(self):
        self.sketch.addConstraint(Sketcher.Constraint("Block", 0))
        for axis, value in (("X", 50), ("Y", 45)):
            with self.subTest(axis=axis):
                self.select("Vertex1")
                Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                self.assertEqual(self.sketch.ConstraintCount, 2)
                self.assertEqual(self.sketch.Constraints[1].Type, "Distance" + axis)
                self.assertAlmostEqual(self.sketch.Constraints[1].Value, value)
                self.assertFalse(self.sketch.getDriving(1))
                self.assertEqual(self.sketch.solve(), 0)
                self.doc.undo()
                self.assertEqual(self.sketch.ConstraintCount, 1)

    def test_coordinate_distances_to_axes(self):
        for axis, name, value in (("X", "V_Axis", 50), ("Y", "H_Axis", 45)):
            for selection in ((name, "Vertex1"), ("Vertex1", name)):
                with self.subTest(axis=axis, selection=selection):
                    self.select(*selection)
                    Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                    self.assert_distance(axis, value)

    def test_external_vertex_coordinates(self):
        source = self.doc.addObject("Part::Feature", "ExternalLine")
        source.Shape = Part.makeLine(App.Vector(-20, -25, 0), App.Vector(-10, -15, 0))
        self.doc.recompute()
        self.sketch.addExternal(source.Name, "Edge1")
        self.doc.recompute()
        self.assertEqual(self.sketch.getGeoVertexIndex(2)[0], -3)
        for axis, value in (("X", -20), ("Y", -25)):
            with self.subTest(axis=axis):
                self.select("Vertex3")
                Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                self.assert_distance(axis, value, driving=False)
                # One external point must not force a movable point's distance to be reference.
                for selection in (("Vertex3", "Vertex1"), ("Vertex1", "Vertex3")):
                    self.select(*selection)
                    Gui.runCommand("Sketcher_ConstrainDistance" + axis)
                    self.assert_distance(axis, 70, driving=True)

    def test_radial_dimensions(self):
        circle = Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 10)
        self.sketch.addGeometry(circle, False)
        self.sketch.addGeometry(Part.ArcOfCircle(circle, 0.2, 2.0), False)
        self.doc.recompute()
        for command in ("Radius", "Diameter", "Radiam"):
            for edge, kind, value in (
                (
                    "Edge2",
                    "Radius" if command == "Radius" else "Diameter",
                    10 if command == "Radius" else 20,
                ),
                (
                    "Edge3",
                    "Diameter" if command == "Diameter" else "Radius",
                    20 if command == "Diameter" else 10,
                ),
            ):
                for reference in (False, True):
                    with self.subTest(command=command, edge=edge, reference=reference):
                        if reference:
                            Gui.runCommand("Sketcher_ToggleDrivingConstraint")
                        try:
                            self.select(edge)
                            Gui.runCommand("Sketcher_Constrain" + command)
                            self.assertEqual(self.sketch.ConstraintCount, 1)
                            self.assertEqual(self.sketch.Constraints[0].Type, kind)
                            self.assertAlmostEqual(self.sketch.Constraints[0].Value, value)
                            self.assertEqual(self.sketch.getDriving(0), not reference)
                            self.assertEqual(self.sketch.solve(), 0)
                            self.doc.undo()
                            self.assertEqual(self.sketch.ConstraintCount, 0)
                            self.doc.redo()
                            self.assertEqual(self.sketch.Constraints[0].Type, kind)
                            self.doc.undo()
                        finally:
                            if reference:
                                Gui.runCommand("Sketcher_ToggleDrivingConstraint")

    def test_radial_dimensions_from_continuous_picking(self):
        self.sketch.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 10), False)
        self.doc.recompute()
        self.view.fitAll()
        self.flush_gui(150)
        for command in ("Radius", "Diameter", "Radiam"):
            with self.subTest(command=command):
                Gui.Selection.clearSelection()
                Gui.runCommand("Sketcher_Constrain" + command)
                # Pick away from the sketch axes so the circle is unambiguous.
                self.click_world(App.Vector(-8, 6, 0))
                self.assertEqual(self.sketch.ConstraintCount, 1)
                expected = "Radius" if command == "Radius" else "Diameter"
                self.assertEqual(self.sketch.Constraints[0].Type, expected)
                self.assertAlmostEqual(
                    self.sketch.Constraints[0].Value, 10 if command == "Radius" else 20
                )
                self.assertTrue(self.sketch.getDriving(0))
                self.assertEqual(self.sketch.solve(), 0)
                self.doc.undo()
                self.assertEqual(self.sketch.ConstraintCount, 0)

    def test_multiple_radial_dimensions(self):
        circle = Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 10)
        self.sketch.addGeometry(circle, False)
        self.sketch.addGeometry(Part.ArcOfCircle(circle, 0.2, 2.0), False)
        self.doc.recompute()
        for command in ("Radius", "Diameter", "Radiam"):
            for edges in (("Edge2", "Edge3"), ("Edge3", "Edge2")):
                for reference in (False, True):
                    with self.subTest(command=command, edges=edges, reference=reference):
                        if reference:
                            Gui.runCommand("Sketcher_ToggleDrivingConstraint")
                        try:
                            self.select(*edges)
                            Gui.runCommand("Sketcher_Constrain" + command)
                            expected = [
                                (
                                    "Diameter"
                                    if command == "Diameter"
                                    or (command == "Radiam" and edge == "Edge2")
                                    else "Radius"
                                )
                                for edge in edges
                            ]
                            if not reference:
                                expected = ["Equal", expected[0]]
                            self.assertEqual([c.Type for c in self.sketch.Constraints], expected)
                            self.assertEqual(self.sketch.solve(), 0)
                            for index in (range(2) if reference else (1,)):
                                self.assertEqual(self.sketch.getDriving(index), not reference)
                            self.doc.undo()
                            self.assertEqual(self.sketch.ConstraintCount, 0)
                        finally:
                            if reference:
                                Gui.runCommand("Sketcher_ToggleDrivingConstraint")

    def test_fixed_and_external_radial_dimensions(self):
        circle = Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 10)
        self.sketch.addGeometry(circle, False)
        self.sketch.addConstraint(Sketcher.Constraint("Block", 1))
        source = self.doc.addObject("Part::Feature", "ExternalCircle")
        source.Shape = circle.toShape()
        self.doc.recompute()
        self.sketch.addExternal(source.Name, "Edge1")
        self.doc.recompute()
        for command in ("Radius", "Diameter", "Radiam"):
            for edge in ("Edge2", "ExternalEdge1"):
                with self.subTest(command=command, edge=edge):
                    self.select(edge)
                    Gui.runCommand("Sketcher_Constrain" + command)
                    self.assertEqual(self.sketch.ConstraintCount, 2)
                    expected = "Radius" if command == "Radius" else "Diameter"
                    self.assertEqual(self.sketch.Constraints[1].Type, expected)
                    self.assertFalse(self.sketch.getDriving(1))
                    self.assertEqual(self.sketch.solve(), 0)
                    self.doc.undo()
                    self.assertEqual(self.sketch.ConstraintCount, 1)

    def test_radial_dimensions_on_bspline_weights(self):
        spline = Part.BSplineCurve()
        spline.interpolate([App.Vector(0, 0, 0), App.Vector(10, 20, 0), App.Vector(30, 0, 0)])
        self.sketch.addGeometry(spline, False)
        self.sketch.exposeInternalGeometry(1)
        self.doc.recompute()
        pole = next(
            index for index, geo in enumerate(self.sketch.Geometry) if isinstance(geo, Part.Circle)
        )
        # Exposing a non-rational spline fixes its first weight automatically.
        weight = next(
            index
            for index, constraint in enumerate(self.sketch.Constraints)
            if constraint.Type == "Weight" and constraint.First == pole
        )
        self.sketch.delConstraint(weight)
        count = self.sketch.ConstraintCount
        for command in ("Radius", "Radiam"):
            with self.subTest(command=command):
                self.select("Edge" + str(pole + 1))
                Gui.runCommand("Sketcher_Constrain" + command)
                self.assertEqual(self.sketch.ConstraintCount, count + 1)
                self.assertEqual(self.sketch.Constraints[-1].Type, "Weight")
                self.assertTrue(self.sketch.getDriving(count))
                self.assertEqual(self.sketch.solve(), 0)
                self.doc.undo()
                self.assertEqual(self.sketch.ConstraintCount, count)

    def test_disabled_continuous_mode_releases_previous_handler(self):
        notifications = App.ParamGet("User parameter:BaseApp/Preferences/NotificationArea")
        saved = notifications.GetBool("NonIntrusiveNotificationsEnabled", True)
        notifications.SetBool("NonIntrusiveNotificationsEnabled", True)
        try:
            for name in ("DistanceX", "Perpendicular", "Tangent", "Equal", "Symmetric"):
                with self.subTest(command=name):
                    self.params.SetBool("ContinuousConstraintMode", True)
                    Gui.Selection.clearSelection()
                    Gui.runCommand("Sketcher_ConstrainDistanceX")
                    self.params.SetBool("ContinuousConstraintMode", False)
                    Gui.runCommand("Sketcher_Constrain" + name)
                    self.flush_gui()
                    self.assertEqual(self.sketch.ConstraintCount, 0)
                    self.assertEqual(self.viewport.cursor().shape(), QtCore.Qt.ArrowCursor)
        finally:
            notifications.SetBool("NonIntrusiveNotificationsEnabled", saved)

    def test_switching_continuous_commands_preserves_sketch(self):
        for name in (
            "Horizontal",
            "Vertical",
            "HorVer",
            "Lock",
            "Block",
            "Coincident",
            "PointOnObject",
            "Distance",
            "DistanceX",
            "DistanceY",
            "Parallel",
            "Perpendicular",
            "Tangent",
            "Radius",
            "Diameter",
            "Radiam",
            "Angle",
            "Equal",
            "Symmetric",
        ):
            with self.subTest(command=name):
                Gui.Selection.clearSelection()
                Gui.runCommand("Sketcher_Constrain" + name)
                self.flush_gui()
                self.assertEqual(self.sketch.ConstraintCount, 0)
                self.assertIsNotNone(Gui.activeDocument().getInEdit())
                self.assertEqual(self.viewport.cursor().shape(), QtCore.Qt.BitmapCursor)

    def test_edit_datum_dialog_resets_hidden_decimals_and_validates(self):
        from PySide import QtWidgets
        from PySide6.QtTest import QTest

        saved_locale = QtCore.QLocale()
        QtCore.QLocale.setDefault(QtCore.QLocale("en_US"))
        self.params.SetBool("ShowDialogOnDistanceConstraint", True)

        try:
            # Replace line with non-round length 47.382914 mm
            self.sketch.delGeometry(0)
            self.sketch.addGeometry(
                Part.LineSegment(App.Vector(0, 0, 0), App.Vector(47.382914, 0, 0)), False
            )
            self.doc.recompute()

            def run_with_dialog(trigger_fn, drive_fn):
                observed = {}
                poll = QtCore.QTimer()
                poll.setInterval(25)
                safety = QtCore.QTimer()
                safety.setSingleShot(True)

                def on_timeout():
                    poll.stop()
                    for w in QtWidgets.QApplication.topLevelWidgets():
                        if w.objectName() == "FloatingDatumDialog" and w.isVisible():
                            observed["safety_closed"] = True
                            w.reject()

                def on_poll():
                    for w in QtWidgets.QApplication.topLevelWidgets():
                        if w.objectName() == "FloatingDatumDialog" and w.isVisible():
                            poll.stop()
                            sb = w.findChild(QtWidgets.QAbstractSpinBox)
                            le = sb.findChild(QtWidgets.QLineEdit) if sb else None
                            # Let deferred post-show selectNumber() singleShot(0) complete
                            QtWidgets.QApplication.processEvents()
                            observed["text"] = le.text() if le else ""
                            observed["selected"] = le.selectedText() if le else ""
                            drive_fn(w, sb, le, observed)
                            return

                poll.timeout.connect(on_poll)
                safety.timeout.connect(on_timeout)
                poll.start()
                safety.start(3000)
                trigger_fn()
                poll.stop()
                safety.stop()
                self.flush_gui(50)
                return observed

            # 1) Brand-new dimension atCursor=True: pressing Enter commits displayed 47.38 mm
            self.select("Edge1")
            obs = run_with_dialog(
                lambda: Gui.runCommand("Sketcher_ConstrainDistanceX"),
                lambda w, sb, le, out: QTest.keyClick(le, QtCore.Qt.Key_Return),
            )
            self.assertEqual(obs.get("text"), "47.38 mm")
            self.assertEqual(obs.get("selected"), "47.38")
            self.assertAlmostEqual(self.sketch.Constraints[0].Value, 47.38, places=6)

            tw = Gui.getMainWindow().findChild(QtWidgets.QListWidget, "listWidgetConstraints")
            self.assertIsNotNone(tw)

            def prepare_and_activate():
                self.flush_gui(50)
                self.assertGreater(tw.count(), 0)
                item = tw.item(0)
                tw.setCurrentItem(item)
                self.flush_gui(20)
                return lambda: tw.itemActivated.emit(item)

            # 2) Existing constraint with long decimals: atCursor=False selects only number and
            #    stepping Up resets hidden decimals (47.382914 -> 48.38, not 48.382914)
            self.sketch.setDatum(0, App.Units.Quantity("47.382914 mm"))
            self.doc.recompute()
            obs = run_with_dialog(
                prepare_and_activate(),
                lambda w, sb, le, out: (
                    QTest.keyClick(le, QtCore.Qt.Key_Up),
                    QTest.keyClick(le, QtCore.Qt.Key_Return),
                ),
            )
            self.assertEqual(obs.get("selected"), "47.38")
            self.assertAlmostEqual(self.sketch.Constraints[0].Value, 48.38, places=6)

            # 3) Explicitly typing more decimals preserves full typed precision (12.3456 mm)
            obs = run_with_dialog(
                prepare_and_activate(),
                lambda w, sb, le, out: (
                    QTest.keyClicks(le, "12.3456"),
                    QTest.keyClick(le, QtCore.Qt.Key_Return),
                ),
            )
            self.assertAlmostEqual(self.sketch.Constraints[0].Value, 12.3456, places=6)

            # 4) Renaming from the Name field without touching value preserves 12.3456 mm
            def rename_only(w, sb, le, out):
                name_btn = w.findChild(QtWidgets.QToolButton, "datumNameToggleBtn")
                name_btn.click()
                name_edit = w.findChild(QtWidgets.QLineEdit, "name")
                QTest.keyClicks(name_edit, "SlotWidth")
                QTest.keyClick(name_edit, QtCore.Qt.Key_Return)

            run_with_dialog(prepare_and_activate(), rename_only)
            self.assertEqual(self.sketch.Constraints[0].Name, "SlotWidth")
            self.assertAlmostEqual(self.sketch.Constraints[0].Value, 12.3456, places=6)

            # 5) Invalid comma decimal in en_US is rejected rather than silently accepting stale value
            self.sketch.setDatum(0, App.Units.Quantity("56.987654 mm"))
            self.doc.recompute()

            def enter_invalid_then_cancel(w, sb, le, out):
                le.setSelection(2, 3)
                QTest.keyClicks(le, ",25")
                QTest.keyClick(le, QtCore.Qt.Key_Return)
                out["still_visible_after_invalid_return"] = w.isVisible()
                if w.isVisible():
                    w.reject()

            obs = run_with_dialog(prepare_and_activate(), enter_invalid_then_cancel)
            self.assertTrue(obs.get("still_visible_after_invalid_return"))
            self.assertAlmostEqual(self.sketch.Constraints[0].Value, 56.987654, places=6)
        finally:
            QtCore.QLocale.setDefault(saved_locale)

