# SPDX-License-Identifier: LGPL-2.1-or-later

"""Docked Reverse Topology & Compliant Mechanism Role Inspector UI."""

from __future__ import annotations

from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from femmodern.material_presets import MATERIAL_PRESETS
from .baseline_eval import MechanismScorecard, evaluate_mechanism_calculix
from .cad_reconstruct import ReconstructedCadResult, reconstruct_25d_cad_solid
from .compliant_simp import (
    TopOpt25DResult,
    build_25d_problem_from_study,
    solve_25d_topology_optimization,
)
from .mechanism_roles import (
    ROLE_DEFINITIONS,
    assign_role,
    create_demo_piezo_amplifier_doc,
    create_mechanism_study,
    detect_mechanism_interfaces,
    get_active_mechanism_study,
    load_role_assignments,
    remove_role,
)

_TOPOPT_DOCK: Optional["ReverseTopologyInspectorDock"] = None


class ReverseTopologyInspectorDock(QtWidgets.QDockWidget):
    """Interactive Role Inspector, Baseline Evaluator & SIMP Optimizer Dock."""

    def __init__(self, parent=None):
        super().__init__("Reverse Topology Inspector", parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernTopOptInspector")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(330)
        self._last_opt_result: Optional[TopOpt25DResult] = None
        self._last_cad_result: Optional[ReconstructedCadResult] = None
        self._last_scorecard: Optional[MechanismScorecard] = None
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        self.setStyleSheet(
            """
            #ModernTopOptInspector QGroupBox {
                margin-top: 16px;
                margin-left: 0px;
                margin-right: 0px;
                padding: 8px;
            }
            #ModernTopOptInspector QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 6px;
                top: 0px;
                padding: 0 3px;
            }
            """
        )
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        container = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(container)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        # Header / Demo loader
        top_row = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("<b>Semantic Mechanism Roles</b>")
        demo_btn = QtWidgets.QPushButton("Load Demo")
        demo_btn.setToolTip("Load a parametric monolithic piezo-amplifier assembly fixture")
        demo_btn.clicked.connect(self._load_demo_assembly)
        top_row.addWidget(title, 1)
        top_row.addWidget(demo_btn)
        layout.addLayout(top_row)

        # 1-Click Role Assignment buttons
        tag_group = QtWidgets.QGroupBox("Tag Selected 3D Part / Face")
        grid = QtWidgets.QGridLayout(tag_group)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(5)
        role_buttons = [
            ("piezo_actuator", "Piezo Actuator"),
            ("locked_support", "Locked Face"),
            ("preload_spring", "Preload Spring"),
            ("design_domain", "Multiplier"),
            ("stylus_output", "Stylus Tip"),
            ("keep_in", "Keep-In"),
            ("keep_out", "Keep-Out"),
        ]
        for idx, (role_key, label) in enumerate(role_buttons):
            btn = QtWidgets.QPushButton(label)
            badge = ROLE_DEFINITIONS[role_key]["badge_hex"]
            btn.setStyleSheet(
                f"QPushButton {{ border-left: 4px solid {badge}; text-align: left; padding: 4px 7px; }}"
            )
            btn.clicked.connect(lambda _chk=False, rk=role_key: self.tag_current_selection(rk))
            grid.addWidget(btn, idx // 2, idx % 2)
        layout.addWidget(tag_group)

        # Assigned Roles Table
        self.roles_list = QtWidgets.QListWidget()
        self.roles_list.setMaximumHeight(115)
        layout.addWidget(self.roles_list)

        rem_row = QtWidgets.QHBoxLayout()
        rem_btn = QtWidgets.QPushButton("Remove Role")
        rem_btn.clicked.connect(self._remove_selected_role)
        iface_btn = QtWidgets.QPushButton("Detect Interfaces")
        iface_btn.clicked.connect(self._detect_interfaces)
        rem_row.addWidget(rem_btn)
        rem_row.addWidget(iface_btn)
        layout.addLayout(rem_row)

        self.iface_label = QtWidgets.QLabel("Interfaces: click Detect Interfaces to verify contacts.")
        self.iface_label.setWordWrap(True)
        self.iface_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(self.iface_label)

        # Optimization Parameters
        opt_group = QtWidgets.QGroupBox("Piezo && Reverse Topology Settings")
        form = QtWidgets.QFormLayout(opt_group)
        form.setContentsMargins(6, 6, 6, 6)
        form.setSpacing(6)

        self.obj_combo = QtWidgets.QComboBox()
        self.obj_combo.addItem("Compliant — Max Stylus Gain", "compliant_gain")
        self.obj_combo.addItem("Lightweight — Max Stiffness", "min_compliance")
        form.addRow("Objective:", self.obj_combo)

        self.mat_combo = QtWidgets.QComboBox()
        for preset in MATERIAL_PRESETS:
            self.mat_combo.addItem(preset.name)
        idx_ti = self.mat_combo.findText("Titanium Ti-6Al-4V")
        if idx_ti >= 0:
            self.mat_combo.setCurrentIndex(idx_ti)
        form.addRow("Material:", self.mat_combo)

        self.stroke_spin = QtWidgets.QDoubleSpinBox()
        self.stroke_spin.setRange(1.0, 500.0)
        self.stroke_spin.setValue(40.0)
        self.stroke_spin.setSuffix(" µm")
        form.addRow("Piezo Stroke:", self.stroke_spin)

        self.force_spin = QtWidgets.QDoubleSpinBox()
        self.force_spin.setRange(10.0, 10000.0)
        self.force_spin.setValue(800.0)
        self.force_spin.setSuffix(" N")
        form.addRow("Block Force:", self.force_spin)

        self.vol_spin = QtWidgets.QDoubleSpinBox()
        self.vol_spin.setRange(15.0, 80.0)
        self.vol_spin.setValue(38.0)
        self.vol_spin.setSuffix(" %")
        form.addRow("Volume:", self.vol_spin)

        self.feat_spin = QtWidgets.QDoubleSpinBox()
        self.feat_spin.setRange(0.5, 10.0)
        self.feat_spin.setValue(2.0)
        self.feat_spin.setSuffix(" mm")
        form.addRow("Min Width:", self.feat_spin)

        self.mode25d_chk = QtWidgets.QCheckBox("2.5D Monolithic / Wire-EDM")
        self.mode25d_chk.setChecked(True)
        form.addRow("", self.mode25d_chk)
        layout.addWidget(opt_group)

        # Action Buttons
        btn_eval = QtWidgets.QPushButton("1. Evaluate Baseline (CalculiX 3D)")
        btn_eval.clicked.connect(self.run_baseline_evaluation)
        layout.addWidget(btn_eval)

        self.run_opt_btn = QtWidgets.QPushButton("2. Run Reverse Topology Synthesis")
        self.run_opt_btn.setStyleSheet(
            "QPushButton { background: #0d9488; color: white; font-weight: bold; "
            "padding: 8px 10px; border-radius: 6px; }"
            "QPushButton:hover { background: #0f766e; }"
        )
        self.run_opt_btn.clicked.connect(self.run_optimization)
        layout.addWidget(self.run_opt_btn)

        # Cutoff slider + Export CAD
        cut_row = QtWidgets.QHBoxLayout()
        cut_row.addWidget(QtWidgets.QLabel("Cutoff:"))
        self.cutoff_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.cutoff_slider.setRange(20, 80)
        self.cutoff_slider.setValue(45)
        self.cutoff_lbl = QtWidgets.QLabel("0.45")
        self.cutoff_slider.valueChanged.connect(lambda v: self.cutoff_lbl.setText(f"{v / 100.0:.2f}"))
        cut_row.addWidget(self.cutoff_slider, 1)
        cut_row.addWidget(self.cutoff_lbl)
        layout.addLayout(cut_row)

        self.export_btn = QtWidgets.QPushButton("3. Export Smooth CAD && Validate")
        self.export_btn.clicked.connect(self.export_and_validate_cad)
        layout.addWidget(self.export_btn)

        # Mechanism Scorecard
        sc_group = QtWidgets.QGroupBox("Mechanism Scorecard")
        sc_layout = QtWidgets.QVBoxLayout(sc_group)
        sc_layout.setContentsMargins(6, 6, 6, 6)
        self.scorecard_lbl = QtWidgets.QLabel(
            "Assign roles (or click Load Demo), then evaluate baseline or synthesize topology."
        )
        self.scorecard_lbl.setWordWrap(True)
        sc_layout.addWidget(self.scorecard_lbl)
        layout.addWidget(sc_group)

        layout.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)

    def _ensure_study(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return None, None
        study = get_active_mechanism_study(doc)
        if study is None:
            study = create_mechanism_study(doc)
        return doc, study

    def refresh(self):
        doc = FreeCAD.ActiveDocument
        study = get_active_mechanism_study(doc) if doc else None
        self.roles_list.clear()
        if study is None:
            return
        assignments = load_role_assignments(study)
        for a in assignments:
            meta = ROLE_DEFINITIONS.get(a.role, {})
            lbl = meta.get("label", a.role)
            sub_txt = f" ({', '.join(a.sub_elements)})" if a.sub_elements else ""
            item = QtWidgets.QListWidgetItem(f"●  {lbl}: {a.object_name}{sub_txt}")
            item.setForeground(QtGui.QColor(meta.get("badge_hex", "#e2e8f0")))
            self.roles_list.addItem(item)

    def _load_demo_assembly(self):
        doc, study, _ = create_demo_piezo_amplifier_doc()
        try:
            FreeCADGui.activeDocument().activeView().viewAxonometric()
            FreeCADGui.SendMsgToActiveView("ViewFit")
        except Exception:
            pass
        self.refresh()
        self._detect_interfaces()
        self.scorecard_lbl.setText(
            "<b>Loaded Monolithic Piezo Amplifier Demo</b><br>"
            "All 5 roles tagged &amp; color-coded. Click <i>Run Reverse Topology Synthesis</i>!"
        )

    def tag_current_selection(self, role_key: str):
        doc, study = self._ensure_study()
        if doc is None or study is None:
            QtWidgets.QMessageBox.warning(
                self, "No Active Document", "Open a CAD model or click Load Piezo Demo first."
            )
            return
        sels = FreeCADGui.Selection.getSelectionEx()
        if not sels:
            QtWidgets.QMessageBox.information(
                self,
                "Select Geometry",
                f"Click a 3D part or face in the viewport first, then click '{ROLE_DEFINITIONS[role_key]['label']}'.",
            )
            return
        for sel in sels:
            kwargs = {}
            if role_key == "piezo_actuator":
                kwargs["free_stroke_um"] = self.stroke_spin.value()
                kwargs["blocking_force_n"] = self.force_spin.value()
            elif role_key == "design_domain":
                kwargs["volume_fraction"] = self.vol_spin.value() / 100.0
                kwargs["min_feature_mm"] = self.feat_spin.value()
                kwargs["material_name"] = self.mat_combo.currentText()
                kwargs["mode_25d"] = self.mode25d_chk.isChecked()
            assign_role(
                doc,
                study,
                role_key,
                sel.Object,
                sub_elements=list(sel.SubElementNames),
                **kwargs,
            )
        self.refresh()
        self._detect_interfaces()

    def _remove_selected_role(self):
        doc, study = self._ensure_study()
        if doc is None or study is None:
            return
        row = self.roles_list.currentRow()
        if row >= 0:
            remove_role(doc, study, row)
            self.refresh()

    def _detect_interfaces(self):
        doc, study = self._ensure_study()
        if doc is None or study is None:
            return
        ifaces = detect_mechanism_interfaces(doc, study)
        if ifaces:
            summary = "; ".join(f"{i.obj_a} ↔ {i.obj_b} ({i.coupling})" for i in ifaces[:4])
            self.iface_label.setText(f"Detected {len(ifaces)} interface(s): {summary}")
        else:
            self.iface_label.setText("No touching part interfaces detected yet.")

    def _sync_study_settings(self, study):
        study.ObjectiveMode = self.obj_combo.currentData()
        study.TargetVolumeFraction = self.vol_spin.value() / 100.0
        study.MinFeatureSizeMm = self.feat_spin.value()
        study.DomainMaterial = self.mat_combo.currentText()
        study.Mode25D = self.mode25d_chk.isChecked()

    def run_baseline_evaluation(self):
        doc, study = self._ensure_study()
        if doc is None or study is None:
            return
        self._sync_study_settings(study)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            sc = evaluate_mechanism_calculix(doc, study, label="Baseline CalculiX", mesh_quality=2)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._last_scorecard = sc
        self._render_scorecard(sc)

    def run_optimization(self):
        doc, study = self._ensure_study()
        if doc is None or study is None:
            return
        self._sync_study_settings(study)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            prob = build_25d_problem_from_study(doc, study, nx=48)
            res = solve_25d_topology_optimization(prob, max_iters=48)
            self._last_opt_result = res
            cad = reconstruct_25d_cad_solid(
                doc,
                res,
                cutoff=self.cutoff_slider.value() / 100.0,
                create_sketch=True,
                solid_name="OptimizedFlexure",
                study=study,
            )
            self._last_cad_result = cad
        except Exception as exc:
            self.scorecard_lbl.setText(f"<span style='color:#dc2626'>Optimization error: {exc}</span>")
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self.scorecard_lbl.setText(
            f"<b>Reverse Topology Converged ({len(res.history)} iters)</b><br>"
            f"Input Stroke: <b>{res.input_stroke_um:.2f} µm</b> → "
            f"Stylus Stroke: <b>{res.output_stroke_um:.2f} µm</b><br>"
            f"Amplification Gain: <b style='color:#16a34a'>{res.gain:.2f}×</b> &nbsp;|&nbsp; "
            f"Drift: <b>{res.parasitic_drift_pct:.1f}%</b><br>"
            f"Est. Peak Stress: <b>{res.peak_stress_mpa:.1f} MPa</b> (FoS {res.safety_factor:.2f})<br>"
            f"Volume: <b>{res.achieved_volume_fraction * 100.0:.1f}%</b> &nbsp;|&nbsp; "
            f"CAD Solid: <b>{cad.solid_object.Name}</b>"
        )

    def export_and_validate_cad(self):
        doc, study = self._ensure_study()
        if doc is None or study is None or self._last_opt_result is None:
            QtWidgets.QMessageBox.information(
                self, "Run Synthesis First", "Run Reverse Topology Synthesis before exporting CAD."
            )
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            cad = reconstruct_25d_cad_solid(
                doc,
                self._last_opt_result,
                cutoff=self.cutoff_slider.value() / 100.0,
                create_sketch=True,
                solid_name="OptimizedFlexure",
                study=study,
            )
            self._last_cad_result = cad
            sc = evaluate_mechanism_calculix(
                doc,
                study,
                domain_override_obj=cad.solid_object,
                label="Optimized Flexure CalculiX",
                mesh_quality=2,
            )
            self._last_scorecard = sc
            self._render_scorecard(sc)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

    def _render_scorecard(self, sc: MechanismScorecard):
        if not sc.converged:
            self.scorecard_lbl.setText(f"<span style='color:#dc2626'>{sc.diagnostics}</span>")
            return
        fos_color = "#16a34a" if sc.safety_factor >= 2.0 else ("#d97706" if sc.safety_factor >= 1.2 else "#dc2626")
        self.scorecard_lbl.setText(
            f"<b>{sc.label}</b> ({sc.solver_used})<br>"
            f"Input Stroke: <b>{sc.input_stroke_um:.2f} µm</b> → "
            f"Stylus: <b>{sc.stylus_stroke_um:.2f} µm</b><br>"
            f"Gain: <b style='color:#16a34a'>{sc.amplification_gain:.2f}×</b> &nbsp;|&nbsp; "
            f"Drift: <b>{sc.parasitic_drift_pct:.1f}%</b><br>"
            f"Peak Stress: <b>{sc.peak_stress_mpa:.1f} MPa</b> &nbsp;|&nbsp; "
            f"FoS: <b style='color:{fos_color}'>{sc.safety_factor:.2f}</b><br>"
            f"<span style='color:#94a3b8;font-size:11px'>{sc.preload_note}</span>"
        )


def show_topopt_inspector() -> ReverseTopologyInspectorDock:
    """Show or raise the Reverse Topology Inspector dock."""
    global _TOPOPT_DOCK
    mw = FreeCADGui.getMainWindow()
    if _TOPOPT_DOCK is None:
        _TOPOPT_DOCK = ReverseTopologyInspectorDock(mw)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _TOPOPT_DOCK)
    _TOPOPT_DOCK.refresh()
    _TOPOPT_DOCK.show()
    _TOPOPT_DOCK.raise_()
    return _TOPOPT_DOCK
