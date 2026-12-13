# SPDX-License-Identifier: LGPL-2.1-or-later

"""Dedicated Freeform Stretch Tent Design Workspace GUI with live 2D Pole Plan Canvas,
Adjusted Elastic Stretch Form-Finding, and Full Stretch Rigging Kit Configurator.
"""

from __future__ import annotations

import json
import math
from typing import List, Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import get_active_tensile_study, set_calculation_mesh_visibility
from tensile_core.stretch_tent import (
    STRETCH_ANCHOR_SYSTEMS,
    STRETCH_FABRIC_COLORS,
    STRETCH_GUY_SYSTEMS,
    STRETCH_POLE_SYSTEMS,
    STRETCH_PRESETS,
    STRETCH_RIGGING_STYLES,
    StretchFormFindingResult,
    StretchPoleSpec,
    StretchTentConfig,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    solve_stretch_form_finding,
)
from tensile_core.tensile_fea import run_tensile_fea_for_study


def _ws_qss() -> str:
    return """
        #TensileStretchWorkspaceDialog QGroupBox {
            margin-top: 15px;
            padding: 7px;
        }
        #TensileStretchWorkspaceDialog QGroupBox::title {
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 6px;
            top: 0px;
            padding: 0 3px;
        }
    """


# ---------------------------------------------------------------------------
# Interactive Top-Down 2D Stretch Pole & Perimeter Rigging Plan Canvas
# ---------------------------------------------------------------------------

class StretchPlanCanvas(QtWidgets.QWidget):
    """Interactive 2D top-down stretch tent plan showing footprint, guy plot, sides & clickable poles."""

    poleSelected = QtCore.Signal(int)
    poleAdded = QtCore.Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(270, 260)
        self._config: Optional[StretchTentConfig] = None
        self._result: Optional[StretchFormFindingResult] = None
        self._selected_idx: int = 0
        self._add_mode: bool = False
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def set_state(
        self,
        config: StretchTentConfig,
        result: Optional[StretchFormFindingResult],
        selected_idx: int = 0,
    ) -> None:
        self._config = config
        self._result = result
        self._selected_idx = selected_idx
        self.update()

    def set_add_mode(self, enabled: bool) -> None:
        self._add_mode = bool(enabled)
        self.setCursor(QtCore.Qt.CrossCursor if enabled else QtCore.Qt.PointingHandCursor)
        self.update()

    def _transform_params(self):
        if self._config is None:
            return 1.0, self.width() * 0.5, self.height() * 0.5
        span_x = max(6.0, self._config.width_m + 2.0 * self._config.guy_offset_m + 2.0)
        span_y = max(6.0, self._config.length_m + 2.0 * self._config.guy_offset_m + 2.0)
        margin = 26.0
        sx = (self.width() - 2.0 * margin) / span_x
        sy = (self.height() - 2.0 * margin) / span_y
        sc = max(2.0, min(sx, sy))
        return sc, self.width() * 0.5, self.height() * 0.5

    def _world_to_px(self, wx: float, wy: float) -> QtCore.QPointF:
        sc, cx, cy = self._transform_params()
        return QtCore.QPointF(cx + wx * sc, cy - wy * sc)

    def _px_to_world(self, pt: QtCore.QPointF) -> tuple:
        sc, cx, cy = self._transform_params()
        return (pt.x() - cx) / sc, (cy - pt.y()) / sc

    def mousePressEvent(self, event):
        if self._config is None or event.button() != QtCore.Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        if self._add_mode:
            wx, wy = self._px_to_world(pos)
            wx = max(-0.42 * self._config.width_m, min(0.42 * self._config.width_m, wx))
            wy = max(-0.42 * self._config.length_m, min(0.42 * self._config.length_m, wy))
            self.poleAdded.emit(round(wx, 2), round(wy, 2))
            return

        # Hit-test internal poles
        best_i = -1
        best_d = 18.0
        for i, p in enumerate(self._config.poles):
            pp = self._world_to_px(p.x_m, p.y_m)
            d = math.hypot(pp.x() - pos.x(), pp.y() - pos.y())
            if d < best_d:
                best_d = d
                best_i = i
        if best_i >= 0:
            self._selected_idx = best_i
            self.poleSelected.emit(best_i)
            self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)

        # Dark CAD drafting background
        painter.fillRect(self.rect(), QtGui.QColor("#0f172a"))
        painter.setPen(QtGui.QPen(QtGui.QColor("#1e293b"), 1))
        for gx in range(0, self.width(), 24):
            painter.drawLine(gx, 0, gx, self.height())
        for gy in range(0, self.height(), 24):
            painter.drawLine(0, gy, self.width(), gy)

        if self._config is None:
            return

        cfg = self._config
        sc, cx, cy = self._transform_params()
        w, l = cfg.width_m, cfg.length_m

        # 1. Required Site Plot rectangle (dashed amber)
        pw = self._result.plot_width_m if self._result else (w + 2.0 * cfg.guy_offset_m)
        pl = self._result.plot_length_m if self._result else (l + 2.0 * cfg.guy_offset_m)
        p_tl = self._world_to_px(-0.5 * pw, 0.5 * pl)
        p_br = self._world_to_px(0.5 * pw, -0.5 * pl)
        plot_rect = QtCore.QRectF(p_tl, p_br)
        pen_plot = QtGui.QPen(QtGui.QColor("#64748b"), 1.2, QtCore.Qt.DashLine)
        painter.setPen(pen_plot)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(plot_rect)

        # 2. Tent Canopy Footprint Polygon (using actual form-found boundary loop if available!)
        poly = QtGui.QPolygonF()
        if self._result is not None and self._result.mesh.edge_cables:
            b_idx = self._result.mesh.edge_cables[0].node_indices
            for ni in b_idx:
                nd = self._result.mesh.nodes[ni]
                poly.append(self._world_to_px(float(nd[0]), float(nd[1])))
        else:
            for wx, wy in ((-0.5 * w, -0.5 * l), (0.5 * w, -0.5 * l), (0.5 * w, 0.5 * l), (-0.5 * w, 0.5 * l)):
                poly.append(self._world_to_px(wx, wy))

        _, frgb = STRETCH_FABRIC_COLORS.get(cfg.fabric_color, STRETCH_FABRIC_COLORS["chino_sand"])
        fill_col = QtGui.QColor(int(frgb[0] * 255), int(frgb[1] * 255), int(frgb[2] * 255), 70)
        painter.setBrush(fill_col)
        painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 2.0))
        painter.drawPolygon(poly)

        # 3. Joining Gutter highlight on Twin Joined tents
        if cfg.shape == "joined_twin":
            g0 = self._world_to_px(0.0, -0.5 * l)
            g1 = self._world_to_px(0.0, 0.5 * l)
            painter.setPen(QtGui.QPen(QtGui.QColor("#0ea5e9"), 3.5))
            painter.drawLine(g0, g1)

        # 4. Guy Ropes & Ground Anchors
        if self._result is not None:
            for ac in self._result.anchor_checks:
                pt_top = self._world_to_px(ac.top_xyz_m[0], ac.top_xyz_m[1])
                pt_gnd = self._world_to_px(ac.ground_xyz_m[0], ac.ground_xyz_m[1])
                painter.setPen(QtGui.QPen(QtGui.QColor("#94a3b8"), 1.0))
                painter.drawLine(pt_top, pt_gnd)
                acol = QtGui.QColor("#f97316") if ac.recommend_two_peg_plate else QtGui.QColor("#38bdf8")
                painter.setBrush(acol)
                painter.setPen(QtCore.Qt.NoPen)
                painter.drawEllipse(pt_gnd, 2.8, 2.8)

        # 5. Side Mode Badges (N / S / E / W)
        mode_colors = {
            "up": "#38bdf8",
            "arch": "#2dd4bf",
            "down": "#fb7185",
            "sidewall": "#a78bfa",
        }
        font_sm = painter.font()
        font_sm.setPointSize(7)
        font_sm.setBold(True)
        painter.setFont(font_sm)
        if cfg.shape != "octa":
            for sname, wx, wy in (
                ("north", 0.0, 0.5 * l + 0.55),
                ("south", 0.0, -0.5 * l - 0.55),
                ("east", 0.5 * w + 0.75, 0.0),
                ("west", -0.5 * w - 0.75, 0.0),
            ):
                m = cfg.side_modes.get(sname, "up")
                pt = self._world_to_px(wx, wy)
                painter.setPen(QtGui.QColor(mode_colors.get(m, "#cbd5e1")))
                lbl = f"{sname[0].upper()}:{m.upper()}"
                painter.drawText(QtCore.QRectF(pt.x() - 36, pt.y() - 8, 72, 16), QtCore.Qt.AlignCenter, lbl)

        # 6. Internal King (250mm gold) & Queen (150mm amber) Push-Up Poles
        for i, p in enumerate(cfg.poles):
            pp = self._world_to_px(p.x_m, p.y_m)
            rad = 9.0 if p.role == "king" else 6.8
            col = QtGui.QColor("#facc15") if p.role == "king" else QtGui.QColor("#fb923c")
            if i == self._selected_idx:
                painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2.4))
            else:
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.4))
            painter.setBrush(col)
            painter.drawEllipse(pp, rad, rad)
            painter.setPen(QtGui.QColor("#f8fafc"))
            painter.drawText(
                QtCore.QRectF(pp.x() - 32, pp.y() + rad + 1, 64, 13),
                QtCore.Qt.AlignCenter,
                f"{p.pole_id} {p.height_m:.1f}m",
            )

        # 7. Legend & Mode Header
        painter.setPen(QtGui.QColor("#cbd5e1"))
        mode_txt = "CLICK INSIDE TENT TO ADD POLE" if self._add_mode else f"Plot: {pw:.1f} × {pl:.1f} m  |  Click pole to edit"
        painter.drawText(8, 15, mode_txt)
        painter.setPen(QtGui.QColor("#facc15"))
        painter.drawText(8, self.height() - 6, "● King (250mm)   ● Queen (150mm)   --- Site Plot")


# ---------------------------------------------------------------------------
# Dedicated Freeform Stretch Tent Design Workspace Dialog
# ---------------------------------------------------------------------------

class StretchTentWorkspaceDialog(QtWidgets.QDialog):
    """Integrated Freeform Stretch Tent Design Studio inside Mod/Tensile."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileStretchWorkspaceDialog")
        self.setWindowTitle("Freeform Stretch Tent Design Workspace")
        self.setMinimumSize(760, 585)
        self.setStyleSheet(_ws_qss())

        self._doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("StretchTentProject")
        self._study = get_active_tensile_study(self._doc)
        self._config = self._load_initial_config()
        self._last_res: Optional[StretchFormFindingResult] = None
        self._last_rig = None
        self._selected_pole_idx = 0
        self._updating = False

        self._build_ui()
        self._sync_ui_from_config()
        self._solve_and_update_3d(fit_view=True)

    def _load_initial_config(self) -> StretchTentConfig:
        if self._study is not None and getattr(self._study, "StretchConfigJSON", ""):
            try:
                return StretchTentConfig.from_dict(json.loads(self._study.StretchConfigJSON))
            except Exception:
                pass
        return create_stretch_preset_config("modular_medium_10_5x15", rigging_style="corners_down")

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Freeform Stretch Tent Design Workspace</b> "
            "<span style='color:#94a3b8'>— Adjusted Elastomeric Large-Strain Form-Finding (Mushroom-Dome Contact) &amp; Complete Rigging Kit</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(10)

        # ---- LEFT COLUMN: Live 2D Pole Plan Canvas + Engineering KPI Summary ----
        left_col = QtWidgets.QVBoxLayout()
        left_col.setSpacing(6)

        plan_box = QtWidgets.QGroupBox("Interactive 2D Pole && Perimeter Plan")
        pl = QtWidgets.QVBoxLayout(plan_box)
        pl.setContentsMargins(6, 8, 6, 6)
        self.canvas = StretchPlanCanvas()
        self.canvas.poleSelected.connect(self._on_canvas_pole_selected)
        self.canvas.poleAdded.connect(self._on_canvas_pole_added)
        pl.addWidget(self.canvas, 1)

        plan_btns = QtWidgets.QHBoxLayout()
        self.add_mode_btn = QtWidgets.QPushButton("+ Click Plan to Add Pole")
        self.add_mode_btn.setCheckable(True)
        self.add_mode_btn.toggled.connect(self.canvas.set_add_mode)
        self.del_pole_btn = QtWidgets.QPushButton("Delete Selected Pole")
        self.del_pole_btn.clicked.connect(self._delete_selected_pole)
        plan_btns.addWidget(self.add_mode_btn)
        plan_btns.addWidget(self.del_pole_btn)
        pl.addLayout(plan_btns)
        left_col.addWidget(plan_box, 1)

        self.kpi_card = QtWidgets.QLabel()
        self.kpi_card.setWordWrap(True)
        self.kpi_card.setMinimumHeight(112)
        self.kpi_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:8px 10px;border-radius:6px;font-size:11.5px;"
        )
        left_col.addWidget(self.kpi_card)
        split.addLayout(left_col, 4)

        # ---- RIGHT COLUMN: 3 Clean Tabs (Shape/Style, Rigging/Poles, Checks/Wind) ----
        tabs = QtWidgets.QTabWidget()

        # TAB 1: Shape, Fabric & Rigging Style
        t1 = QtWidgets.QWidget()
        f1 = QtWidgets.QFormLayout(t1)
        f1.setVerticalSpacing(6)

        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset_combo.setMinimumContentsLength(22)
        for pid, pinfo in STRETCH_PRESETS.items():
            self.preset_combo.addItem(pinfo["name"], pid)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        f1.addRow("Model:", self.preset_combo)

        dim_row = QtWidgets.QHBoxLayout()
        self.w_spin = QtWidgets.QDoubleSpinBox()
        self.w_spin.setRange(4.5, 35.0)
        self.w_spin.setSuffix(" m")
        self.l_spin = QtWidgets.QDoubleSpinBox()
        self.l_spin.setRange(4.5, 35.0)
        self.l_spin.setSuffix(" m")
        self.eave_spin = QtWidgets.QDoubleSpinBox()
        self.eave_spin.setRange(1.8, 4.2)
        self.eave_spin.setSingleStep(0.1)
        self.eave_spin.setSuffix(" m")
        dim_row.addWidget(QtWidgets.QLabel("W:"))
        dim_row.addWidget(self.w_spin)
        dim_row.addWidget(QtWidgets.QLabel("L:"))
        dim_row.addWidget(self.l_spin)
        dim_row.addWidget(QtWidgets.QLabel("H:"))
        dim_row.addWidget(self.eave_spin)
        f1.addRow("Size:", dim_row)

        self.style_combo = QtWidgets.QComboBox()
        self.style_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.style_combo.setMinimumContentsLength(22)
        for sid, (slbl, _) in STRETCH_RIGGING_STYLES.items():
            self.style_combo.addItem(slbl, sid)
        self.style_combo.currentIndexChanged.connect(self._on_rigging_style_changed)
        f1.addRow("Style:", self.style_combo)

        # Per-side override dropdowns (clean 2x2 grid so full labels always show!)
        side_grid = QtWidgets.QGridLayout()
        side_grid.setHorizontalSpacing(8)
        side_grid.setVerticalSpacing(4)
        self.side_combos = {}
        for idx_s, (sname, short) in enumerate((("north", "North"), ("south", "South"), ("east", "East"), ("west", "West"))):
            cb = QtWidgets.QComboBox()
            for val, txt in (("up", "Up (Fly)"), ("arch", "Arch"), ("down", "Down"), ("sidewall", "Sidewall")):
                cb.addItem(txt, val)
            cb.currentIndexChanged.connect(self._on_side_override_changed)
            r_g, c_g = divmod(idx_s, 2)
            side_grid.addWidget(QtWidgets.QLabel(f"{short}:"), r_g, c_g * 2)
            side_grid.addWidget(cb, r_g, c_g * 2 + 1)
            self.side_combos[sname] = cb
        f1.addRow("Sides:", side_grid)

        self.fabric_combo = QtWidgets.QComboBox()
        self.fabric_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fabric_combo.setMinimumContentsLength(22)
        self.fabric_combo.addItem("Elastomeric V3 2-Way FR 720 g/m² (Rental)", "stretch_v3_720")
        self.fabric_combo.addItem("Elastomeric M2Pro Heavy FR 730 g/m² (Semi-Perm)", "stretch_m2pro_730")
        self.fabric_combo.addItem("Elastomeric Light 4-Way FR 560 g/m² (Event)", "stretch_light_560")
        f1.addRow("Fabric:", self.fabric_combo)

        col_row = QtWidgets.QHBoxLayout()
        self.color_combo = QtWidgets.QComboBox()
        for cid, (cname, _rgb) in STRETCH_FABRIC_COLORS.items():
            self.color_combo.addItem(cname, cid)
        self.view_mode_combo = QtWidgets.QComboBox()
        self.view_mode_combo.addItem("Fabric Shade", "fabric")
        self.view_mode_combo.addItem("Stretch Strain % Map", "stretch_strain")
        self.view_mode_combo.currentIndexChanged.connect(self._on_side_override_changed)
        col_row.addWidget(self.color_combo, 1)
        col_row.addWidget(self.view_mode_combo, 1)
        f1.addRow("Color:", col_row)

        opts_row = QtWidgets.QHBoxLayout()
        self.prestretch_spin = QtWidgets.QDoubleSpinBox()
        self.prestretch_spin.setRange(1.0, 10.0)
        self.prestretch_spin.setValue(3.5)
        self.prestretch_spin.setSingleStep(0.5)
        self.prestretch_spin.setSuffix(" %")
        self.catenary_chk = QtWidgets.QCheckBox("Catenary Boundary Rope")
        opts_row.addWidget(self.prestretch_spin)
        opts_row.addWidget(self.catenary_chk)
        f1.addRow("Stretch:", opts_row)

        self.show_calc_mesh_chk = QtWidgets.QCheckBox("Show Calculation Mesh (FEA / Form-Finding)")
        self.show_calc_mesh_chk.setChecked(False)
        self.show_calc_mesh_chk.toggled.connect(self._on_toggle_calc_mesh)
        f1.addRow("Surface:", self.show_calc_mesh_chk)

        tabs.addTab(t1, "1. Shape && Style")

        # TAB 2: Poles & Stretch Rigging Hardware
        t2 = QtWidgets.QWidget()
        l2 = QtWidgets.QVBoxLayout(t2)
        l2.setSpacing(6)

        rig_form = QtWidgets.QFormLayout()
        rig_form.setVerticalSpacing(5)
        self.pole_sys_combo = QtWidgets.QComboBox()
        self.pole_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pole_sys_combo.setMinimumContentsLength(22)
        for ps_id, ps_info in STRETCH_POLE_SYSTEMS.items():
            self.pole_sys_combo.addItem(ps_info["name"], ps_id)
        rig_form.addRow("Pole Set:", self.pole_sys_combo)

        self.anchor_sys_combo = QtWidgets.QComboBox()
        self.anchor_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.anchor_sys_combo.setMinimumContentsLength(22)
        for as_id, as_info in STRETCH_ANCHOR_SYSTEMS.items():
            self.anchor_sys_combo.addItem(as_info["name"], as_id)
        rig_form.addRow("Anchors:", self.anchor_sys_combo)

        self.guy_sys_combo = QtWidgets.QComboBox()
        self.guy_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.guy_sys_combo.setMinimumContentsLength(22)
        for gs_id, gs_info in STRETCH_GUY_SYSTEMS.items():
            self.guy_sys_combo.addItem(gs_info["name"], gs_id)
        rig_form.addRow("Guy Lines:", self.guy_sys_combo)

        self.storm_chk = QtWidgets.QCheckBox("Include Over-Canopy Storm Belt Set (18 m Ratchet)")
        rig_form.addRow("Storm Kit:", self.storm_chk)
        l2.addLayout(rig_form)

        # Selected Internal Pole Editor (2 crisp rows so Role dropdown is never truncated!)
        pedit_box = QtWidgets.QGroupBox("Selected Push-Up Pole Editor")
        pe_v = QtWidgets.QVBoxLayout(pedit_box)
        pe_v.setSpacing(4)
        pe_r1 = QtWidgets.QHBoxLayout()
        self.p_role_combo = QtWidgets.QComboBox()
        self.p_role_combo.addItem("King Pole (250 mm Alu Mushroom)", "king")
        self.p_role_combo.addItem("Queen Pole (150 mm Rubber Dome)", "queen")
        btn_apply_pole = QtWidgets.QPushButton("Apply Pole Edit")
        btn_apply_pole.clicked.connect(self._apply_selected_pole_edit)
        pe_r1.addWidget(self.p_role_combo, 1)
        pe_r1.addWidget(btn_apply_pole)
        pe_v.addLayout(pe_r1)

        pe_r2 = QtWidgets.QHBoxLayout()
        self.p_x_spin = QtWidgets.QDoubleSpinBox()
        self.p_x_spin.setRange(-20.0, 20.0)
        self.p_x_spin.setSingleStep(0.25)
        self.p_x_spin.setPrefix("X: ")
        self.p_x_spin.setSuffix(" m")
        self.p_y_spin = QtWidgets.QDoubleSpinBox()
        self.p_y_spin.setRange(-20.0, 20.0)
        self.p_y_spin.setSingleStep(0.25)
        self.p_y_spin.setPrefix("Y: ")
        self.p_y_spin.setSuffix(" m")
        self.p_h_spin = QtWidgets.QDoubleSpinBox()
        self.p_h_spin.setRange(2.4, 6.2)
        self.p_h_spin.setSingleStep(0.1)
        self.p_h_spin.setPrefix("H: ")
        self.p_h_spin.setSuffix(" m")
        pe_r2.addWidget(self.p_x_spin)
        pe_r2.addWidget(self.p_y_spin)
        pe_r2.addWidget(self.p_h_spin)
        pe_v.addLayout(pe_r2)
        l2.addWidget(pedit_box)

        # Stretch Rigging BOM Table
        self.bom_table = QtWidgets.QTableWidget(0, 4)
        self.bom_table.setHorizontalHeaderLabels(["Rigging Component", "Qty", "WLL (kN)", "Mass (kg)"])
        bh = self.bom_table.horizontalHeader()
        bh.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        bh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.bom_table.verticalHeader().setVisible(False)
        self.bom_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.bom_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l2.addWidget(self.bom_table, 1)
        tabs.addTab(t2, "2. Rigging Kit")

        # TAB 3: Adjusted Stretch Checks & Engineering Handoff
        t3 = QtWidgets.QWidget()
        l3 = QtWidgets.QVBoxLayout(t3)
        l3.setSpacing(6)

        self.pole_table = QtWidgets.QTableWidget(0, 5)
        self.pole_table.setHorizontalHeaderLabels(["Pole", "Role", "Height", "Load / FoS", "Modular Pack"])
        ph = self.pole_table.horizontalHeader()
        ph.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        ph.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        self.pole_table.verticalHeader().setVisible(False)
        self.pole_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.pole_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l3.addWidget(self.pole_table, 1)

        handoff_box = QtWidgets.QGroupBox("Wind / FEA && Normative Compliance (EU / CZ / ES)")
        hl = QtWidgets.QHBoxLayout(handoff_box)
        btn_wind = QtWidgets.QPushButton("Wind / Snow...")
        btn_wind.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_WindCalculator"))
        btn_fea = QtWidgets.QPushButton("CalculiX FEA")
        btn_fea.clicked.connect(self._run_calculix_fea)
        btn_rep = QtWidgets.QPushButton("Norm Report...")
        btn_rep.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_ComplianceReport"))
        hl.addWidget(btn_wind)
        hl.addWidget(btn_fea)
        hl.addWidget(btn_rep)
        l3.addWidget(handoff_box)
        tabs.addTab(t3, "3. Pole Checks")

        split.addWidget(tabs, 6)
        root.addLayout(split, 1)

        # ---- BOTTOM ACTION BAR ----
        foot = QtWidgets.QHBoxLayout()
        self.solve_btn = QtWidgets.QPushButton("Solve Adjusted Stretch Form-Finding && Build 3D Rig")
        self.solve_btn.setStyleSheet("font-weight:bold;padding:8px;")
        self.solve_btn.clicked.connect(lambda: self._solve_and_update_3d(fit_view=True))
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        foot.addWidget(self.solve_btn, 1)
        foot.addWidget(btns)
        root.addLayout(foot)

        self.status_lbl = QtWidgets.QLabel("Ready.")
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _sync_ui_from_config(self):
        self._updating = True
        c = self._config
        for combo, val in (
            (self.preset_combo, c.preset_id),
            (self.style_combo, c.rigging_style),
            (self.fabric_combo, c.fabric_id),
            (self.color_combo, c.fabric_color),
            (self.pole_sys_combo, c.pole_system),
            (self.anchor_sys_combo, c.anchor_system),
            (self.guy_sys_combo, c.guy_system),
        ):
            idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.w_spin.setValue(c.width_m)
        self.l_spin.setValue(c.length_m)
        self.eave_spin.setValue(c.eave_height_m)
        self.prestretch_spin.setValue(c.pre_stretch_pct)
        self.catenary_chk.setChecked(c.catenary_boundary_rope)
        self.storm_chk.setChecked(c.include_storm_belts)
        for sname, cb in self.side_combos.items():
            idx = cb.findData(c.side_modes.get(sname, "up"))
            if idx >= 0:
                cb.setCurrentIndex(idx)
        self._sync_selected_pole_fields()
        self._updating = False

    def _sync_selected_pole_fields(self):
        if not self._config.poles:
            return
        self._selected_pole_idx = max(0, min(self._selected_pole_idx, len(self._config.poles) - 1))
        p = self._config.poles[self._selected_pole_idx]
        idx = self.p_role_combo.findData(p.role)
        if idx >= 0:
            self.p_role_combo.setCurrentIndex(idx)
        self.p_x_spin.setValue(p.x_m)
        self.p_y_spin.setValue(p.y_m)
        self.p_h_spin.setValue(p.height_m)

    def _pull_config_from_ui(self):
        c = self._config
        c.width_m = float(self.w_spin.value())
        c.length_m = float(self.l_spin.value())
        c.eave_height_m = float(self.eave_spin.value())
        c.rigging_style = str(self.style_combo.currentData())
        c.fabric_id = str(self.fabric_combo.currentData())
        c.fabric_color = str(self.color_combo.currentData())
        c.pole_system = str(self.pole_sys_combo.currentData())
        c.anchor_system = str(self.anchor_sys_combo.currentData())
        c.guy_system = str(self.guy_sys_combo.currentData())
        c.pre_stretch_pct = float(self.prestretch_spin.value())
        c.catenary_boundary_rope = self.catenary_chk.isChecked()
        c.include_storm_belts = self.storm_chk.isChecked()
        for sname, cb in self.side_combos.items():
            c.side_modes[sname] = str(cb.currentData())

    def _on_preset_changed(self):
        if self._updating:
            return
        pid = str(self.preset_combo.currentData())
        self._config = create_stretch_preset_config(
            preset_id=pid,
            rigging_style=str(self.style_combo.currentData() or "corners_down"),
            pole_system=str(self.pole_sys_combo.currentData() or "alu_6005_t6"),
            anchor_system=str(self.anchor_sys_combo.currentData() or "rebar_pegs_y25"),
            fabric_id=str(self.fabric_combo.currentData() or "stretch_v3_720"),
            fabric_color=str(self.color_combo.currentData() or "chino_sand"),
        )
        self._selected_pole_idx = 0
        self._sync_ui_from_config()
        self._solve_and_update_3d(fit_view=True)

    def _on_rigging_style_changed(self):
        if self._updating:
            return
        sid = str(self.style_combo.currentData())
        _, smodes = STRETCH_RIGGING_STYLES.get(sid, STRETCH_RIGGING_STYLES["corners_down"])
        self._updating = True
        self._config.rigging_style = sid
        self._config.side_modes = dict(smodes)
        for sname, cb in self.side_combos.items():
            idx = cb.findData(smodes.get(sname, "up"))
            if idx >= 0:
                cb.setCurrentIndex(idx)
        self._updating = False
        self._solve_and_update_3d(fit_view=False)

    def _on_side_override_changed(self):
        if self._updating:
            return
        self._solve_and_update_3d(fit_view=False)

    def _on_canvas_pole_selected(self, idx: int):
        self._selected_pole_idx = idx
        self._sync_selected_pole_fields()

    def _on_canvas_pole_added(self, wx: float, wy: float):
        n_q = sum(1 for p in self._config.poles if p.role == "queen") + 1
        self._config.poles.append(
            StretchPoleSpec(f"Q{n_q}", "queen", wx, wy, 3.6, "rubber_dome_150", "rubber_foot")
        )
        self._selected_pole_idx = len(self._config.poles) - 1
        self.add_mode_btn.setChecked(False)
        self._sync_selected_pole_fields()
        self._solve_and_update_3d(fit_view=False)

    def _apply_selected_pole_edit(self):
        if not self._config.poles:
            return
        p = self._config.poles[self._selected_pole_idx]
        role = str(self.p_role_combo.currentData())
        p.role = role
        p.top_cap = "alu_mushroom_250" if role == "king" else "rubber_dome_150"
        p.base_type = "universal_slider" if role == "king" else "rubber_foot"
        p.x_m = float(self.p_x_spin.value())
        p.y_m = float(self.p_y_spin.value())
        p.height_m = float(self.p_h_spin.value())
        self._solve_and_update_3d(fit_view=False)

    def _delete_selected_pole(self):
        if len(self._config.poles) <= 1:
            self.status_lbl.setText("At least 1 internal push-up pole must remain in a stretch tent.")
            return
        self._config.poles.pop(self._selected_pole_idx)
        self._selected_pole_idx = max(0, self._selected_pole_idx - 1)
        self._sync_selected_pole_fields()
        self._solve_and_update_3d(fit_view=False)

    def _on_toggle_calc_mesh(self, checked: bool):
        if self._updating or self._study is None:
            return
        set_calculation_mesh_visibility(self._study, checked)
        if self._last_res is not None and str(self.view_mode_combo.currentData() or "fabric") == "stretch_strain":
            from tensile_core.stretch_tent import _apply_stretch_viewport_colors

            _apply_stretch_viewport_colors(self._study, self._last_res, color_mode="stretch_strain")

    def _solve_and_update_3d(self, fit_view: bool = False):
        self._pull_config_from_ui()
        try:
            res = solve_stretch_form_finding(self._config)
            color_mode = str(self.view_mode_combo.currentData() or "fabric")
            study, res, rig = build_stretch_tent_scene(
                self._doc,
                self._config,
                stretch_res=res,
                study_name="TensileStudy",
                color_mode=color_mode,
                show_calculation_mesh=self.show_calc_mesh_chk.isChecked(),
            )
            self._study = study
            self._last_res = res
            self._last_rig = rig
            self.canvas.set_state(self._config, res, self._selected_pole_idx)
            self._populate_metrics(res, rig)

            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                if fit_view:
                    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
                    FreeCADGui.ActiveDocument.ActiveView.fitAll()
            self.status_lbl.setText(res.diagnostics)
        except Exception as exc:
            self.status_lbl.setText(f"Stretch Form-Finding Error: {exc}")

    def _populate_metrics(self, res: StretchFormFindingResult, rig):
        st_col = "#4ade80" if res.stretch_ok else "#fb7185"
        dr_col = "#fb7185" if res.ff_result.ponding_warning else "#4ade80"
        dr_txt = "PONDING RISK" if res.ff_result.ponding_warning else "Drainage OK"
        pk = res.modular_pole_pack
        pack_str = (
            f"3m×{pk.get('3.0m', 0)} / 2m×{pk.get('2.0m', 0)} / 1.5m×{pk.get('1.5m', 0)} + {pk.get('connectors', 0)} conn"
            if self._config.pole_system == "alu_6005_t6"
            else f"{len(res.pole_checks)} timber poles"
        )
        self.kpi_card.setText(
            f"<b style='color:#38bdf8'>{STRETCH_PRESETS.get(self._config.preset_id, {}).get('name', 'Stretch Tent')}</b><br>"
            f"Peak Stretch=<b style='color:{st_col}'>{res.peak_stretch_pct:.1f}%</b> (lim {res.elastic_limit_pct:.0f}%) | "
            f"<b style='color:{dr_col}'>{dr_txt}</b><br>"
            f"Max Pole=<b>{res.max_pole_load_kn:.1f} kN</b> | Peg Pull-Out=<b>{res.max_peg_pullout_kgf:.0f} kgf</b><br>"
            f"Usable=<b>{res.usable_area_m2:.0f} m²</b> ({res.seated_dinner_pax} din / {res.cocktail_pax} cockt) | "
            f"Rig=<b>{rig.total_system_mass_kg:.0f} kg</b><br>"
            f"<span style='color:#94a3b8'>Pole Pack: {pack_str}</span>"
        )

        # Populate Rigging BOM table
        self.bom_table.setRowCount(len(rig.bom))
        for r, item in enumerate(rig.bom):
            self.bom_table.setItem(r, 0, QtWidgets.QTableWidgetItem(item.name))
            q_it = QtWidgets.QTableWidgetItem(str(item.quantity))
            q_it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            w_it = QtWidgets.QTableWidgetItem(f"{item.unit_wll_kn:.1f}")
            w_it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            m_it = QtWidgets.QTableWidgetItem(f"{item.total_mass_kg:.1f}")
            m_it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            self.bom_table.setItem(r, 1, q_it)
            self.bom_table.setItem(r, 2, w_it)
            self.bom_table.setItem(r, 3, m_it)
        self.bom_table.resizeRowsToContents()

        # Populate Pole Structural Check table
        self.pole_table.setRowCount(len(res.pole_checks))
        for r, pc in enumerate(res.pole_checks):
            self.pole_table.setItem(r, 0, QtWidgets.QTableWidgetItem(pc.pole_id))
            self.pole_table.setItem(r, 1, QtWidgets.QTableWidgetItem(pc.role.capitalize()))
            self.pole_table.setItem(r, 2, QtWidgets.QTableWidgetItem(f"{pc.height_m:.2f} m"))
            lf_it = QtWidgets.QTableWidgetItem(f"{pc.axial_load_kn:.1f} kN (FoS {pc.buckling_fos:.1f})")
            lf_it.setForeground(QtGui.QColor("#4ade80" if pc.ok else "#fb7185"))
            self.pole_table.setItem(r, 3, lf_it)
            sec_txt = " + ".join(f"{s:g}m" for s in pc.modular_sections)
            self.pole_table.setItem(r, 4, QtWidgets.QTableWidgetItem(sec_txt))
        self.pole_table.resizeRowsToContents()

    def _run_calculix_fea(self):
        if self._study is None:
            return
        self.status_lbl.setText("Running CalculiX *NLGEOM on active Stretch Tent under Wind Uplift...")
        QtWidgets.QApplication.processEvents()
        try:
            fea = run_tensile_fea_for_study(self._study, load_case="ec1_wind_uplift")
            self.status_lbl.setText(
                f"CalculiX converged! Max Disp={fea.max_displacement_mm:.1f} mm, "
                f"Peak Tension={fea.peak_membrane_kn_m:.2f} kN/m, Membrane FoS={fea.membrane_fos:.2f}."
            )
        except Exception as exc:
            self.status_lbl.setText(f"FEA Error: {exc}")
