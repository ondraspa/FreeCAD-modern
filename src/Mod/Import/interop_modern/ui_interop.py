# SPDX-License-Identifier: LGPL-2.1-or-later

"""Qt GUI dialogs for the Universal Export & Interop Studio and Smart Import Doctor."""

from __future__ import annotations

import os
import tempfile
from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from .format_2d_fab import discover_dwg_converters, export_clean_2d_dxf, export_clean_2d_svg
from .format_3mf import discover_installed_slicers, export_3mf, send_to_slicer
from .format_gltf_usdz import export_glb, export_usdz
from .import_doctor import diagnose_import_file, smart_import_file
from .normal_tessellator import collect_exportable_objects
from .release_pack import RELEASE_PRESETS, export_release_pack


class ExportInteropStudioDialog(QtWidgets.QDialog):
    """Unified Export & Interop Studio for 3MF, Slicer Handoff, GLB, USDZ, 1:1 DXF/SVG & Release Packs."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernInteropStudioDialog")
        self.setWindowTitle("Export & Interop Studio")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(
            """
            #ModernInteropStudioDialog QGroupBox {
                margin-top: 16px;
                padding: 8px;
            }
            #ModernInteropStudioDialog QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 6px;
                top: 0px;
                padding: 0 3px;
            }
            """
        )
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QtWidgets.QLabel(
            "<b>Universal Export &amp; Interop Studio</b><br>"
            "<span style='color:#94a3b8'>Multi-color 3MF, exact-normal PBR glTF/GLB &amp; Apple USDZ, "
            "1:1 layered laser/CNC DXF/SVG, Slicer handoff &amp; Release Packs.</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        # 1. Tessellation quality & target scope
        q_box = QtWidgets.QGroupBox("Mesh Quality && Target Scope")
        qf = QtWidgets.QFormLayout(q_box)
        self.quality_combo = QtWidgets.QComboBox()
        self.quality_combo.addItem("Draft (0.25 mm chordal — fastest)", 0.25)
        self.quality_combo.addItem("Standard CAD (0.10 mm — balanced)", 0.10)
        self.quality_combo.addItem("Fine 3D Print / Render (0.04 mm — smooth curves)", 0.04)
        self.quality_combo.setCurrentIndex(1)
        qf.addRow("Tessellation:", self.quality_combo)

        self.sel_only_check = QtWidgets.QCheckBox("Export only currently selected objects (if any)")
        self.sel_only_check.setChecked(False)
        qf.addRow("Scope:", self.sel_only_check)
        layout.addWidget(q_box)

        # 2. Quick Single-Format Export & Slicer Handoff
        quick_box = QtWidgets.QGroupBox("Quick Format Export && Slicer Handoff")
        ql = QtWidgets.QGridLayout(quick_box)
        ql.setSpacing(6)

        btn_3mf = QtWidgets.QPushButton("Export Multi-Color 3MF...")
        btn_3mf.clicked.connect(self._export_3mf)
        btn_slicer = QtWidgets.QPushButton("Send to Slicer (3MF)")
        btn_slicer.clicked.connect(self._send_to_slicer)
        btn_glb = QtWidgets.QPushButton("Export PBR glTF / GLB...")
        btn_glb.clicked.connect(self._export_glb)
        btn_usdz = QtWidgets.QPushButton("Export Apple / Blender USDZ...")
        btn_usdz.clicked.connect(self._export_usdz)
        btn_dxf = QtWidgets.QPushButton("Export 1:1 Layered DXF...")
        btn_dxf.clicked.connect(self._export_dxf)
        btn_svg = QtWidgets.QPushButton("Export 1:1 Laser SVG...")
        btn_svg.clicked.connect(self._export_svg)

        ql.addWidget(btn_3mf, 0, 0)
        ql.addWidget(btn_slicer, 0, 1)
        ql.addWidget(btn_glb, 1, 0)
        ql.addWidget(btn_usdz, 1, 1)
        ql.addWidget(btn_dxf, 2, 0)
        ql.addWidget(btn_svg, 2, 1)

        slicers = discover_installed_slicers()
        dwg_tools = discover_dwg_converters()
        slicer_txt = ", ".join(s["name"] for s in slicers) if slicers else "None auto-detected (saves 3MF)"
        dwg_txt = ", ".join(dwg_tools.keys()) if dwg_tools else "Install libredwg-tools or ODAFileConverter"
        env_lbl = QtWidgets.QLabel(
            f"<span style='color:#94a3b8'>Slicers: {slicer_txt}<br>DWG Bridge: {dwg_txt}</span>"
        )
        env_lbl.setWordWrap(True)
        ql.addWidget(env_lbl, 3, 0, 1, 2)
        layout.addWidget(quick_box)

        # 3. 1-Click Multi-Format Release Pack
        pack_box = QtWidgets.QGroupBox("1-Click Multi-Format Release Pack")
        pl = QtWidgets.QVBoxLayout(pack_box)
        prow = QtWidgets.QHBoxLayout()
        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.addItem("Full Manufacturing Pack (STEP + 3MF + GLB + USDZ + DXF + SVG + BOM)", "full_manufacturing")
        self.preset_combo.addItem("3D Printing Pack (3MF + STEP + BOM)", "3d_printing")
        self.preset_combo.addItem("CNC / Laser Shop Pack (STEP + 1:1 DXF + SVG + BOM)", "cnc_laser_shop")
        self.preset_combo.addItem("Visual / AR / Blender Pack (GLB + USDZ + STEP)", "visual_ar_blender")
        prow.addWidget(self.preset_combo, 1)
        pl.addLayout(prow)

        pack_row2 = QtWidgets.QHBoxLayout()
        self.zip_check = QtWidgets.QCheckBox("Bundle .zip archive")
        self.zip_check.setChecked(True)
        self.pack_btn = QtWidgets.QPushButton("Export Release Pack...")
        self.pack_btn.clicked.connect(self._export_release_pack)
        pack_row2.addWidget(self.zip_check, 1)
        pack_row2.addWidget(self.pack_btn)
        pl.addLayout(pack_row2)
        layout.addWidget(pack_box)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _get_targets(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            raise ValueError("No active FreeCAD document.")
        sel = FreeCADGui.Selection.getSelection() if self.sel_only_check.isChecked() else None
        targets = collect_exportable_objects(doc, sel)
        if not targets:
            raise ValueError("No exportable 3D solid or shell objects found.")
        return doc, targets

    def _tol(self) -> float:
        return float(self.quality_combo.currentData())

    def _export_3mf(self):
        try:
            _, targets = self._get_targets()
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Multi-Color 3MF", "model.3mf", "3MF (*.3mf)")
            if not path:
                return
            info = export_3mf(targets, path, linear_deflection=self._tol())
            self.status_lbl.setText(f"Exported 3MF: {info['part_count']} part(s), {info['triangle_count']} tris -> {os.path.basename(path)}")
        except Exception as exc:
            self.status_lbl.setText(f"3MF Error: {exc}")

    def _send_to_slicer(self):
        try:
            _, targets = self._get_targets()
            info = send_to_slicer(targets, linear_deflection=self._tol(), launch=True)
            if info.get("launched"):
                self.status_lbl.setText(f"Sent {info['part_count']} part(s) to {os.path.basename(str(info['slicer_binary']))}!")
            else:
                self.status_lbl.setText(f"No slicer installed; staged 3MF at {info['path']}")
        except Exception as exc:
            self.status_lbl.setText(f"Slicer Handoff Error: {exc}")

    def _export_glb(self):
        try:
            _, targets = self._get_targets()
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export glTF / GLB", "model.glb", "GLB (*.glb)")
            if not path:
                return
            info = export_glb(targets, path, linear_deflection=self._tol())
            self.status_lbl.setText(f"Exported GLB (exact OCCT normals): {info['part_count']} part(s), {info['triangle_count']} tris")
        except Exception as exc:
            self.status_lbl.setText(f"GLB Error: {exc}")

    def _export_usdz(self):
        try:
            _, targets = self._get_targets()
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export USDZ / USDA", "model.usdz", "USDZ (*.usdz);;USDA (*.usda)")
            if not path:
                return
            info = export_usdz(targets, path, linear_deflection=self._tol())
            self.status_lbl.setText(f"Exported USDZ: {info['part_count']} part(s), {info['bytes'] / 1024.0:.1f} KB")
        except Exception as exc:
            self.status_lbl.setText(f"USDZ Error: {exc}")

    def _export_dxf(self):
        try:
            _, targets = self._get_targets()
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export 1:1 Layered DXF", "profile_1to1.dxf", "DXF (*.dxf)")
            if not path:
                return
            info = export_clean_2d_dxf(targets[0], path)
            self.status_lbl.setText(f"Exported 1:1 DXF: {info['entity_count']} entities ({info['width_mm']} x {info['height_mm']} mm)")
        except Exception as exc:
            self.status_lbl.setText(f"DXF Error: {exc}")

    def _export_svg(self):
        try:
            _, targets = self._get_targets()
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export 1:1 Laser SVG", "profile_1to1.svg", "SVG (*.svg)")
            if not path:
                return
            info = export_clean_2d_svg(targets[0], path)
            self.status_lbl.setText(f"Exported 1:1 SVG: {info['entity_count']} entities ({info['width_mm']} x {info['height_mm']} mm)")
        except Exception as exc:
            self.status_lbl.setText(f"SVG Error: {exc}")

    def _export_release_pack(self):
        try:
            doc, targets = self._get_targets()
            out_dir = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Release Pack Output Directory")
            if not out_dir:
                return
            res = export_release_pack(
                doc,
                out_dir,
                objects=targets,
                preset=self.preset_combo.currentData(),
                create_zip=self.zip_check.isChecked(),
                linear_deflection=self._tol(),
            )
            self.status_lbl.setText(
                f"Exported Release Pack ({len(res['files'])} files) -> {os.path.basename(res['zip_path'] or out_dir)}"
            )
        except Exception as exc:
            self.status_lbl.setText(f"Release Pack Error: {exc}")


class SmartImportDoctorDialog(QtWidgets.QDialog):
    """Pre-import diagnostic card with unit scaling, Y-up -> Z-up fix, and STEP shell healing."""

    def __init__(self, parent=None, initial_path: str = ""):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("SmartImportDoctorDialog")
        self.setWindowTitle("Smart Import Doctor")
        self.setMinimumWidth(480)
        self._file_path = initial_path
        self._build_ui()
        if initial_path and os.path.isfile(initial_path):
            self._inspect_file(initial_path)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        file_row = QtWidgets.QHBoxLayout()
        self.path_edit = QtWidgets.QLineEdit(self._file_path)
        self.path_edit.setPlaceholderText("Select .step, .iges, .3mf, .stl, .obj, .glb, .dxf, .dwg...")
        browse_btn = QtWidgets.QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse_btn)
        layout.addLayout(file_row)

        self.diag_text = QtWidgets.QPlainTextEdit()
        self.diag_text.setReadOnly(True)
        self.diag_text.setMaximumHeight(130)
        self.diag_text.setPlainText("Choose a CAD or mesh file to diagnose units, orientation & geometry health.")
        layout.addWidget(self.diag_text)

        form = QtWidgets.QFormLayout()
        self.scale_spin = QtWidgets.QDoubleSpinBox()
        self.scale_spin.setRange(0.0001, 10000.0)
        self.scale_spin.setDecimals(4)
        self.scale_spin.setValue(1.0)
        form.addRow("Unit Scale Factor:", self.scale_spin)

        self.yup_check = QtWidgets.QCheckBox("Convert Y-up -> Z-up (+90 deg around X)")
        form.addRow("Axis Fix:", self.yup_check)

        self.heal_check = QtWidgets.QCheckBox("Auto-sew open STEP/IGES shells && unify split faces")
        self.heal_check.setChecked(True)
        form.addRow("CAD Healing:", self.heal_check)
        layout.addLayout(form)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        btns.button(QtWidgets.QDialogButtonBox.Ok).setText("Import with Repairs")
        btns.accepted.connect(self._do_import)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Select File for Smart Import Doctor",
            "",
            "CAD & 3D Files (*.step *.stp *.iges *.igs *.3mf *.stl *.obj *.glb *.gltf *.dxf *.svg *.dwg);;All Files (*)",
        )
        if path:
            self._inspect_file(path)

    def _inspect_file(self, path: str):
        self._file_path = path
        self.path_edit.setText(path)
        try:
            diag = diagnose_import_file(path)
            self.diag_text.setPlainText(diag.summary_text() + "\n" + "\n".join(diag.recommendations))
            self.scale_spin.setValue(diag.recommended_scale)
            self.yup_check.setChecked(diag.likely_y_up)
            self.heal_check.setChecked(diag.needs_step_healing)
        except Exception as exc:
            self.diag_text.setPlainText(f"Diagnosis error: {exc}")

    def _do_import(self):
        path = self.path_edit.text().strip()
        if not path or not os.path.isfile(path):
            self.diag_text.setPlainText("Please select a valid file first.")
            return
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("ImportedModel")
        try:
            smart_import_file(
                doc,
                path,
                scale_factor=self.scale_spin.value(),
                convert_y_up_to_z_up=self.yup_check.isChecked(),
                heal_shells=self.heal_check.isChecked(),
            )
            self.accept()
        except Exception as exc:
            self.diag_text.setPlainText(f"Import failed: {exc}")


def show_interop_studio() -> ExportInteropStudioDialog:
    dlg = ExportInteropStudioDialog(FreeCADGui.getMainWindow())
    dlg.show()
    dlg.raise_()
    return dlg


def show_import_doctor() -> SmartImportDoctorDialog:
    dlg = SmartImportDoctorDialog(FreeCADGui.getMainWindow())
    dlg.show()
    dlg.raise_()
    return dlg
