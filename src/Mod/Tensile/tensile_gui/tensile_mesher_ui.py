# SPDX-License-Identifier: LGPL-2.1-or-later

"""Dedicated On-Demand Tensile Mesher & FEA / Modern FEM / Fluid CFD Prep Dialog.

Works seamlessly for BOTH Formfinder parametric architectural membranes AND
Freeform stretch tents, meshing the exact smooth NURBS CAD surface only when
the user is ready for structural or fluid simulation.
"""

from __future__ import annotations

from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from tensile_core.cad_builder import get_active_tensile_study
from tensile_core.tensile_mesher import (
    MESHER_TARGET_MODES,
    TensileMeshConfig,
    TensileMeshReport,
    clear_tensile_analysis_mesh,
    generate_tensile_analysis_mesh,
)

from .progress_dialog import run_with_tensile_progress


class TensileMesherDialog(QtWidgets.QDialog):
    """On-demand mesher bridging pure parametric NURBS canopies to FEA, Modern FEM & Open/Closed CFD."""

    def __init__(self, parent=None, study=None, default_target: str = "tensile_fea"):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("Tensile Mesher — FEA, Modern FEM & Open/Closed Fluid CFD Prep")
        self.setMinimumWidth(620)
        self.setMinimumHeight(560)
        self._study = study or get_active_tensile_study()
        self._default_target = default_target
        self._last_report: Optional[TensileMeshReport] = None
        self._build_ui()
        self._refresh_study_banner()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(10)

        hdr = QtWidgets.QLabel(
            "<b style='font-size:14px;'>On-Demand Analysis Mesher (Parametric NURBS → FEA / FEM / CFD)</b><br>"
            "<span style='color:#94a3b8;'>Design your membrane or stretch tent as a pure smooth parametric CAD surface first, "
            "then generate an exact simulation mesh only when ready for structural FEA, Modern FEM, or Open/Closed Fluid CFD.</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        # Active Study Status Banner
        self.study_card = QtWidgets.QLabel()
        self.study_card.setWordWrap(True)
        self.study_card.setStyleSheet(
            "background: #0f172a; color: #e2e8f0; border: 1px solid #334155;"
            "border-radius: 6px; padding: 8px 10px; font-size: 12px;"
        )
        root.addWidget(self.study_card)

        # Target Simulation Selector
        target_box = QtWidgets.QGroupBox("1. Simulation Target")
        t_lay = QtWidgets.QVBoxLayout(target_box)
        self.target_combo = QtWidgets.QComboBox()
        for key, label in MESHER_TARGET_MODES.items():
            self.target_combo.addItem(label, key)
        idx_def = self.target_combo.findData(self._default_target)
        if idx_def >= 0:
            self.target_combo.setCurrentIndex(idx_def)
        self.target_combo.currentIndexChanged.connect(self._on_target_changed)
        t_lay.addWidget(self.target_combo)

        self.target_desc = QtWidgets.QLabel()
        self.target_desc.setWordWrap(True)
        self.target_desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        t_lay.addWidget(self.target_desc)
        root.addWidget(target_box)

        # Mesh Sizing & Solver Options
        cfg_box = QtWidgets.QGroupBox("2. Surface Meshing && Domain Settings")
        form = QtWidgets.QFormLayout(cfg_box)
        form.setSpacing(7)

        size_row = QtWidgets.QHBoxLayout()
        self.edge_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.edge_slider.setRange(150, 1200)
        self.edge_slider.setSingleStep(50)
        self.edge_slider.setValue(450)
        self.edge_spin = QtWidgets.QDoubleSpinBox()
        self.edge_spin.setRange(150.0, 1500.0)
        self.edge_spin.setSingleStep(50.0)
        self.edge_spin.setDecimals(0)
        self.edge_spin.setValue(450.0)
        self.edge_spin.setSuffix(" mm")
        self.edge_slider.valueChanged.connect(lambda v: self.edge_spin.setValue(float(v)))
        self.edge_spin.valueChanged.connect(lambda v: self.edge_slider.setValue(int(min(1200, max(150, v)))))
        size_row.addWidget(self.edge_slider, 1)
        size_row.addWidget(self.edge_spin)
        form.addRow("Target Element Size:", size_row)

        opts_row = QtWidgets.QHBoxLayout()
        self.curv_chk = QtWidgets.QCheckBox("Curvature Refinement")
        self.curv_chk.setChecked(True)
        self.order2_chk = QtWidgets.QCheckBox("2nd-Order Elements (Tri6)")
        self.order2_chk.setChecked(False)
        self.overlay_chk = QtWidgets.QCheckBox("Show Mesh in 3D")
        self.overlay_chk.setChecked(True)
        opts_row.addWidget(self.curv_chk)
        opts_row.addWidget(self.order2_chk)
        opts_row.addWidget(self.overlay_chk)
        form.addRow("Mesh Options:", opts_row)

        # FEM Pressure option
        self.pressure_spin = QtWidgets.QDoubleSpinBox()
        self.pressure_spin.setRange(-3000.0, 3000.0)
        self.pressure_spin.setSingleStep(50.0)
        self.pressure_spin.setValue(-650.0)
        self.pressure_spin.setSuffix(" Pa")
        self.pressure_spin.setToolTip("Negative = wind uplift suction; positive = snow / downward load")
        form.addRow("FEM Design Pressure:", self.pressure_spin)

        # CFD Wind Tunnel / Enclosure options
        cfd_row = QtWidgets.QHBoxLayout()
        self.thick_spin = QtWidgets.QDoubleSpinBox()
        self.thick_spin.setRange(20.0, 200.0)
        self.thick_spin.setSingleStep(10.0)
        self.thick_spin.setValue(60.0)
        self.thick_spin.setSuffix(" mm")
        self.wind_dir_spin = QtWidgets.QDoubleSpinBox()
        self.wind_dir_spin.setRange(0.0, 359.0)
        self.wind_dir_spin.setSingleStep(15.0)
        self.wind_dir_spin.setValue(0.0)
        self.wind_dir_spin.setSuffix("°")
        self.ground_chk = QtWidgets.QCheckBox("Ground Wall")
        self.ground_chk.setChecked(True)
        cfd_row.addWidget(QtWidgets.QLabel("Baffle:"))
        cfd_row.addWidget(self.thick_spin)
        cfd_row.addWidget(QtWidgets.QLabel("Flow Dir:"))
        cfd_row.addWidget(self.wind_dir_spin)
        cfd_row.addWidget(self.ground_chk)
        form.addRow("Fluid CFD Domain:", cfd_row)

        root.addWidget(cfg_box)

        # Mesh Quality Report
        rep_box = QtWidgets.QGroupBox("3. Mesh Quality && Simulation Readiness")
        r_lay = QtWidgets.QVBoxLayout(rep_box)
        self.report_text = QtWidgets.QPlainTextEdit()
        self.report_text.setReadOnly(True)
        self.report_text.setMinimumHeight(118)
        self.report_text.setMaximumHeight(140)
        self.report_text.setPlainText(
            "No analysis mesh generated yet — document is in Pure Parametric NURBS CAD mode.\n"
            "Click 'Generate Mesh & Setup Study' to mesh the exact smooth NURBS canopy."
        )
        r_lay.addWidget(self.report_text)
        root.addWidget(rep_box)

        # Primary Action Buttons
        btn_row1 = QtWidgets.QHBoxLayout()
        self.btn_mesh = QtWidgets.QPushButton("Generate Mesh && Setup Study")
        self.btn_mesh.setMinimumHeight(34)
        self.btn_mesh.setStyleSheet(
            "QPushButton { background: #059669; color: #ffffff; font-weight: bold; border-radius: 5px; padding: 6px 14px; }"
            "QPushButton:hover { background: #047857; }"
        )
        self.btn_mesh.clicked.connect(self._on_generate_mesh)

        self.btn_clear = QtWidgets.QPushButton("Clear Mesh (Return to Pure CAD)")
        self.btn_clear.setMinimumHeight(34)
        self.btn_clear.clicked.connect(self._on_clear_mesh)

        btn_row1.addWidget(self.btn_mesh, 2)
        btn_row1.addWidget(self.btn_clear, 1)
        root.addLayout(btn_row1)

        # Direct Handoff Buttons to Solvers
        btn_row2 = QtWidgets.QHBoxLayout()
        self.btn_fea = QtWidgets.QPushButton("Run Tensile FEA...")
        self.btn_fea.clicked.connect(self._launch_tensile_fea)
        self.btn_fem = QtWidgets.QPushButton("Switch to Modern FEM")
        self.btn_fem.clicked.connect(self._launch_modern_fem)
        self.btn_cfd = QtWidgets.QPushButton("Run Wind / Fluid CFD...")
        self.btn_cfd.clicked.connect(self._launch_wind_cfd)
        btn_close = QtWidgets.QPushButton("Close")
        btn_close.clicked.connect(self.accept)

        btn_row2.addWidget(self.btn_fea)
        btn_row2.addWidget(self.btn_fem)
        btn_row2.addWidget(self.btn_cfd)
        btn_row2.addWidget(btn_close)
        root.addLayout(btn_row2)

        self._on_target_changed()

    def _refresh_study_banner(self) -> None:
        self._study = self._study or get_active_tensile_study()
        if self._study is None:
            self.study_card.setText(
                "<b style='color:#f59e0b;'>No Active Tensile Membrane or Stretch Tent Study Found</b><br>"
                "Create a shape in <b>Formfinder Studio</b> or <b>Freeform Stretch Tent</b> first, then open Mesher."
            )
            self.btn_mesh.setEnabled(False)
            return

        self.btn_mesh.setEnabled(True)
        area = float(getattr(self._study, "SurfaceAreaM2", 0.0))
        rep = str(getattr(self._study, "SurfaceRepresentation", "Smooth NURBS"))
        mstat = str(getattr(self._study, "AnalysisMeshStatus", "Not Meshed (Pure Parametric NURBS)"))
        pure = bool(getattr(self._study, "PureParametricMode", False))
        badge_col = "#10b981" if "Meshed (" in mstat else ("#f59e0b" if "Out of Date" in mstat else "#38bdf8")
        self.study_card.setText(
            f"<b>Active Parametric Canopy:</b> {self._study.Label}  ({area:.1f} m² • {rep})<br>"
            f"<b>CAD Mode:</b> {'Pure Parametric NURBS' if pure else 'Standard Parametric'}  |  "
            f"<b>Mesh Status:</b> <span style='color:{badge_col}; font-weight:bold;'>{mstat}</span>"
        )

    def _on_target_changed(self) -> None:
        mode = str(self.target_combo.currentData() or "tensile_fea")
        descs = {
            "tensile_fea": "Refines the smooth NURBS canopy and materializes the equilibrium membrane/cable/mast mesh for CalculiX *NLGEOM structural FEA.",
            "modern_fem": "Creates a native FreeCAD Modern FEM study (FemAnalysis + FemShellMesh + Fabric Material + Shell Thickness + Supports + Pressure + CalculiX).",
            "cfd_open": "Thickens the smooth NURBS canopy into a watertight 3D baffle solid and builds an Open Wind-Tunnel Fluid Domain with inlet/outlet/body/ground patches.",
            "cfd_closed": "Builds a watertight Closed Interior Air Cavity directly beneath the NURBS canopy down to the floor with classified inlet/outlet/wall patches for Indoor CFD.",
        }
        self.target_desc.setText(descs.get(mode, ""))
        self.order2_chk.setEnabled(mode == "modern_fem")
        self.pressure_spin.setEnabled(mode == "modern_fem")
        self.thick_spin.setEnabled(mode == "cfd_open")
        self.wind_dir_spin.setEnabled(mode in ("cfd_open", "cfd_closed"))
        self.ground_chk.setEnabled(mode == "cfd_open")

    def build_config(self) -> TensileMeshConfig:
        return TensileMeshConfig(
            target_mode=str(self.target_combo.currentData() or "tensile_fea"),
            target_edge_mm=float(self.edge_spin.value()),
            curvature_refinement=bool(self.curv_chk.isChecked()),
            second_order=bool(self.order2_chk.isChecked()),
            canopy_thickness_mm=float(self.thick_spin.value()),
            wind_direction_deg=float(self.wind_dir_spin.value()),
            design_pressure_pa=float(self.pressure_spin.value()),
            include_ground_wall=bool(self.ground_chk.isChecked()),
            show_mesh_overlay=bool(self.overlay_chk.isChecked()),
        )

    def _on_generate_mesh(self) -> None:
        if self._study is None:
            return
        cfg = self.build_config()

        def _work(cb):
            return generate_tensile_analysis_mesh(
                self._study.Document,
                self._study,
                config=cfg,
                progress_cb=cb,
            )

        rep = run_with_tensile_progress(
            f"Meshing Parametric NURBS Canopy ({cfg.target_mode})",
            _work,
            parent=self,
            subtitle=f"{self._study.Label} • Target {cfg.target_edge_mm:.0f} mm",
            auto_close=True,
            summary_fn=lambda r: r.summary if r is not None else "Done",
        )
        if rep is None:
            return
        self._last_report = rep
        self._refresh_study_banner()
        lines = [
            f"Target:        {MESHER_TARGET_MODES.get(rep.target_mode, rep.target_mode)}",
            f"Surface Mesh:  {rep.node_count} nodes, {rep.triangle_count} triangles ({rep.surface_area_m2:.1f} m²)",
            f"Edge Lengths:  min {rep.min_edge_mm:.0f} mm | mean {rep.mean_edge_mm:.0f} mm | max {rep.max_edge_mm:.0f} mm",
            f"Quality:       min angle {rep.min_angle_deg:.1f}° | 99% aspect ratio {rep.max_aspect_ratio:.2f}",
        ]
        if rep.fem_analysis_name:
            lines.append(f"Modern FEM:    Study '{rep.fem_analysis_name}' + Mesh '{rep.fem_mesh_name}' ready!")
        if rep.cfd_fluid_name:
            lines.append(
                f"Fluid CFD:     Domain '{rep.cfd_fluid_name}' (watertight={rep.watertight}, patches={rep.cfd_patches})"
            )
        lines.append(f"Objects:       {', '.join(rep.created_objects)}")
        self.report_text.setPlainText("\n".join(lines))

    def _on_clear_mesh(self) -> None:
        if self._study is None:
            return
        removed = clear_tensile_analysis_mesh(self._study.Document, self._study)
        self._refresh_study_banner()
        self.report_text.setPlainText(
            f"Cleared {removed} generated mesh/CFD object(s).\n"
            "Document returned to Pure Parametric NURBS CAD mode."
        )

    def _launch_tensile_fea(self) -> None:
        self.accept()
        FreeCADGui.runCommand("Tensile_RunFEA")

    def _launch_modern_fem(self) -> None:
        self.accept()
        try:
            FreeCADGui.activateWorkbench("FemWorkbench")
            from femmodern.ui_panels import show_study_inspector

            show_study_inspector()
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Switch to Modern FEM warning: {exc}\n")

    def _launch_wind_cfd(self) -> None:
        self.accept()
        FreeCADGui.runCommand("Tensile_WindCFD")
