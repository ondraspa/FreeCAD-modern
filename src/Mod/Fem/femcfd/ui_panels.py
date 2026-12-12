# SPDX-License-Identifier: LGPL-2.1-or-later

"""Docked Modern Open & Closed Fluids / CFD Inspector UI and Flow Wizard."""

from __future__ import annotations

from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from femmodern.study_manager import find_candidate_solids
from .fluid_domain import (
    FluidDomainResult,
    create_demo_pipe_doc,
    create_demo_wind_tunnel_doc,
    create_planar_lids,
    create_wind_tunnel_domain,
    extract_internal_fluid_volume,
    read_patch_metadata,
)
from .fluid_presets import FLUID_PRESETS
from .openfoam_case import CfdStudyConfig
from .openfoam_runner import CfdRunSummary, run_openfoam_cfd_study

_CFD_DOCK: Optional["ModernCfdInspectorDock"] = None


class ModernCfdInspectorDock(QtWidgets.QDockWidget):
    """Guided Flow Simulation Inspector for Open & Closed CFD."""

    def __init__(self, parent=None):
        super().__init__("Fluids / CFD Flow Inspector", parent or FreeCADGui.getMainWindow())
        self.setObjectName("ModernCfdInspector")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(320)
        self._active_domain: Optional[FluidDomainResult] = None
        self._last_summary: Optional[CfdRunSummary] = None
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet(
            """
            #ModernCfdInspector QGroupBox {
                margin-top: 16px;
                margin-left: 0px;
                margin-right: 0px;
                padding: 8px;
            }
            #ModernCfdInspector QGroupBox::title {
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

        # Quick Demo Launchers
        demo_row = QtWidgets.QHBoxLayout()
        pipe_btn = QtWidgets.QPushButton("Load Closed Pipe")
        pipe_btn.clicked.connect(self._load_pipe_demo)
        aero_btn = QtWidgets.QPushButton("Load Wind Tunnel")
        aero_btn.clicked.connect(self._load_aero_demo)
        demo_row.addWidget(pipe_btn)
        demo_row.addWidget(aero_btn)
        layout.addLayout(demo_row)

        # Step 1: Flow Type & Domain Setup
        dom_group = QtWidgets.QGroupBox("1. Flow Type && Fluid Domain")
        dom_layout = QtWidgets.QVBoxLayout(dom_group)
        dom_layout.setContentsMargins(6, 6, 6, 6)
        dom_layout.setSpacing(6)

        self.mode_combo = QtWidgets.QComboBox()
        self.mode_combo.addItem("Closed / Internal Flow (Pipes, Valves)", "closed")
        self.mode_combo.addItem("Open / External Flow (Wind Tunnel)", "open")
        dom_layout.addWidget(self.mode_combo)

        btn_row1 = QtWidgets.QHBoxLayout()
        self.lids_btn = QtWidgets.QPushButton("Create Lids")
        self.lids_btn.clicked.connect(self.action_create_lids)
        self.extract_btn = QtWidgets.QPushButton("Extract Fluid")
        self.extract_btn.clicked.connect(self.action_extract_internal)
        btn_row1.addWidget(self.lids_btn)
        btn_row1.addWidget(self.extract_btn)
        dom_layout.addLayout(btn_row1)

        btn_row2 = QtWidgets.QHBoxLayout()
        self.tunnel_btn = QtWidgets.QPushButton("Wind Tunnel")
        self.tunnel_btn.clicked.connect(self.action_create_wind_tunnel)
        self.ground_chk = QtWidgets.QCheckBox("Ground")
        self.sym_chk = QtWidgets.QCheckBox("Half-Sym")
        btn_row2.addWidget(self.tunnel_btn, 1)
        btn_row2.addWidget(self.ground_chk)
        btn_row2.addWidget(self.sym_chk)
        dom_layout.addLayout(btn_row2)

        self.domain_lbl = QtWidgets.QLabel("No fluid volume extracted yet.")
        self.domain_lbl.setWordWrap(True)
        self.domain_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        dom_layout.addWidget(self.domain_lbl)
        layout.addWidget(dom_group)

        # Step 2: Fluid & Boundary Conditions
        bc_group = QtWidgets.QGroupBox("2. Fluid && Boundary Conditions")
        form = QtWidgets.QFormLayout(bc_group)
        form.setContentsMargins(6, 6, 6, 6)
        form.setSpacing(6)

        self.fluid_combo = QtWidgets.QComboBox()
        for f in FLUID_PRESETS:
            self.fluid_combo.addItem(f.name)
        form.addRow("Fluid:", self.fluid_combo)

        self.vel_spin = QtWidgets.QDoubleSpinBox()
        self.vel_spin.setRange(0.05, 150.0)
        self.vel_spin.setValue(5.0)
        self.vel_spin.setSuffix(" m/s")
        form.addRow("Inlet Vel.:", self.vel_spin)

        self.pout_spin = QtWidgets.QDoubleSpinBox()
        self.pout_spin.setRange(-1e5, 1e6)
        self.pout_spin.setValue(0.0)
        self.pout_spin.setSuffix(" Pa")
        form.addRow("Outlet P:", self.pout_spin)

        self.turb_combo = QtWidgets.QComboBox()
        self.turb_combo.addItem("Turbulent (k-ω SST)", "kOmegaSST")
        self.turb_combo.addItem("Laminar", "laminar")
        form.addRow("Regime:", self.turb_combo)

        self.dir_combo = QtWidgets.QComboBox()
        self.dir_combo.addItem("+X", (1.0, 0.0, 0.0))
        self.dir_combo.addItem("-X", (-1.0, 0.0, 0.0))
        self.dir_combo.addItem("+Y", (0.0, 1.0, 0.0))
        self.dir_combo.addItem("+Z", (0.0, 0.0, 1.0))
        form.addRow("Flow Axis:", self.dir_combo)

        self.qual_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.qual_slider.setRange(1, 5)
        self.qual_slider.setValue(2)
        form.addRow("Mesh (1–5):", self.qual_slider)

        self.iter_spin = QtWidgets.QSpinBox()
        self.iter_spin.setRange(20, 2000)
        self.iter_spin.setValue(100)
        form.addRow("Iterations:", self.iter_spin)
        layout.addWidget(bc_group)

        # Step 3: Solve Button
        self.solve_btn = QtWidgets.QPushButton("▶  Mesh && Solve in OpenFOAM")
        self.solve_btn.setStyleSheet(
            "QPushButton { background: #0284c7; color: white; font-weight: bold; "
            "padding: 8px 10px; border-radius: 6px; }"
            "QPushButton:hover { background: #0369a1; }"
        )
        self.solve_btn.clicked.connect(self.action_mesh_and_solve)
        layout.addWidget(self.solve_btn)

        # Step 4: Engineering Goals & Post-Processing
        goals_group = QtWidgets.QGroupBox("3. Flow Goals && Visualization")
        g_layout = QtWidgets.QVBoxLayout(goals_group)
        g_layout.setContentsMargins(6, 6, 6, 6)
        self.goals_lbl = QtWidgets.QLabel(
            "Run OpenFOAM to display Pressure Drop, Flow Rate, Velocity & Drag."
        )
        self.goals_lbl.setWordWrap(True)
        g_layout.addWidget(self.goals_lbl)

        vis_row = QtWidgets.QHBoxLayout()
        self.stream_btn = QtWidgets.QPushButton("Streamlines")
        self.stream_btn.clicked.connect(self.action_toggle_streamlines)
        self.cut_btn = QtWidgets.QPushButton("Cut-Plane")
        self.cut_btn.clicked.connect(self.action_toggle_cutplane)
        vis_row.addWidget(self.stream_btn)
        vis_row.addWidget(self.cut_btn)
        g_layout.addLayout(vis_row)
        layout.addWidget(goals_group)

        layout.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)

    def _find_active_fluid_obj(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return None
        if self._active_domain is not None:
            obj = doc.getObject(self._active_domain.fluid_object.Name)
            if obj is not None:
                return obj
        for obj in doc.Objects:
            if hasattr(obj, "CfdPatchFacesJson"):
                return obj
        return None

    def _load_pipe_demo(self):
        doc, pipe = create_demo_pipe_doc()
        self.mode_combo.setCurrentIndex(0)
        self.fluid_combo.setCurrentText("Water (20 °C)")
        self.vel_spin.setValue(2.0)
        self._active_domain = extract_internal_fluid_volume(doc, pipe)
        self.domain_lbl.setText(self._active_domain.note)
        try:
            FreeCADGui.activeDocument().activeView().viewAxonometric()
            FreeCADGui.SendMsgToActiveView("ViewFit")
        except Exception:
            pass

    def _load_aero_demo(self):
        doc, pod = create_demo_wind_tunnel_doc()
        self.mode_combo.setCurrentIndex(1)
        self.fluid_combo.setCurrentText("Air (20 °C)")
        self.vel_spin.setValue(15.0)
        self._active_domain = create_wind_tunnel_domain(
            doc, [pod], flow_direction=(1.0, 0.0, 0.0), ground_wall=self.ground_chk.isChecked()
        )
        self.domain_lbl.setText(self._active_domain.note)
        try:
            FreeCADGui.activeDocument().activeView().viewAxonometric()
            FreeCADGui.SendMsgToActiveView("ViewFit")
        except Exception:
            pass

    def action_create_lids(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        sels = FreeCADGui.Selection.getSelectionEx()
        target = sels[0].Object if sels else (find_candidate_solids(doc)[0] if find_candidate_solids(doc) else None)
        face_names = list(sels[0].SubElementNames) if sels and sels[0].SubElementNames else None
        if target is None:
            return
        try:
            lids = create_planar_lids(doc, target, opening_face_names=face_names)
            self.domain_lbl.setText(f"Created {len(lids)} planar fluid lid(s). Now click Extract Fluid Cavity.")
        except Exception as exc:
            self.domain_lbl.setText(f"Lid creation note: {exc}")

    def action_extract_internal(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        solids = [o for o in find_candidate_solids(doc) if not o.Name.startswith("CfdLid")]
        if not solids:
            return
        lids = [o for o in doc.Objects if o.Name.startswith("CfdLid")]
        try:
            self._active_domain = extract_internal_fluid_volume(doc, solids[0], lid_objs=lids or None)
            self.mode_combo.setCurrentIndex(0)
            self.domain_lbl.setText(self._active_domain.note)
        except Exception as exc:
            self.domain_lbl.setText(f"Extraction error: {exc}")

    def action_create_wind_tunnel(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        sels = [s.Object for s in FreeCADGui.Selection.getSelectionEx()]
        targets = sels if sels else find_candidate_solids(doc)
        if not targets:
            return
        try:
            self._active_domain = create_wind_tunnel_domain(
                doc,
                targets,
                flow_direction=self.dir_combo.currentData(),
                ground_wall=self.ground_chk.isChecked(),
                symmetry_half=self.sym_chk.isChecked(),
            )
            self.mode_combo.setCurrentIndex(1)
            self.domain_lbl.setText(self._active_domain.note)
        except Exception as exc:
            self.domain_lbl.setText(f"Wind tunnel error: {exc}")

    def action_mesh_and_solve(self):
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        fluid_obj = self._find_active_fluid_obj()
        if fluid_obj is None:
            if self.mode_combo.currentData() == "closed":
                self.action_extract_internal()
            else:
                self.action_create_wind_tunnel()
            fluid_obj = self._find_active_fluid_obj()
        if fluid_obj is None:
            self.goals_lbl.setText("Extract an internal fluid cavity or create a wind tunnel first.")
            return

        flow_mode = getattr(fluid_obj, "CfdFlowMode", self.mode_combo.currentData())
        fdir_vec = getattr(fluid_obj, "CfdFlowDirection", None)
        fdir = (float(fdir_vec.x), float(fdir_vec.y), float(fdir_vec.z)) if fdir_vec else self.dir_combo.currentData()
        a_ref = float(getattr(fluid_obj, "CfdFrontalAreaM2", 0.001) or 0.001)

        cfg = CfdStudyConfig(
            case_name=f"Cfd_{flow_mode}",
            flow_mode=flow_mode,
            fluid_name=self.fluid_combo.currentText(),
            inlet_velocity_m_s=self.vel_spin.value(),
            outlet_pressure_pa=self.pout_spin.value(),
            turbulence_model=self.turb_combo.currentData(),
            max_iterations=self.iter_spin.value(),
            mesh_quality=self.qual_slider.value(),
            flow_direction=fdir,
            frontal_area_m2=a_ref,
        )

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            summary = run_openfoam_cfd_study(
                doc,
                fluid_obj,
                cfg,
                patch_faces=read_patch_metadata(fluid_obj),
                import_results=True,
            )
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self._last_summary = summary
        if not summary.converged:
            self.goals_lbl.setText(f"<span style='color:#dc2626'>{summary.diagnostics}</span>")
            return

        g = summary.goals
        lines = [
            f"<b>OpenFOAM Converged</b> ({summary.iterations_completed} iters, {summary.cell_count:,} cells)",
            f"Max Velocity: <b>{g.max_velocity_m_s:.2f} m/s</b>",
        ]
        if flow_mode == "closed":
            lines.append(f"Pressure Drop ΔP: <b>{g.pressure_drop_pa:.2f} Pa</b>")
            lines.append(f"Volume Flow Rate: <b>{g.inlet_flow_l_min:.2f} L/min</b>")
        else:
            lines.append(f"Drag Force F<sub>d</sub>: <b>{g.drag_n:.4f} N</b> (C<sub>d</sub>={g.cd:.3f})")
            lines.append(f"Lift Force F<sub>l</sub>: <b>{g.lift_n:.4f} N</b> (C<sub>l</sub>={g.cl:.3f})")
        self.goals_lbl.setText("<br>".join(lines))

    def action_toggle_streamlines(self):
        if self._last_summary and self._last_summary.streamlines_object:
            vo = self._last_summary.streamlines_object.ViewObject
            vo.Visibility = not vo.Visibility

    def action_toggle_cutplane(self):
        if self._last_summary and self._last_summary.cut_plane_object:
            vo = self._last_summary.cut_plane_object.ViewObject
            vo.Visibility = not vo.Visibility


def show_cfd_inspector() -> ModernCfdInspectorDock:
    """Show or raise the docked Modern Fluids / CFD Inspector."""
    global _CFD_DOCK
    mw = FreeCADGui.getMainWindow()
    if _CFD_DOCK is None:
        _CFD_DOCK = ModernCfdInspectorDock(mw)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _CFD_DOCK)
    _CFD_DOCK.show()
    _CFD_DOCK.raise_()
    return _CFD_DOCK
