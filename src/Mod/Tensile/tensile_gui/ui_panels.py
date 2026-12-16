# SPDX-License-Identifier: LGPL-2.1-or-later

"""Docked Tensile Inspector and New Tent / Membrane Wizard dialogs."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from tensile_core.cad_builder import (
    _regenerate_mesh_from_study_properties,
    _study_sync_guard,
    apply_membrane_display_state,
    create_or_update_tensile_study,
    get_active_tensile_study,
    load_mesh_from_study,
    set_calculation_mesh_visibility,
    set_smooth_surface_mode,
)
from tensile_core.form_finding import FormFindingResult, solve_form_finding
from tensile_core.materials import (
    CABLE_MATERIALS,
    MEMBRANE_MATERIALS,
    POLE_MATERIALS,
)
from tensile_core.presets import PRESET_CATALOG, generate_from_custom_boundary, generate_preset
from tensile_core.formfinder_studio import (
    FORMFINDER_TEMPLATES,
    build_formfinder_scene,
    create_formfinder_template,
    solve_formfinder_membrane,
)
from tensile_core.cmt_sheet import K3_MACRO_CATALOG, build_k3_tent_macro
from tensile_core.stretch_tent import (
    STRETCH_PRESETS,
    STRETCH_PRESET_CATEGORIES,
    StretchTentConfig,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    reset_stretch_rigging_overrides,
    solve_stretch_form_finding,
)

from .progress_dialog import run_with_tensile_progress


_INSPECTOR_DOCK: Optional["TensileInspectorDock"] = None


def _is_stretch_study(study) -> bool:
    """Return True if `study` is a Freeform Stretch Tent study with serialized StretchConfigJSON."""
    if study is None:
        return False
    ptype = str(getattr(study, "TensileStudyType", "") or "")
    return ptype.startswith("stretch_") and bool(getattr(study, "StretchConfigJSON", ""))


def _ensure_doc():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("TensileProject")
    return doc


def _fit_view():
    try:
        v = FreeCADGui.ActiveDocument.ActiveView
        if v:
            v.viewIsometric()
            v.fitAll()
    except Exception:
        pass


class NewTentWizardDialog(QtWidgets.QDialog):
    """Parametric wizard for creating all 5 architectural membrane families & all 23 Freeform stretch tents."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("New Tent & Tensile Membrane")
        self.setMinimumWidth(470)
        self._build_ui()

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QtWidgets.QLabel(
            "<b>Create Parametric Tent / Tensile Membrane Structure</b><br>"
            "<span style='color:#94a3b8'>Generates initial topology, runs FDM + Nonlinear DR "
            "form-finding, and builds 3D steel masts, poles, cables &amp; anchor plates.</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        form = QtWidgets.QFormLayout()
        form.setSpacing(7)

        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset_combo.setMinimumContentsLength(22)
        for key, title, family in PRESET_CATALOG:
            self.preset_combo.addItem(f"{title}  [{family}]", key)
        for pid, pinfo in STRETCH_PRESETS.items():
            cat_lbl = STRETCH_PRESET_CATEGORIES.get(str(pinfo.get("category", "modular")), "Stretch Tent")
            self.preset_combo.addItem(f"{pinfo['name']}  [Stretch — {cat_lbl}]", f"stretch:{pid}")
        self.preset_combo.addItem("Custom Selected 3D Wire / Edges  [CAD Boundary]", "custom_boundary")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        form.addRow("Structure Type:", self.preset_combo)

        self.mat_combo = QtWidgets.QComboBox()
        for m in MEMBRANE_MATERIALS:
            self.mat_combo.addItem(f"{m.name} (Roll {m.roll_width_m:.2f} m)", m.id)
        self.mat_combo.setCurrentIndex(2)  # PVC Type III 1002 S2
        form.addRow("Membrane Fabric:", self.mat_combo)

        self.cable_combo = QtWidgets.QComboBox()
        for c in CABLE_MATERIALS:
            self.cable_combo.addItem(c.name, c.id)
        self.cable_combo.setCurrentIndex(2)  # D10 mm
        form.addRow("Structural Cable:", self.cable_combo)

        self.pole_combo = QtWidgets.QComboBox()
        for p in POLE_MATERIALS:
            self.pole_combo.addItem(p.name, p.id)
        self.pole_combo.setCurrentIndex(1)  # Steel CHS 139.7
        form.addRow("Mast / Arch / Pole:", self.pole_combo)

        self.span_x_spin = QtWidgets.QDoubleSpinBox()
        self.span_x_spin.setRange(1.5, 80.0)
        self.span_x_spin.setValue(8.0)
        self.span_x_spin.setSuffix(" m")
        form.addRow("Span X / Diameter:", self.span_x_spin)

        self.span_y_spin = QtWidgets.QDoubleSpinBox()
        self.span_y_spin.setRange(1.5, 80.0)
        self.span_y_spin.setValue(8.0)
        self.span_y_spin.setSuffix(" m")
        form.addRow("Span Y / Length:", self.span_y_spin)

        self.high_z_spin = QtWidgets.QDoubleSpinBox()
        self.high_z_spin.setRange(0.5, 30.0)
        self.high_z_spin.setValue(4.4)
        self.high_z_spin.setSuffix(" m")
        form.addRow("Peak / High Height:", self.high_z_spin)

        self.low_z_spin = QtWidgets.QDoubleSpinBox()
        self.low_z_spin.setRange(0.0, 20.0)
        self.low_z_spin.setValue(2.0)
        self.low_z_spin.setSuffix(" m")
        form.addRow("Eave / Low Height:", self.low_z_spin)

        self.sag_spin = QtWidgets.QDoubleSpinBox()
        self.sag_spin.setRange(2.0, 20.0)
        self.sag_spin.setValue(8.0)
        self.sag_spin.setSuffix(" %")
        form.addRow("Cable Scallop Sag:", self.sag_spin)

        self.prestress_spin = QtWidgets.QDoubleSpinBox()
        self.prestress_spin.setRange(0.1, 20.0)
        self.prestress_spin.setValue(3.0)
        self.prestress_spin.setSuffix(" kN/m")
        form.addRow("Target Prestress:", self.prestress_spin)

        self.pressure_spin = QtWidgets.QDoubleSpinBox()
        self.pressure_spin.setRange(0.0, 2500.0)
        self.pressure_spin.setValue(350.0)
        self.pressure_spin.setSuffix(" Pa")
        form.addRow("Internal Pressure:", self.pressure_spin)

        self.count_spin = QtWidgets.QSpinBox()
        self.count_spin.setRange(2, 12)
        self.count_spin.setValue(6)
        form.addRow("Points / Bays / Masts:", self.count_spin)

        self.style_combo = QtWidgets.QComboBox()
        self.style_combo.addItem("Crossed-Pole Geodesic Dome", "dome")
        self.style_combo.addItem("Multi-Hoop Tunnel Tent", "tunnel")
        form.addRow("Camping Pole Style:", self.style_combo)

        self.double_layer_check = QtWidgets.QCheckBox("Double-layer ETFE pneumatic cushion (upper + lower foil)")
        self.double_layer_check.setChecked(True)
        form.addRow("", self.double_layer_check)

        self.auto_ff_check = QtWidgets.QCheckBox("Run FDM + Dynamic Relaxation form-finding immediately")
        self.auto_ff_check.setChecked(True)
        form.addRow("", self.auto_ff_check)

        layout.addLayout(form)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        btns.button(QtWidgets.QDialogButtonBox.Ok).setText("Create Tent")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self._on_preset_changed()

    def _select_combo_data(self, combo: QtWidgets.QComboBox, target: str) -> None:
        idx = combo.findData(target)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _on_preset_changed(self):
        key = self.preset_combo.currentData()
        self.pressure_spin.setEnabled(key == "pneumatic_cushion")
        self.double_layer_check.setEnabled(key == "pneumatic_cushion")
        self.style_combo.setEnabled(key == "bending_active_tent")

        # Smart engineering defaults per structure family
        if key == "hypar":
            self.span_x_spin.setValue(8.0)
            self.span_y_spin.setValue(8.0)
            self.high_z_spin.setValue(4.2)
            self.low_z_spin.setValue(2.0)
            self.prestress_spin.setValue(3.0)
            self._select_combo_data(self.mat_combo, "pvc_type3_1002")
            self._select_combo_data(self.pole_combo, "steel_chs_139")
        elif key == "star_sail":
            self.span_x_spin.setValue(11.0)
            self.high_z_spin.setValue(3.8)
            self.low_z_spin.setValue(2.1)
            self.count_spin.setValue(6)
            self.prestress_spin.setValue(1.0)
            self._select_combo_data(self.mat_combo, "hdpe_commercial_95")
            self._select_combo_data(self.pole_combo, "steel_chs_88")
        elif key == "conic":
            self.span_x_spin.setValue(13.0)
            self.high_z_spin.setValue(6.2)
            self.low_z_spin.setValue(2.6)
            self.count_spin.setValue(8)
            self.prestress_spin.setValue(3.0)
            self._select_combo_data(self.mat_combo, "pvc_type3_1002")
            self._select_combo_data(self.pole_combo, "steel_chs_193")
        elif key == "ridge_valley":
            self.span_x_spin.setValue(12.0)
            self.span_y_spin.setValue(10.0)
            self.high_z_spin.setValue(4.8)
            self.low_z_spin.setValue(2.6)
            self.count_spin.setValue(3)
            self.prestress_spin.setValue(3.0)
            self._select_combo_data(self.mat_combo, "pvc_type3_1002")
        elif key == "arch_vault":
            self.span_x_spin.setValue(10.0)
            self.span_y_spin.setValue(14.0)
            self.high_z_spin.setValue(4.6)
            self.low_z_spin.setValue(1.2)
            self.count_spin.setValue(3)
            self.prestress_spin.setValue(3.0)
            self._select_combo_data(self.mat_combo, "pvc_type3_1002")
            self._select_combo_data(self.pole_combo, "alu_arch_100")
        elif key == "pneumatic_cushion":
            self.span_x_spin.setValue(8.0)
            self.span_y_spin.setValue(5.0)
            self.high_z_spin.setValue(1.1)
            self.pressure_spin.setValue(350.0)
            self.prestress_spin.setValue(0.6)
            self._select_combo_data(self.mat_combo, "etfe_250um")
            self._select_combo_data(self.pole_combo, "alu_arch_100")
        elif key == "bending_active_tent":
            self.span_x_spin.setValue(3.2)
            self.span_y_spin.setValue(3.2)
            self.high_z_spin.setValue(1.55)
            self.low_z_spin.setValue(0.0)
            self.count_spin.setValue(3)
            self.prestress_spin.setValue(0.035)
            self._select_combo_data(self.mat_combo, "ripstop_40d_silnylon")
            self._select_combo_data(self.cable_combo, "cable_dyneema_4")
            self._select_combo_data(self.pole_combo, "gfrp_pole_9_5")
        elif isinstance(key, str) and key.startswith("stretch:"):
            pid = key.split(":", 1)[1]
            cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)
            self.span_x_spin.setValue(cfg.width_m)
            self.span_y_spin.setValue(cfg.length_m)
            self.high_z_spin.setValue(max((p.height_m for p in cfg.poles), default=5.0))
            self.low_z_spin.setValue(cfg.eave_height_m)
            self.count_spin.setValue(max(2, min(12, len(cfg.poles))))
            self.prestress_spin.setValue(max(0.5, cfg.pre_stretch_pct * 0.15))
            self._select_combo_data(self.mat_combo, cfg.fabric_id)

    def build_stretch_config(self):
        key = self.preset_combo.currentData()
        if not (isinstance(key, str) and key.startswith("stretch:")):
            return None
        pid = key.split(":", 1)[1]
        cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)
        cfg.width_m = float(self.span_x_spin.value())
        cfg.length_m = float(self.span_y_spin.value())
        cfg.eave_height_m = float(self.low_z_spin.value())
        mat_id = self.mat_combo.currentData()
        if isinstance(mat_id, str) and mat_id.startswith("stretch_"):
            cfg.fabric_id = mat_id
        return cfg

    def build_mesh(self):
        key = self.preset_combo.currentData()
        mat_id = self.mat_combo.currentData()
        cable_id = self.cable_combo.currentData()
        pole_id = self.pole_combo.currentData()
        ps = self.prestress_spin.value()

        if key == "custom_boundary":
            pts = _extract_selected_boundary_points_m()
            return generate_from_custom_boundary(
                pts,
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "hypar":
            return generate_preset(
                "hypar",
                span_x_m=self.span_x_spin.value(),
                span_y_m=self.span_y_spin.value(),
                high_z_m=self.high_z_spin.value(),
                low_z_m=self.low_z_spin.value(),
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "star_sail":
            return generate_preset(
                "star_sail",
                n_points=self.count_spin.value(),
                radius_m=0.5 * self.span_x_spin.value(),
                high_z_m=self.high_z_spin.value(),
                low_z_m=self.low_z_spin.value(),
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "conic":
            return generate_preset(
                "conic",
                radius_m=0.5 * self.span_x_spin.value(),
                peak_z_m=self.high_z_spin.value(),
                eave_z_m=self.low_z_spin.value(),
                n_perimeter_masts=self.count_spin.value(),
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "ridge_valley":
            bays = max(1, min(6, self.count_spin.value()))
            return generate_preset(
                "ridge_valley",
                n_bays=bays,
                bay_width_m=self.span_x_spin.value() / float(bays),
                span_y_m=self.span_y_spin.value(),
                ridge_z_m=self.high_z_spin.value(),
                valley_z_m=max(self.low_z_spin.value() + 0.3, 0.5 * (self.high_z_spin.value() + self.low_z_spin.value())),
                eave_z_m=self.low_z_spin.value(),
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "arch_vault":
            return generate_preset(
                "arch_vault",
                span_x_m=self.span_x_spin.value(),
                length_y_m=self.span_y_spin.value(),
                arch_height_m=self.high_z_spin.value(),
                eave_z_m=self.low_z_spin.value(),
                n_arches=max(2, self.count_spin.value()),
                cable_sag_pct=self.sag_spin.value(),
                material_id=mat_id,
                cable_id=cable_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        if key == "pneumatic_cushion":
            return generate_preset(
                "pneumatic_cushion",
                span_x_m=self.span_x_spin.value(),
                span_y_m=self.span_y_spin.value(),
                rise_m=self.high_z_spin.value(),
                internal_pressure_pa=self.pressure_spin.value(),
                double_layer=self.double_layer_check.isChecked(),
                material_id=mat_id,
                pole_id=pole_id,
                prestress_kn_m=ps,
            )
        return generate_preset(
            "bending_active_tent",
            style=self.style_combo.currentData(),
            span_x_m=self.span_x_spin.value(),
            span_y_m=self.span_y_spin.value(),
            arch_height_m=self.high_z_spin.value(),
            n_hoops=max(2, self.count_spin.value()),
            material_id=mat_id,
            cable_id=cable_id,
            pole_id=pole_id,
            prestress_kn_m=ps,
        )


def _extract_selected_boundary_points_m():
    """Extract ordered 3D corner points (meters) from currently selected FreeCAD wire/edges, with safe fallback."""
    pts = []
    try:
        sel = FreeCADGui.Selection.getSelectionEx()
        for sx in sel:
            shp = getattr(sx.Object, "Shape", None)
            if shp is None:
                continue
            verts = shp.OrderedVertexes if hasattr(shp, "OrderedVertexes") and shp.OrderedVertexes else shp.Vertexes
            for v in verts:
                pt = (v.Point.x / 1000.0, v.Point.y / 1000.0, v.Point.z / 1000.0)
                if not pts or (abs(pt[0] - pts[-1][0]) + abs(pt[1] - pts[-1][1]) + abs(pt[2] - pts[-1][2]) > 1e-3):
                    pts.append(pt)
    except Exception:
        pass
    if len(pts) < 3:
        # Clean asymmetric 5-point architectural courtyard canopy fallback
        return [
            (-4.0, -3.5, 4.2),
            (4.0, -3.0, 2.2),
            (5.0, 2.5, 4.5),
            (0.0, 4.8, 2.1),
            (-4.5, 2.0, 3.6),
        ]
    return pts


class TensileInspectorDock(QtWidgets.QDockWidget):
    """Docked Tent & Tensile Membrane Engineering Inspector."""

    def __init__(self, parent=None):
        super().__init__("Membrane Studio (Formfinder && K3-Tent)", parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileInspectorDock")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(385)
        self._last_ff: Optional[FormFindingResult] = None
        self._last_fea: Any = None
        self._last_patterns: Any = None
        self._syncing_ui: bool = False
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        self.setStyleSheet(
            """
            #TensileInspectorDock QGroupBox {
                margin-top: 16px;
                margin-left: 0px;
                margin-right: 0px;
                padding: 8px;
            }
            #TensileInspectorDock QGroupBox::title {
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

        def _compact_combo(cb: QtWidgets.QComboBox) -> QtWidgets.QComboBox:
            cb.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(10)
            return cb

        # Header + 1-click Switch to Stretch Tent Workbench
        wb_hdr = QtWidgets.QHBoxLayout()
        lbl_hdr = QtWidgets.QLabel("<b>Formfinder &amp; K3-Tent Studio</b>")
        lbl_hdr.setStyleSheet("color:#38bdf8;font-size:12px;")
        wb_hdr.addWidget(lbl_hdr, 1)
        self.switch_stretch_btn = QtWidgets.QPushButton("Stretch Tent WB →")
        self.switch_stretch_btn.setToolTip(
            "Switch cleanly to the Freeform && RHI Stretch Tent Workbench (Drag-and-Drop Rigging, Custom Fit, CMT Sheets)."
        )
        self.switch_stretch_btn.setMaximumHeight(24)
        self.switch_stretch_btn.clicked.connect(self._switch_to_stretch_wb)
        wb_hdr.addWidget(self.switch_stretch_btn)
        layout.addLayout(wb_hdr)

        # 0. Native Docked Formfinder & K3-Tent Macro Builder (zero popup required!)
        studio_box = QtWidgets.QGroupBox("0. Formfinder Velarias && K3-Tent Macros")
        sf = QtWidgets.QVBoxLayout(studio_box)
        sf.setSpacing(5)

        ff_row = QtWidgets.QHBoxLayout()
        self.ff_template_combo = _compact_combo(QtWidgets.QComboBox())
        self.ff_template_combo.setToolTip("Austrian Formfinder parametric membrane canopy template (Hypar, Star Sail, Conic, Twin-Peak, Arch Vault).")
        for tid, tinfo in FORMFINDER_TEMPLATES.items():
            self.ff_template_combo.addItem(str(tinfo.get("name", tid)), tid)
        ff_row.addWidget(self.ff_template_combo, 1)
        self.ff_build_btn = QtWidgets.QPushButton("Build Velaria")
        self.ff_build_btn.setToolTip("Solve Formfinder membrane equilibrium and build smooth NURBS canopy + steel masts.")
        self.ff_build_btn.clicked.connect(self._build_formfinder_quick)
        ff_row.addWidget(self.ff_build_btn)
        sf.addLayout(ff_row)

        ff_row2 = QtWidgets.QHBoxLayout()
        self.ff_drag_btn = QtWidgets.QPushButton("Live 3D Drag")
        self.ff_drag_btn.setToolTip("Drag membrane mast tops and corner tie-offs directly in the 3D viewport with live equilibrium update.")
        self.ff_drag_btn.clicked.connect(self._start_formfinder_drag)
        self.ff_sculpt_btn = QtWidgets.QPushButton("2D/3D Sculptor...")
        self.ff_sculpt_btn.setToolTip("Open expanded Formfinder edge-split, conic ring & interior point sculptor window.")
        self.ff_sculpt_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_FormfinderStudio"))
        ff_row2.addWidget(self.ff_drag_btn)
        ff_row2.addWidget(self.ff_sculpt_btn)
        sf.addLayout(ff_row2)

        k3_form = QtWidgets.QFormLayout()
        k3_form.setSpacing(4)
        self.k3_macro_combo = _compact_combo(QtWidgets.QComboBox())
        self.k3_macro_combo.setToolTip("European K3-Tent parametric architectural structures (Clear-Span Keder Hall, Pagoda, Arcum, Geodesic Dome).")
        for mid, minfo in K3_MACRO_CATALOG.items():
            self.k3_macro_combo.addItem(str(minfo.get("name", mid)), mid)
        self.k3_macro_combo.currentIndexChanged.connect(self._on_k3_macro_changed)
        k3_form.addRow("K3 Model:", self.k3_macro_combo)

        k3_grid = QtWidgets.QGridLayout()
        k3_grid.setSpacing(4)
        self.k3_w_spin = QtWidgets.QDoubleSpinBox()
        self.k3_w_spin.setRange(3.0, 60.0)
        self.k3_w_spin.setValue(15.0)
        self.k3_w_spin.setSuffix(" m")
        self.k3_w_spin.setToolTip("Clear span width of the K3-Tent structure (m).")
        self.k3_l_spin = QtWidgets.QDoubleSpinBox()
        self.k3_l_spin.setRange(3.0, 100.0)
        self.k3_l_spin.setValue(20.0)
        self.k3_l_spin.setSuffix(" m")
        self.k3_l_spin.setToolTip("Total hall / pavilion length along keder bays (m).")
        self.k3_bays_spin = QtWidgets.QSpinBox()
        self.k3_bays_spin.setRange(1, 24)
        self.k3_bays_spin.setValue(4)
        self.k3_bays_spin.setToolTip("Number of structural portal bays / geodesic sectors.")
        self.k3_eave_spin = QtWidgets.QDoubleSpinBox()
        self.k3_eave_spin.setRange(0.0, 12.0)
        self.k3_eave_spin.setValue(3.2)
        self.k3_eave_spin.setSuffix(" m")
        self.k3_eave_spin.setToolTip("Side eave column / keder track elevation above grade (m).")
        self.k3_peak_spin = QtWidgets.QDoubleSpinBox()
        self.k3_peak_spin.setRange(2.0, 20.0)
        self.k3_peak_spin.setValue(6.0)
        self.k3_peak_spin.setSuffix(" m")
        self.k3_peak_spin.setToolTip("Apex / ridge peak height above ground (m).")

        k3_grid.addWidget(QtWidgets.QLabel("Width:"), 0, 0)
        k3_grid.addWidget(self.k3_w_spin, 0, 1)
        k3_grid.addWidget(QtWidgets.QLabel("Length:"), 0, 2)
        k3_grid.addWidget(self.k3_l_spin, 0, 3)
        k3_grid.addWidget(QtWidgets.QLabel("Eave:"), 1, 0)
        k3_grid.addWidget(self.k3_eave_spin, 1, 1)
        k3_grid.addWidget(QtWidgets.QLabel("Peak:"), 1, 2)
        k3_grid.addWidget(self.k3_peak_spin, 1, 3)
        k3_grid.addWidget(QtWidgets.QLabel("Bays:"), 2, 0)
        k3_grid.addWidget(self.k3_bays_spin, 2, 1)
        self.k3_build_btn = QtWidgets.QPushButton("Build K3 Structure")
        self.k3_build_btn.setToolTip("Generate pure parametric NURBS canopy && 3D aluminum/steel structural frame ready for Mesher.")
        self.k3_build_btn.setStyleSheet("QPushButton{background:#0284c7;color:white;font-weight:bold;padding:4px 6px;border-radius:4px;}")
        self.k3_build_btn.clicked.connect(self._build_k3_macro_quick)
        k3_grid.addWidget(self.k3_build_btn, 2, 2, 1, 2)
        sf.addLayout(k3_form)
        sf.addLayout(k3_grid)

        self.mesher_quick_btn = QtWidgets.QPushButton("On-Demand Mesher → FEA / CFD")
        self.mesher_quick_btn.setToolTip("Discretize the smooth parametric NURBS surface into finite elements (Tri3/Quad4/3D Air) for FEA && CFD.")
        self.mesher_quick_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_Mesher"))
        sf.addWidget(self.mesher_quick_btn)
        layout.addWidget(studio_box)

        # 1. Quick Preset & Study Header
        preset_box = QtWidgets.QGroupBox("1. Tent Structure && Fabric")
        pf = QtWidgets.QFormLayout(preset_box)
        pf.setSpacing(6)

        self.preset_combo = _compact_combo(QtWidgets.QComboBox())
        self.preset_combo.setToolTip("Select an architectural tensile membrane family or classic tent preset.")
        for key, title, _ in PRESET_CATALOG:
            self.preset_combo.addItem(title, key)
        for pid, pinfo in STRETCH_PRESETS.items():
            self.preset_combo.addItem(f"[Stretch] {pinfo['name']}", f"stretch:{pid}")
        pf.addRow("Preset:", self.preset_combo)

        self.mat_combo = _compact_combo(QtWidgets.QComboBox())
        self.mat_combo.setToolTip("Choose architectural membrane fabric spec (Serge Ferrari Precontraint, Mehler, PTFE Sheerfill, ETFE).")
        for m in MEMBRANE_MATERIALS:
            self.mat_combo.addItem(f"{m.category}: {m.id}", m.id)
        self.mat_combo.setCurrentIndex(2)
        pf.addRow("Fabric:", self.mat_combo)

        self.prestress_spin = QtWidgets.QDoubleSpinBox()
        self.prestress_spin.setRange(0.1, 20.0)
        self.prestress_spin.setValue(3.0)
        self.prestress_spin.setSuffix(" kN/m")
        self.prestress_spin.setToolTip("Biaxial membrane prestress force intensity (kN/m) in warp and weft directions.")
        pf.addRow("Prestress:", self.prestress_spin)

        btn_row1 = QtWidgets.QHBoxLayout()
        self.create_btn = QtWidgets.QPushButton("Create")
        self.create_btn.setToolTip("Generate selected membrane or stretch preset with solved form-finding geometry.")
        self.create_btn.clicked.connect(self.create_quick_preset)
        self.wizard_btn = QtWidgets.QPushButton("Wizard...")
        self.wizard_btn.setToolTip("Open guided New Tent && Membrane parametric creation wizard.")
        self.wizard_btn.clicked.connect(self.open_wizard)
        self.gallery_btn = QtWidgets.QPushButton("Gallery...")
        self.gallery_btn.setToolTip("Browse all categorized Architectural Membrane && Freeform Stretch presets.")
        self.gallery_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_PresetGallery"))
        btn_row1.addWidget(self.create_btn)
        btn_row1.addWidget(self.wizard_btn)
        btn_row1.addWidget(self.gallery_btn)
        pf.addRow(btn_row1)
        layout.addWidget(preset_box)

        # 2. Live Parametric Form, Smooth NURBS Surface & Calculation Mesh Display
        ff_box = QtWidgets.QGroupBox("2. Parametric Form && Surface")
        ff_l = QtWidgets.QVBoxLayout(ff_box)
        ff_l.setSpacing(6)

        pgrid = QtWidgets.QGridLayout()
        pgrid.setHorizontalSpacing(6)
        pgrid.setVerticalSpacing(4)

        self.param_span_x = QtWidgets.QDoubleSpinBox()
        self.param_span_x.setRange(1.0, 80.0)
        self.param_span_x.setSingleStep(0.5)
        self.param_span_x.setValue(8.0)
        self.param_span_x.setSuffix(" m")

        self.param_span_y = QtWidgets.QDoubleSpinBox()
        self.param_span_y.setRange(1.0, 80.0)
        self.param_span_y.setSingleStep(0.5)
        self.param_span_y.setValue(8.0)
        self.param_span_y.setSuffix(" m")

        self.param_high_z = QtWidgets.QDoubleSpinBox()
        self.param_high_z.setRange(0.3, 30.0)
        self.param_high_z.setSingleStep(0.2)
        self.param_high_z.setValue(4.2)
        self.param_high_z.setSuffix(" m")

        self.param_low_z = QtWidgets.QDoubleSpinBox()
        self.param_low_z.setRange(0.0, 20.0)
        self.param_low_z.setSingleStep(0.2)
        self.param_low_z.setValue(2.0)
        self.param_low_z.setSuffix(" m")

        self.param_sag = QtWidgets.QDoubleSpinBox()
        self.param_sag.setRange(2.0, 22.0)
        self.param_sag.setSingleStep(0.5)
        self.param_sag.setValue(8.0)
        self.param_sag.setSuffix(" %")

        self.param_mesh_res = QtWidgets.QSpinBox()
        self.param_mesh_res.setRange(6, 32)
        self.param_mesh_res.setValue(14)
        self.param_mesh_res.setToolTip("Underlying FEA / form-finding calculation mesh density")

        pgrid.addWidget(QtWidgets.QLabel("Span X:"), 0, 0)
        pgrid.addWidget(self.param_span_x, 0, 1)
        pgrid.addWidget(QtWidgets.QLabel("Span Y:"), 0, 2)
        pgrid.addWidget(self.param_span_y, 0, 3)
        pgrid.addWidget(QtWidgets.QLabel("High Z:"), 1, 0)
        pgrid.addWidget(self.param_high_z, 1, 1)
        pgrid.addWidget(QtWidgets.QLabel("Low Z:"), 1, 2)
        pgrid.addWidget(self.param_low_z, 1, 3)
        pgrid.addWidget(QtWidgets.QLabel("Sag:"), 2, 0)
        pgrid.addWidget(self.param_sag, 2, 1)
        pgrid.addWidget(QtWidgets.QLabel("Mesh:"), 2, 2)
        pgrid.addWidget(self.param_mesh_res, 2, 3)
        ff_l.addLayout(pgrid)

        self.apply_params_btn = QtWidgets.QPushButton("Apply Parametric Update (Re-Solve)")
        self.apply_params_btn.setStyleSheet("font-weight:bold;")
        self.apply_params_btn.clicked.connect(self.apply_live_parameters)
        ff_l.addWidget(self.apply_params_btn)

        disp_row = QtWidgets.QHBoxLayout()
        self.smooth_nurbs_chk = QtWidgets.QCheckBox("Smooth NURBS")
        self.smooth_nurbs_chk.setChecked(True)
        self.smooth_nurbs_chk.setToolTip("Render smooth analytical C2 BSpline membrane surface")
        self.smooth_nurbs_chk.toggled.connect(self._on_smooth_nurbs_toggled)

        self.show_calc_mesh_chk = QtWidgets.QCheckBox("Show Calc Mesh")
        self.show_calc_mesh_chk.setChecked(False)
        self.show_calc_mesh_chk.setToolTip("Show/hide underlying FEA & form-finding calculation triangle mesh")
        self.show_calc_mesh_chk.toggled.connect(self._on_show_calc_mesh_toggled)

        disp_row.addWidget(self.smooth_nurbs_chk)
        disp_row.addWidget(self.show_calc_mesh_chk)
        ff_l.addLayout(disp_row)

        ff_btns = QtWidgets.QHBoxLayout()
        self.ff_btn = QtWidgets.QPushButton("Solve FDM + DR")
        self.ff_btn.clicked.connect(self.run_form_finding)
        self.curv_btn = QtWidgets.QPushButton("Curvature Map")
        self.curv_btn.setCheckable(True)
        self.curv_btn.clicked.connect(self.toggle_curvature_map)
        ff_btns.addWidget(self.ff_btn)
        ff_btns.addWidget(self.curv_btn)
        ff_l.addLayout(ff_btns)

        self.ff_status = QtWidgets.QLabel("No active Tensile study yet. Create a preset above.")
        self.ff_status.setWordWrap(True)
        ff_l.addWidget(self.ff_status)
        layout.addWidget(ff_box)

        # 3. Structural FEA & Wind / Snow Loads (Phase 20)
        fea_box = QtWidgets.QGroupBox("3. Structural FEA && Wind CFD")
        fea_l = QtWidgets.QVBoxLayout(fea_box)
        fea_l.setSpacing(6)

        self.load_case_combo = QtWidgets.QComboBox()
        self.load_case_combo.addItem("Eurocode 1 Snow (0.85 kN/m2)", "ec1_snow")
        self.load_case_combo.addItem("Eurocode 1 Wind Uplift (26 m/s)", "ec1_wind_uplift")
        self.load_case_combo.addItem("Eurocode 1 Wind Downward (26 m/s)", "ec1_wind_down")
        self.load_case_combo.addItem("ASCE 7 Wind Uplift (45 m/s)", "asce7_wind_uplift")
        self.load_case_combo.addItem("Prestress + Self-Weight Only", "prestress_only")
        fea_l.addWidget(self.load_case_combo)

        fea_btns = QtWidgets.QHBoxLayout()
        self.fea_btn = QtWidgets.QPushButton("Run NLGEOM FEA")
        self.fea_btn.clicked.connect(self.run_structural_fea)
        self.cfd_btn = QtWidgets.QPushButton("Wind CFD + FEA")
        self.cfd_btn.clicked.connect(self.run_wind_cfd_fea)
        fea_btns.addWidget(self.fea_btn)
        fea_btns.addWidget(self.cfd_btn)
        fea_l.addLayout(fea_btns)

        self.fea_status = QtWidgets.QLabel("Ready for CalculiX *NLGEOM membrane/cable/mast solve.")
        self.fea_status.setWordWrap(True)
        fea_l.addWidget(self.fea_status)
        layout.addWidget(fea_box)

        # 4. Geodesic Patterning & CNC Plotter Export (Phase 21)
        pat_box = QtWidgets.QGroupBox("4. Patterning && CNC Cut Export")
        pat_l = QtWidgets.QVBoxLayout(pat_box)
        pat_l.setSpacing(6)

        seam_row = QtWidgets.QHBoxLayout()
        seam_row.addWidget(QtWidgets.QLabel("Seams:"))
        self.seam_combo = QtWidgets.QComboBox()
        self.seam_combo.addItem("Geodesic / Auto-Roll", "geodesic")
        self.seam_combo.addItem("Planar Parallel Strips", "planar")
        self.seam_combo.addItem("Radial Conic Gores", "radial")
        seam_row.addWidget(self.seam_combo, 1)
        pat_l.addLayout(seam_row)

        pat_btns = QtWidgets.QHBoxLayout()
        self.pat_btn = QtWidgets.QPushButton("Generate Patterns")
        self.pat_btn.clicked.connect(self.run_patterning)
        self.export_btn = QtWidgets.QPushButton("Export CNC Pack")
        self.export_btn.clicked.connect(self.export_cnc_pack)
        pat_btns.addWidget(self.pat_btn)
        pat_btns.addWidget(self.export_btn)
        pat_l.addLayout(pat_btns)

        self.preview_pat_btn = QtWidgets.QPushButton("Preview 2D Fabric Roll Nesting")
        self.preview_pat_btn.clicked.connect(self.preview_patterns_2d)
        pat_l.addWidget(self.preview_pat_btn)

        self.pat_status = QtWidgets.QLabel("Generate flattened patterns with warp/weft compensation.")
        self.pat_status.setWordWrap(True)
        pat_l.addWidget(self.pat_status)
        layout.addWidget(pat_box)

        # 5. Country Wind/Snow (EU/CZ/ES), Rigging Simulator & Normative Report (Phase 23)
        norm_box = QtWidgets.QGroupBox("5. Wind (EU/CZ/ES), Rigging && Norm Report")
        norm_l = QtWidgets.QVBoxLayout(norm_box)
        norm_l.setSpacing(6)

        norm_row1 = QtWidgets.QHBoxLayout()
        self.wind_calc_btn = QtWidgets.QPushButton("Wind / Snow Calc")
        self.wind_calc_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_WindCalculator"))
        self.rig_btn = QtWidgets.QPushButton("Rigging && Stage Sim")
        self.rig_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_RiggingBuilder"))
        norm_row1.addWidget(self.wind_calc_btn)
        norm_row1.addWidget(self.rig_btn)
        norm_l.addLayout(norm_row1)

        ws_row = QtWidgets.QHBoxLayout()
        self.formfinder_ws_btn = QtWidgets.QPushButton("Formfinder Studio...")
        self.formfinder_ws_btn.setStyleSheet("font-weight:bold;")
        self.formfinder_ws_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_FormfinderStudio"))
        self.stretch_ws_btn = QtWidgets.QPushButton("Stretch Tent Studio...")
        self.stretch_ws_btn.setStyleSheet("font-weight:bold;")
        self.stretch_ws_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_StretchWorkspace"))
        ws_row.addWidget(self.formfinder_ws_btn)
        ws_row.addWidget(self.stretch_ws_btn)
        norm_l.addLayout(ws_row)

        self.mesher_btn = QtWidgets.QPushButton("Mesher → FEA / Modern FEM / Fluid CFD...")
        self.mesher_btn.setStyleSheet("font-weight:bold; color:#10b981;")
        self.mesher_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_Mesher"))
        norm_l.addWidget(self.mesher_btn)

        self.norm_rep_btn = QtWidgets.QPushButton("Generate Normative Compliance Report (EU/CZ/ES)")
        self.norm_rep_btn.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_ComplianceReport"))
        norm_l.addWidget(self.norm_rep_btn)
        layout.addWidget(norm_box)

        layout.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)

    def refresh(self):
        study = get_active_tensile_study()
        if study is None:
            self.ff_btn.setText("Solve FDM + DR")
            self.ff_btn.setToolTip("Run hybrid Force Density Method (FDM) + Nonlinear Dynamic Relaxation (DR) form-finding")
            self.ff_status.setText("No active Tensile study. Click 'Create Preset' or 'Wizard...'.")
            return

        is_stretch = _is_stretch_study(study)
        if is_stretch:
            self.ff_btn.setText("Solve Stretch DR")
            self.ff_btn.setToolTip(
                "Run Freeform knitted stretch fabric Dynamic Relaxation (preserves all internal poles, "
                "500 mm patches, V-bridles & border insets)"
            )
        else:
            self.ff_btn.setText("Solve FDM + DR")
            self.ff_btn.setToolTip("Run hybrid Force Density Method (FDM) + Nonlinear Dynamic Relaxation (DR) form-finding")

        self._syncing_ui = True
        try:
            if hasattr(study, "SpanX"):
                self.param_span_x.setValue(float(study.SpanX.Value) / 1000.0)
            if hasattr(study, "SpanY"):
                self.param_span_y.setValue(float(study.SpanY.Value) / 1000.0)
            if hasattr(study, "HighPointZ"):
                self.param_high_z.setValue(float(study.HighPointZ.Value) / 1000.0)
            if hasattr(study, "LowPointZ"):
                self.param_low_z.setValue(float(study.LowPointZ.Value) / 1000.0)
            if hasattr(study, "CableSagPct"):
                self.param_sag.setValue(float(study.CableSagPct))
            if hasattr(study, "MeshResolution"):
                self.param_mesh_res.setValue(int(study.MeshResolution))
            if hasattr(study, "PrestressWarp"):
                self.prestress_spin.setValue(float(study.PrestressWarp))
            if hasattr(study, "SmoothNurbsSurface"):
                self.smooth_nurbs_chk.setChecked(bool(study.SmoothNurbsSurface))
            if hasattr(study, "ShowCalculationMesh"):
                self.show_calc_mesh_chk.setChecked(bool(study.ShowCalculationMesh))
            if hasattr(study, "ShowCurvatureMap"):
                self.curv_btn.setChecked(bool(study.ShowCurvatureMap))
        finally:
            self._syncing_ui = False

        surf_rep = str(getattr(study, "SurfaceRepresentation", "Smooth NURBS") or "Smooth NURBS")
        pure_mode = bool(getattr(study, "PureParametricMode", False))
        mesh_stat = str(getattr(study, "AnalysisMeshStatus", "") or "")
        mesh_state = "Visible" if bool(getattr(study, "ShowCalculationMesh", False)) else "Hidden"
        n_tris = int(getattr(study, "CalculationTriangles", 0))
        mesh_line = (
            f"CAD Mode: <b>Pure NURBS</b> ({mesh_stat or 'Not Meshed'})"
            if pure_mode
            else f"Calc Mesh: {n_tris} tris (<b>{mesh_state}</b>)"
        )
        if getattr(study, "FormFindingSummaryJson", ""):
            try:
                s = json.loads(study.FormFindingSummaryJson)
                warn = "PONDING RISK!" if s.get("ponding_warning") else "Drainage OK"
                self.ff_status.setText(
                    f"<b>{study.Label}</b><br>"
                    f"Surface: <b>{surf_rep}</b><br>"
                    f"{mesh_line} | Area: <b>{s.get('surface_area_m2', 0):.1f} m&sup2;</b><br>"
                    f"Anticlastic: <b>{s.get('anticlastic_fraction', 0) * 100:.0f}%</b> | "
                    f"Residual: {s.get('residual_ratio', 0):.1e} | {warn}"
                )
            except Exception:
                pass
        else:
            self.ff_status.setText(
                f"<b>{study.Label}</b><br>Surface: <b>{surf_rep}</b> | {mesh_line}"
            )

        if getattr(study, "FeaSummaryJson", ""):
            try:
                f = json.loads(study.FeaSummaryJson)
                self.fea_status.setText(
                    f"<b>{f.get('load_case', 'FEA')}</b>: Peak <b>{f.get('peak_membrane_kn_m', 0):.2f} kN/m</b> "
                    f"(FoS <b>{f.get('membrane_fos', 0):.2f}</b>)<br>"
                    f"Max Cable: {f.get('peak_cable_kn', 0):.1f} kN | Wrinkled: {f.get('wrinkled_area_pct', 0):.1f}%"
                )
            except Exception:
                pass
        else:
            self.fea_status.setText("Ready for CalculiX *NLGEOM membrane/cable/mast solve.")
        if getattr(study, "PatternSummaryJson", ""):
            try:
                p = json.loads(study.PatternSummaryJson)
                self.pat_status.setText(
                    f"<b>{p.get('panel_count', 0)} Panels</b> | Roll: {p.get('roll_width_m', 0):.2f} m<br>"
                    f"Roll Used: <b>{p.get('total_roll_length_m', 0):.2f} m</b> | "
                    f"Waste: <b>{p.get('waste_pct', 0):.1f}%</b>"
                )
            except Exception:
                pass
        else:
            self.pat_status.setText("Generate flattened patterns with warp/weft compensation.")

    def _on_smooth_nurbs_toggled(self, checked: bool):
        if self._syncing_ui:
            return
        study = get_active_tensile_study()
        if study is not None:
            set_smooth_surface_mode(study, checked)
            self.refresh()

    def _on_show_calc_mesh_toggled(self, checked: bool):
        if self._syncing_ui:
            return
        study = get_active_tensile_study()
        if study is not None:
            set_calculation_mesh_visibility(study, checked)
            self.refresh()

    def apply_live_parameters(self):
        """Push live parametric geometry & prestress edits to the FreeCAD study and recompute equilibrium."""
        study = get_active_tensile_study()
        if study is None:
            self.create_quick_preset()
            return

        if _is_stretch_study(study):
            cfg = StretchTentConfig.from_dict(json.loads(study.StretchConfigJSON))
            sx_m = max(4.5, float(self.param_span_x.value()))
            sy_m = max(4.5, float(self.param_span_y.value()))
            hz_m = max(1.5, float(self.param_high_z.value()))
            lz_m = max(0.5, float(self.param_low_z.value()))
            old_w = max(1.0, cfg.width_m)
            old_l = max(1.0, cfg.length_m)
            old_max_h = max((p.height_m for p in cfg.poles), default=4.2)
            footprint_changed = (abs(sx_m - old_w) > 0.05) or (abs(sy_m - old_l) > 0.05)
            height_changed = (abs(hz_m - old_max_h) > 0.02) or (abs(lz_m - cfg.eave_height_m) > 0.02)
            if footprint_changed or height_changed:
                scale_x = sx_m / old_w
                scale_y = sy_m / old_l
                scale_h = hz_m / max(0.5, old_max_h)
                cfg.width_m = sx_m
                cfg.length_m = sy_m
                cfg.eave_height_m = lz_m
                for p in cfg.poles:
                    p.x_m = round(p.x_m * scale_x, 3)
                    p.y_m = round(p.y_m * scale_y, 3)
                    p.height_m = round(max(lz_m + 0.35, p.height_m * scale_h), 3)
                if footprint_changed:
                    reset_stretch_rigging_overrides(cfg)

            keep_curv = bool(getattr(study, "ShowCurvatureMap", False))
            show_mesh = bool(getattr(study, "ShowCalculationMesh", False))

            def _task(cb):
                cb(3, f"Updating Freeform Stretch Tent {cfg.width_m:.1f} × {cfg.length_m:.1f} m (Eave {cfg.eave_height_m:.2f} m, {len(cfg.poles)} poles)...")
                res = solve_stretch_form_finding(cfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                build_stretch_tent_scene(
                    study.Document,
                    cfg,
                    stretch_res=res,
                    study_name=study.Name,
                    show_calculation_mesh=show_mesh,
                    progress_cb=cb,
                )
                return res

            res = run_with_tensile_progress(
                "Stretch Tent Parametric Re-Solve",
                _task,
                parent=self,
                subtitle=f"{cfg.width_m:.1f} × {cfg.length_m:.1f} m | {len(cfg.poles)} internal poles | {float(cfg.fabric_weight_g_m2 or 720.0):.0f} g/m²",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%, "
                    f"Poles={'SLIP RISK' if r.any_pole_slip_risk else 'All LOCKED'}"
                ),
            )
            self._last_ff = res.ff_result
            if keep_curv:
                with _study_sync_guard((study.Document.Name, study.Name)):
                    study.ShowCurvatureMap = True
                apply_membrane_display_state(study, mesh=res.mesh, ff_result=res.ff_result)
            self.refresh()
            _fit_view()
            return

        with _study_sync_guard((study.Document.Name, study.Name)):
            study.SpanX = self.param_span_x.value() * 1000.0
            study.SpanY = self.param_span_y.value() * 1000.0
            study.HighPointZ = self.param_high_z.value() * 1000.0
            study.LowPointZ = self.param_low_z.value() * 1000.0
            study.CableSagPct = self.param_sag.value()
            study.MeshResolution = self.param_mesh_res.value()
            study.PrestressWarp = self.prestress_spin.value()
            study.PrestressWeft = self.prestress_spin.value()

        keep_curv = bool(getattr(study, "ShowCurvatureMap", False))

        def _arch_task(cb):
            cb(4, f"Regenerating {study.TensileStudyType} mesh ({self.param_span_x.value():.1f} × {self.param_span_y.value():.1f} m)...")
            mesh = _regenerate_mesh_from_study_properties(study)
            if mesh is None:
                return None
            ff = solve_form_finding(mesh, progress_cb=lambda p, m: cb(5 + int(0.82 * p), m))
            cb(90, "Rebuilding smooth C2 NURBS surface, FEA calculation mesh & 3D structural hardware...")
            create_or_update_tensile_study(
                study.Document,
                ff.mesh,
                ff_result=ff,
                study_name=study.Name,
                build_cad_hardware=True,
                show_curvature_colors=keep_curv,
            )
            cb(100, f"Equilibrium updated: Area={ff.surface_area_m2:.1f} m², Residual={ff.residual_ratio:.1e}")
            return ff

        ff = run_with_tensile_progress(
            "Parametric Form-Finding Update",
            _arch_task,
            parent=self,
            subtitle=f"{study.Label} | {self.param_span_x.value():.1f} × {self.param_span_y.value():.1f} m | Prestress {self.prestress_spin.value():.2f} kN/m",
            auto_close=False,
            summary_fn=lambda r: (
                f"Area={r.surface_area_m2:.1f} m², Anticlastic={r.anticlastic_fraction * 100:.0f}%, Residual={r.residual_ratio:.1e}"
                if r is not None
                else "No mesh updated."
            ),
        )
        if ff is not None:
            self._last_ff = ff
        self.refresh()
        _fit_view()

    def open_wizard(self):
        dlg = NewTentWizardDialog(self)
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            doc = _ensure_doc()
            scfg = dlg.build_stretch_config()
            if scfg is not None:
                def _stretch_wiz(cb):
                    res = solve_stretch_form_finding(scfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                    build_stretch_tent_scene(doc, scfg, stretch_res=res, progress_cb=cb)
                    return res

                res = run_with_tensile_progress(
                    "Build Freeform Stretch Tent (Wizard)",
                    _stretch_wiz,
                    parent=self,
                    subtitle=f"{scfg.preset_id} | {scfg.width_m:.1f} × {scfg.length_m:.1f} m | {len(scfg.poles)} poles",
                    auto_close=False,
                    summary_fn=lambda r: f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%",
                )
                self._last_ff = res.ff_result
                self.refresh()
                _fit_view()
                return

            auto_ff = dlg.auto_ff_check.isChecked()

            def _arch_wiz(cb):
                cb(5, "Generating initial parametric membrane mesh from Wizard...")
                mesh = dlg.build_mesh()
                ff = solve_form_finding(mesh, progress_cb=lambda p, m: cb(8 + int(0.80 * p), m)) if auto_ff else None
                cb(90, "Building smooth NURBS canopy & 3D steel/cable hardware...")
                create_or_update_tensile_study(doc, ff.mesh if ff else mesh, ff_result=ff)
                cb(100, "New Tensile Membrane study created.")
                return ff

            self._last_ff = run_with_tensile_progress(
                "Build Parametric Tensile Membrane (Wizard)",
                _arch_wiz,
                parent=self,
                auto_close=False,
                summary_fn=lambda r: f"Area={r.surface_area_m2:.1f} m², Residual={r.residual_ratio:.1e}" if r else "Initial mesh built.",
            )
            self.refresh()
            _fit_view()

    def create_quick_preset(self):
        doc = _ensure_doc()
        key = self.preset_combo.currentData()
        label = self.preset_combo.currentText()
        if isinstance(key, str) and key.startswith("stretch:"):
            pid = key.split(":", 1)[1]
            cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)

            def _stretch_preset(cb):
                res = solve_stretch_form_finding(cfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                build_stretch_tent_scene(doc, cfg, stretch_res=res, progress_cb=cb)
                return res

            res = run_with_tensile_progress(
                f"Create Stretch Tent — {label}",
                _stretch_preset,
                parent=self,
                subtitle=f"{cfg.width_m:.1f} × {cfg.length_m:.1f} m | {len(cfg.poles)} internal poles | {float(cfg.fabric_weight_g_m2 or 720.0):.0f} g/m²",
                auto_close=False,
                summary_fn=lambda r: f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%",
            )
            self._last_ff = res.ff_result
            self.refresh()
            _fit_view()
            return

        mat_id = self.mat_combo.currentData()
        kwargs: Dict[str, Any] = {"material_id": mat_id, "prestress_kn_m": self.prestress_spin.value()}
        if key == "bending_active_tent":
            kwargs["material_id"] = "ripstop_40d_silnylon"
            kwargs["prestress_kn_m"] = 0.035
        elif key == "pneumatic_cushion":
            kwargs["material_id"] = "etfe_250um"
            kwargs["prestress_kn_m"] = 0.6

        def _arch_preset(cb):
            cb(5, f"Generating '{label}' preset mesh ({kwargs['material_id']}, prestress={kwargs['prestress_kn_m']:.2f} kN/m)...")
            mesh = generate_preset(key, **kwargs)
            ff = solve_form_finding(mesh, progress_cb=lambda p, m: cb(8 + int(0.80 * p), m))
            cb(90, "Building smooth NURBS membrane surface & 3D masts/cables/anchors...")
            create_or_update_tensile_study(doc, ff.mesh, ff_result=ff)
            cb(100, f"Preset ready: Area={ff.surface_area_m2:.1f} m², Residual={ff.residual_ratio:.1e}")
            return ff

        self._last_ff = run_with_tensile_progress(
            f"Create Membrane Preset — {label}",
            _arch_preset,
            parent=self,
            auto_close=False,
            summary_fn=lambda r: f"Area={r.surface_area_m2:.1f} m², Anticlastic={r.anticlastic_fraction * 100:.0f}%",
        )
        self.refresh()
        _fit_view()

    def run_form_finding(self, show_curvature: bool = False):
        study = get_active_tensile_study()
        if study is None:
            self.create_quick_preset()
            return

        if _is_stretch_study(study):
            cfg = StretchTentConfig.from_dict(json.loads(study.StretchConfigJSON))
            show_mesh = bool(getattr(study, "ShowCalculationMesh", False))

            def _stretch_solve(cb):
                cb(3, f"Detected Freeform Stretch Tent study ('{cfg.preset_id}') — routing to Knitted Stretch DR Solver (preserving poles & rigging)...")
                res = solve_stretch_form_finding(cfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                build_stretch_tent_scene(
                    study.Document,
                    cfg,
                    stretch_res=res,
                    study_name=study.Name,
                    show_calculation_mesh=show_mesh,
                    progress_cb=cb,
                )
                return res

            res = run_with_tensile_progress(
                "Freeform Stretch Tent Knitted DR Solver",
                _stretch_solve,
                parent=self,
                subtitle=f"{cfg.width_m:.1f} × {cfg.length_m:.1f} m | {len(cfg.poles)} internal poles | {float(cfg.fabric_weight_g_m2 or 720.0):.0f} g/m²",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%, "
                    f"Border Droop={r.border_eave_droop_mm:.0f} mm"
                ),
            )
            self._last_ff = res.ff_result
            if show_curvature or bool(getattr(study, "ShowCurvatureMap", False)):
                with _study_sync_guard((study.Document.Name, study.Name)):
                    study.ShowCurvatureMap = True
                apply_membrane_display_state(study, mesh=res.mesh, ff_result=res.ff_result)
            self.refresh()
            return

        mesh = load_mesh_from_study(study)
        if mesh is None:
            return
        mesh.prestress_warp_kn_m = self.prestress_spin.value()
        mesh.prestress_weft_kn_m = self.prestress_spin.value()

        def _arch_solve(cb):
            ff = solve_form_finding(mesh, progress_cb=lambda p, m: cb(int(0.86 * p), m))
            cb(90, "Updating smooth C2 NURBS surface, calculation mesh & 3D hardware...")
            create_or_update_tensile_study(
                study.Document,
                ff.mesh,
                ff_result=ff,
                study_name=study.Name,
                show_curvature_colors=show_curvature,
            )
            cb(100, f"Equilibrium converged: Area={ff.surface_area_m2:.1f} m², Residual={ff.residual_ratio:.1e}")
            return ff

        self._last_ff = run_with_tensile_progress(
            "FDM + Nonlinear Dynamic Relaxation Form-Finding",
            _arch_solve,
            parent=self,
            subtitle=f"{study.Label} | Prestress {mesh.prestress_warp_kn_m:.2f} kN/m",
            auto_close=False,
            summary_fn=lambda r: f"Area={r.surface_area_m2:.1f} m², Anticlastic={r.anticlastic_fraction * 100:.0f}%, Residual={r.residual_ratio:.1e}",
        )
        self.refresh()

    def toggle_curvature_map(self, checked: Optional[bool] = None):
        study = get_active_tensile_study()
        if study is None:
            self.create_quick_preset()
            study = get_active_tensile_study()
        if study is None:
            return
        if checked is None:
            new_state = not bool(getattr(study, "ShowCurvatureMap", False))
        else:
            new_state = bool(checked)
        if hasattr(study, "ShowCurvatureMap"):
            study.ShowCurvatureMap = new_state
        apply_membrane_display_state(study)
        self.refresh()

    def run_structural_fea(self):
        try:
            from tensile_core.tensile_fea import run_tensile_fea_for_study

            study = get_active_tensile_study()
            if study is None:
                self.create_quick_preset()
                study = get_active_tensile_study()
            lc = self.load_case_combo.currentData()
            lc_label = self.load_case_combo.currentText()
            self._last_fea = run_with_tensile_progress(
                "CalculiX *NLGEOM Structural FEA",
                lambda cb: run_tensile_fea_for_study(study, load_case=lc, progress_cb=cb),
                parent=self,
                subtitle=f"{study.Label} | Load Case: {lc_label}",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Max Disp={r.max_displacement_mm:.1f} mm, Peak Membrane={r.peak_membrane_kn_m:.2f} kN/m, "
                    f"FoS={r.membrane_fos:.2f}, Max Cable={r.peak_cable_kn:.1f} kN"
                ),
            )
            self.refresh()
        except ImportError:
            self.fea_status.setText("Phase 20 FEA module is not loaded yet.")
        except Exception as exc:
            self.fea_status.setText(f"FEA error: {exc}")

    def run_wind_cfd_fea(self):
        try:
            from tensile_core.tensile_fea import run_tensile_wind_cfd_and_fea

            study = get_active_tensile_study()
            if study is None:
                self.create_quick_preset()
                study = get_active_tensile_study()
            self._last_fea = run_with_tensile_progress(
                "3D OpenFOAM Wind Tunnel CFD + CalculiX FEA",
                lambda cb: run_tensile_wind_cfd_and_fea(study, wind_speed_m_s=26.0, progress_cb=cb),
                parent=self,
                subtitle=f"{study.Label} | OpenFOAM simpleFoam @ 26.0 m/s → Cp Surface Mapping → CalculiX *NLGEOM",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Max Disp={r.max_displacement_mm:.1f} mm, Peak Membrane={r.peak_membrane_kn_m:.2f} kN/m, "
                    f"FoS={r.membrane_fos:.2f}"
                ),
            )
            self.refresh()
        except ImportError:
            self.fea_status.setText("Phase 20 OpenFOAM Wind Coupling is not loaded yet.")
        except Exception as exc:
            self.fea_status.setText(f"CFD-FEA error: {exc}")

    def run_patterning(self):
        try:
            from tensile_core.patterning import generate_patterns_for_study

            study = get_active_tensile_study()
            if study is None:
                self.create_quick_preset()
                study = get_active_tensile_study()
            mode = self.seam_combo.currentData()
            mode_lbl = self.seam_combo.currentText()
            self._last_patterns = run_with_tensile_progress(
                "CNC Cutting Pattern Flattening & Roll Nesting",
                lambda cb: generate_patterns_for_study(study, seam_mode=mode, progress_cb=cb),
                parent=self,
                subtitle=f"{study.Label} | Seams: {mode_lbl}",
                auto_close=False,
                summary_fn=lambda r: (
                    f"{len(r.panels)} panels nested on {r.roll_width_m:.2f} m roll "
                    f"({r.total_roll_length_m:.2f} m used, {r.waste_pct:.1f}% waste)"
                ),
            )
            self.refresh()
        except ImportError:
            self.pat_status.setText("Phase 21 Patterning module is not loaded yet.")
        except Exception as exc:
            self.pat_status.setText(f"Patterning error: {exc}")

    def preview_patterns_2d(self, modal: bool = True):
        """Render the nested 2D fabric roll with crisp native QPainter vector graphics."""
        if self._last_patterns is None:
            self.run_patterning()
        if self._last_patterns is None:
            return None
        dlg = build_pattern_preview_dialog(self._last_patterns, self)
        if modal:
            dlg.exec()
        else:
            dlg.show()
            dlg.raise_()
        return dlg

    def export_cnc_pack(self):
        try:
            from tensile_core.plotter_export import export_cnc_fabrication_pack

            study = get_active_tensile_study()
            if study is None:
                return
            out_dir = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Select CNC Pattern & Cut-List Export Folder"
            )
            if not out_dir:
                return
            result = export_cnc_fabrication_pack(study, out_dir, pattern_result=self._last_patterns)
            self.pat_status.setText(
                f"Exported CNC Pack to <b>{os.path.basename(out_dir)}</b>: "
                f"DXF + SVG + Hardware BOM ({result.get('panel_count', 0)} panels)."
            )
        except ImportError:
            self.pat_status.setText("Phase 21 CNC Export module is not loaded yet.")
        except Exception as exc:
            self.pat_status.setText(f"Export error: {exc}")

    def _on_k3_macro_changed(self):
        mid = str(self.k3_macro_combo.currentData() or "k3_keder_hall")
        cat = K3_MACRO_CATALOG.get(mid, {})
        if not cat:
            return
        self.k3_w_spin.setValue(float(cat.get("width_m", 15.0)))
        self.k3_l_spin.setValue(float(cat.get("length_m", 20.0)))
        self.k3_bays_spin.setValue(int(cat.get("bays", 4)))
        self.k3_eave_spin.setValue(float(cat.get("eave_h_m", 3.2)))
        self.k3_peak_spin.setValue(float(cat.get("peak_h_m", 6.0)))

    def _build_formfinder_quick(self):
        doc = _ensure_doc()
        tid = str(self.ff_template_combo.currentData() or "hypar_4pt")
        spec = create_formfinder_template(tid)

        def _work(cb=None):
            res = solve_formfinder_membrane(spec, progress_cb=cb)
            build_formfinder_scene(doc, spec, res=res, study_name="TensileStudy", pure_parametric=True)
            return res

        res = run_with_tensile_progress(
            f"Formfinder Canopy — {spec.title}",
            _work,
            parent=self,
            auto_close=False,
            summary_fn=lambda r: f"Area={r.ff_result.surface_area_m2:.1f} m², Residual={r.ff_result.residual_ratio:.1e}",
        )
        if res is not None:
            self._last_ff = res.ff_result
        self.refresh()
        _fit_view()

    def _start_formfinder_drag(self):
        try:
            from .formfinder_live_dragger import start_formfinder_live_session

            start_formfinder_live_session()
        except Exception as exc:
            QtWidgets.QMessageBox.information(self, "Formfinder 3D Drag", f"Build a Formfinder canopy first: {exc}")

    def _build_k3_macro_quick(self):
        doc = _ensure_doc()
        mid = str(self.k3_macro_combo.currentData() or "k3_keder_hall")
        params = {
            "width_m": float(self.k3_w_spin.value()),
            "length_m": float(self.k3_l_spin.value()),
            "bays": int(self.k3_bays_spin.value()),
            "eave_height_m": float(self.k3_eave_spin.value()),
            "peak_height_m": float(self.k3_peak_spin.value()),
            "prestress_kn_m": float(self.prestress_spin.value()),
            "material_id": str(self.mat_combo.currentData() or "pvc_type3_1002"),
        }

        def _work(cb=None):
            if cb:
                cb(15, f"Generating parametric K3-Tent {mid} CAD & NURBS canopy...")
            _st, ff_res, _fr = build_k3_tent_macro(doc, macro_id=mid, params=params, pure_parametric=True)
            if cb:
                cb(100, f"Ready: Area={ff_res.surface_area_m2:.1f} m²")
            return ff_res

        ff = run_with_tensile_progress(
            f"Build K3-Tent Structure ({mid})",
            _work,
            parent=self,
            auto_close=False,
            summary_fn=lambda r: f"Area={r.surface_area_m2:.1f} m², Pure NURBS ready for Mesher",
        )
        if ff is not None:
            self._last_ff = ff
        self.refresh()
        _fit_view()

    def _switch_to_stretch_wb(self):
        try:
            FreeCADGui.activateWorkbench("StretchTentWorkbench")
        except Exception:
            pass



class RollNestingPreviewWidget(QtWidgets.QWidget):
    """Crisp anti-aliased 2D fabric roll nesting & CNC cut-layer preview widget."""

    def __init__(self, pattern_result, parent=None):
        super().__init__(parent)
        self._pat = pattern_result
        self.setMinimumSize(780, 320)

    def paintEvent(self, event):
        from PySide import QtGui

        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = self.rect()
        painter.fillRect(rect, QtGui.QColor("#0f172a"))

        pat = self._pat
        if pat is None or not pat.panels:
            return

        roll_w_mm = max(500.0, pat.roll_width_m * 1000.0)
        roll_l_mm = max(1000.0, pat.total_roll_length_m * 1000.0)
        pad_px = 28.0
        avail_w = max(50.0, rect.width() - 2.0 * pad_px)
        avail_h = max(50.0, rect.height() - 2.0 * pad_px - 22.0)

        # Render roll in 1..2 wrapped bands if super long so panels look large and crisp!
        # Or keep true aspect with generous horizontal fill
        sx = avail_w / roll_l_mm
        sy = avail_h / roll_w_mm
        scale = min(sx, sy)
        draw_w = roll_l_mm * scale
        draw_h = roll_w_mm * scale
        ox0 = (rect.width() - draw_w) * 0.5
        oy0 = (rect.height() - draw_h) * 0.5 + 6.0

        def _pt(x_mm: float, y_mm: float) -> QtCore.QPointF:
            return QtCore.QPointF(ox0 + x_mm * scale, oy0 + (roll_w_mm - y_mm) * scale)

        # Fabric roll sheet background & border (ROLL_BOUNDARY)
        roll_rect = QtCore.QRectF(ox0, oy0, draw_w, draw_h)
        painter.fillRect(roll_rect, QtGui.QColor("#f8fafc"))
        painter.setPen(QtGui.QPen(QtGui.QColor("#64748b"), 2.0))
        painter.drawRect(roll_rect)

        # 5-meter ruler ticks along bottom edge
        step_m = 2 if pat.total_roll_length_m <= 20.0 else 5
        painter.setPen(QtGui.QPen(QtGui.QColor("#94a3b8"), 1.0))
        font_tick = painter.font()
        font_tick.setPointSize(8)
        painter.setFont(font_tick)
        m_cur = 0
        while m_cur * 1000.0 <= roll_l_mm + 1.0:
            p_top = _pt(m_cur * 1000.0, 0.0)
            painter.drawLine(p_top, QtCore.QPointF(p_top.x(), p_top.y() + 6.0))
            painter.drawText(QtCore.QPointF(p_top.x() - 8.0, p_top.y() + 18.0), f"{m_cur}m")
            m_cur += step_m

        # Draw each nested cutting panel
        pen_cut = QtGui.QPen(QtGui.QColor("#ef4444"), 1.8)
        pen_seam = QtGui.QPen(QtGui.QColor("#2563eb"), 1.3, QtCore.Qt.DashLine)
        pen_notch = QtGui.QPen(QtGui.QColor("#16a34a"), 1.8)
        fill_panel = QtGui.QBrush(QtGui.QColor(14, 165, 233, 45))

        font_lbl = painter.font()
        font_lbl.setPointSize(9)
        font_lbl.setBold(True)
        painter.setFont(font_lbl)

        for panel in pat.panels:
            px, py = panel.roll_offset_mm
            cut_poly = QtGui.QPolygonF([_pt(x + px, y + py) for x, y in panel.cut_outline_mm])
            seam_poly = QtGui.QPolygonF([_pt(x + px, y + py) for x, y in panel.seam_outline_mm])

            painter.setBrush(fill_panel)
            painter.setPen(pen_cut)
            painter.drawPolygon(cut_poly)

            painter.setBrush(QtCore.Qt.NoBrush)
            painter.setPen(pen_seam)
            painter.drawPolygon(seam_poly)

            painter.setPen(pen_notch)
            for n in panel.notches_mm:
                p_l = _pt(n.p_left[0] + px, n.p_left[1] + py)
                p_t = _pt(n.p_tip[0] + px, n.p_tip[1] + py)
                p_r = _pt(n.p_right[0] + px, n.p_right[1] + py)
                painter.drawLine(p_l, p_t)
                painter.drawLine(p_t, p_r)

            br = seam_poly.boundingRect()
            painter.setPen(QtGui.QColor("#0f172a"))
            painter.drawText(br, QtCore.Qt.AlignCenter, panel.panel_id)

        # Draw corner reinforcement patches
        pen_patch = QtGui.QPen(QtGui.QColor("#9333ea"), 1.6)
        fill_patch = QtGui.QBrush(QtGui.QColor(168, 85, 247, 55))
        for rp in pat.corner_patches:
            px, py = rp.roll_offset_mm
            poly = QtGui.QPolygonF([_pt(x + px, y + py) for x, y in rp.outline_mm])
            painter.setBrush(fill_patch)
            painter.setPen(pen_patch)
            painter.drawPolygon(poly)

        painter.end()


def build_pattern_preview_dialog(pattern_result, parent=None) -> QtWidgets.QDialog:
    """Create a crisp 2D Fabric Roll Nesting & CNC Cut Preview dialog."""
    dlg = QtWidgets.QDialog(parent or FreeCADGui.getMainWindow())
    dlg.setWindowTitle("2D Fabric Roll Nesting & CNC Pattern Preview")
    dlg.resize(900, 460)
    vl = QtWidgets.QVBoxLayout(dlg)
    vl.setSpacing(8)
    lbl = QtWidgets.QLabel(
        f"<b>{pattern_result.seam_mode.title()} Cutting Patterns</b> — {pattern_result.diagnostics}<br>"
        "<span style='color:#94a3b8'>Red: CUT_LINE (weld + cable pocket) &nbsp;|&nbsp; "
        "Blue dashed: SEAM_LINE &nbsp;|&nbsp; Green: Alignment V-Notches &nbsp;|&nbsp; "
        "Purple: Corner Reinforcement Patches</span>"
    )
    lbl.setWordWrap(True)
    vl.addWidget(lbl)
    canvas = RollNestingPreviewWidget(pattern_result, dlg)
    vl.addWidget(canvas, 1)
    btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
    btns.rejected.connect(dlg.close)
    vl.addWidget(btns)
    return dlg


def show_tensile_inspector(force_show: bool = True) -> TensileInspectorDock:
    """Create or focus the docked Tensile Membrane Inspector."""
    global _INSPECTOR_DOCK
    mw = FreeCADGui.getMainWindow()
    if _INSPECTOR_DOCK is None or _INSPECTOR_DOCK.parent() is None:
        _INSPECTOR_DOCK = TensileInspectorDock(mw)
        if mw is not None:
            mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _INSPECTOR_DOCK)
    _INSPECTOR_DOCK.refresh()
    if force_show:
        _INSPECTOR_DOCK.show()
        _INSPECTOR_DOCK.raise_()
    return _INSPECTOR_DOCK


def hide_tensile_inspector() -> None:
    """Hide the docked Tensile Membrane Inspector when leaving the Tensile workbench."""
    if _INSPECTOR_DOCK is None:
        return
    try:
        if _INSPECTOR_DOCK.parent() is not None:
            _INSPECTOR_DOCK.hide()
    except RuntimeError:
        pass


def refresh_tensile_inspector_if_open() -> None:
    """Sync the docked Tensile Inspector spinboxes & KPIs if it has already been instantiated."""
    if _INSPECTOR_DOCK is None:
        return
    try:
        if _INSPECTOR_DOCK.parent() is not None:
            _INSPECTOR_DOCK.refresh()
    except RuntimeError:
        pass

