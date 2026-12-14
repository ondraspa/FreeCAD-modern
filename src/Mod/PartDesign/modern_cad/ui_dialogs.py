# SPDX-License-Identifier: LGPL-2.1-or-later

"""Clean Qt GUI dialogs for all 7 Phase 16 Core CAD Accelerators."""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from .bolted_connection import (
    BOLT_PROPERTY_CLASSES,
    HOLE_SERIES_SPECS,
    BoltedConnectionReport,
    build_bolted_connection,
    evaluate_bolted_joint_vdi2230,
    export_bolted_joint_csv,
    export_bolted_joint_html,
)
from .dfm_analyzer import (
    DfmAnalysisReport,
    analyze_solid_dfm,
    apply_dfm_overlay,
    clear_dfm_overlay,
    export_dfm_report_html,
)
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
from .weldments import (
    STRUCTURAL_PROFILES,
    WeldmentCutListReport,
    build_weldment_frame,
    export_cutlist_csv,
    export_cutlist_html,
    extract_segments_from_objects,
)
from .power_transmission import (
    GEAR_MATERIALS,
    TIMING_BELT_PROFILES,
    PowerTransmissionReport,
    build_power_transmission_drive,
    evaluate_gear_pair_iso6336,
    evaluate_timing_belt_drive,
    export_power_transmission_csv,
    export_power_transmission_html,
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
        self.setMinimumWidth(520)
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


# ---------------------------------------------------------------------------
# 23.1 DFM Manufacturability Studio Dialog (Draft, Wall Thickness, Undercuts & 3D Overhangs)
# ---------------------------------------------------------------------------
class DfmAnalyzerDialog(QtWidgets.QDialog):
    """Interactive DFM Manufacturability Studio with live opaque 3D face overlays and click-to-highlight."""

    _PULL_AXES = {
        "+Z": ("+Z (Top Pull / Build Up)", (0.0, 0.0, 1.0)),
        "-Z": ("-Z (Bottom Pull)", (0.0, 0.0, -1.0)),
        "+X": ("+X Axis", (1.0, 0.0, 0.0)),
        "-X": ("-X Axis", (-1.0, 0.0, 0.0)),
        "+Y": ("+Y Axis", (0.0, 1.0, 0.0)),
        "-Y": ("-Y Axis", (0.0, -1.0, 0.0)),
    }

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernDfmAnalyzerDialog")
        self.setWindowTitle("DFM Manufacturability Studio (Draft · Wall Thickness · Overhang)")
        self.setMinimumSize(510, 560)
        self.resize(540, 585)
        self.setStyleSheet(_groupbox_qss("ModernDfmAnalyzerDialog"))
        self._report: Optional[DfmAnalysisReport] = None
        self._active_obj = None
        self._build_ui()
        self._populate_solids()
        if self._active_obj is not None:
            self._run_analysis()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>DFM Manufacturability Studio</b> "
            "<span style='color:#94a3b8'>— Exact OCCT Draft, Undercuts, Ray-Cast Wall Thickness &amp; 3D-Print Overhangs</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        cfg_box = QtWidgets.QGroupBox("Target Solid, Pull / Build Axis && Thresholds")
        cf = QtWidgets.QFormLayout(cfg_box)
        cf.setVerticalSpacing(5)

        self.obj_combo = QtWidgets.QComboBox()
        self.obj_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.obj_combo.setMinimumContentsLength(16)
        cf.addRow("Solid:", self.obj_combo)

        row_mode = QtWidgets.QHBoxLayout()
        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItem("Draft Angle & Undercuts", "draft")
        self.mode_combo.addItem("Wall Thickness (Ray-Cast)", "thickness")
        self.mode_combo.addItem("3D-Print Overhangs", "overhang")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)

        self.axis_combo = QtWidgets.QComboBox()
        for k, (lbl, _) in self._PULL_AXES.items():
            self.axis_combo.addItem(lbl, k)
        row_mode.addWidget(self.mode_combo, 1)
        row_mode.addWidget(self.axis_combo, 1)
        cf.addRow("Check:", row_mode)

        thr_row = QtWidgets.QHBoxLayout()
        self.draft_spin = QtWidgets.QDoubleSpinBox()
        self.draft_spin.setRange(0.2, 15.0)
        self.draft_spin.setValue(2.0)
        self.draft_spin.setSingleStep(0.5)
        self.draft_spin.setPrefix("Draft ")
        self.draft_spin.setSuffix("°")

        self.min_w_spin = QtWidgets.QDoubleSpinBox()
        self.min_w_spin.setRange(0.2, 20.0)
        self.min_w_spin.setValue(1.2)
        self.min_w_spin.setSingleStep(0.2)
        self.min_w_spin.setPrefix("Min ")
        self.min_w_spin.setSuffix("mm")

        self.max_w_spin = QtWidgets.QDoubleSpinBox()
        self.max_w_spin.setRange(1.0, 100.0)
        self.max_w_spin.setValue(4.5)
        self.max_w_spin.setSingleStep(0.5)
        self.max_w_spin.setPrefix("Max ")
        self.max_w_spin.setSuffix("mm")

        self.ov_spin = QtWidgets.QDoubleSpinBox()
        self.ov_spin.setRange(20.0, 80.0)
        self.ov_spin.setValue(45.0)
        self.ov_spin.setSingleStep(5.0)
        self.ov_spin.setPrefix("Ov ")
        self.ov_spin.setSuffix("°")

        thr_row.addWidget(self.draft_spin)
        thr_row.addWidget(self.min_w_spin)
        thr_row.addWidget(self.max_w_spin)
        thr_row.addWidget(self.ov_spin)
        cf.addRow("Limits:", thr_row)
        root.addWidget(cfg_box)

        # Scorecard KPI card
        self.score_card = QtWidgets.QLabel("Select a solid and click Run DFM Check.")
        self.score_card.setWordWrap(True)
        self.score_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.2px;"
        )
        root.addWidget(self.score_card)

        # Active overlay color legend strip
        self.legend_lbl = QtWidgets.QLabel()
        self.legend_lbl.setWordWrap(True)
        self.legend_lbl.setStyleSheet(
            "background:#1e293b;color:#e2e8f0;padding:5px 8px;border-radius:4px;font-size:10.8px;"
        )
        root.addWidget(self.legend_lbl)
        self._update_legend("draft")

        # Per-face diagnostics table (click row -> highlights FaceN in 3D!)
        self.face_table = QtWidgets.QTableWidget(0, 5)
        self.face_table.setHorizontalHeaderLabels(["Face", "Type", "Draft °", "Wall (mm)", "Finding"])
        fh = self.face_table.horizontalHeader()
        fh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        fh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        fh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        fh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        fh.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        self.face_table.verticalHeader().setVisible(False)
        self.face_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.face_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.face_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.face_table.itemClicked.connect(self._on_face_row_clicked)
        root.addWidget(self.face_table, 1)

        # Action footer
        btn_row = QtWidgets.QHBoxLayout()
        self.run_btn = QtWidgets.QPushButton("Run DFM Check")
        self.run_btn.setStyleSheet("font-weight:bold;padding:6px 12px;")
        self.run_btn.clicked.connect(self._run_analysis)
        self.restore_btn = QtWidgets.QPushButton("Restore Colors")
        self.restore_btn.clicked.connect(self._restore_colors)
        self.export_btn = QtWidgets.QPushButton("Export HTML...")
        self.export_btn.clicked.connect(self._export_html)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.run_btn, 1)
        btn_row.addWidget(self.restore_btn)
        btn_row.addWidget(self.export_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self.status_lbl = QtWidgets.QLabel("Click any face row to highlight that face in the 3D viewport.")
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _populate_solids(self):
        self.obj_combo.clear()
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        sel_obj, _ = _selected_obj_and_subs()
        sel_idx = 0
        for obj in doc.Objects:
            sh = getattr(obj, "Shape", None)
            if sh is None or sh.isNull() or not getattr(sh, "Solids", None):
                continue
            # Prefer visible top-level bodies / features
            if getattr(obj, "ViewObject", None) is not None and not obj.ViewObject.Visibility:
                if sel_obj is None or obj.Name != sel_obj.Name:
                    continue
            self.obj_combo.addItem(f"{obj.Label} ({len(sh.Faces)} faces)", obj.Name)
            if sel_obj is not None and obj.Name == sel_obj.Name:
                sel_idx = self.obj_combo.count() - 1
        if self.obj_combo.count() > 0:
            self.obj_combo.setCurrentIndex(sel_idx)
            self._active_obj = doc.getObject(str(self.obj_combo.currentData()))

    def _update_legend(self, mode: str):
        if mode == "thickness":
            txt = (
                "<b>Wall Thickness Map:</b> "
                "<span style='color:#f87171'>■ Thin (&lt;Min)</span> &nbsp; "
                "<span style='color:#34d399'>■ Nominal Wall</span> &nbsp; "
                "<span style='color:#fb923c'>■ Thick (&gt;Max Sink Risk)</span>"
            )
        elif mode == "overhang":
            txt = (
                "<b>3D-Print Overhang Map:</b> "
                "<span style='color:#34d399'>■ Self-Supporting</span> &nbsp; "
                "<span style='color:#fb923c'>■ Moderate Support (45–65°)</span> &nbsp; "
                "<span style='color:#f87171'>■ Steep/Bridge Support (&gt;65°)</span>"
            )
        else:
            txt = (
                "<b>Draft &amp; Undercut Map:</b> "
                "<span style='color:#34d399'>■ Positive Draft</span> &nbsp; "
                "<span style='color:#facc15'>■ Low/0° Draft</span> &nbsp; "
                "<span style='color:#f87171'>■ Undercut</span> &nbsp; "
                "<span style='color:#e879f9'>■ Straddle</span> &nbsp; "
                "<span style='color:#93c5fd'>■ Parting Flat</span>"
            )
        self.legend_lbl.setText(txt)

    def _on_mode_changed(self):
        mode = str(self.mode_combo.currentData() or "draft")
        self._update_legend(mode)
        if self._active_obj is not None and self._report is not None:
            apply_dfm_overlay(self._active_obj, self._report, mode=mode)
            self._populate_table(self._report, mode)

    def _run_analysis(self):
        doc = FreeCAD.ActiveDocument
        if doc is None or self.obj_combo.count() == 0:
            self.status_lbl.setText("No solid body found in the active document.")
            return
        obj = doc.getObject(str(self.obj_combo.currentData()))
        if obj is None:
            return
        self._active_obj = obj
        axis_key = str(self.axis_combo.currentData() or "+Z")
        _, pull_vec = self._PULL_AXES.get(axis_key, self._PULL_AXES["+Z"])
        mode = str(self.mode_combo.currentData() or "draft")
        try:
            rep = analyze_solid_dfm(
                obj,
                pull_direction=pull_vec,
                min_draft_deg=float(self.draft_spin.value()),
                min_wall_mm=float(self.min_w_spin.value()),
                max_wall_mm=float(self.max_w_spin.value()),
                max_overhang_deg=float(self.ov_spin.value()),
            )
            self._report = rep
            apply_dfm_overlay(obj, rep, mode=mode)
            self._update_legend(mode)
            self._populate_scorecard(rep)
            self._populate_table(rep, mode)
            self.status_lbl.setText(rep.recommendations[0] if rep.recommendations else rep.summary)
        except Exception as exc:
            self.status_lbl.setText(f"DFM Analysis Error: {exc}")

    def _populate_scorecard(self, rep: DfmAnalysisReport):
        import html as _html

        col_map = {"PASS": "#4ade80", "WARN": "#facc15", "FAIL": "#fb7185"}
        sc_col = "#4ade80" if rep.overall_score_pct >= 85 else ("#facc15" if rep.overall_score_pct >= 65 else "#fb7185")
        dx, dy, dz = rep.bounding_box_mm
        self.score_card.setText(
            f"<b style='color:#38bdf8'>{_html.escape(rep.object_label)}</b> "
            f"({dx:.1f}×{dy:.1f}×{dz:.1f} mm, {rep.volume_cm3:.1f} cm³) &nbsp;|&nbsp; "
            f"Score: <b style='color:{sc_col}'>{rep.overall_score_pct}/100</b><br>"
            f"Molding: <b style='color:{col_map[rep.molding_status]}'>{rep.molding_status}</b> &nbsp;|&nbsp; "
            f"CNC 3-Axis: <b style='color:{col_map[rep.cnc_status]}'>{rep.cnc_status}</b> &nbsp;|&nbsp; "
            f"3D Print: <b style='color:{col_map[rep.print3d_status]}'>{rep.print3d_status}</b><br>"
            f"Wall Range: <b>{rep.global_min_wall_mm:.2f}–{rep.global_max_wall_mm:.2f} mm</b> | "
            f"Undercuts: <b style='color:{'#fb7185' if rep.undercut_face_count else '#4ade80'}'>{rep.undercut_face_count}</b> | "
            f"Low Draft: <b>{rep.insufficient_draft_count}</b> | "
            f"Thin Walls: <b style='color:{'#fb7185' if rep.thin_wall_face_count else '#4ade80'}'>{rep.thin_wall_face_count}</b> | "
            f"Supports: <b>{rep.support_face_count}</b>"
        )

    def _populate_table(self, rep: DfmAnalysisReport, mode: str):
        # Prioritize flagged/problematic faces at the top of the table so engineers spot issues immediately!
        def _rank(f):
            if mode == "thickness":
                return (0 if f.thickness_zone == "thin" else (1 if f.thickness_zone == "thick" else 2), f.min_thickness_mm if f.min_thickness_mm > 0 else 999.0)
            if mode == "overhang":
                return (0 if f.needs_support else 1, -f.overhang_deg)
            return (0 if f.undercut else (1 if f.draft_zone == "insufficient" else (2 if f.draft_zone == "positive" else 3)), f.draft_angle_deg)

        sorted_faces = sorted(rep.faces, key=_rank)
        self.face_table.setRowCount(len(sorted_faces))
        for r, f in enumerate(sorted_faces):
            f_it = QtWidgets.QTableWidgetItem(f"Face{f.face_index}")
            f_it.setData(QtCore.Qt.UserRole, f.face_index)
            self.face_table.setItem(r, 0, f_it)
            self.face_table.setItem(r, 1, QtWidgets.QTableWidgetItem(f.surface_type))
            self.face_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{f.draft_angle_deg:+.1f}°"))
            w_txt = f"{f.min_thickness_mm:.2f}" if f.min_thickness_mm > 0 else "—"
            self.face_table.setItem(r, 3, QtWidgets.QTableWidgetItem(w_txt))

            if mode == "thickness":
                if f.thickness_zone == "thin":
                    msg, fg = f"THIN WALL (< {rep.min_wall_mm:.1f} mm)", "#fb7185"
                elif f.thickness_zone == "thick":
                    msg, fg = f"THICK BOSS (> {rep.max_wall_mm:.1f} mm)", "#fb923c"
                elif f.thickness_zone == "ok":
                    msg, fg = "Wall OK", "#4ade80"
                else:
                    msg, fg = "Unmeasured", "#94a3b8"
            elif mode == "overhang":
                if f.needs_support:
                    msg, fg = f"NEEDS SUPPORT ({f.overhang_deg:.0f}°)", "#fb7185" if f.overhang_deg >= 65 else "#fb923c"
                else:
                    msg, fg = f"Self-Supporting ({f.overhang_deg:.0f}°)", "#4ade80"
            else:
                if f.draft_zone == "negative":
                    msg, fg = "UNDERCUT (Slider/Flip)", "#fb7185"
                elif f.draft_zone == "straddle":
                    msg, fg = "STRADDLE (Split Parting)", "#e879f9"
                elif f.draft_zone == "insufficient":
                    msg, fg = f"LOW DRAFT (< {rep.min_draft_req_deg:.1f}°)", "#facc15"
                elif f.draft_zone == "positive":
                    msg, fg = "Positive Draft OK", "#4ade80"
                else:
                    msg, fg = "Parting Flat", "#93c5fd"

            m_it = QtWidgets.QTableWidgetItem(msg)
            m_it.setForeground(QtGui.QColor(fg))
            self.face_table.setItem(r, 4, m_it)
        self.face_table.resizeRowsToContents()

    def _on_face_row_clicked(self, item):
        if self._active_obj is None:
            return
        row = item.row()
        f_it = self.face_table.item(row, 0)
        if f_it is None:
            return
        face_name = f_it.text()
        try:
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Selection.addSelection(self._active_obj.Document.Name, self._active_obj.Name, face_name)
            self.status_lbl.setText(f"Highlighted {self._active_obj.Label}.{face_name} in 3D viewport.")
        except Exception:
            pass

    def _restore_colors(self):
        if self._active_obj is not None and clear_dfm_overlay(self._active_obj):
            self.status_lbl.setText(f"Restored original viewport colors on {self._active_obj.Label}.")
        else:
            self.status_lbl.setText("No DFM overlay active to restore.")

    def _export_html(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export DFM Manufacturability Report",
            f"dfm_report_{self._report.object_name}.html",
            "HTML Report (*.html)",
        )
        if path:
            export_dfm_report_html(self._report, path)
            self.status_lbl.setText(f"Exported DFM HTML scorecard -> {path}")


# ---------------------------------------------------------------------------
# 24.1 Structural Weldments & Extruded Aluminum Frame Builder Dialog
# ---------------------------------------------------------------------------
class WeldmentFrameDialog(QtWidgets.QDialog):
    """Interactive Structural Weldments & Extruded Aluminum Frame Builder with live Saw Cut-List & Nesting."""

    _PRESETS = [
        ("workbench", "Industrial Workbench / Table Frame"),
        ("cube_printer", "Enclosed Cube Frame (3D Printer / Robotics)"),
        ("cantilever_rack", "Cantilever Heavy Rack + Knee Braces"),
        ("equipment_skid", "Equipment Skid / Cross-Member Base"),
        ("selected", "Selected Sketch / 3D Wire Edges"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernWeldmentFrameDialog")
        self.setWindowTitle("Structural Weldments & Extruded Frame Builder")
        self.setMinimumSize(520, 565)
        self.resize(540, 585)
        self.setStyleSheet(_groupbox_qss("ModernWeldmentFrameDialog"))
        self._report: Optional[WeldmentCutListReport] = None
        self._build_ui()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Structural Weldments &amp; Extruded Frame Builder</b> "
            "<span style='color:#94a3b8'>— SHS · RHS · IPE · UPN · Angle · Pipe · T-Slot 2020–4080 · Auto Miters &amp; Saw Cut-List</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        cfg_box = QtWidgets.QGroupBox("Skeleton, Structural Profile && Corner Details")
        cf = QtWidgets.QFormLayout(cfg_box)
        cf.setVerticalSpacing(5)

        src_row = QtWidgets.QHBoxLayout()
        self.preset_combo = QtWidgets.QComboBox()
        for key, lbl in self._PRESETS:
            self.preset_combo.addItem(lbl, key)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        self.profile_combo = QtWidgets.QComboBox()
        for pid, spec in STRUCTURAL_PROFILES.items():
            self.profile_combo.addItem(spec.label, pid)
        default_idx = self.profile_combo.findData("SHS_40x40x3")
        if default_idx >= 0:
            self.profile_combo.setCurrentIndex(default_idx)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)

        src_row.addWidget(self.preset_combo, 1)
        src_row.addWidget(self.profile_combo, 1)
        cf.addRow("Frame:", src_row)

        dim_row = QtWidgets.QHBoxLayout()
        self.len_spin = QtWidgets.QDoubleSpinBox()
        self.len_spin.setRange(150.0, 12000.0)
        self.len_spin.setValue(1400.0)
        self.len_spin.setSingleStep(50.0)
        self.len_spin.setPrefix("L ")
        self.len_spin.setSuffix(" mm")

        self.wid_spin = QtWidgets.QDoubleSpinBox()
        self.wid_spin.setRange(150.0, 8000.0)
        self.wid_spin.setValue(750.0)
        self.wid_spin.setSingleStep(50.0)
        self.wid_spin.setPrefix("W ")
        self.wid_spin.setSuffix(" mm")

        self.hgt_spin = QtWidgets.QDoubleSpinBox()
        self.hgt_spin.setRange(150.0, 5000.0)
        self.hgt_spin.setValue(820.0)
        self.hgt_spin.setSingleStep(50.0)
        self.hgt_spin.setPrefix("H ")
        self.hgt_spin.setSuffix(" mm")

        dim_row.addWidget(self.len_spin)
        dim_row.addWidget(self.wid_spin)
        dim_row.addWidget(self.hgt_spin)
        cf.addRow("Size:", dim_row)

        trim_row = QtWidgets.QHBoxLayout()
        self.trim_combo = QtWidgets.QComboBox()
        self.trim_combo.addItem("Auto (45° Rail Miters + Butt Legs)", "auto")
        self.trim_combo.addItem("All 45° Bisector Miters", "miter")
        self.trim_combo.addItem("Square Butt Trims (90°)", "butt")
        self.trim_combo.addItem("Untrimmed Centerlines", "none")

        self.stock_spin = QtWidgets.QDoubleSpinBox()
        self.stock_spin.setRange(1000.0, 12000.0)
        self.stock_spin.setValue(6000.0)
        self.stock_spin.setSingleStep(500.0)
        self.stock_spin.setPrefix("Bar ")
        self.stock_spin.setSuffix(" mm")

        trim_row.addWidget(self.trim_combo, 1)
        trim_row.addWidget(self.stock_spin)
        cf.addRow("Corners:", trim_row)

        opt_row = QtWidgets.QHBoxLayout()
        self.braces_chk = QtWidgets.QCheckBox("Mid Braces")
        self.braces_chk.setChecked(True)
        self.gussets_chk = QtWidgets.QCheckBox("Corner Gussets (75 mm)")
        self.gussets_chk.setChecked(True)
        self.caps_chk = QtWidgets.QCheckBox("End-Caps / Baseplates")
        self.caps_chk.setChecked(True)
        opt_row.addWidget(self.braces_chk)
        opt_row.addWidget(self.gussets_chk)
        opt_row.addWidget(self.caps_chk)
        cf.addRow("Details:", opt_row)
        root.addWidget(cfg_box)

        self.kpi_card = QtWidgets.QLabel(
            "Configure a structural steel or T-slot aluminum frame and click <b>Build Weldment Frame</b>."
        )
        self.kpi_card.setWordWrap(True)
        self.kpi_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.2px;"
        )
        root.addWidget(self.kpi_card)

        self.nesting_lbl = QtWidgets.QLabel("Stock-Bar Nesting: ready (First-Fit Decreasing · 3.0 mm saw kerf)")
        self.nesting_lbl.setWordWrap(True)
        self.nesting_lbl.setStyleSheet(
            "background:#1e293b;color:#cbd5e1;padding:5px 8px;border-radius:4px;font-size:10.8px;"
        )
        root.addWidget(self.nesting_lbl)

        self.cut_table = QtWidgets.QTableWidget(0, 5)
        self.cut_table.setHorizontalHeaderLabels(["Item", "Qty", "Cut (mm)", "Miter Angles", "Mass (kg)"])
        ch = self.cut_table.horizontalHeader()
        ch.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        ch.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        ch.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        ch.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        ch.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.cut_table.verticalHeader().setVisible(False)
        self.cut_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.cut_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.cut_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        root.addWidget(self.cut_table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self.build_btn = QtWidgets.QPushButton("Build Weldment Frame")
        self.build_btn.setStyleSheet("font-weight:bold;padding:6px 12px;")
        self.build_btn.clicked.connect(self._build_frame)
        self.csv_btn = QtWidgets.QPushButton("Export CSV...")
        self.csv_btn.clicked.connect(self._export_csv)
        self.html_btn = QtWidgets.QPushButton("Shop HTML...")
        self.html_btn.clicked.connect(self._export_html)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.build_btn, 1)
        btn_row.addWidget(self.csv_btn)
        btn_row.addWidget(self.html_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self.status_lbl = QtWidgets.QLabel("Tip: Select any 2D/3D Sketch or Wire and choose 'Selected Sketch / 3D Wire Edges' to frame custom paths.")
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _on_preset_changed(self):
        is_sel = (str(self.preset_combo.currentData()) == "selected")
        for w in (self.len_spin, self.wid_spin, self.hgt_spin, self.braces_chk):
            w.setEnabled(not is_sel)

    def _on_profile_changed(self):
        pid = str(self.profile_combo.currentData() or "SHS_40x40x3")
        spec = STRUCTURAL_PROFILES.get(pid)
        if spec is not None:
            self.stock_spin.setValue(spec.stock_bar_mm)

    def _build_frame(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            doc = FreeCAD.newDocument("WeldmentProject")
        preset = str(self.preset_combo.currentData() or "workbench")
        pid = str(self.profile_combo.currentData() or "SHS_40x40x3")
        trim_mode = str(self.trim_combo.currentData() or "auto")

        custom_segs = None
        if preset == "selected":
            sel_objs = [s.Object for s in FreeCADGui.Selection.getSelectionEx() if getattr(s, "Object", None) is not None]
            custom_segs = extract_segments_from_objects(sel_objs)
            if not custom_segs:
                self.status_lbl.setText("No linear edges found in selection. Select a Sketch or 3D Wire first.")
                return

        try:
            grp, rep = build_weldment_frame(
                doc,
                segments=custom_segs,
                profile_id=pid,
                trim_mode=trim_mode,
                add_gussets=self.gussets_chk.isChecked(),
                add_end_caps=self.caps_chk.isChecked(),
                stock_bar_mm=float(self.stock_spin.value()),
                frame_name=f"Weldment_{pid}",
                preset=preset,
                length_mm=float(self.len_spin.value()),
                width_mm=float(self.wid_spin.value()),
                height_mm=float(self.hgt_spin.value()),
                add_mid_braces=self.braces_chk.isChecked(),
            )
            self._report = rep
            self._populate_report(rep)
            try:
                view = FreeCADGui.ActiveDocument.ActiveView
                view.viewIsometric()
                view.fitAll()
            except Exception:
                pass
            self.status_lbl.setText(f"Built {grp.Label} ({rep.member_count} members, {rep.gusset_count} gussets, {rep.endcap_count} caps/plates).")
        except Exception as exc:
            self.status_lbl.setText(f"Weldment Error: {exc}")

    def _populate_report(self, rep: WeldmentCutListReport):
        import html as _html

        yield_col = "#4ade80" if rep.overall_utilization_pct >= 80.0 else "#facc15"
        self.kpi_card.setText(
            f"<b style='color:#38bdf8'>{_html.escape(rep.profile_label)}</b> &nbsp;|&nbsp; "
            f"{_html.escape(rep.material)}<br>"
            f"Members: <b>{rep.member_count}</b> ({rep.total_length_m:.2f} m) &nbsp;|&nbsp; "
            f"Gussets: <b>{rep.gusset_count}</b> &nbsp;|&nbsp; "
            f"Caps/Plates: <b>{rep.endcap_count}</b><br>"
            f"Stock Bars ({rep.stock_bar_mm / 1000.0:.1f} m): <b style='color:{yield_col}'>{rep.bars_required} bars ({rep.overall_utilization_pct:.1f}% yield)</b> &nbsp;|&nbsp; "
            f"Total Mass: <b style='color:#fbbf24'>{rep.total_steel_mass_kg:.1f} kg</b>"
        )
        bar_bits = [
            f"Bar {b.bar_index}: {' + '.join(f'{c:.0f}' for c in b.cuts_mm)} mm (offcut {b.offcut_mm:.0f} mm)"
            for b in rep.stock_bars[:3]
        ]
        if len(rep.stock_bars) > 3:
            bar_bits.append(f"+ {len(rep.stock_bars) - 3} more bar(s)")
        self.nesting_lbl.setText("<b>Stock Nesting:</b> " + " &nbsp;|&nbsp; ".join(bar_bits))

        self.cut_table.setRowCount(len(rep.grouped_rows))
        for r, row in enumerate(rep.grouped_rows):
            self.cut_table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"#{row.item_no}"))
            q_it = QtWidgets.QTableWidgetItem(f"{row.quantity}×")
            q_it.setForeground(QtGui.QColor("#38bdf8"))
            self.cut_table.setItem(r, 1, q_it)
            self.cut_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{row.cut_length_mm:.1f}"))
            ang_txt = (
                f"{row.start_cut_deg:.0f}° / {row.end_cut_deg:.0f}° Miter"
                if (row.start_cut_deg < 89.0 or row.end_cut_deg < 89.0)
                else "90° / 90° Square"
            )
            a_it = QtWidgets.QTableWidgetItem(ang_txt)
            a_it.setForeground(QtGui.QColor("#fbbf24" if "Miter" in ang_txt else "#4ade80"))
            self.cut_table.setItem(r, 3, a_it)
            self.cut_table.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{row.total_mass_kg:.2f}"))
        self.cut_table.resizeRowsToContents()

    def _export_csv(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Weldment Cut-List CSV", f"cutlist_{self._report.profile_id}.csv", "CSV Files (*.csv)"
        )
        if path:
            export_cutlist_csv(self._report, path)
            self.status_lbl.setText(f"Exported Saw Cut-List CSV -> {path}")

    def _export_html(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Printable Shop Cut-List & Nesting HTML", f"shop_cutlist_{self._report.profile_id}.html", "HTML Report (*.html)"
        )
        if path:
            export_cutlist_html(self._report, path)
            self.status_lbl.setText(f"Exported Printable Shop Cut-List HTML -> {path}")


# ---------------------------------------------------------------------------
# 27.1 Smart Bolted Connection, Hole-Series & VDI 2230 Joint Dialog
# ---------------------------------------------------------------------------
class BoltedConnectionDialog(QtWidgets.QDialog):
    """Multi-part Hole-Series machining, auto-sized ISO hardware stack, and VDI 2230 joint verification."""

    _JOINT_PRESETS = [
        ("flange_blind_tapped", "Pipe Flange (Blind-Tapped)"),
        ("lap_plates_through_nut", "Two-Plate Lap (Through + Nut)"),
        ("selected_solids", "Selected Solids in Document"),
    ]

    _HEAD_TYPES = [
        ("iso4762_shcs", "ISO 4762 SHCS"),
        ("iso4017_hex_bolt", "ISO 4017 Hex Bolt"),
        ("iso10642_fshcs", "ISO 10642 Countersunk"),
    ]

    _RECESS_MODES = [
        ("counterbore", "Counterbore"),
        ("flush", "Flush Surface"),
        ("countersink", "90° Countersink"),
    ]

    _TERMINATIONS = [
        ("blind_tapped", "Blind Tapped"),
        ("through_nut", "Through + Hex Nut"),
    ]

    _FITS = [
        ("medium", "Medium Fit"),
        ("close", "Close Fit"),
        ("loose", "Loose Fit"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernBoltedConnectionDialog")
        self.setWindowTitle("Smart Bolted Connection & VDI 2230 Joint Studio")
        self.setMinimumSize(540, 570)
        self.resize(555, 590)
        self.setStyleSheet(_groupbox_qss("ModernBoltedConnectionDialog"))
        self._report: Optional[BoltedConnectionReport] = None
        self._build_ui()
        self._refresh_vdi_preview()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Smart Bolted Connection &amp; Hole-Series Generator</b> "
            "<span style='color:#94a3b8'>— ISO 273 Clearance · Counterbore · Blind Tap · VDI 2230 Torque &amp; Slip</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        cfg_box = QtWidgets.QGroupBox("Joint Stack, Fastener Spec && Applied Loads")
        cf = QtWidgets.QFormLayout(cfg_box)
        cf.setVerticalSpacing(5)

        self.joint_combo = QtWidgets.QComboBox()
        for key, lbl in self._JOINT_PRESETS:
            self.joint_combo.addItem(lbl, key)
        self.joint_combo.currentIndexChanged.connect(self._on_joint_changed)
        cf.addRow("Joint:", self.joint_combo)

        bolt_row = QtWidgets.QHBoxLayout()
        self.spec_combo = QtWidgets.QComboBox()
        for sp in ("M4", "M5", "M6", "M8", "M10", "M12", "M16", "M20", "M24"):
            self.spec_combo.addItem(sp, sp)
        self.spec_combo.setCurrentText("M8")
        self.spec_combo.currentIndexChanged.connect(self._refresh_vdi_preview)

        self.head_combo = QtWidgets.QComboBox()
        for hk, hlbl in self._HEAD_TYPES:
            self.head_combo.addItem(hlbl, hk)
        self.head_combo.currentIndexChanged.connect(self._on_head_changed)

        self.grade_combo = QtWidgets.QComboBox()
        for gk in BOLT_PROPERTY_CLASSES:
            self.grade_combo.addItem(f"Class {gk}" if gk[0].isdigit() else gk, gk)
        self.grade_combo.setCurrentIndex(1)  # Class 10.9 default
        self.grade_combo.currentIndexChanged.connect(self._refresh_vdi_preview)

        bolt_row.addWidget(self.spec_combo)
        bolt_row.addWidget(self.head_combo, 1)
        bolt_row.addWidget(self.grade_combo)
        cf.addRow("Bolt:", bolt_row)

        hole_row = QtWidgets.QHBoxLayout()
        self.recess_combo = QtWidgets.QComboBox()
        for rk, rlbl in self._RECESS_MODES:
            self.recess_combo.addItem(rlbl, rk)
        self.term_combo = QtWidgets.QComboBox()
        for tk, tlbl in self._TERMINATIONS:
            self.term_combo.addItem(tlbl, tk)
        self.term_combo.currentIndexChanged.connect(self._refresh_vdi_preview)
        self.fit_combo = QtWidgets.QComboBox()
        for fk, flbl in self._FITS:
            self.fit_combo.addItem(flbl, fk)

        hole_row.addWidget(self.recess_combo, 1)
        hole_row.addWidget(self.term_combo, 1)
        hole_row.addWidget(self.fit_combo, 1)
        cf.addRow("Holes:", hole_row)

        pat_row = QtWidgets.QHBoxLayout()
        self.count_spin = QtWidgets.QSpinBox()
        self.count_spin.setRange(1, 32)
        self.count_spin.setValue(8)
        self.count_spin.setSuffix(" bolts")
        self.count_spin.valueChanged.connect(self._refresh_vdi_preview)

        self.pcd_spin = QtWidgets.QDoubleSpinBox()
        self.pcd_spin.setRange(20.0, 2000.0)
        self.pcd_spin.setValue(110.0)
        self.pcd_spin.setSingleStep(5.0)
        self.pcd_spin.setPrefix("PCD ")
        self.pcd_spin.setSuffix(" mm")

        self.pitch_y_spin = QtWidgets.QDoubleSpinBox()
        self.pitch_y_spin.setRange(20.0, 2000.0)
        self.pitch_y_spin.setValue(70.0)
        self.pitch_y_spin.setSingleStep(5.0)
        self.pitch_y_spin.setPrefix("Py ")
        self.pitch_y_spin.setSuffix(" mm")
        self.pitch_y_spin.setEnabled(False)

        pat_row.addWidget(self.count_spin)
        pat_row.addWidget(self.pcd_spin, 1)
        pat_row.addWidget(self.pitch_y_spin, 1)
        cf.addRow("Pattern:", pat_row)

        load_row = QtWidgets.QHBoxLayout()
        self.fa_spin = QtWidgets.QDoubleSpinBox()
        self.fa_spin.setRange(0.0, 5000.0)
        self.fa_spin.setValue(18.0)
        self.fa_spin.setSingleStep(2.0)
        self.fa_spin.setPrefix("FA ")
        self.fa_spin.setSuffix(" kN")
        self.fa_spin.valueChanged.connect(self._refresh_vdi_preview)

        self.fq_spin = QtWidgets.QDoubleSpinBox()
        self.fq_spin.setRange(0.0, 5000.0)
        self.fq_spin.setValue(6.0)
        self.fq_spin.setSingleStep(2.0)
        self.fq_spin.setPrefix("FQ ")
        self.fq_spin.setSuffix(" kN")
        self.fq_spin.valueChanged.connect(self._refresh_vdi_preview)

        self.washer_chk = QtWidgets.QCheckBox("Top Washer")
        self.washer_chk.setChecked(True)
        self.cutaway_chk = QtWidgets.QCheckBox("90° Cutaway")
        self.cutaway_chk.setChecked(False)

        load_row.addWidget(self.fa_spin, 1)
        load_row.addWidget(self.fq_spin, 1)
        load_row.addWidget(self.washer_chk)
        load_row.addWidget(self.cutaway_chk)
        cf.addRow("Loads:", load_row)
        root.addWidget(cfg_box)

        self.kpi_card = QtWidgets.QLabel("Calculating VDI 2230 preload and tightening torque...")
        self.kpi_card.setWordWrap(True)
        self.kpi_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.2px;"
        )
        root.addWidget(self.kpi_card)

        self.bom_table = QtWidgets.QTableWidget(0, 5)
        self.bom_table.setHorizontalHeaderLabels(["Item", "Component / Machining Callout", "Standard / Spec", "Qty", "Mass (g)"])
        bh = self.bom_table.horizontalHeader()
        bh.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        bh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.bom_table.verticalHeader().setVisible(False)
        self.bom_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.bom_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.bom_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        root.addWidget(self.bom_table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self.build_btn = QtWidgets.QPushButton("Build Bolted Joint")
        self.build_btn.setStyleSheet("font-weight:bold;padding:6px 12px;")
        self.build_btn.clicked.connect(self._build_joint)
        self.csv_btn = QtWidgets.QPushButton("Export CSV...")
        self.csv_btn.clicked.connect(self._export_csv)
        self.html_btn = QtWidgets.QPushButton("Joint HTML...")
        self.html_btn.clicked.connect(self._export_html)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.build_btn, 1)
        btn_row.addWidget(self.csv_btn)
        btn_row.addWidget(self.html_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self.status_lbl = QtWidgets.QLabel(
            "Tip: Enable '90° Cutaway' to slice clamped plates along two bolt axes and inspect counterbore & blind tap depth."
        )
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _on_joint_changed(self):
        preset = str(self.joint_combo.currentData())
        is_lap = preset == "lap_plates_through_nut"
        self.pitch_y_spin.setEnabled(is_lap)
        self.pcd_spin.setPrefix("Px " if is_lap else "PCD ")
        if is_lap:
            self.head_combo.setCurrentIndex(1)  # ISO 4017 Hex Bolt
            self.recess_combo.setCurrentIndex(1)  # Flush Surface
            self.term_combo.setCurrentIndex(1)  # Through + Hex Nut
            self.count_spin.setValue(4)
            self.pcd_spin.setValue(80.0)
        elif preset == "flange_blind_tapped":
            self.head_combo.setCurrentIndex(0)  # ISO 4762 SHCS
            self.recess_combo.setCurrentIndex(0)  # Counterbore
            self.term_combo.setCurrentIndex(0)  # Blind Tapped
            self.count_spin.setValue(8)
            self.pcd_spin.setValue(110.0)
        self._refresh_vdi_preview()

    def _on_head_changed(self):
        if str(self.head_combo.currentData()) == "iso10642_fshcs":
            self.recess_combo.setCurrentIndex(2)  # 90° Countersink
        self._refresh_vdi_preview()

    def _refresh_vdi_preview(self):
        spec = str(self.spec_combo.currentData() or "M8")
        grade = str(self.grade_combo.currentData() or "10.9")
        head = str(self.head_combo.currentData() or "iso4762_shcs")
        n_bolts = int(self.count_spin.value())
        d = float(HOLE_SERIES_SPECS.get(spec, HOLE_SERIES_SPECS["M8"])["close"])
        est_eng = 1.5 * float(spec[1:]) if spec.startswith("M") else d
        vdi = evaluate_bolted_joint_vdi2230(
            spec=spec,
            bolt_count=n_bolts,
            grade=grade,
            head_type=head,
            thread_engagement_mm=est_eng,
            axial_load_kn=float(self.fa_spin.value()),
            shear_load_kn=float(self.fq_spin.value()),
        )
        self._update_kpi_label(vdi, headline=f"{n_bolts}× {spec} · Class {grade}")

    def _update_kpi_label(self, vdi, headline: str):
        import html as _html

        col = {"PASS": "#4ade80", "WARN": "#facc15", "FAIL": "#f87171"}.get(vdi.status, "#f8fafc")
        self.kpi_card.setText(
            f"<b style='color:#38bdf8'>{_html.escape(headline)}</b> &nbsp;|&nbsp; "
            f"VDI 2230: <b style='color:{col}'>{vdi.status}</b><br>"
            f"Torque: <b style='color:#fbbf24'>{vdi.tightening_torque_nm:.1f} N·m</b> &nbsp;|&nbsp; "
            f"Preload F<sub>M</sub>: <b>{vdi.preload_per_bolt_kn:.2f} kN</b> ({vdi.total_clamp_kn:.1f} kN tot) &nbsp;|&nbsp; "
            f"Residual: <b>{vdi.residual_clamp_kn:.1f} kN</b><br>"
            f"Safety: SF<sub>yield</sub>=<b>{vdi.sf_yield:.2f}</b> &bull; "
            f"SF<sub>clamp</sub>=<b>{vdi.sf_clamp:.2f}</b> &bull; "
            f"SF<sub>slip</sub>=<b>{vdi.sf_slip:.2f}</b> &nbsp;|&nbsp; "
            f"Eng: <b>{vdi.thread_engagement_mm:.1f} mm</b>"
        )

    def _build_joint(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            doc = FreeCAD.newDocument("BoltedJointProject")
        preset = str(self.joint_combo.currentData() or "flange_blind_tapped")
        spec = str(self.spec_combo.currentData() or "M8")
        grade = str(self.grade_combo.currentData() or "10.9")
        head = str(self.head_combo.currentData() or "iso4762_shcs")
        recess = str(self.recess_combo.currentData() or "counterbore")
        term = str(self.term_combo.currentData() or "blind_tapped")
        fit = str(self.fit_combo.currentData() or "medium")
        pat_mode = "rect_array" if preset == "lap_plates_through_nut" else "bolt_circle"

        sel_solids = None
        if preset == "selected_solids":
            sel_solids = [
                s.Object
                for s in FreeCADGui.Selection.getSelectionEx()
                if getattr(s, "Object", None) is not None and getattr(s.Object, "Shape", None) is not None
            ]

        try:
            grp, rep = build_bolted_connection(
                doc,
                preset=preset,
                solids=sel_solids,
                spec=spec,
                grade=grade,
                head_type=head,
                head_recess=recess,
                termination=term,
                clearance_fit=fit,
                pattern_mode=pat_mode,
                bolt_count=int(self.count_spin.value()),
                pcd_mm=float(self.pcd_spin.value()),
                rect_nx=2,
                rect_ny=2,
                pitch_x_mm=float(self.pcd_spin.value()),
                pitch_y_mm=float(self.pitch_y_spin.value()),
                add_top_washer=self.washer_chk.isChecked(),
                add_bottom_washer=True,
                axial_load_kn=float(self.fa_spin.value()),
                shear_load_kn=float(self.fq_spin.value()),
                section_cutaway=self.cutaway_chk.isChecked(),
            )
            self._populate_report(rep)
            try:
                view = FreeCADGui.ActiveDocument.ActiveView
                view.viewIsometric()
                view.fitAll()
            except Exception:
                pass
            self.status_lbl.setText(
                f"Built {grp.Label} — Total grip {rep.total_grip_mm:.1f} mm, auto bolt length {rep.bolt_length_mm:g} mm ({rep.total_hardware_mass_g:.1f} g)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Bolted Joint Error: {exc}")

    def _populate_report(self, rep: BoltedConnectionReport):
        self._report = rep
        if rep.vdi_check is not None:
            head_lbl = dict(self._HEAD_TYPES).get(rep.head_type, rep.head_type)
            self._update_kpi_label(
                rep.vdi_check,
                headline=f"{rep.bolt_count}× {head_lbl} {rep.spec} × {rep.bolt_length_mm:g} mm · Class {rep.vdi_check.grade}",
            )

        rows_total = len(rep.bom_items) + len(rep.layers)
        self.bom_table.setRowCount(rows_total)
        r = 0
        for item in rep.bom_items:
            self.bom_table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"#{item.item_no}"))
            self.bom_table.setItem(r, 1, QtWidgets.QTableWidgetItem(item.part_label))
            self.bom_table.setItem(r, 2, QtWidgets.QTableWidgetItem(item.standard))
            q_it = QtWidgets.QTableWidgetItem(f"{item.quantity}×")
            q_it.setForeground(QtGui.QColor("#38bdf8"))
            self.bom_table.setItem(r, 3, q_it)
            self.bom_table.setItem(r, 4, QtWidgets.QTableWidgetItem(f"{item.total_mass_g:.1f}"))
            r += 1
        for idx, layer in enumerate(rep.layers):
            h_it = QtWidgets.QTableWidgetItem(f"H{idx + 1}")
            h_it.setForeground(QtGui.QColor("#fbbf24"))
            self.bom_table.setItem(r, 0, h_it)
            self.bom_table.setItem(r, 1, QtWidgets.QTableWidgetItem(f"{layer.label}: {layer.hole_callout}"))
            self.bom_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"t={layer.thickness_mm:.1f}mm"))
            self.bom_table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{rep.bolt_count}×"))
            self.bom_table.setItem(r, 4, QtWidgets.QTableWidgetItem("—"))
            r += 1
        self.bom_table.resizeRowsToContents()

    def _export_csv(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Bolted Joint BOM & Hole Schedule CSV", f"bolted_joint_{self._report.spec}.csv", "CSV Files (*.csv)"
        )
        if path:
            export_bolted_joint_csv(self._report, path)
            self.status_lbl.setText(f"Exported Bolted Joint CSV -> {path}")

    def _export_html(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export VDI 2230 Bolted Joint Engineering HTML", f"vdi2230_joint_{self._report.spec}.html", "HTML Report (*.html)"
        )
        if path:
            export_bolted_joint_html(self._report, path)
            self.status_lbl.setText(f"Exported VDI 2230 Joint HTML -> {path}")


# ---------------------------------------------------------------------------
# 29.1 Power Transmission Studio (Involute Gears, Planetary & Timing Belts)
# ---------------------------------------------------------------------------
class PowerTransmissionDialog(QtWidgets.QDialog):
    """Parametric Involute Spur, Helical & Planetary Gears + Synchronous Timing Belt Studio."""

    _MODES = [
        ("spur_pair", "Spur Gear Pair (External)"),
        ("helical_pair", "Helical Gear Pair (Quiet Helical)"),
        ("planetary_stage", "Epicyclic Planetary Stage (Sun + Planets + Ring)"),
        ("timing_belt_drive", "Synchronous Timing Pulley & 3D Belt (GT2 / HTD / T5)"),
    ]

    _BORE_TYPES = [
        ("din6885_keyway", "DIN 6885 Keyway"),
        ("d_flat", "Stepper D-Flat"),
        ("plain_bore", "Plain Bore"),
        ("solid", "Solid / Pilot"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernPowerTransmissionDialog")
        self.setWindowTitle("Power Transmission Studio — Involute Gears, Planetary, Timing Belts & ISO 6336")
        self.setMinimumSize(550, 560)
        self.resize(565, 585)
        self.setStyleSheet(_groupbox_qss("ModernPowerTransmissionDialog"))
        self._report: Optional[PowerTransmissionReport] = None
        self._build_ui()
        self._on_mode_changed()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Power Transmission Studio</b> "
            "<span style='color:#94a3b8'>— Involute Spur/Helical/Planetary · GT2/HTD/T5 Belt Drives · DIN 6885 · ISO 6336</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        cfg_box = QtWidgets.QGroupBox("Gear && Synchronous Belt Drive Parameters")
        cf = QtWidgets.QFormLayout(cfg_box)
        cf.setVerticalSpacing(5)

        self.mode_combo = QtWidgets.QComboBox()
        for mkey, mlbl in self._MODES:
            self.mode_combo.addItem(mlbl, mkey)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        cf.addRow("Drive Mode:", self.mode_combo)

        t_row = QtWidgets.QHBoxLayout()
        self.z1_spin = QtWidgets.QSpinBox()
        self.z1_spin.setRange(8, 120)
        self.z1_spin.setValue(18)
        self.z1_spin.setPrefix("Z1 ")
        self.z1_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.z2_spin = QtWidgets.QSpinBox()
        self.z2_spin.setRange(10, 200)
        self.z2_spin.setValue(42)
        self.z2_spin.setPrefix("Z2 ")
        self.z2_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.planet_spin = QtWidgets.QSpinBox()
        self.planet_spin.setRange(2, 6)
        self.planet_spin.setValue(3)
        self.planet_spin.setSuffix(" planets")
        self.planet_spin.valueChanged.connect(self._refresh_kpi_preview)

        t_row.addWidget(self.z1_spin, 1)
        t_row.addWidget(self.z2_spin, 1)
        t_row.addWidget(self.planet_spin, 1)
        cf.addRow("Teeth:", t_row)

        g_row = QtWidgets.QHBoxLayout()
        self.mod_spin = QtWidgets.QDoubleSpinBox()
        self.mod_spin.setRange(0.5, 12.0)
        self.mod_spin.setSingleStep(0.5)
        self.mod_spin.setValue(2.0)
        self.mod_spin.setPrefix("m ")
        self.mod_spin.setSuffix(" mm")
        self.mod_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.helix_spin = QtWidgets.QDoubleSpinBox()
        self.helix_spin.setRange(0.0, 35.0)
        self.helix_spin.setSingleStep(2.0)
        self.helix_spin.setValue(18.0)
        self.helix_spin.setPrefix("β ")
        self.helix_spin.setSuffix("°")
        self.helix_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.width_spin = QtWidgets.QDoubleSpinBox()
        self.width_spin.setRange(4.0, 80.0)
        self.width_spin.setSingleStep(2.0)
        self.width_spin.setValue(16.0)
        self.width_spin.setPrefix("b ")
        self.width_spin.setSuffix(" mm")
        self.width_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.belt_combo = QtWidgets.QComboBox()
        for pk, pv in TIMING_BELT_PROFILES.items():
            self.belt_combo.addItem(pv["name"], pk)
        self.belt_combo.setCurrentIndex(1)  # HTD_5M
        self.belt_combo.currentIndexChanged.connect(self._refresh_kpi_preview)

        self.center_spin = QtWidgets.QDoubleSpinBox()
        self.center_spin.setRange(40.0, 800.0)
        self.center_spin.setSingleStep(5.0)
        self.center_spin.setValue(140.0)
        self.center_spin.setPrefix("C ")
        self.center_spin.setSuffix(" mm")
        self.center_spin.valueChanged.connect(self._refresh_kpi_preview)

        g_row.addWidget(self.mod_spin)
        g_row.addWidget(self.helix_spin)
        g_row.addWidget(self.width_spin)
        g_row.addWidget(self.belt_combo, 1)
        g_row.addWidget(self.center_spin)
        cf.addRow("Geometry:", g_row)

        s_row = QtWidgets.QHBoxLayout()
        self.b1_spin = QtWidgets.QDoubleSpinBox()
        self.b1_spin.setRange(4.0, 80.0)
        self.b1_spin.setValue(12.0)
        self.b1_spin.setPrefix("d1 ")
        self.b1_spin.setSuffix("mm")

        self.b2_spin = QtWidgets.QDoubleSpinBox()
        self.b2_spin.setRange(4.0, 80.0)
        self.b2_spin.setValue(16.0)
        self.b2_spin.setPrefix("d2 ")
        self.b2_spin.setSuffix("mm")

        self.bore_type_combo = QtWidgets.QComboBox()
        for bk, blbl in self._BORE_TYPES:
            self.bore_type_combo.addItem(blbl, bk)

        self.mat1_combo = QtWidgets.QComboBox()
        self.mat2_combo = QtWidgets.QComboBox()
        for mk, mv in GEAR_MATERIALS.items():
            self.mat1_combo.addItem(mv["name"], mk)
            self.mat2_combo.addItem(mv["name"], mk)
        self.mat2_combo.setCurrentIndex(1)  # C45
        self.mat1_combo.currentIndexChanged.connect(self._refresh_kpi_preview)
        self.mat2_combo.currentIndexChanged.connect(self._refresh_kpi_preview)

        s_row.addWidget(self.b1_spin)
        s_row.addWidget(self.b2_spin)
        s_row.addWidget(self.bore_type_combo, 1)
        cf.addRow("Shaft Bores:", s_row)

        m_row = QtWidgets.QHBoxLayout()
        m_row.addWidget(self.mat1_combo, 1)
        m_row.addWidget(self.mat2_combo, 1)
        cf.addRow("Materials:", m_row)

        l_row = QtWidgets.QHBoxLayout()
        self.power_spin = QtWidgets.QDoubleSpinBox()
        self.power_spin.setRange(0.05, 250.0)
        self.power_spin.setSingleStep(0.5)
        self.power_spin.setValue(1.50)
        self.power_spin.setSuffix(" kW")
        self.power_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.rpm_spin = QtWidgets.QDoubleSpinBox()
        self.rpm_spin.setRange(10.0, 12000.0)
        self.rpm_spin.setSingleStep(50.0)
        self.rpm_spin.setValue(1450.0)
        self.rpm_spin.setSuffix(" rpm")
        self.rpm_spin.valueChanged.connect(self._refresh_kpi_preview)

        self.ka_spin = QtWidgets.QDoubleSpinBox()
        self.ka_spin.setRange(1.0, 2.25)
        self.ka_spin.setSingleStep(0.05)
        self.ka_spin.setValue(1.25)
        self.ka_spin.setPrefix("KA ")
        self.ka_spin.valueChanged.connect(self._refresh_kpi_preview)

        l_row.addWidget(self.power_spin, 1)
        l_row.addWidget(self.rpm_spin, 1)
        l_row.addWidget(self.ka_spin)
        cf.addRow("Operating:", l_row)
        root.addWidget(cfg_box)

        self.kpi_card = QtWidgets.QLabel("Computing ISO 6336 gear stress and contact ratio...")
        self.kpi_card.setWordWrap(True)
        self.kpi_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.2px;"
        )
        root.addWidget(self.kpi_card)

        self.parts_table = QtWidgets.QTableWidget(0, 5)
        self.parts_table.setHorizontalHeaderLabels(["Item", "Component", "Geometry / Bore Spec", "Pitch / OD", "Mass (g)"])
        ph = self.parts_table.horizontalHeader()
        ph.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        ph.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        ph.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.parts_table.verticalHeader().setVisible(False)
        self.parts_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.parts_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.parts_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        root.addWidget(self.parts_table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self.build_btn = QtWidgets.QPushButton("Build 3D Drive")
        self.build_btn.setStyleSheet("font-weight:bold;padding:6px 12px;")
        self.build_btn.clicked.connect(self._build_drive)
        self.csv_btn = QtWidgets.QPushButton("Export CSV...")
        self.csv_btn.clicked.connect(self._export_csv)
        self.html_btn = QtWidgets.QPushButton("Drive HTML...")
        self.html_btn.clicked.connect(self._export_html)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.build_btn, 1)
        btn_row.addWidget(self.csv_btn)
        btn_row.addWidget(self.html_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self.status_lbl = QtWidgets.QLabel(
            "Select Spur, Helical, Epicyclic Planetary, or Synchronous Timing Belt Drive and click Build 3D Drive."
        )
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _on_mode_changed(self):
        mode = str(self.mode_combo.currentData() or "spur_pair")
        is_belt = mode == "timing_belt_drive"
        is_helical = mode == "helical_pair"
        is_planet = mode == "planetary_stage"
        self.mod_spin.setVisible(not is_belt)
        self.mod_spin.setEnabled(not is_belt)
        self.helix_spin.setVisible(not is_belt)
        self.helix_spin.setEnabled(is_helical)
        self.planet_spin.setVisible(is_planet)
        self.planet_spin.setEnabled(is_planet)
        self.belt_combo.setVisible(is_belt)
        self.belt_combo.setEnabled(is_belt)
        self.center_spin.setVisible(is_belt)
        self.center_spin.setEnabled(is_belt)
        self.mat1_combo.setEnabled(not is_belt)
        self.mat2_combo.setEnabled(not is_belt)
        self._refresh_kpi_preview()

    def _refresh_kpi_preview(self):
        import html as _html

        mode = str(self.mode_combo.currentData() or "spur_pair")
        z1 = int(self.z1_spin.value())
        z2 = int(self.z2_spin.value())
        w_b = float(self.width_spin.value())
        pwr = float(self.power_spin.value())
        rpm = float(self.rpm_spin.value())
        ka = float(self.ka_spin.value())
        if mode == "timing_belt_drive":
            chk = evaluate_timing_belt_drive(
                z1=z1,
                z2=z2,
                profile_id=str(self.belt_combo.currentData() or "HTD_5M"),
                belt_width_mm=w_b,
                nominal_center_mm=float(self.center_spin.value()),
                power_kw=pwr,
                rpm_in=rpm,
                ka_factor=ka,
            )
            col = {"PASS": "#4ade80", "WARN": "#facc15", "FAIL": "#f87171"}.get(chk.status, "#f8fafc")
            self.kpi_card.setText(
                f"<b style='color:#38bdf8'>{_html.escape(chk.belt_profile)} · {chk.belt_teeth}T (L={chk.belt_pitch_length_mm:.1f} mm)</b>"
                f" &nbsp;|&nbsp; Status: <b style='color:{col}'>{chk.status}</b><br>"
                f"Ratio u=<b>{chk.ratio_u:.2f}:1</b> | Exact Center C=<b>{chk.exact_center_distance_mm:.2f} mm</b> | "
                f"Wrap=<b>{chk.wrap_angle_small_deg:.0f}°</b> ({chk.teeth_in_mesh} teeth)<br>"
                f"Pull F<sub>e</sub>=<b>{chk.effective_pull_n:.0f} N</b> | "
                f"Shaft Load=<b>{chk.shaft_load_n:.0f} N</b> | "
                f"Belt SF=<b>{chk.sf_belt:.2f}</b>"
            )
        else:
            helix = float(self.helix_spin.value()) if mode == "helical_pair" else 0.0
            n_pl = int(self.planet_spin.value()) if mode == "planetary_stage" else 1
            chk = evaluate_gear_pair_iso6336(
                z1=z1,
                z2=z2,
                module_mm=float(self.mod_spin.value()),
                helix_angle_deg=helix,
                face_width_mm=w_b,
                mat1_id=str(self.mat1_combo.currentData() or "steel_16mncr5"),
                mat2_id=str(self.mat2_combo.currentData() or "steel_c45"),
                power_kw=pwr,
                rpm_in=rpm,
                ka_factor=ka,
                load_share_branches=n_pl,
            )
            col = {"PASS": "#4ade80", "WARN": "#facc15", "FAIL": "#f87171"}.get(chk.status, "#f8fafc")
            min_sf = min(chk.sf_1, chk.sf_2)
            self.kpi_card.setText(
                f"<b style='color:#38bdf8'>ISO 6336 Gear Check · Ratio {chk.ratio_u:.2f}:1</b>"
                f" &nbsp;|&nbsp; Status: <b style='color:{col}'>{chk.status}</b><br>"
                f"Center a=<b>{chk.center_distance_mm:.2f} mm</b> | "
                f"ε<sub>γ</sub>=<b>{chk.total_contact_ratio:.2f}</b> | "
                f"Torque: <b>{chk.torque_pinion_nm:.1f} → {chk.torque_wheel_nm:.1f} N·m</b><br>"
                f"Root Bending σ<sub>F</sub>=<b>{max(chk.sigma_f1_mpa, chk.sigma_f2_mpa):.0f} MPa</b> (SF=<b>{min_sf:.2f}</b>) | "
                f"Pitting σ<sub>H</sub>=<b>{chk.sigma_h_mpa:.0f} MPa</b> (SH=<b>{chk.sh:.2f}</b>)"
            )

    def _build_drive(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            doc = FreeCAD.newDocument("PowerTransmissionProject")
        mode = str(self.mode_combo.currentData() or "spur_pair")
        try:
            grp, rep = build_power_transmission_drive(
                doc,
                mode=mode,
                z1=int(self.z1_spin.value()),
                z2=int(self.z2_spin.value()),
                module_mm=float(self.mod_spin.value()),
                helix_angle_deg=float(self.helix_spin.value()),
                face_width_mm=float(self.width_spin.value()),
                planet_count=int(self.planet_spin.value()),
                belt_profile=str(self.belt_combo.currentData() or "HTD_5M"),
                belt_width_mm=float(self.width_spin.value()),
                nominal_center_mm=float(self.center_spin.value()),
                bore1_mm=float(self.b1_spin.value()),
                bore2_mm=float(self.b2_spin.value()),
                bore_type=str(self.bore_type_combo.currentData() or "din6885_keyway"),
                mat1_id=str(self.mat1_combo.currentData() or "steel_16mncr5"),
                mat2_id=str(self.mat2_combo.currentData() or "steel_c45"),
                power_kw=float(self.power_spin.value()),
                rpm_in=float(self.rpm_spin.value()),
                ka_factor=float(self.ka_spin.value()),
            )
            self._populate_report(rep)
            try:
                view = FreeCADGui.ActiveDocument.ActiveView
                view.viewIsometric()
                view.fitAll()
            except Exception:
                pass
            self.status_lbl.setText(
                f"Built {grp.Label}: ratio {rep.ratio:.2f}:1, center {rep.center_distance_mm:.2f} mm, {len(rep.parts)} parts ({rep.total_mass_g:.1f} g)."
            )
        except Exception as exc:
            self.status_lbl.setText(f"Power Transmission Error: {exc}")

    def _populate_report(self, rep: PowerTransmissionReport):
        self._report = rep
        self.parts_table.setRowCount(len(rep.parts))
        for r, row in enumerate(rep.parts):
            self.parts_table.setItem(r, 0, QtWidgets.QTableWidgetItem(row.item_id))
            self.parts_table.setItem(r, 1, QtWidgets.QTableWidgetItem(row.name))
            self.parts_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{row.spec} | {row.bore_callout}"))
            self.parts_table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{row.pitch_diam_mm:.1f}/{row.outer_diam_mm:.1f}mm"))
            m_it = QtWidgets.QTableWidgetItem(f"{row.mass_g:.1f}")
            m_it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.parts_table.setItem(r, 4, m_it)
        self.parts_table.resizeRowsToContents()
        self._refresh_kpi_preview()

    def _export_csv(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Power Transmission BOM CSV", f"power_transmission_{self._report.mode}.csv", "CSV Files (*.csv)"
        )
        if path:
            export_power_transmission_csv(self._report, path)
            self.status_lbl.setText(f"Exported Power Transmission CSV -> {path}")

    def _export_html(self):
        if self._report is None:
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export ISO 6336 / Timing Belt Drive Report HTML", f"power_transmission_{self._report.mode}.html", "HTML Report (*.html)"
        )
        if path:
            export_power_transmission_html(self._report, path)
            self.status_lbl.setText(f"Exported Power Transmission Report -> {path}")

