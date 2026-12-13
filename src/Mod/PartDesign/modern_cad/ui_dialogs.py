# SPDX-License-Identifier: LGPL-2.1-or-later

"""Clean Qt GUI dialogs for all 7 Phase 16 Core CAD Accelerators."""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from .direct_edit import direct_delete_face_heal, direct_offset_face, direct_split_body
from .mesh_to_cad import convert_mesh_to_cad_solid, extract_cross_section_sketch
from .sheet_metal import (
    SHEET_METAL_PRESETS,
    add_edge_flange,
    create_base_flange,
    unfold_sheet_metal,
)
from .sketch3d_tube import create_3d_sketch_wire, sweep_tube_frame
from .smart_features import infer_extrude_operation, smart_extrude, smart_revolve
from .surface_decal import apply_surface_decal
from .threads_fasteners import (
    BEARING_SPECS,
    THREAD_SPECS,
    apply_cosmetic_thread,
    create_standard_fastener,
    detect_spec_from_diameter,
)


def _groupbox_qss(obj_name: str) -> str:
    return f"""
        #{obj_name} QGroupBox {{
            margin-top: 16px;
            padding: 8px;
        }}
        #{obj_name} QGroupBox::title {{
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 6px;
            top: 0px;
            padding: 0 3px;
        }}
    """


def _selected_obj_and_subs() -> Tuple[Optional[object], List[str]]:
    sel_ex = FreeCADGui.Selection.getSelectionEx()
    if not sel_ex:
        return None, []
    return sel_ex[0].Object, list(sel_ex[0].SubElementNames)


# ---------------------------------------------------------------------------
# 16.1 Smart Extrude / Smart Revolve Dialog
# ---------------------------------------------------------------------------
class SmartFeatureDialog(QtWidgets.QDialog):
    """Unified Smart Extrude & Smart Revolve dialog with auto Join/Cut/New-Body inference."""

    def __init__(self, kind: str = "extrude", parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.kind = kind
        self.setObjectName("ModernSmartFeatureDialog")
        self.setWindowTitle("Smart Extrude" if kind == "extrude" else "Smart Revolve")
        self.setMinimumWidth(420)
        self.setStyleSheet(_groupbox_qss("ModernSmartFeatureDialog"))
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        obj, subs = _selected_obj_and_subs()
        self._target_obj = obj
        self._sub_name = subs[0] if subs else ""

        hdr = QtWidgets.QLabel(
            f"<b>{'Unified Smart Extrude' if self.kind == 'extrude' else 'Unified Smart Revolve'}</b><br>"
            "<span style='color:#94a3b8'>Auto-creates a Body when needed and infers Join, Cut, or New Body cleanly.</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        box = QtWidgets.QGroupBox("Parameters")
        form = QtWidgets.QFormLayout(box)

        profile_txt = f"{obj.Label} ({self._sub_name or 'Whole Sketch'})" if obj else "None selected — pick a sketch or face"
        form.addRow("Profile:", QtWidgets.QLabel(profile_txt))

        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItem("Auto-Infer (Join / Cut / New Body)", "auto")
        self.mode_combo.addItem("Join (Add Material)", "join")
        self.mode_combo.addItem("Cut (Remove Material)", "cut")
        self.mode_combo.addItem("New Body (Separate Solid)", "new_body")
        if self.kind == "extrude":
            self.mode_combo.addItem("Intersect (Keep Overlap)", "intersect")
        form.addRow("Operation:", self.mode_combo)

        if self.kind == "extrude":
            self.val_spin = QtWidgets.QDoubleSpinBox()
            self.val_spin.setRange(0.1, 10000.0)
            self.val_spin.setValue(20.0)
            self.val_spin.setSuffix(" mm")
            form.addRow("Distance:", self.val_spin)
        else:
            self.val_spin = QtWidgets.QDoubleSpinBox()
            self.val_spin.setRange(1.0, 360.0)
            self.val_spin.setValue(360.0)
            self.val_spin.setSuffix(" deg")
            form.addRow("Angle:", self.val_spin)

            self.axis_combo = QtWidgets.QComboBox()
            for ax in ("V_Axis", "H_Axis", "X_Axis", "Y_Axis", "Z_Axis"):
                self.axis_combo.addItem(ax, ax)
            form.addRow("Axis:", self.axis_combo)

        self.sym_chk = QtWidgets.QCheckBox("Symmetric (Midplane)")
        self.rev_chk = QtWidgets.QCheckBox("Reverse Direction")
        form.addRow("", self.sym_chk)
        form.addRow("", self.rev_chk)
        layout.addWidget(box)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btns.accepted.connect(self._apply)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _apply(self):
        doc = FreeCAD.ActiveDocument
        if doc is None or self._target_obj is None:
            self.status_lbl.setText("Select a closed sketch or planar face first.")
            return
        try:
            if self.kind == "extrude":
                res = smart_extrude(
                    doc,
                    self._target_obj,
                    length_mm=self.val_spin.value(),
                    mode=self.mode_combo.currentData(),
                    reversed_dir=self.rev_chk.isChecked(),
                    symmetric=self.sym_chk.isChecked(),
                    sub_name=self._sub_name,
                )
            else:
                res = smart_revolve(
                    doc,
                    self._target_obj,
                    angle_deg=self.val_spin.value(),
                    axis_name=self.axis_combo.currentData(),
                    mode=self.mode_combo.currentData(),
                    reversed_dir=self.rev_chk.isChecked(),
                    symmetric=self.sym_chk.isChecked(),
                    sub_name=self._sub_name,
                )
            self.status_lbl.setText(f"Done ({res['resolved_mode']}), volume = {res['volume_mm3']:.1f} mm^3.")
            self.accept()
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.2 Direct Editing Dialog (Delete Face / Offset Face / Split Body)
# ---------------------------------------------------------------------------
class DirectEditDialog(QtWidgets.QDialog):
    """Direct Editing tools on imported neutral STEP solids."""

    def __init__(self, initial_mode: str = "delete", parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernDirectEditDialog")
        self.setWindowTitle("Direct Editing (Imported STEP / Neutral CAD)")
        self.setMinimumWidth(450)
        self.setStyleSheet(_groupbox_qss("ModernDirectEditDialog"))
        self._initial_mode = initial_mode
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        obj, subs = _selected_obj_and_subs()
        self._obj = obj
        self._subs = [s for s in subs if s.startswith("Face")]

        tabs = QtWidgets.QTabWidget()
        self.tabs = tabs

        # Tab 1: Delete Face & Heal
        t_del = QtWidgets.QWidget()
        dl = QtWidgets.QVBoxLayout(t_del)
        dl.addWidget(
            QtWidgets.QLabel(
                "Removes unwanted bolt holes, bosses, pockets, or fillets using OCCT defeaturing "
                "and heals adjacent analytical surfaces."
            )
        )
        self.del_faces_edit = QtWidgets.QLineEdit(", ".join(self._subs))
        self.del_faces_edit.setPlaceholderText("e.g. Face7, Face8")
        dl.addWidget(QtWidgets.QLabel("Selected Face(s):"))
        dl.addWidget(self.del_faces_edit)
        btn_del = QtWidgets.QPushButton("Delete Face && Heal Solid")
        btn_del.clicked.connect(self._run_delete)
        dl.addWidget(btn_del)
        dl.addStretch()
        tabs.addTab(t_del, "Delete Face")

        # Tab 2: Offset / Push-Pull Face
        t_off = QtWidgets.QWidget()
        ol = QtWidgets.QFormLayout(t_off)
        self.off_faces_edit = QtWidgets.QLineEdit(", ".join(self._subs))
        ol.addRow("Face(s):", self.off_faces_edit)
        self.off_delta = QtWidgets.QDoubleSpinBox()
        self.off_delta.setRange(-500.0, 500.0)
        self.off_delta.setValue(2.0)
        self.off_delta.setSuffix(" mm")
        ol.addRow("Push/Pull or Radius Delta:", self.off_delta)
        btn_off = QtWidgets.QPushButton("Apply Direct Face Offset")
        btn_off.clicked.connect(self._run_offset)
        ol.addRow("", btn_off)
        tabs.addTab(t_off, "Offset Face")

        # Tab 3: Split Body
        t_sp = QtWidgets.QWidget()
        sl = QtWidgets.QFormLayout(t_sp)
        self.sp_axis = QtWidgets.QComboBox()
        self.sp_axis.addItem("XY Plane (Normal Z)", (0.0, 0.0, 1.0))
        self.sp_axis.addItem("YZ Plane (Normal X)", (1.0, 0.0, 0.0))
        self.sp_axis.addItem("XZ Plane (Normal Y)", (0.0, 1.0, 0.0))
        sl.addRow("Split Plane:", self.sp_axis)
        self.sp_pos = QtWidgets.QDoubleSpinBox()
        self.sp_pos.setRange(-5000.0, 5000.0)
        self.sp_pos.setValue(0.0)
        self.sp_pos.setSuffix(" mm")
        sl.addRow("Plane Offset:", self.sp_pos)
        btn_sp = QtWidgets.QPushButton("Split Solid into Two Bodies")
        btn_sp.clicked.connect(self._run_split)
        sl.addRow("", btn_sp)
        tabs.addTab(t_sp, "Split Body")

        idx_map = {"delete": 0, "offset": 1, "split": 2}
        tabs.setCurrentIndex(idx_map.get(self._initial_mode, 0))
        layout.addWidget(tabs)

        self.status_lbl = QtWidgets.QLabel(f"Target: {obj.Label if obj else 'None selected'}")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _run_delete(self):
        try:
            faces = [s.strip() for s in self.del_faces_edit.text().split(",") if s.strip()]
            res = direct_delete_face_heal(FreeCAD.ActiveDocument, self._obj, faces)
            self.status_lbl.setText(f"Healed solid: {res['faces_before']} -> {res['faces_after']} faces.")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _run_offset(self):
        try:
            faces = [s.strip() for s in self.off_faces_edit.text().split(",") if s.strip()]
            res = direct_offset_face(FreeCAD.ActiveDocument, self._obj, faces, self.off_delta.value())
            self.status_lbl.setText(f"Offset applied: {', '.join(res['modified'])}.")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _run_split(self):
        try:
            n = self.sp_axis.currentData()
            off = self.sp_pos.value()
            orig = (n[0] * off, n[1] * off, n[2] * off)
            res = direct_split_body(FreeCAD.ActiveDocument, self._obj, orig, n)
            self.status_lbl.setText(f"Split into {res['count']} body/bodies: volumes {res['volumes_mm3']} mm^3.")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.3 Interactive 3D Sketcher & Tube/Frame Sweep Dialog
# ---------------------------------------------------------------------------
class Sketch3DTubeDialog(QtWidgets.QDialog):
    """3D Sketch coordinate/plane editor + 1-click Structural Tube/Cable Sweep."""

    def __init__(self, initial_tab: int = 0, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernSketch3DDialog")
        self.setWindowTitle("3D Sketcher & Structural Tube Sweep")
        self.setMinimumWidth(480)
        self.setStyleSheet(_groupbox_qss("ModernSketch3DDialog"))
        self._build_ui(initial_tab)

    def _build_ui(self, initial_tab: int):
        layout = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget()

        # Tab 1: 3D Sketch Wire
        t1 = QtWidgets.QWidget()
        l1 = QtWidgets.QVBoxLayout(t1)
        l1.addWidget(QtWidgets.QLabel("Enter 3D waypoints (X, Y, Z in mm — one point per line):"))
        self.pts_edit = QtWidgets.QPlainTextEdit("0, 0, 0\n120, 0, 0\n120, 80, 0\n120, 80, 90\n0, 80, 90")
        self.pts_edit.setMaximumHeight(120)
        l1.addWidget(self.pts_edit)

        f1 = QtWidgets.QFormLayout()
        self.radius_spin = QtWidgets.QDoubleSpinBox()
        self.radius_spin.setRange(0.0, 500.0)
        self.radius_spin.setValue(18.0)
        self.radius_spin.setSuffix(" mm")
        f1.addRow("3D Bend Radius:", self.radius_spin)
        self.bspline_chk = QtWidgets.QCheckBox("Smooth 3D B-Spline Curve")
        self.closed_chk = QtWidgets.QCheckBox("Close 3D Loop")
        f1.addRow("", self.bspline_chk)
        f1.addRow("", self.closed_chk)
        l1.addLayout(f1)

        btn_w = QtWidgets.QPushButton("Create 3D Sketch Wire")
        btn_w.clicked.connect(self._create_wire)
        l1.addWidget(btn_w)
        tabs.addTab(t1, "3D Sketch")

        # Tab 2: Tube / Frame Sweep
        t2 = QtWidgets.QWidget()
        f2 = QtWidgets.QFormLayout(t2)
        self.prof_combo = QtWidgets.QComboBox()
        self.prof_combo.addItem("Round Hollow Tube / Pipe", "round_tube")
        self.prof_combo.addItem("Solid Round Bar / Cable", "round_bar")
        self.prof_combo.addItem("Square Hollow Section (SHS)", "square_tube")
        self.prof_combo.addItem("Rectangular Hollow Section (RHS)", "rect_tube")
        f2.addRow("Profile:", self.prof_combo)

        self.od_spin = QtWidgets.QDoubleSpinBox()
        self.od_spin.setRange(1.0, 500.0)
        self.od_spin.setValue(16.0)
        self.od_spin.setSuffix(" mm")
        f2.addRow("Outer Dia / Width:", self.od_spin)

        self.h_spin = QtWidgets.QDoubleSpinBox()
        self.h_spin.setRange(1.0, 500.0)
        self.h_spin.setValue(24.0)
        self.h_spin.setSuffix(" mm")
        f2.addRow("Rect Height:", self.h_spin)

        self.wall_spin = QtWidgets.QDoubleSpinBox()
        self.wall_spin.setRange(0.2, 50.0)
        self.wall_spin.setValue(2.0)
        self.wall_spin.setSuffix(" mm")
        f2.addRow("Wall Thickness:", self.wall_spin)

        btn_sw = QtWidgets.QPushButton("Sweep Tube Along Selected 3D Wire")
        btn_sw.clicked.connect(self._sweep)
        f2.addRow("", btn_sw)
        tabs.addTab(t2, "Tube / Frame Sweep")

        tabs.setCurrentIndex(initial_tab)
        layout.addWidget(tabs)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _create_wire(self):
        try:
            doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Sketch3D")
            pts = []
            for line in self.pts_edit.toPlainText().splitlines():
                s = line.strip()
                if not s:
                    continue
                vals = [float(x.strip()) for x in s.replace(";", ",").split(",")]
                if len(vals) >= 3:
                    pts.append(vals[:3])
            res = create_3d_sketch_wire(
                doc,
                pts,
                closed=self.closed_chk.isChecked(),
                smooth_bspline=self.bspline_chk.isChecked(),
                corner_radius_mm=self.radius_spin.value(),
            )
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(doc.Name, res["object"].Name)
            self.status_lbl.setText(f"Created '{res['object'].Name}' (length {res['length_mm']} mm, {res['edge_count']} edges).")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _sweep(self):
        try:
            doc = FreeCAD.ActiveDocument
            obj, _ = _selected_obj_and_subs()
            if obj is None and doc is not None:
                for o in reversed(doc.Objects):
                    if hasattr(o, "Points3D"):
                        obj = o
                        break
            res = sweep_tube_frame(
                doc,
                obj,
                profile=self.prof_combo.currentData(),
                outer_mm=self.od_spin.value(),
                height_mm=self.h_spin.value(),
                wall_mm=self.wall_spin.value(),
            )
            self.status_lbl.setText(
                f"Swept '{res['object'].Label}' (length {res['path_length_mm']} mm, vol {res['volume_mm3']} mm^3)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.4 Cosmetic/Physical Thread & Fastener Library Dialog
# ---------------------------------------------------------------------------
class ThreadsFastenersDialog(QtWidgets.QDialog):
    """Apply Cosmetic/Physical Threads and insert built-in ISO/DIN/ANSI Fasteners & Bearings."""

    def __init__(self, initial_tab: int = 0, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernFastenersDialog")
        self.setWindowTitle("Threads & ISO/DIN/ANSI Fastener Library")
        self.setMinimumWidth(460)
        self.setStyleSheet(_groupbox_qss("ModernFastenersDialog"))
        self._build_ui(initial_tab)

    def _build_ui(self, initial_tab: int):
        layout = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget()
        obj, subs = _selected_obj_and_subs()
        self._obj = obj
        self._face = next((s for s in subs if s.startswith("Face")), "")

        # Tab 1: Fastener Browser
        t_f = QtWidgets.QWidget()
        ff = QtWidgets.QFormLayout(t_f)
        self.fastener_kind = QtWidgets.QComboBox()
        self.fastener_kind.addItem("ISO 4762 — Socket Head Cap Screw (SHCS)", "iso4762_shcs")
        self.fastener_kind.addItem("ISO 4017 — Hex Head Bolt", "iso4017_hex_bolt")
        self.fastener_kind.addItem("ISO 4032 — Hex Nut", "iso4032_hex_nut")
        self.fastener_kind.addItem("ISO 7089 — Flat Washer", "iso7089_washer")
        self.fastener_kind.addItem("ISO 2338 — Dowel Pin", "iso2338_dowel")
        self.fastener_kind.addItem("Deep-Groove Ball Bearing — 608 (8x22x7)", "bearing_608")
        self.fastener_kind.addItem("Deep-Groove Ball Bearing — 6000 (10x26x8)", "bearing_6000")
        self.fastener_kind.addItem("Deep-Groove Ball Bearing — 6202 (15x35x11)", "bearing_6202")
        ff.addRow("Hardware Type:", self.fastener_kind)

        self.fastener_spec = QtWidgets.QComboBox()
        for sp in THREAD_SPECS.keys():
            self.fastener_spec.addItem(sp, sp)
        self.fastener_spec.setCurrentText("M6")
        ff.addRow("Thread Size:", self.fastener_spec)

        self.fastener_len = QtWidgets.QDoubleSpinBox()
        self.fastener_len.setRange(4.0, 200.0)
        self.fastener_len.setValue(20.0)
        self.fastener_len.setSuffix(" mm")
        ff.addRow("Length:", self.fastener_len)

        btn_ins = QtWidgets.QPushButton("Insert Hardware Part")
        btn_ins.clicked.connect(self._insert_fastener)
        ff.addRow("", btn_ins)
        tabs.addTab(t_f, "ISO/DIN Fasteners")

        # Tab 2: Cosmetic & Physical Thread Tool
        t_t = QtWidgets.QWidget()
        tf = QtWidgets.QFormLayout(t_t)
        self.thr_face_edit = QtWidgets.QLineEdit(self._face)
        tf.addRow("Cylindrical Face:", self.thr_face_edit)
        self.thr_spec = QtWidgets.QComboBox()
        self.thr_spec.addItem("Auto-Detect from Hole/Shaft Diameter", "auto")
        for sp in THREAD_SPECS.keys():
            self.thr_spec.addItem(sp, sp)
        tf.addRow("Thread Spec:", self.thr_spec)
        self.thr_class = QtWidgets.QComboBox()
        for cl in ("6H", "6g", "2B", "2A"):
            self.thr_class.addItem(cl, cl)
        tf.addRow("Tolerance Class:", self.thr_class)
        self.thr_phys = QtWidgets.QCheckBox("Generate Physical Helical Thread (for 3D Printing)")
        tf.addRow("3D Print Mode:", self.thr_phys)
        btn_thr = QtWidgets.QPushButton("Apply Thread to Selected Face")
        btn_thr.clicked.connect(self._apply_thread)
        tf.addRow("", btn_thr)
        tabs.addTab(t_t, "Cosmetic / 3D Threads")

        tabs.setCurrentIndex(initial_tab)
        layout.addWidget(tabs)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _insert_fastener(self):
        try:
            doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("Hardware")
            res = create_standard_fastener(
                doc,
                kind=self.fastener_kind.currentData(),
                spec=self.fastener_spec.currentData(),
                length_mm=self.fastener_len.value(),
            )
            self.status_lbl.setText(f"Inserted '{res['object'].Label}' (vol {res['volume_mm3']} mm^3).")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _apply_thread(self):
        try:
            res = apply_cosmetic_thread(
                FreeCAD.ActiveDocument,
                self._obj,
                self.thr_face_edit.text().strip(),
                thread_spec=self.thr_spec.currentData(),
                thread_class=self.thr_class.currentData(),
                physical_3d_print=self.thr_phys.isChecked(),
            )
            self.status_lbl.setText(f"Applied thread: {res['callout']} ({'Physical' if res['physical'] else 'Cosmetic'}).")
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.5 Smart Mesh-to-CAD Wizard Dialog
# ---------------------------------------------------------------------------
class MeshToCadDialog(QtWidgets.QDialog):
    """Reverse-engineer STL / OBJ / 3MF meshes into unified OCCT BREP solids & editable sketches."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernMeshToCadDialog")
        self.setWindowTitle("Smart Mesh-to-CAD Reverse Engineering Wizard")
        self.setMinimumWidth(470)
        self.setStyleSheet(_groupbox_qss("ModernMeshToCadDialog"))
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        box = QtWidgets.QGroupBox("Source Mesh && Reconstruction Settings")
        f = QtWidgets.QFormLayout(box)

        row = QtWidgets.QHBoxLayout()
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText("Pick .stl / .obj / .3mf (or leave blank to convert selected object)")
        b_btn = QtWidgets.QPushButton("Browse...")
        b_btn.clicked.connect(self._browse)
        row.addWidget(self.path_edit, 1)
        row.addWidget(b_btn)
        f.addRow("Mesh File:", row)

        self.sew_spin = QtWidgets.QDoubleSpinBox()
        self.sew_spin.setRange(0.001, 5.0)
        self.sew_spin.setDecimals(3)
        self.sew_spin.setValue(0.050)
        self.sew_spin.setSuffix(" mm")
        f.addRow("Sewing Tol:", self.sew_spin)

        self.unify_chk = QtWidgets.QCheckBox("Unify coplanar facets into clean analytical BREP faces")
        self.unify_chk.setChecked(True)
        f.addRow("Cleanup:", self.unify_chk)

        self.slice_chk = QtWidgets.QCheckBox("Also extract mid-height 2D cross-section Sketch")
        f.addRow("Sketch:", self.slice_chk)
        layout.addWidget(box)

        btn_go = QtWidgets.QPushButton("Convert Mesh to Clean CAD Solid")
        btn_go.clicked.connect(self._run)
        layout.addWidget(btn_go)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _browse(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Mesh File", "", "3D Meshes (*.stl *.obj *.3mf);;All Files (*)"
        )
        if p:
            self.path_edit.setText(p)

    def _run(self):
        try:
            doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("MeshToCAD")
            src = self.path_edit.text().strip()
            if not src:
                obj, _ = _selected_obj_and_subs()
                src = obj
            res = convert_mesh_to_cad_solid(
                doc,
                src,
                sew_tolerance=self.sew_spin.value(),
                unify_coplanar=self.unify_chk.isChecked(),
            )
            msg = (
                f"Converted {res['triangles_in']} tris -> {res['faces_after_unify']} BREP faces "
                f"(solid={res['is_solid']}, planar={res['planar_regions']}, curved={res['curved_regions']})."
            )
            if self.slice_chk.isChecked():
                sk = extract_cross_section_sketch(doc, res["object"])
                msg += f" Extracted {sk['edge_count']} sketch edges."
            self.status_lbl.setText(msg)
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.6 Sheet Metal Quick Tools Dialog
# ---------------------------------------------------------------------------
class SheetMetalDialog(QtWidgets.QDialog):
    """Base Flange, Edge Flange, K-Factor presets & 1-Click Flat Pattern + Layered DXF."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernSheetMetalDialog")
        self.setWindowTitle("Sheet Metal Quick Tools & Flat-Pattern DXF")
        self.setMinimumWidth(470)
        self.setStyleSheet(_groupbox_qss("ModernSheetMetalDialog"))
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)

        b_box = QtWidgets.QGroupBox("1. Base Flange && Material K-Factor")
        bf = QtWidgets.QFormLayout(b_box)
        self.mat_combo = QtWidgets.QComboBox()
        for m in SHEET_METAL_PRESETS.keys():
            self.mat_combo.addItem(f"{m} (K={SHEET_METAL_PRESETS[m]['k_factor']:.2f})", m)
        bf.addRow("Material:", self.mat_combo)
        self.w_spin = QtWidgets.QDoubleSpinBox()
        self.w_spin.setRange(10, 2000)
        self.w_spin.setValue(120.0)
        self.w_spin.setSuffix(" mm")
        self.l_spin = QtWidgets.QDoubleSpinBox()
        self.l_spin.setRange(10, 2000)
        self.l_spin.setValue(80.0)
        self.l_spin.setSuffix(" mm")
        self.t_spin = QtWidgets.QDoubleSpinBox()
        self.t_spin.setRange(0.3, 25.0)
        self.t_spin.setValue(1.5)
        self.t_spin.setSuffix(" mm")
        bf.addRow("Base Width:", self.w_spin)
        bf.addRow("Base Length:", self.l_spin)
        bf.addRow("Thickness:", self.t_spin)
        btn_base = QtWidgets.QPushButton("Create Base Flange")
        btn_base.clicked.connect(self._create_base)
        bf.addRow("", btn_base)
        layout.addWidget(b_box)

        f_box = QtWidgets.QGroupBox("2. Add Edge Flange && Unfold")
        ff = QtWidgets.QFormLayout(f_box)
        self.side_combo = QtWidgets.QComboBox()
        for s in ("+X", "-X", "+Y", "-Y"):
            self.side_combo.addItem(s, s)
        ff.addRow("Edge Side:", self.side_combo)
        self.flen_spin = QtWidgets.QDoubleSpinBox()
        self.flen_spin.setRange(5, 500)
        self.flen_spin.setValue(25.0)
        self.flen_spin.setSuffix(" mm")
        ff.addRow("Flange Height:", self.flen_spin)
        self.ang_spin = QtWidgets.QDoubleSpinBox()
        self.ang_spin.setRange(15, 165)
        self.ang_spin.setValue(90.0)
        self.ang_spin.setSuffix(" deg")
        ff.addRow("Bend Angle:", self.ang_spin)

        row_b = QtWidgets.QHBoxLayout()
        btn_add = QtWidgets.QPushButton("Add Edge Flange")
        btn_add.clicked.connect(self._add_flange)
        btn_unf = QtWidgets.QPushButton("Unfold Flat Pattern")
        btn_unf.clicked.connect(lambda: self._unfold(False))
        btn_dxf = QtWidgets.QPushButton("Unfold + 1:1 DXF...")
        btn_dxf.clicked.connect(lambda: self._unfold(True))
        row_b.addWidget(btn_add)
        row_b.addWidget(btn_unf)
        row_b.addWidget(btn_dxf)
        ff.addRow("", row_b)
        layout.addWidget(f_box)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _active_sm(self):
        obj, _ = _selected_obj_and_subs()
        if obj is not None and hasattr(obj, "SMThicknessMm"):
            return obj
        doc = FreeCAD.ActiveDocument
        if doc:
            for o in reversed(doc.Objects):
                if hasattr(o, "SMThicknessMm"):
                    return o
        return None

    def _create_base(self):
        try:
            doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("SheetMetal")
            res = create_base_flange(
                doc,
                width_mm=self.w_spin.value(),
                length_mm=self.l_spin.value(),
                thickness_mm=self.t_spin.value(),
                material=self.mat_combo.currentData(),
            )
            self.status_lbl.setText(
                f"Created '{res['object'].Label}' (K={res['k_factor']:.2f}, R={res['bend_radius_mm']} mm)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _add_flange(self):
        try:
            sm = self._active_sm()
            res = add_edge_flange(
                FreeCAD.ActiveDocument,
                sm,
                side=self.side_combo.currentData(),
                flange_len_mm=self.flen_spin.value(),
                bend_angle_deg=self.ang_spin.value(),
            )
            self.status_lbl.setText(
                f"Added flange #{res['bend_count']} (BA = {res['bend_allowance_mm']} mm)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")

    def _unfold(self, export_dxf: bool):
        try:
            sm = self._active_sm()
            dxf_path = None
            if export_dxf:
                dxf_path, _ = QtWidgets.QFileDialog.getSaveFileName(
                    self, "Export 1:1 Sheet Metal Flat Pattern DXF", "flat_pattern_1to1.dxf", "DXF (*.dxf)"
                )
                if not dxf_path:
                    return
            res = unfold_sheet_metal(FreeCAD.ActiveDocument, sm, export_dxf_path=dxf_path)
            self.status_lbl.setText(
                f"Unfolded flat pattern: {res['flat_width_mm']} x {res['flat_height_mm']} mm ({res['bend_count']} bends)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")


# ---------------------------------------------------------------------------
# 16.7 Surface Decal Dialog
# ---------------------------------------------------------------------------
class SurfaceDecalDialog(QtWidgets.QDialog):
    """Project PNG/SVG logos & labels onto planar or cylindrical faces (persisted for GLB/Blender)."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernSurfaceDecalDialog")
        self.setWindowTitle("Surface Decal Projection")
        self.setMinimumWidth(450)
        self.setStyleSheet(_groupbox_qss("ModernSurfaceDecalDialog"))
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        obj, subs = _selected_obj_and_subs()
        self._obj = obj
        face = next((s for s in subs if s.startswith("Face")), "Face6")

        box = QtWidgets.QGroupBox("Decal Artwork && Target Face")
        f = QtWidgets.QFormLayout(box)
        self.face_edit = QtWidgets.QLineEdit(face)
        f.addRow("Target Face:", self.face_edit)

        row = QtWidgets.QHBoxLayout()
        self.img_edit = QtWidgets.QLineEdit()
        self.img_edit.setPlaceholderText("Select PNG or JPG logo / panel label...")
        b_btn = QtWidgets.QPushButton("Browse...")
        b_btn.clicked.connect(self._browse)
        row.addWidget(self.img_edit, 1)
        row.addWidget(b_btn)
        f.addRow("Image File:", row)

        self.w_spin = QtWidgets.QDoubleSpinBox()
        self.w_spin.setRange(0.0, 2000.0)
        self.w_spin.setValue(0.0)
        self.w_spin.setSpecialValueText("Auto-fit 60% of face")
        self.w_spin.setSuffix(" mm")
        f.addRow("Width:", self.w_spin)
        layout.addWidget(box)

        btn_go = QtWidgets.QPushButton("Apply Surface Decal")
        btn_go.clicked.connect(self._apply)
        layout.addWidget(btn_go)

        self.status_lbl = QtWidgets.QLabel(f"Target: {obj.Label if obj else 'None selected'}")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _browse(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Decal Image", "", "Images (*.png *.jpg *.jpeg *.svg);;All Files (*)"
        )
        if p:
            self.img_edit.setText(p)

    def _apply(self):
        try:
            res = apply_surface_decal(
                FreeCAD.ActiveDocument,
                self._obj,
                self.face_edit.text().strip(),
                self.img_edit.text().strip(),
                width_mm=self.w_spin.value(),
            )
            self.status_lbl.setText(
                f"Projected {res['mapping']} decal ({res['width_mm']} x {res['height_mm']} mm) -> {res['decal_object'].Label}."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Error: {exc}")
