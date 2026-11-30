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

"""SolidWorks-style Assembly Interference Detection and View Mates commands."""

from dataclasses import dataclass

import FreeCAD as App
import Part

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets
    from pivy import coin

import UtilsAssembly

translate = App.Qt.translate


@dataclass
class InterferenceResult:
    comp_a: object
    comp_b: object
    volume_mm3: float
    common_shape: object
    center: object


def _collect_component_solids(assembly):
    """Collect (component_obj, global_shape) pairs for all visible solid components in assembly."""
    results = []
    if assembly is None or not hasattr(assembly, "Group"):
        return results

    def visit(container, parent_plc):
        for obj in getattr(container, "Group", []):
            if obj is None:
                continue
            if (
                obj.isDerivedFrom("Assembly::JointGroup")
                or obj.isDerivedFrom("Assembly::ViewGroup")
                or obj.isDerivedFrom("Assembly::BomGroup")
                or obj.isDerivedFrom("Assembly::SimulationGroup")
                or obj.isDerivedFrom("Assembly::SnapshotGroup")
                or obj.isDerivedFrom("App::Origin")
                or obj.isDerivedFrom("App::LocalCoordinateSystem")
                or obj.isDerivedFrom("App::DatumElement")
                or hasattr(obj, "ObjectToGround")
            ):
                continue
            if hasattr(obj, "Visibility") and not obj.Visibility:
                continue
            if getattr(obj, "Suppressed", False):
                continue

            local_plc = obj.Placement if hasattr(obj, "Placement") else App.Placement()
            global_plc = parent_plc.multiply(local_plc)

            if obj.isDerivedFrom("Assembly::AssemblyObject") or obj.isDerivedFrom(
                "Assembly::AssemblyLink"
            ):
                visit(obj, global_plc)
                continue

            shape = None
            try:
                raw_shape = Part.getShape(obj, "", needSubElement=False, retType=0)
                if raw_shape is not None and not raw_shape.isNull() and raw_shape.Solids:
                    # Part.getShape(obj) already incorporates obj's local Placement;
                    # apply only parent_plc when nested inside a sub-assembly.
                    shape = raw_shape.copy()
                    if not parent_plc.isIdentity():
                        shape.transformShape(parent_plc.toMatrix(), True)
            except Exception:
                shape = None

            if shape is not None and not shape.isNull():
                results.append((obj, shape))

    visit(assembly, App.Placement())
    return results


def compute_assembly_interferences(assembly, min_volume=1e-3):
    """Run pairwise solid clash detection across visible components of an assembly.

    Returns a list of InterferenceResult sorted by descending overlap volume (mm^3).
    Surface-only touching (volume <= min_volume) is ignored so properly mated flush
    faces do not report false clashes.
    """
    components = _collect_component_solids(assembly)
    clashes = []
    n = len(components)
    for i in range(n):
        obj_a, shape_a = components[i]
        bbox_a = shape_a.BoundBox
        if not bbox_a.isValid():
            continue
        for j in range(i + 1, n):
            obj_b, shape_b = components[j]
            bbox_b = shape_b.BoundBox
            if not bbox_b.isValid():
                continue
            if not bbox_a.intersect(bbox_b):
                continue
            try:
                common = shape_a.common(shape_b)
            except Exception:
                continue
            if common is None or common.isNull():
                continue
            vol = getattr(common, "Volume", 0.0)
            if vol > min_volume:
                center = (
                    common.BoundBox.Center
                    if common.BoundBox.isValid()
                    else App.Vector(0, 0, 0)
                )
                clashes.append(
                    InterferenceResult(
                        comp_a=obj_a,
                        comp_b=obj_b,
                        volume_mm3=float(vol),
                        common_shape=common,
                        center=center,
                    )
                )

    clashes.sort(key=lambda r: r.volume_mm3, reverse=True)
    return clashes


def _ref_has_missing_element(ref):
    if not ref or len(ref) < 2:
        return False
    subs = ref[1] if isinstance(ref[1], (list, tuple)) else [ref[1]]
    for sub in subs:
        if isinstance(sub, str) and ("?" in sub):
            return True
    return False


def collect_component_mates(assembly, component=None):
    """Collect mates in assembly, optionally filtered to those touching `component`."""
    mates = []
    if assembly is None:
        return mates

    joint_group = UtilsAssembly.getJointGroup(assembly)
    if joint_group is None:
        return mates

    redundant_names = set(assembly.getLastRedundant()) if hasattr(assembly, "getLastRedundant") else set()
    malformed_names = set(assembly.getLastMalformed()) if hasattr(assembly, "getLastMalformed") else set()

    for joint in getattr(joint_group, "Group", []):
        if joint is None:
            continue
        if hasattr(joint, "ObjectToGround"):
            if component is None or joint.ObjectToGround == component:
                mates.append(
                    {
                        "joint": joint,
                        "type": "Fixed (Ground)",
                        "other": joint.ObjectToGround.Label if joint.ObjectToGround else "",
                        "status": "Fixed",
                        "suppressed": bool(getattr(joint, "Suppressed", False)),
                        "missing": False,
                    }
                )
            continue

        if not hasattr(joint, "Reference1") or not hasattr(joint, "Reference2"):
            continue

        p1 = UtilsAssembly.getMovingPart(joint.Reference1)
        p2 = UtilsAssembly.getMovingPart(joint.Reference2)
        if component is not None and p1 != component and p2 != component:
            continue

        missing = _ref_has_missing_element(joint.Reference1) or _ref_has_missing_element(
            joint.Reference2
        )
        suppressed = bool(getattr(joint, "Suppressed", False))
        if missing:
            status = "Missing Reference"
        elif joint.Name in malformed_names:
            status = "Malformed"
        elif joint.Name in redundant_names:
            status = "Over-defined / Redundant"
        elif suppressed:
            status = "Suppressed"
        else:
            status = "OK"

        other_part = p2 if component is not None and p1 == component else p1
        if component is None:
            other_label = f"{p1.Label if p1 else '?'} ↔ {p2.Label if p2 else '?'}"
        else:
            other_label = other_part.Label if other_part else "?"

        mates.append(
            {
                "joint": joint,
                "type": str(getattr(joint, "JointType", "Joint")),
                "other": other_label,
                "status": status,
                "suppressed": suppressed,
                "missing": missing,
            }
        )

    return mates


if App.GuiUp:

    def _build_clash_coin_node(shape):
        """Build a non-destructive bright translucent red Coin3D overlay node for an interference solid."""
        sep = coin.SoSeparator()

        mat = coin.SoMaterial()
        mat.diffuseColor.setValue(1.0, 0.14, 0.14)
        mat.emissiveColor.setValue(0.65, 0.06, 0.06)
        mat.transparency.setValue(0.15)
        sep.addChild(mat)

        style = coin.SoDrawStyle()
        style.style.setValue(coin.SoDrawStyle.FILLED)
        sep.addChild(style)

        try:
            verts, tris = shape.tessellate(0.25)
        except Exception:
            verts, tris = [], []

        if verts and tris:
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, len(verts), [(v.x, v.y, v.z) for v in verts])
            sep.addChild(coords)

            indices = []
            for tri in tris:
                indices.extend([int(tri[0]), int(tri[1]), int(tri[2]), -1])
            face_set = coin.SoIndexedFaceSet()
            face_set.coordIndex.setValues(0, len(indices), indices)
            sep.addChild(face_set)

        return sep

    class TaskInterferenceDetection(QtCore.QObject):
        """SolidWorks-style Interference Detection left PropertyManager."""

        def __init__(self, assembly):
            super().__init__()
            self.assembly = assembly
            self.doc = assembly.Document
            self.gui_doc = Gui.getDocument(self.doc)
            self.view = self.gui_doc.activeView() if self.gui_doc else None
            self.overlay_root = None
            self.clashes = []
            self._saved_transparency = {}

            self._build_ui()
            self.run_detection()

        def _build_ui(self):
            self.form = QtWidgets.QWidget()
            self.form.setWindowTitle(translate("Assembly", "Interference Detection"))
            self.form.setMinimumWidth(0)
            self.form.destroyed.connect(self._clear_overlay)
            root = QtWidgets.QVBoxLayout(self.form)
            root.setContentsMargins(4, 6, 4, 6)
            root.setSpacing(6)

            top_row = QtWidgets.QHBoxLayout()
            self.recalc_btn = QtWidgets.QPushButton(
                translate("Assembly", "Calculate"), self.form
            )
            self.recalc_btn.clicked.connect(self.run_detection)
            top_row.addWidget(self.recalc_btn)
            top_row.addStretch(1)
            root.addLayout(top_row)

            self.summary_label = QtWidgets.QLabel("", self.form)
            self.summary_label.setWordWrap(True)
            self.summary_label.setMinimumWidth(0)
            root.addWidget(self.summary_label)

            self.result_list = QtWidgets.QListWidget(self.form)
            self.result_list.setWordWrap(True)
            self.result_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            self.result_list.setMinimumWidth(0)
            self.result_list.currentRowChanged.connect(self._on_row_selected)
            root.addWidget(self.result_list)

            self.show_all_check = QtWidgets.QCheckBox(
                translate("Assembly", "Show all overlaps"), self.form
            )
            self.show_all_check.setToolTip(
                translate("Assembly", "Highlight all detected interferences simultaneously in 3D")
            )
            self.show_all_check.setChecked(True)
            self.show_all_check.toggled.connect(lambda _c: self._refresh_overlay())
            root.addWidget(self.show_all_check)

            self.translucent_check = QtWidgets.QCheckBox(
                translate("Assembly", "Make clashing parts transparent"), self.form
            )
            self.translucent_check.setChecked(True)
            self.translucent_check.toggled.connect(lambda _c: self._refresh_overlay())
            root.addWidget(self.translucent_check)

        def _restore_transparency(self):
            for obj, prev_val in list(self._saved_transparency.items()):
                try:
                    vo = getattr(obj, "ViewObject", None)
                    if vo is not None and hasattr(vo, "Transparency"):
                        vo.Transparency = prev_val
                except Exception:
                    pass
            self._saved_transparency.clear()

        def _apply_clash_transparency(self, targets):
            self._restore_transparency()
            if not self.translucent_check.isChecked():
                return
            for clash in targets:
                for obj in (clash.comp_a, clash.comp_b):
                    if obj is None or obj in self._saved_transparency:
                        continue
                    try:
                        vo = getattr(obj, "ViewObject", None)
                        if vo is not None and hasattr(vo, "Transparency"):
                            self._saved_transparency[obj] = int(vo.Transparency)
                            vo.Transparency = max(int(vo.Transparency), 72)
                    except Exception:
                        pass

        def _clear_overlay(self):
            self._restore_transparency()
            if self.overlay_root is not None and self.view is not None:
                try:
                    sg = self.view.getSceneGraph()
                    if sg is not None:
                        sg.removeChild(self.overlay_root)
                except Exception:
                    pass
                self.overlay_root = None

        def _refresh_overlay(self):
            self._clear_overlay()
            if not self.clashes or self.view is None:
                return
            sg = self.view.getSceneGraph()
            if sg is None:
                return

            self.overlay_root = coin.SoSeparator()
            if self.show_all_check.isChecked():
                targets = self.clashes
            else:
                row = self.result_list.currentRow()
                targets = [self.clashes[row]] if 0 <= row < len(self.clashes) else []

            self._apply_clash_transparency(targets)
            for clash in targets:
                self.overlay_root.addChild(_build_clash_coin_node(clash.common_shape))

            sg.addChild(self.overlay_root)

        def run_detection(self):
            self._restore_transparency()
            self.clashes = compute_assembly_interferences(self.assembly)
            self.result_list.clear()

            ok_color = "#22c55e"
            err_color = "#f85149"

            if not self.clashes:
                self.summary_label.setText(
                    translate("Assembly", "No interferences detected between components.")
                )
                self.summary_label.setStyleSheet(f"color: {ok_color}; font-weight: 600;")
            else:
                total_vol = sum(c.volume_mm3 for c in self.clashes)
                self.summary_label.setText(
                    translate(
                        "Assembly",
                        "%1 interference(s) — %2 mm³ total",
                    )
                    .replace("%1", str(len(self.clashes)))
                    .replace("%2", f"{total_vol:.2f}")
                )
                self.summary_label.setStyleSheet(f"color: {err_color}; font-weight: 600;")
                for idx, clash in enumerate(self.clashes, start=1):
                    item_text = (
                        f"{clash.comp_a.Label} ↔ {clash.comp_b.Label}\n"
                        f"Overlap: {clash.volume_mm3:.2f} mm³"
                    )
                    item = QtWidgets.QListWidgetItem(item_text)
                    item.setToolTip(
                        f"Interference {idx}: {clash.comp_a.Label} ↔ {clash.comp_b.Label} "
                        f"({clash.volume_mm3:.2f} mm³)"
                    )
                    self.result_list.addItem(item)
                self.result_list.setCurrentRow(0)

            self._refresh_overlay()

        def _on_row_selected(self, row):
            if 0 <= row < len(self.clashes):
                clash = self.clashes[row]
                Gui.Selection.clearSelection()
                Gui.Selection.addSelection(self.doc.Name, clash.comp_a.Name)
                Gui.Selection.addSelection(self.doc.Name, clash.comp_b.Name)
            if not self.show_all_check.isChecked():
                self._refresh_overlay()

        def getStandardButtons(self):
            return QtWidgets.QDialogButtonBox.Close

        def reject(self):
            self._clear_overlay()
            return True

        def accept(self):
            self._clear_overlay()
            return True

    class TaskViewMates(QtCore.QObject):
        """SolidWorks-style View Mates panel for a selected component or entire assembly."""

        def __init__(self, assembly, component=None):
            super().__init__()
            self.assembly = assembly
            self.component = component
            self.doc = assembly.Document
            self.entries = []
            self._build_ui()
            self._populate()

        def _build_ui(self):
            self.form = QtWidgets.QWidget()
            self.form.setMinimumWidth(0)
            title = (
                translate("Assembly", "View Mates — %1").replace("%1", self.component.Label)
                if self.component
                else translate("Assembly", "View All Mates")
            )
            self.form.setWindowTitle(title)
            root = QtWidgets.QVBoxLayout(self.form)
            root.setContentsMargins(4, 6, 4, 6)
            root.setSpacing(6)

            self.header_label = QtWidgets.QLabel(title, self.form)
            self.header_label.setWordWrap(True)
            self.header_label.setStyleSheet("font-weight: 600;")
            root.addWidget(self.header_label)

            self.table = QtWidgets.QTableWidget(0, 3, self.form)
            self.table.setMinimumWidth(0)
            self.table.setHorizontalHeaderLabels(
                [
                    translate("Assembly", "Mate"),
                    translate("Assembly", "Part"),
                    translate("Assembly", "Status"),
                ]
            )
            self.table.horizontalHeader().setStretchLastSection(True)
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
            self.table.itemSelectionChanged.connect(self._on_selection_changed)
            self.table.cellDoubleClicked.connect(lambda _r, _c: self._on_edit())
            root.addWidget(self.table)

            btn_row = QtWidgets.QHBoxLayout()
            btn_row.setSpacing(4)
            self.edit_btn = QtWidgets.QPushButton(translate("Assembly", "Edit"), self.form)
            self.edit_btn.setMinimumWidth(0)
            self.edit_btn.clicked.connect(self._on_edit)
            self.suppress_btn = QtWidgets.QPushButton(
                translate("Assembly", "Suppress"), self.form
            )
            self.suppress_btn.setToolTip(translate("Assembly", "Suppress / Unsuppress Mate"))
            self.suppress_btn.setMinimumWidth(0)
            self.suppress_btn.clicked.connect(self._on_toggle_suppress)
            self.flip_btn = QtWidgets.QPushButton(translate("Assembly", "Flip"), self.form)
            self.flip_btn.setMinimumWidth(0)
            self.flip_btn.clicked.connect(self._on_flip)
            btn_row.addWidget(self.edit_btn)
            btn_row.addWidget(self.suppress_btn)
            btn_row.addWidget(self.flip_btn)
            root.addLayout(btn_row)

            self.repair_btn = QtWidgets.QPushButton(
                translate("Assembly", "What's Wrong? (Repair)"), self.form
            )
            self.repair_btn.setMinimumWidth(0)
            self.repair_btn.clicked.connect(self._on_open_repair)
            root.addWidget(self.repair_btn)

        def _populate(self):
            self.entries = collect_component_mates(self.assembly, self.component)
            self.table.setRowCount(len(self.entries))
            any_missing = False
            for row, entry in enumerate(self.entries):
                j = entry["joint"]
                self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(f"{j.Label} ({entry['type']})"))
                self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(entry["other"]))
                status_item = QtWidgets.QTableWidgetItem(entry["status"])
                if entry["missing"] or entry["status"] in ("Malformed", "Over-defined / Redundant"):
                    status_item.setForeground(QtCore.Qt.red)
                    any_missing = any_missing or entry["missing"]
                elif entry["suppressed"]:
                    status_item.setForeground(QtCore.Qt.gray)
                self.table.setItem(row, 2, status_item)
            self.table.resizeColumnsToContents()
            self.repair_btn.setVisible(any_missing)

        def _selected_joint(self):
            row = self.table.currentRow()
            if 0 <= row < len(self.entries):
                return self.entries[row]["joint"]
            return None

        def _on_selection_changed(self):
            j = self._selected_joint()
            if j is not None:
                Gui.Selection.clearSelection()
                Gui.Selection.addSelection(self.doc.Name, j.Name)

        def _on_edit(self):
            j = self._selected_joint()
            if j is None or hasattr(j, "ObjectToGround"):
                return
            Gui.Control.closeDialog()
            Gui.getDocument(self.doc).setEdit(j.Name, 0)

        def _on_toggle_suppress(self):
            j = self._selected_joint()
            if j is None or not hasattr(j, "Suppressed"):
                return
            Gui.ActiveDocument.openCommand("Toggle Mate Suppress")
            j.Suppressed = not j.Suppressed
            self.assembly.solve()
            self.assembly.recompute(True)
            Gui.ActiveDocument.commitCommand()
            self._populate()

        def _on_flip(self):
            j = self._selected_joint()
            if j is None or not hasattr(j, "Proxy") or not hasattr(j.Proxy, "flipOnePart"):
                return
            Gui.ActiveDocument.openCommand("Flip Mate Alignment")
            j.Proxy.flipOnePart(j)
            self.assembly.recompute(True)
            Gui.ActiveDocument.commitCommand()

        def _on_open_repair(self):
            Gui.Control.closeDialog()
            Gui.runCommand("Part_RepairReferences")

        def getStandardButtons(self):
            return QtWidgets.QDialogButtonBox.Close

        def reject(self):
            return True

    class CommandInterferenceDetection:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_InterferenceDetection",
                "MenuText": QT_TRANSLATE_NOOP(
                    "Assembly_InterferenceDetection", "Interference Detection"
                ),
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_InterferenceDetection",
                    "Checks all visible assembly components for 3D solid interferences and highlights overlap volumes in red.",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return (
                UtilsAssembly.isAssemblyCommandActive()
                and UtilsAssembly.assembly_has_at_least_n_parts(2)
            )

        def Activated(self):
            assembly = UtilsAssembly.activeAssembly()
            if assembly is None:
                return
            panel = TaskInterferenceDetection(assembly)
            Gui.Control.showDialog(panel)

    class CommandViewMates:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_ViewMates",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_ViewMates", "View Mates"),
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_ViewMates",
                    "Lists all mates attached to the selected component (or the whole assembly) with live status and quick edit/suppress/flip controls.",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return (
                UtilsAssembly.isAssemblyCommandActive()
                and UtilsAssembly.assembly_has_at_least_n_parts(1)
            )

        def Activated(self):
            assembly = UtilsAssembly.activeAssembly()
            if assembly is None:
                return
            component = None
            sel = Gui.Selection.getSelectionEx("*", 0)
            for s in sel:
                if s.SubElementNames:
                    comp, _ = UtilsAssembly.getComponentReference(
                        assembly, s.Object, s.SubElementNames[0]
                    )
                    if comp is not None:
                        component = comp
                        break
                elif s.Object != assembly and assembly.hasObject(s.Object):
                    component = s.Object
                    break
            panel = TaskViewMates(assembly, component)
            Gui.Control.showDialog(panel)

    Gui.addCommand("Assembly_InterferenceDetection", CommandInterferenceDetection())
    Gui.addCommand("Assembly_ViewMates", CommandViewMates())
