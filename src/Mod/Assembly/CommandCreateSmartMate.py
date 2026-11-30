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

"""SolidWorks-style unified Smart Mate PropertyManager and Quick Mate floating popup."""

import FreeCAD as App
import Part

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets

import JointObject
import UtilsAssembly

translate = App.Qt.translate

SMART_MATE_MODES = [
    "Coincident",
    "Concentric",
    "Parallel",
    "Perpendicular",
    "Tangent",
    "Distance",
    "Angle",
]

MATE_MODE_ICONS = {
    "Coincident": "Assembly_CreateJointPlanar",
    "Concentric": "Assembly_CreateJointCylindrical",
    "Parallel": "Assembly_CreateJointParallel",
    "Perpendicular": "Assembly_CreateJointPerpendicular",
    "Tangent": "Assembly_CreateJointTangent",
    "Distance": "Assembly_CreateJointDistance",
    "Angle": "Assembly_CreateJointAngle",
}

_active_smart_mate_task = None
_quick_mate_observer = None


def classify_shape_element(shape):
    """Classify a Part TopoShape subelement (Face, Edge, Vertex) for Smart Mate inference."""
    if shape is None or shape.isNull():
        return "unknown"

    stype = shape.ShapeType
    if stype == "Face":
        surf = getattr(shape, "Surface", None)
        if surf is None:
            return "unknown"
        if isinstance(surf, Part.Plane):
            return "plane"
        if isinstance(surf, (Part.Cylinder, Part.Cone)):
            return "cylinder"
        if isinstance(surf, (Part.Sphere, Part.Toroid)):
            return "sphere"
        return "unknown"

    if stype == "Edge":
        curve = getattr(shape, "Curve", None)
        if curve is None:
            return "unknown"
        if isinstance(curve, Part.Circle):
            return "cylinder"
        if isinstance(curve, Part.Line):
            return "line"
        return "unknown"

    if stype == "Vertex":
        return "point"

    return "unknown"


def classify_mate_entity(ref):
    """Classify an Assembly joint reference ([moving_part, [sub, sub]]) into a mate entity kind."""
    if not ref or len(ref) < 2 or ref[0] is None:
        return "unknown"

    sel_obj = UtilsAssembly.getObject(ref)
    if sel_obj is None:
        return "unknown"

    if sel_obj.isDerivedFrom("App::Plane") or sel_obj.isDerivedFrom("Part::Plane"):
        return "plane"
    if sel_obj.isDerivedFrom("App::Line") or sel_obj.isDerivedFrom("Part::Line"):
        return "line"
    if sel_obj.isDerivedFrom("App::Point") or sel_obj.isDerivedFrom("Part::Point"):
        return "point"

    sub_list = ref[1]
    if not sub_list:
        return "unknown"
    elt_name = UtilsAssembly.getElementName(sub_list[0])
    if not elt_name:
        return "unknown"

    try:
        owner_shape = UtilsAssembly.getReferenceOwnerShape(ref)
        if owner_shape is not None and not owner_shape.isNull():
            sub_shape = UtilsAssembly.get_element(owner_shape, elt_name)
            return classify_shape_element(sub_shape)
    except Exception:
        pass

    return "unknown"


def infer_mate_modes(kind1, kind2):
    """Return (default_mode, compatible_modes) for a pair of entity kinds."""
    pair = tuple(sorted((kind1 or "unknown", kind2 or "unknown")))

    if pair == ("plane", "plane"):
        return ("Coincident", ["Coincident", "Parallel", "Perpendicular", "Distance", "Angle"])

    if pair == ("cylinder", "cylinder"):
        return (
            "Concentric",
            ["Concentric", "Tangent", "Parallel", "Perpendicular", "Distance", "Angle"],
        )

    if pair == ("cylinder", "plane"):
        return ("Tangent", ["Tangent", "Parallel", "Perpendicular", "Distance", "Angle"])

    if pair in {("cylinder", "line"), ("line", "line")}:
        return ("Concentric", ["Concentric", "Parallel", "Perpendicular", "Distance", "Angle"])

    if pair == ("line", "plane"):
        return ("Coincident", ["Coincident", "Parallel", "Perpendicular", "Distance", "Angle"])

    if pair == ("point", "point"):
        return ("Coincident", ["Coincident", "Distance"])

    if "point" in pair:
        return ("Coincident", ["Coincident", "Distance"])

    if "sphere" in pair:
        return ("Tangent", ["Tangent", "Concentric", "Distance"])

    return ("Coincident", ["Coincident", "Parallel", "Perpendicular", "Distance", "Angle"])


def mate_mode_to_joint_spec(mode, lock_rotation=False, distance=0.0, angle=0.0):
    """Translate a SolidWorks-style mate mode into native Assembly JointType and properties."""
    if mode == "Coincident":
        return ("Distance", {"Distance": 0.0})
    if mode == "Tangent":
        return ("Distance", {"Distance": 0.0})
    if mode == "Concentric":
        return ("Slider" if lock_rotation else "Cylindrical", {})
    if mode == "Parallel":
        return ("Parallel", {})
    if mode == "Perpendicular":
        return ("Perpendicular", {})
    if mode == "Distance":
        return ("Distance", {"Distance": float(distance)})
    if mode == "Angle":
        return ("Angle", {"Angle": float(angle)})
    return ("Distance", {"Distance": 0.0})


def _friendly_ref_label(ref):
    part = UtilsAssembly.getMovingPart(ref)
    part_label = part.Label if part else "?"
    elt = UtilsAssembly.getElementName(ref[1][0]) if ref and len(ref) > 1 and ref[1] else ""
    kind = classify_mate_entity(ref)
    kind_str = f" ({kind.capitalize()})" if kind != "unknown" else ""
    return f"{part_label} : {elt or 'Origin'}{kind_str}"


def create_smart_mate(
    assembly,
    ref1,
    ref2,
    mode=None,
    lock_rotation=False,
    distance=0.0,
    angle=0.0,
    flip=False,
    solve=True,
):
    """Create a native FreeCAD Assembly Joint from a SolidWorks-style Smart Mate specification.

    Callable headlessly without GUI for scripting and unit tests.
    """
    if assembly is None or not ref1 or not ref2:
        return None

    kind1 = classify_mate_entity(ref1)
    kind2 = classify_mate_entity(ref2)
    default_mode, compatible = infer_mate_modes(kind1, kind2)
    chosen_mode = mode if mode in compatible else default_mode

    joint_type, props = mate_mode_to_joint_spec(
        chosen_mode, lock_rotation=lock_rotation, distance=distance, angle=angle
    )
    type_index = JointObject.JointTypes.index(joint_type)

    joint_group = UtilsAssembly.getJointGroup(assembly)
    joint = joint_group.newObject("App::FeaturePython", chosen_mode)
    joint.Label = chosen_mode
    JointObject.Joint(joint, type_index)
    if App.GuiUp and joint.ViewObject:
        JointObject.ViewProviderJoint(joint.ViewObject)
        joint.Visibility = False

    for prop_name, prop_val in props.items():
        if hasattr(joint, prop_name):
            setattr(joint, prop_name, prop_val)

    # Bind connectors through native JointObject path (runs preSolve & updates JCS placements)
    joint.Proxy.setJointConnectors(joint, [ref1, ref2])

    if flip:
        joint.Proxy.flipOnePart(joint)

    if solve and assembly.Type == "Assembly":
        assembly.solve()

    return joint


def _extract_two_component_refs(assembly, selection):
    """Extract exactly 2 distinct-component refs from a Gui selection list, or None."""
    refs = []
    seen_parts = []
    for sel in selection:
        if not sel.SubElementNames:
            continue
        for sub_name in sel.SubElementNames:
            moving_part, new_sub = UtilsAssembly.getComponentReference(
                assembly, sel.Object, sub_name
            )
            if moving_part is None:
                return None
            if moving_part in seen_parts:
                return None
            seen_parts.append(moving_part)
            refs.append([moving_part, [new_sub, new_sub]])
            if len(refs) > 2:
                return None
    if len(refs) != 2:
        return None
    return refs


if App.GuiUp:

    class TaskAssemblySmartMate(QtCore.QObject):
        """SolidWorks-style continuous Mate PropertyManager."""

        def __init__(self, initial_refs=None, initial_mode=None):
            super().__init__()

            global _active_smart_mate_task
            _active_smart_mate_task = self

            self.assembly = UtilsAssembly.activeAssembly()
            if not self.assembly:
                self.assembly = UtilsAssembly.activePart()
                self.activeType = "Part"
            else:
                self.activeType = "Assembly"
                self.assembly.ensureIdentityPlacements()

            if not self.assembly:
                return

            self.doc = self.assembly.Document
            self.gui_doc = Gui.getDocument(self.doc)
            self.view = self.gui_doc.activeView() if self.gui_doc else None

            if self.activeType == "Assembly":
                self.assembly.ViewObject.MoveOnlyPreselected = True
                self.assembly.ViewObject.MoveInCommand = False

            self.refs = []
            self.current_mode = None
            self.compatible_modes = list(SMART_MATE_MODES)
            self.joint = None
            self.transaction_open = False
            self._updating_ui = False

            self._build_ui()

            UtilsAssembly.setJointsPickableState(self.doc, False)
            Gui.Selection.addSelectionGate(
                JointObject.MakeJointSelGate(self, self.assembly),
                Gui.Selection.ResolveMode.NoResolve,
            )
            Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)
            Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.GreedySelection)

            if initial_refs and len(initial_refs) == 2:
                self.refs = list(initial_refs)
                self._sync_from_refs(preferred_mode=initial_mode)
            else:
                self._load_initial_selection(preferred_mode=initial_mode)

        def _build_ui(self):
            self.form = QtWidgets.QWidget()
            self.form.setWindowTitle(translate("Assembly", "Mate"))
            root = QtWidgets.QVBoxLayout(self.form)
            root.setContentsMargins(6, 6, 6, 6)
            root.setSpacing(8)

            # 1. Mate Selections group
            sel_group = QtWidgets.QGroupBox(translate("Assembly", "Mate Selections"), self.form)
            sel_layout = QtWidgets.QVBoxLayout(sel_group)
            sel_layout.setSpacing(4)

            hint = QtWidgets.QLabel(
                translate(
                    "Assembly",
                    "Click two faces, edges, or vertices on separate components.",
                ),
                sel_group,
            )
            hint.setWordWrap(True)
            sel_layout.addWidget(hint)

            self.ref_list = QtWidgets.QListWidget(sel_group)
            self.ref_list.setMaximumHeight(68)
            sel_layout.addWidget(self.ref_list)

            sel_btn_row = QtWidgets.QHBoxLayout()
            self.clear_btn = QtWidgets.QPushButton(translate("Assembly", "Clear"), sel_group)
            self.clear_btn.clicked.connect(self.onClearSelection)
            sel_btn_row.addStretch(1)
            sel_btn_row.addWidget(self.clear_btn)
            sel_layout.addLayout(sel_btn_row)
            root.addWidget(sel_group)

            # 2. Standard Mates grid
            mates_group = QtWidgets.QGroupBox(translate("Assembly", "Standard Mates"), self.form)
            mates_grid = QtWidgets.QGridLayout(mates_group)
            mates_grid.setSpacing(4)

            self.mode_buttons = {}
            self.mode_button_group = QtWidgets.QButtonGroup(self.form)
            self.mode_button_group.setExclusive(True)

            for idx, mode in enumerate(SMART_MATE_MODES):
                btn = QtWidgets.QToolButton(mates_group)
                btn.setCheckable(True)
                btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                btn.setSizePolicy(
                    QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred
                )
                btn.setText(translate("Assembly", mode))
                icon_name = MATE_MODE_ICONS.get(mode, "Assembly_SmartMate")
                btn.setIcon(Gui.getIcon(icon_name))
                btn.setIconSize(QtCore.QSize(20, 20))
                btn.clicked.connect(lambda checked, m=mode: self.onModeClicked(m))
                self.mode_buttons[mode] = btn
                self.mode_button_group.addButton(btn)
                mates_grid.addWidget(btn, idx // 2, idx % 2)

            root.addWidget(mates_group)

            # 3. Options (Distance / Angle / Lock Rotation / Flip Alignment)
            opts_group = QtWidgets.QGroupBox(translate("Assembly", "Mate Options"), self.form)
            opts_form = QtWidgets.QFormLayout(opts_group)
            opts_form.setSpacing(6)

            self.distance_spin = QtWidgets.QDoubleSpinBox(opts_group)
            self.distance_spin.setRange(-1e6, 1e6)
            self.distance_spin.setDecimals(2)
            self.distance_spin.setSingleStep(1.0)
            self.distance_spin.setSuffix(" mm")
            self.distance_spin.valueChanged.connect(self.onDistanceChanged)
            self.distance_label = QtWidgets.QLabel(translate("Assembly", "Distance:"), opts_group)
            opts_form.addRow(self.distance_label, self.distance_spin)

            self.angle_spin = QtWidgets.QDoubleSpinBox(opts_group)
            self.angle_spin.setRange(-360.0, 360.0)
            self.angle_spin.setDecimals(2)
            self.angle_spin.setSingleStep(5.0)
            self.angle_spin.setSuffix(" °")
            self.angle_spin.valueChanged.connect(self.onAngleChanged)
            self.angle_label = QtWidgets.QLabel(translate("Assembly", "Angle:"), opts_group)
            opts_form.addRow(self.angle_label, self.angle_spin)

            self.lock_rot_check = QtWidgets.QCheckBox(
                translate("Assembly", "Lock rotation"), opts_group
            )
            self.lock_rot_check.toggled.connect(self.onLockRotationToggled)
            opts_form.addRow(self.lock_rot_check)

            self.flip_btn = QtWidgets.QPushButton(
                translate("Assembly", "Flip Mate Alignment"), opts_group
            )
            self.flip_btn.clicked.connect(self.onFlipClicked)
            opts_form.addRow(self.flip_btn)

            root.addWidget(opts_group)

            # 4. Continuous Add & Next button (SolidWorks green checkmark workflow)
            self.add_next_btn = QtWidgets.QPushButton(
                translate("Assembly", "Add Mate && Continue"), self.form
            )
            self.add_next_btn.setEnabled(False)
            self.add_next_btn.clicked.connect(self.onAddAndContinue)
            root.addWidget(self.add_next_btn)

            self.status_label = QtWidgets.QLabel("", self.form)
            self.status_label.setWordWrap(True)
            root.addWidget(self.status_label)
            root.addStretch(1)

            self._refresh_option_visibility()

        def _load_initial_selection(self, preferred_mode=None):
            sel = Gui.Selection.getSelectionEx("*", 0)
            if not sel:
                return
            refs = _extract_two_component_refs(self.assembly, sel)
            if refs:
                self.refs = refs
                self._sync_from_refs(preferred_mode=preferred_mode)

        def addSelection(self, doc_name, obj_name, sub_name, pnt):
            if not sub_name or doc_name != self.doc.Name:
                return
            obj = self.doc.getObject(obj_name)
            if obj is None:
                return
            moving_part, new_sub = UtilsAssembly.getComponentReference(
                self.assembly, obj, sub_name
            )
            if moving_part is None:
                return

            if len(self.refs) >= 2:
                # Replace second selection if user keeps picking
                if moving_part == UtilsAssembly.getMovingPart(self.refs[0]):
                    return
                self.refs[1] = [moving_part, [new_sub, new_sub]]
            elif len(self.refs) == 1:
                if moving_part == UtilsAssembly.getMovingPart(self.refs[0]):
                    self.status_label.setText(
                        translate("Assembly", "Pick a second entity on a different component.")
                    )
                    return
                self.refs.append([moving_part, [new_sub, new_sub]])
            else:
                self.refs.append([moving_part, [new_sub, new_sub]])

            self._sync_from_refs()

        def _refresh_ref_list(self):
            self.ref_list.clear()
            for ref in self.refs:
                self.ref_list.addItem(_friendly_ref_label(ref))

        def _refresh_option_visibility(self):
            is_dist = self.current_mode == "Distance"
            is_angle = self.current_mode == "Angle"
            is_conc = self.current_mode == "Concentric"
            has_pair = len(self.refs) == 2

            self.distance_label.setVisible(is_dist)
            self.distance_spin.setVisible(is_dist)
            self.angle_label.setVisible(is_angle)
            self.angle_spin.setVisible(is_angle)
            self.lock_rot_check.setVisible(is_conc)
            self.flip_btn.setEnabled(has_pair and self.joint is not None)
            self.add_next_btn.setEnabled(has_pair and self.joint is not None)

            for mode, btn in self.mode_buttons.items():
                btn.setEnabled(not has_pair or mode in self.compatible_modes)

        def _gui_doc(self):
            try:
                return Gui.getDocument(self.doc.Name) if self.doc else None
            except Exception:
                return None

        def _abort_pending_joint(self):
            if self.transaction_open:
                gdoc = self._gui_doc()
                if gdoc is not None:
                    gdoc.abortCommand()
                self.transaction_open = False
                self.joint = None
                if self.activeType == "Assembly":
                    try:
                        self.assembly.recompute(True)
                    except Exception:
                        pass

        def _sync_from_refs(self, preferred_mode=None):
            self._refresh_ref_list()
            if len(self.refs) < 2:
                self._abort_pending_joint()
                self.compatible_modes = list(SMART_MATE_MODES)
                self.status_label.setText(
                    translate("Assembly", "Select one more entity on another component.")
                    if len(self.refs) == 1
                    else ""
                )
                self._refresh_option_visibility()
                return

            kind1 = classify_mate_entity(self.refs[0])
            kind2 = classify_mate_entity(self.refs[1])
            default_mode, compatible = infer_mate_modes(kind1, kind2)
            self.compatible_modes = compatible
            if preferred_mode and preferred_mode in compatible:
                chosen = preferred_mode
            elif self.current_mode in compatible:
                chosen = self.current_mode
            else:
                chosen = default_mode

            self.current_mode = chosen
            self._updating_ui = True
            self.mode_buttons[chosen].setChecked(True)
            self._updating_ui = False

            self._create_or_update_preview_joint()
            self._refresh_option_visibility()

        def _create_or_update_preview_joint(self):
            if len(self.refs) != 2 or not self.current_mode:
                return

            self._abort_pending_joint()

            gdoc = self._gui_doc()
            if gdoc is None:
                return
            gdoc.openCommand(f"Smart Mate ({self.current_mode})")
            self.transaction_open = True

            self.joint = create_smart_mate(
                self.assembly,
                self.refs[0],
                self.refs[1],
                mode=self.current_mode,
                lock_rotation=self.lock_rot_check.isChecked(),
                distance=self.distance_spin.value(),
                angle=self.angle_spin.value(),
                flip=False,
                solve=True,
            )
            if self.joint is not None:
                self.joint.Visibility = True
                if self.current_mode == "Distance":
                    self._updating_ui = True
                    try:
                        cur_d = abs(UtilsAssembly.getJointDistance(self.joint))
                        self.distance_spin.setValue(round(cur_d, 2))
                        self.joint.Distance = self.distance_spin.value()
                    except Exception:
                        pass
                    self._updating_ui = False
                self.status_label.setText(
                    translate("Assembly", "Previewing %1 mate.").replace("%1", self.current_mode)
                )

        def onModeClicked(self, mode):
            if self._updating_ui or mode == self.current_mode:
                return
            self.current_mode = mode
            if len(self.refs) == 2:
                self._create_or_update_preview_joint()
            self._refresh_option_visibility()

        def onDistanceChanged(self, val):
            if self._updating_ui or self.joint is None or self.current_mode != "Distance":
                return
            self.joint.Distance = float(val)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onAngleChanged(self, val):
            if self._updating_ui or self.joint is None or self.current_mode != "Angle":
                return
            self.joint.Angle = float(val)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onLockRotationToggled(self, checked):
            if self._updating_ui or self.joint is None or self.current_mode != "Concentric":
                return
            target_type = "Slider" if checked else "Cylindrical"
            self.joint.Proxy.setJointType(self.joint, target_type)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onFlipClicked(self):
            if self.joint is None:
                return
            self.joint.Proxy.flipOnePart(self.joint)

        def onClearSelection(self):
            self._abort_pending_joint()
            self.refs.clear()
            self.current_mode = None
            Gui.Selection.clearSelection()
            self._refresh_ref_list()
            self._refresh_option_visibility()

        def _commit_pending_joint(self):
            if not self.transaction_open or self.joint is None:
                return False
            self.joint.Visibility = False
            if self.activeType == "Assembly":
                self.assembly.recompute(True)
            else:
                self.doc.removeObject(self.joint.Name)
            gdoc = self._gui_doc()
            if gdoc is not None:
                gdoc.commitCommand()
            self.transaction_open = False
            self.joint = None
            return True

        def onAddAndContinue(self):
            mode_added = self.current_mode or "Mate"
            if self._commit_pending_joint():
                self.refs.clear()
                self.current_mode = None
                Gui.Selection.clearSelection()
                self._refresh_ref_list()
                self._refresh_option_visibility()
                self.status_label.setText(
                    translate("Assembly", "Added %1 mate. Pick next pair.").replace(
                        "%1", mode_added
                    )
                )

        def accept(self):
            if self.transaction_open and self.joint is not None:
                self._commit_pending_joint()
            self.deactivate()
            return True

        def reject(self):
            self._abort_pending_joint()
            self.deactivate()
            return True

        def deactivate(self):
            global _active_smart_mate_task
            _active_smart_mate_task = None
            if self.activeType == "Assembly" and self.assembly:
                self.assembly.clearUndo()
                self.assembly.ViewObject.MoveOnlyPreselected = False
                self.assembly.ViewObject.MoveInCommand = True
            Gui.Selection.removeSelectionGate()
            Gui.Selection.removeObserver(self)
            Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
            Gui.Selection.clearSelection()
            UtilsAssembly.setJointsPickableState(self.doc, True)
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    class QuickMatePopup(QtWidgets.QFrame):
        """Floating SolidWorks-style Quick Mate pill toolbar shown when 2 component entities are selected."""

        def __init__(self, parent=None):
            super().__init__(
                parent,
                QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint,
            )
            self.setObjectName("AssemblyQuickMatePopup")
            self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
            self.setStyleSheet(
                "QFrame#AssemblyQuickMatePopup {"
                "  background-color: palette(window);"
                "  border: 1px solid palette(mid);"
                "  border-radius: 6px;"
                "}"
                "QToolButton[defaultMate='true'] {"
                "  border: 1px solid #3b82f6;"
                "  background-color: rgba(59, 130, 246, 0.22);"
                "  border-radius: 4px;"
                "}"
            )
            self._layout = QtWidgets.QHBoxLayout(self)
            self._layout.setContentsMargins(6, 4, 6, 4)
            self._layout.setSpacing(3)
            self._assembly = None
            self._refs = None

        def show_for_pair(self, assembly, refs):
            self._assembly = assembly
            self._refs = refs

            while self._layout.count():
                item = self._layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

            kind1 = classify_mate_entity(refs[0])
            kind2 = classify_mate_entity(refs[1])
            default_mode, compatible = infer_mate_modes(kind1, kind2)

            title = QtWidgets.QLabel(translate("Assembly", "Mate:"), self)
            title.setStyleSheet("font-weight: 600; padding-right: 2px;")
            self._layout.addWidget(title)

            for mode in compatible:
                btn = QtWidgets.QToolButton(self)
                btn.setAutoRaise(True)
                btn.setIcon(Gui.getIcon(MATE_MODE_ICONS.get(mode, "Assembly_SmartMate")))
                btn.setIconSize(QtCore.QSize(20, 20))
                btn.setToolTip(
                    translate("Assembly", "%1 Mate (click to apply)").replace("%1", mode)
                )
                if mode == default_mode:
                    btn.setProperty("defaultMate", True)
                btn.clicked.connect(lambda _c=False, m=mode: self._apply_quick_mate(m))
                self._layout.addWidget(btn)

            more_btn = QtWidgets.QToolButton(self)
            more_btn.setAutoRaise(True)
            more_btn.setText("...")
            more_btn.setToolTip(translate("Assembly", "Open Smart Mate options panel"))
            more_btn.clicked.connect(self._open_full_panel)
            self._layout.addWidget(more_btn)

            self.adjustSize()
            cursor_pos = QtGui.QCursor.pos()
            self.move(cursor_pos.x() + 18, cursor_pos.y() - self.height() - 16)
            self.show()

        def _apply_quick_mate(self, mode):
            assembly = self._assembly
            refs = self._refs
            self.hide()
            if assembly is None or not refs:
                return
            if mode in ("Distance", "Angle"):
                panel = TaskAssemblySmartMate(initial_refs=refs, initial_mode=mode)
                Gui.Control.showDialog(panel)
                return
            gdoc = Gui.getDocument(assembly.Document.Name)
            if gdoc is None:
                return
            gdoc.openCommand(f"Quick Mate ({mode})")
            try:
                create_smart_mate(assembly, refs[0], refs[1], mode=mode, solve=True)
                assembly.recompute(True)
                gdoc.commitCommand()
            except Exception as exc:
                gdoc.abortCommand()
                App.Console.PrintError(f"Quick Mate failed: {exc}\n")
            Gui.Selection.clearSelection()

        def _open_full_panel(self):
            refs = self._refs
            self.hide()
            panel = TaskAssemblySmartMate(initial_refs=refs)
            Gui.Control.showDialog(panel)

    class QuickMateSelectionObserver:
        """Shows QuickMatePopup whenever 2 distinct assembly components' faces/edges are Ctrl-selected."""

        def __init__(self):
            self.popup = QuickMatePopup(Gui.getMainWindow())

        def _refresh(self):
            try:
                if self.popup is None:
                    return
                if _active_smart_mate_task is not None or JointObject.activeTask is not None:
                    self.popup.hide()
                    return
                if Gui.Control.activeDialog():
                    self.popup.hide()
                    return
                assembly = UtilsAssembly.activeAssembly()
                if assembly is None:
                    self.popup.hide()
                    return
                sel = Gui.Selection.getSelectionEx("*", 0)
                refs = _extract_two_component_refs(assembly, sel) if sel else None
                if refs:
                    self.popup.show_for_pair(assembly, refs)
                else:
                    self.popup.hide()
            except RuntimeError:
                self.popup = None

        def addSelection(self, doc, obj, sub, pnt):
            QtCore.QTimer.singleShot(0, self._refresh)

        def removeSelection(self, doc, obj, sub):
            QtCore.QTimer.singleShot(0, self._refresh)

        def setSelection(self, doc):
            QtCore.QTimer.singleShot(0, self._refresh)

        def clearSelection(self, doc):
            self.popup.hide()

    def install_quick_mate_observer():
        global _quick_mate_observer
        if _quick_mate_observer is None:
            _quick_mate_observer = QuickMateSelectionObserver()
            Gui.Selection.addObserver(_quick_mate_observer, Gui.Selection.ResolveMode.NoResolve)

    def remove_quick_mate_observer():
        global _quick_mate_observer
        if _quick_mate_observer is not None:
            _quick_mate_observer.popup.hide()
            Gui.Selection.removeObserver(_quick_mate_observer)
            _quick_mate_observer.popup.deleteLater()
            _quick_mate_observer = None

    class CommandSmartMate:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_SmartMate",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_SmartMate", "Mate"),
                "Accel": "M",
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_SmartMate",
                    "<p>Creates SolidWorks-style smart mates between two faces, edges, or vertices.</p>"
                    "<p>Automatically infers Coincident, Concentric, Tangent, Parallel, Perpendicular, "
                    "Distance, or Angle mates with live preview, alignment flip, and continuous chaining.</p>",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return UtilsAssembly.assembly_has_at_least_n_parts(1) and (
                UtilsAssembly.isAssemblyCommandActive() or _active_smart_mate_task is not None
            )

        def Activated(self):
            if _active_smart_mate_task is not None:
                _active_smart_mate_task.reject()
            if JointObject.activeTask is not None:
                JointObject.activeTask.reject()
            panel = TaskAssemblySmartMate()
            Gui.Control.showDialog(panel)

    Gui.addCommand("Assembly_SmartMate", CommandSmartMate())
