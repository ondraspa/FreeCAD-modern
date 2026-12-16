# SPDX-License-Identifier: LGPL-2.1-or-later

"""Qt GUI dialogs, docked Study Inspector, and in-viewport Results HUD for Modern FEM."""

from __future__ import annotations

import math
import os
import tempfile
from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from .auto_contacts import (
    create_fem_constraints_for_pairs,
    detect_touching_face_pairs,
)
from .auto_mesh import generate_auto_mesh
from .material_presets import MATERIAL_PRESETS, apply_material_preset, get_material_preset
from .solver_discovery import ensure_configured_solvers, get_solver_health
from .study_manager import (
    STUDY_TYPE_LABELS,
    StudySummary,
    create_modern_study,
    export_study_report_html,
    find_candidate_solids,
    get_active_analysis,
    run_modern_fem_study,
    validate_study_readiness,
)

_INSPECTOR_DOCK: Optional["ModernStudyInspectorDock"] = None
_RESULTS_HUD: Optional["ResultsHudOverlay"] = None


class NewStudyWizardDialog(QtWidgets.QDialog):
    """Guided wizard to create a part or multi-body assembly FEM study."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("New Simulation Study")
        self.setMinimumWidth(460)
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)

        header = QtWidgets.QLabel(
            "<b>Create a Modern Structural / Thermal Study</b><br>"
            "<span style='color:#94a3b8'>Auto-detects assembly contacts, syncs materials, "
            "and configures CalculiX + Gmsh automatically.</span>"
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)

        self.name_edit = QtWidgets.QLineEdit("Static Structural Study")
        form.addRow("Study Name:", self.name_edit)

        self.type_combo = QtWidgets.QComboBox()
        for key, label in STUDY_TYPE_LABELS.items():
            self.type_combo.addItem(label, key)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Analysis Type:", self.type_combo)

        self.material_combo = QtWidgets.QComboBox()
        self.material_combo.addItem("Auto-detect from Part Swatch / Aluminum 6061-T6", "")
        for preset in MATERIAL_PRESETS:
            self.material_combo.addItem(
                f"{preset.name}  (E={preset.youngs_modulus_mpa / 1000.0:.1f} GPa, Sy={preset.yield_strength_mpa:.0f} MPa)",
                preset.name,
            )
        form.addRow("Material:", self.material_combo)

        self.contacts_check = QtWidgets.QCheckBox("Auto-detect touching assembly faces")
        self.contacts_check.setChecked(True)
        form.addRow("Assembly:", self.contacts_check)

        self.contact_type_combo = QtWidgets.QComboBox()
        self.contact_type_combo.addItem("Bonded (*TIE / Shared Nodes)", "bonded")
        self.contact_type_combo.addItem("Frictional Contact (*CONTACT)", "contact")
        self.contact_type_combo.addItem("No-Penetration Sliding", "sliding")
        form.addRow("Joint Behavior:", self.contact_type_combo)

        slider_row = QtWidgets.QHBoxLayout()
        self.quality_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.quality_slider.setRange(1, 5)
        self.quality_slider.setValue(3)
        self.quality_label = QtWidgets.QLabel("3 — Balanced")
        self.quality_slider.valueChanged.connect(self._update_quality_label)
        slider_row.addWidget(self.quality_slider, 1)
        slider_row.addWidget(self.quality_label)
        form.addRow("Mesh Quality:", slider_row)

        self.mesh_now_check = QtWidgets.QCheckBox("Generate auto-mesh immediately")
        self.mesh_now_check.setChecked(False)
        form.addRow("", self.mesh_now_check)

        layout.addLayout(form)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Create Study")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_type_changed(self):
        label = self.type_combo.currentText()
        self.name_edit.setText(f"{label} Study")

    def _update_quality_label(self, val: int):
        names = {1: "Coarse", 2: "Draft", 3: "Balanced", 4: "Fine", 5: "Very Fine"}
        self.quality_label.setText(f"{val} — {names.get(val, 'Balanced')}")

    def create_study_in_active_doc(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            QtWidgets.QMessageBox.warning(
                self, "No Active Document", "Open or create a 3D part or assembly first."
            )
            return None
        return create_modern_study(
            doc,
            study_type=self.type_combo.currentData(),
            name=self.name_edit.text(),
            material_name=self.material_combo.currentData() or None,
            auto_contacts=self.contacts_check.isChecked(),
            contact_type=self.contact_type_combo.currentData(),
            quality_level=self.quality_slider.value(),
            mesh_now=self.mesh_now_check.isChecked(),
        )


class SolverHealthDialog(QtWidgets.QDialog):
    """Diagnostics dialog showing detected CalculiX, Gmsh, OpenFOAM & Elmer binaries."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("Simulation Solver Health")
        self.setMinimumSize(680, 340)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        intro = QtWidgets.QLabel(
            "<b>Zero-Configuration Solver Auto-Discovery</b> — "
            "All bundled and system solvers detected on this workstation:"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Solver", "Status", "Role", "Detected Binary / Hint"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table)

        btn_row = QtWidgets.QHBoxLayout()
        detect_btn = QtWidgets.QPushButton("Auto-Detect && Configure All")
        detect_btn.clicked.connect(self._auto_configure)
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(detect_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _auto_configure(self):
        ensure_configured_solvers(force=True)
        self.refresh()

    def refresh(self):
        statuses = get_solver_health()
        self.table.setRowCount(len(statuses))
        for row, status in enumerate(statuses.values()):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(status.display_name))
            badge = QtWidgets.QTableWidgetItem("Ready" if status.available else "Not Found")
            badge.setForeground(
                QtGui.QColor("#16a34a" if status.available else "#d97706")
            )
            self.table.setItem(row, 1, badge)
            self.table.setItem(row, 2, QtWidgets.QTableWidgetItem(status.role))
            detail = (
                f"{status.binary_path} ({status.version})"
                if status.available and status.version
                else (status.binary_path or status.install_hint)
            )
            self.table.setItem(row, 3, QtWidgets.QTableWidgetItem(detail))


class ResultsHudOverlay(QtWidgets.QFrame):
    """Floating bottom-right 3D viewport HUD for post-processing FEM results."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernFemResultsHud")
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setStyleSheet(
            """
            #ModernFemResultsHud {
                background: rgba(15, 23, 42, 224);
                border: 1px solid rgba(148, 163, 184, 90);
                border-radius: 10px;
                color: #f1f5f9;
            }
            #ModernFemResultsHud QLabel { color: #e2e8f0; font-size: 11px; }
            #ModernFemResultsHud QPushButton {
                background: #334155; color: #f8fafc; border: 1px solid #475569;
                border-radius: 5px; padding: 3px 8px; font-size: 11px;
            }
            #ModernFemResultsHud QPushButton:hover { background: #2563eb; }
            #ModernFemResultsHud QComboBox {
                background: #1e293b; color: #f8fafc; border: 1px solid #475569;
                border-radius: 4px; padding: 2px 6px; font-size: 11px;
            }
            """
        )
        self._summary: Optional[StudySummary] = None
        self._warp_filter = None
        self._anim_phase = 0.0
        self._anim_timer = QtCore.QTimer(self)
        self._anim_timer.setInterval(60)
        self._anim_timer.timeout.connect(self._tick_animation)
        self._build_ui()
        self.setFixedWidth(320)

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        top = QtWidgets.QHBoxLayout()
        self.title_lbl = QtWidgets.QLabel("<b>Results HUD</b>")
        self.close_btn = QtWidgets.QPushButton("✕")
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.clicked.connect(self.hide)
        top.addWidget(self.title_lbl, 1)
        top.addWidget(self.close_btn)
        layout.addLayout(top)

        self.kpi_lbl = QtWidgets.QLabel("Run a study to display Stress, FoS & Displacement.")
        self.kpi_lbl.setWordWrap(True)
        layout.addWidget(self.kpi_lbl)

        field_row = QtWidgets.QHBoxLayout()
        field_row.addWidget(QtWidgets.QLabel("Field:"))
        self.field_combo = QtWidgets.QComboBox()
        self.field_combo.addItems(
            ["von Mises Stress", "Displacement", "Factor of Safety", "Stress xx", "Stress yy"]
        )
        self.field_combo.currentTextChanged.connect(self._on_field_changed)
        field_row.addWidget(self.field_combo, 1)
        layout.addLayout(field_row)

        warp_row = QtWidgets.QHBoxLayout()
        warp_row.addWidget(QtWidgets.QLabel("Deform:"))
        self.scale_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.scale_slider.setRange(0, 50)
        self.scale_slider.setValue(10)
        self.scale_slider.valueChanged.connect(self._on_scale_changed)
        self.scale_lbl = QtWidgets.QLabel("10x")
        self.anim_btn = QtWidgets.QPushButton("▶ Animate")
        self.anim_btn.setCheckable(True)
        self.anim_btn.toggled.connect(self._toggle_animation)
        warp_row.addWidget(self.scale_slider, 1)
        warp_row.addWidget(self.scale_lbl)
        warp_row.addWidget(self.anim_btn)
        layout.addLayout(warp_row)

        btn_row = QtWidgets.QHBoxLayout()
        self.probe_btn = QtWidgets.QPushButton("Probe Max")
        self.probe_btn.clicked.connect(self._probe_max)
        self.report_btn = QtWidgets.QPushButton("Export HTML Report")
        self.report_btn.clicked.connect(self._export_report)
        btn_row.addWidget(self.probe_btn)
        btn_row.addWidget(self.report_btn)
        layout.addLayout(btn_row)

    def bind_summary(self, summary: StudySummary):
        self._summary = summary
        self._warp_filter = None
        self.title_lbl.setText(f"<b>Results — {summary.study_name}</b>")
        fos_color = "#4ade80" if summary.min_fos >= 2.0 else ("#fbbf24" if summary.min_fos >= 1.2 else "#f87171")
        extra = ""
        if summary.eigen_frequencies_hz:
            extra = f"<br>Mode 1: <b>{summary.eigen_frequencies_hz[0]:.1f} Hz</b>"
        self.kpi_lbl.setText(
            f"Peak Stress: <b>{summary.max_stress_mpa:.2f} MPa</b> &nbsp;|&nbsp; "
            f"Min FoS: <b style='color:{fos_color}'>{summary.min_fos:.2f}</b><br>"
            f"Max Disp: <b>{summary.max_disp_mm * 1000.0:.2f} µm</b> ({summary.max_disp_mm:.4f} mm)"
            f"{extra}"
        )
        self.reposition_over_viewport()
        self.show()
        self.raise_()

    def reposition_over_viewport(self):
        mw = FreeCADGui.getMainWindow()
        if mw is None:
            return
        self.adjustSize()
        hud_w = max(self.width(), self.sizeHint().width(), 320)
        hud_h = max(self.sizeHint().height(), 138)
        self.resize(hud_w, hud_h)
        mdi = mw.centralWidget()
        if mdi is not None:
            top_left = mdi.mapTo(mw, QtCore.QPoint(0, 0))
            x = top_left.x() + max(12, mdi.width() - hud_w - 18)
            y = top_left.y() + max(12, mdi.height() - hud_h - 46)
            self.move(x, y)

    def _on_field_changed(self, field_name: str):
        if self._summary is None or self._summary.pipeline_object is None:
            return
        pipe = self._summary.pipeline_object
        try:
            avail = list(pipe.ViewObject.getEnumerationsOfProperty("Field"))
            target = field_name if field_name in avail else (
                "von Mises Stress" if "von Mises Stress" in avail else avail[0]
            )
            pipe.ViewObject.Field = target
        except Exception:
            pass

    def _ensure_warp(self):
        if self._summary is None or self._summary.pipeline_object is None:
            return None
        if self._warp_filter is not None:
            return self._warp_filter
        try:
            import ObjectsFem

            doc = self._summary.pipeline_object.Document
            warp = ObjectsFem.makePostVtkFilterWarp(doc, self._summary.pipeline_object, "ModernHudWarp")
            warp.Vector = "Displacement"
            warp.Factor = float(self.scale_slider.value())
            self._warp_filter = warp
            doc.recompute()
            return warp
        except Exception:
            return None

    def _on_scale_changed(self, val: int):
        self.scale_lbl.setText(f"{val}x")
        warp = self._ensure_warp()
        if warp is not None:
            try:
                warp.Factor = float(val)
                warp.Document.recompute()
            except Exception:
                pass

    def _toggle_animation(self, checked: bool):
        if checked:
            self.anim_btn.setText("❚❚ Stop")
            self._anim_timer.start()
        else:
            self.anim_btn.setText("▶ Animate")
            self._anim_timer.stop()

    def _tick_animation(self):
        self._anim_phase += 0.25
        amp = max(1, self.scale_slider.value())
        factor = amp * (0.5 + 0.5 * math.sin(self._anim_phase))
        warp = self._ensure_warp()
        if warp is not None:
            try:
                warp.Factor = float(factor)
                warp.Document.recompute()
            except Exception:
                pass

    def _probe_max(self):
        if self._summary is None:
            return
        s_pos = self._summary.max_stress_pos_mm
        d_pos = self._summary.max_disp_pos_mm
        msg = (
            f"Peak Stress: {self._summary.max_stress_mpa:.2f} MPa"
            + (f" at ({s_pos[0]:.2f}, {s_pos[1]:.2f}, {s_pos[2]:.2f}) mm" if s_pos else "")
            + f"\nMax Disp: {self._summary.max_disp_mm:.4f} mm"
            + (f" at ({d_pos[0]:.2f}, {d_pos[1]:.2f}, {d_pos[2]:.2f}) mm" if d_pos else "")
        )
        FreeCAD.Console.PrintMessage(f"[Modern FEM Probe] {msg}\n")
        self.kpi_lbl.setToolTip(msg)

    def _export_report(self):
        if self._summary is None:
            return
        default_path = os.path.join(
            tempfile.gettempdir(), f"{self._summary.study_name.replace(' ', '_')}_report.html"
        )
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export HTML Simulation Report", default_path, "HTML Files (*.html)"
        )
        if path:
            export_study_report_html(self._summary, path)
            FreeCAD.Console.PrintMessage(f"Exported FEM report to {path}\n")


class ModernStudyInspectorDock(QtWidgets.QDockWidget):
    """Docked Traffic-Light FEM Study Inspector."""

    def __init__(self, parent=None):
        super().__init__("Simulation Study Inspector", parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernFemStudyInspector")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(295)
        self._last_summary: Optional[StudySummary] = None
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        self.setStyleSheet(
            """
            #ModernFemStudyInspector QGroupBox {
                margin-top: 16px;
                margin-left: 0px;
                margin-right: 0px;
                padding: 8px;
            }
            #ModernFemStudyInspector QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 6px;
                top: 0px;
                padding: 0 3px;
            }
            """
        )
        container = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(container)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        # Study bar
        study_row = QtWidgets.QHBoxLayout()
        self.study_combo = QtWidgets.QComboBox()
        self.study_combo.currentIndexChanged.connect(self._on_study_selected)
        new_btn = QtWidgets.QPushButton("+ New")
        new_btn.clicked.connect(self._open_new_wizard)
        study_row.addWidget(self.study_combo, 1)
        study_row.addWidget(new_btn)
        layout.addLayout(study_row)

        # Traffic-light checklist
        chk_box = QtWidgets.QGroupBox("Setup Readiness")
        chk_layout = QtWidgets.QVBoxLayout(chk_box)
        self.checklist = QtWidgets.QListWidget()
        self.checklist.setMaximumHeight(165)
        chk_layout.addWidget(self.checklist)
        layout.addWidget(chk_box)

        # Quick Setup Controls
        setup_box = QtWidgets.QGroupBox("Quick Setup")
        setup_form = QtWidgets.QFormLayout(setup_box)
        setup_form.setSpacing(6)

        self.mat_combo = QtWidgets.QComboBox()
        for preset in MATERIAL_PRESETS:
            self.mat_combo.addItem(preset.name)
        apply_mat_btn = QtWidgets.QPushButton("Apply")
        apply_mat_btn.clicked.connect(self._apply_quick_material)
        mat_row = QtWidgets.QHBoxLayout()
        mat_row.addWidget(self.mat_combo, 1)
        mat_row.addWidget(apply_mat_btn)
        setup_form.addRow("Material:", mat_row)

        self.contacts_btn = QtWidgets.QPushButton("Detect Assembly Contacts")
        self.contacts_btn.clicked.connect(self._detect_contacts)
        setup_form.addRow("Contacts:", self.contacts_btn)

        mesh_row = QtWidgets.QHBoxLayout()
        self.quality_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.quality_slider.setRange(1, 5)
        self.quality_slider.setValue(3)
        self.mesh_btn = QtWidgets.QPushButton("Auto-Mesh")
        self.mesh_btn.clicked.connect(self._run_auto_mesh)
        mesh_row.addWidget(self.quality_slider, 1)
        mesh_row.addWidget(self.mesh_btn)
        setup_form.addRow("Mesh (1–5):", mesh_row)
        layout.addWidget(setup_box)

        # Primary Run CTA
        self.run_btn = QtWidgets.QPushButton("▶  Run Simulation Study")
        self.run_btn.setStyleSheet(
            "QPushButton { background: #2563eb; color: white; font-weight: bold; "
            "padding: 8px 12px; border-radius: 6px; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self.run_btn.clicked.connect(self._run_study)
        layout.addWidget(self.run_btn)

        # Results Scorecard
        kpi_box = QtWidgets.QGroupBox("Results Scorecard")
        kpi_layout = QtWidgets.QVBoxLayout(kpi_box)
        self.kpi_label = QtWidgets.QLabel("No results computed yet.")
        self.kpi_label.setWordWrap(True)
        kpi_layout.addWidget(self.kpi_label)

        action_row = QtWidgets.QHBoxLayout()
        self.hud_btn = QtWidgets.QPushButton("Results HUD")
        self.hud_btn.clicked.connect(self._show_hud)
        self.report_btn = QtWidgets.QPushButton("HTML Report")
        self.report_btn.clicked.connect(self._export_report)
        action_row.addWidget(self.hud_btn)
        action_row.addWidget(self.report_btn)
        kpi_layout.addLayout(action_row)
        layout.addWidget(kpi_box)

        layout.addStretch(1)
        self.setWidget(container)

    def refresh(self):
        doc = FreeCAD.ActiveDocument
        self.study_combo.blockSignals(True)
        self.study_combo.clear()
        analyses = []
        if doc is not None:
            analyses = [o for o in doc.Objects if o.isDerivedFrom("Fem::FemAnalysis")]
            for a in analyses:
                self.study_combo.addItem(a.Label, a.Name)
        active = get_active_analysis(doc)
        if active is not None:
            idx = self.study_combo.findData(active.Name)
            if idx >= 0:
                self.study_combo.setCurrentIndex(idx)
        self.study_combo.blockSignals(False)

        self.checklist.clear()
        items = validate_study_readiness(doc, active)
        icons = {"ok": "●", "warn": "▲", "error": "✖"}
        colors = {
            "ok": QtGui.QColor("#16a34a"),
            "warn": QtGui.QColor("#d97706"),
            "error": QtGui.QColor("#dc2626"),
        }
        for item in items:
            row = QtWidgets.QListWidgetItem(f"{icons[item.status]}  {item.label}: {item.detail}")
            row.setForeground(colors[item.status])
            self.checklist.addItem(row)

    def _current_analysis(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return None
        name = self.study_combo.currentData()
        if name:
            obj = doc.getObject(name)
            if obj is not None:
                return obj
        return get_active_analysis(doc)

    def _on_study_selected(self):
        analysis = self._current_analysis()
        if analysis is not None:
            try:
                import FemGui

                FemGui.setActiveAnalysis(analysis)
            except Exception:
                pass
        self.refresh()

    def _open_new_wizard(self):
        dlg = NewStudyWizardDialog(self)
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            dlg.create_study_in_active_doc()
            self.refresh()

    def _apply_quick_material(self):
        doc = FreeCAD.ActiveDocument
        analysis = self._current_analysis()
        if doc is None or analysis is None:
            return
        preset = get_material_preset(self.mat_combo.currentText())
        apply_material_preset(doc, analysis, preset)
        doc.recompute()
        self.refresh()

    def _detect_contacts(self):
        doc = FreeCAD.ActiveDocument
        analysis = self._current_analysis()
        if doc is None or analysis is None:
            return
        solids = find_candidate_solids(doc)
        pairs = detect_touching_face_pairs(solids, tolerance_mm=0.08, default_type="bonded")
        if pairs:
            create_fem_constraints_for_pairs(doc, analysis, pairs)
            doc.recompute()
            self.kpi_label.setText(f"Detected and bonded {len(pairs)} touching assembly face pair(s).")
        else:
            self.kpi_label.setText("No contacting face pairs found across multiple solids.")
        self.refresh()

    def _run_auto_mesh(self):
        doc = FreeCAD.ActiveDocument
        analysis = self._current_analysis()
        if doc is None or analysis is None:
            return
        mesh_src = getattr(analysis, "ModernMeshSource", None)
        if mesh_src is None:
            solids = find_candidate_solids(doc)
            if not solids:
                return
            mesh_src = solids[0]
        try:
            metrics = generate_auto_mesh(
                doc, analysis, mesh_src, quality_level=self.quality_slider.value()
            )
            self.kpi_label.setText(
                f"Auto-mesh ready: {metrics.node_count:,} nodes, {metrics.volume_count:,} elements."
            )
        except Exception as exc:
            self.kpi_label.setText(f"Meshing error: {exc}")
        self.refresh()

    def _run_study(self):
        doc = FreeCAD.ActiveDocument
        analysis = self._current_analysis()
        if doc is None or analysis is None:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            summary = run_modern_fem_study(
                doc, analysis, auto_mesh_quality=self.quality_slider.value()
            )
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self._last_summary = summary
        if summary.converged:
            fos_color = "#16a34a" if summary.min_fos >= 2.0 else ("#d97706" if summary.min_fos >= 1.2 else "#dc2626")
            self.kpi_label.setText(
                f"<b>Converged</b> ({summary.node_count:,} nodes)<br>"
                f"Peak Stress: <b>{summary.max_stress_mpa:.2f} MPa</b><br>"
                f"Min Safety Factor: <b style='color:{fos_color}'>{summary.min_fos:.2f}</b><br>"
                f"Max Displacement: <b>{summary.max_disp_mm * 1000.0:.2f} µm</b>"
            )
            show_results_hud(summary)
        else:
            self.kpi_label.setText(f"<span style='color:#dc2626'>{summary.diagnostics}</span>")
        self.refresh()

    def _show_hud(self):
        if self._last_summary is not None:
            show_results_hud(self._last_summary)
        else:
            show_results_hud(None)

    def _export_report(self):
        if self._last_summary is None:
            QtWidgets.QMessageBox.information(
                self, "No Results", "Run a study first to export an HTML report."
            )
            return
        default_path = os.path.join(
            tempfile.gettempdir(), f"{self._last_summary.study_name.replace(' ', '_')}_report.html"
        )
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export HTML Simulation Report", default_path, "HTML Files (*.html)"
        )
        if path:
            export_study_report_html(self._last_summary, path)


def show_study_inspector() -> ModernStudyInspectorDock:
    """Show or raise the docked Modern FEM Study Inspector."""
    global _INSPECTOR_DOCK
    mw = FreeCADGui.getMainWindow()
    if _INSPECTOR_DOCK is None:
        _INSPECTOR_DOCK = ModernStudyInspectorDock(mw)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _INSPECTOR_DOCK)
    _INSPECTOR_DOCK.refresh()
    _INSPECTOR_DOCK.show()
    _INSPECTOR_DOCK.raise_()
    return _INSPECTOR_DOCK


def show_results_hud(summary: Optional[StudySummary] = None) -> ResultsHudOverlay:
    """Show or update the floating 3D viewport Results HUD."""
    global _RESULTS_HUD
    mw = FreeCADGui.getMainWindow()
    if _RESULTS_HUD is None:
        _RESULTS_HUD = ResultsHudOverlay(mw)
    if summary is not None:
        _RESULTS_HUD.bind_summary(summary)
    else:
        _RESULTS_HUD.reposition_over_viewport()
        _RESULTS_HUD.show()
        _RESULTS_HUD.raise_()
    return _RESULTS_HUD
