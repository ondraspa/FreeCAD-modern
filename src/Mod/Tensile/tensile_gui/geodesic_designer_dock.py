# SPDX-License-Identifier: LGPL-2.1-or-later

"""Native Docked Geodesic Dome Studio (QDockWidget) & 4-Sheet Engineering Drawing Viewer.

Supports both Temporary Event / Glamping Domes and Permanent Double-Layered Insulated
Geodesic Dome Houses with real-time strut/panel/hub calculation, ISO 6946 thermal envelope
readout, 3D section cutaway, 4-sheet workshop SVG drawings, 1:1 CNC DXF, CSV BOM, and
native FreeCAD TechDraw sheet creation.
"""

from __future__ import annotations

import json
import math
import os
from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import get_active_tensile_study
from tensile_core.geodesic_dome import (
    CLADDING_MATERIALS,
    DOME_APPROACHES,
    DOME_PRESETS,
    INSULATION_MATERIALS,
    INTERIOR_FINISHES,
    STRUT_PROFILES,
    GeodesicDomeConfig,
    GeodesicDomeResult,
    build_geodesic_dome_scene,
    create_geodesic_preset_config,
    solve_geodesic_dome,
)
from tensile_core.geodesic_drawings import (
    build_dome_sheet1_assembly_map_svg,
    build_dome_sheet2_struts_svg,
    build_dome_sheet3_panels_svg,
    build_dome_sheet4_wall_and_hubs_svg,
    create_geodesic_techdraw_sheets,
    export_dome_drawings_package,
)

from .progress_dialog import run_with_tensile_progress

try:
    from PySide import QtSvgWidgets

    _HAS_SVG_WIDGET = True
except Exception:
    try:
        from PySide6 import QtSvgWidgets  # type: ignore

        _HAS_SVG_WIDGET = True
    except Exception:
        _HAS_SVG_WIDGET = False


_GEODOME_DOCK: Optional["GeodesicDomeDesignerDock"] = None


def _ensure_doc():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("GeodesicDomeProject")
    return doc


def _fit_view():
    try:
        view = FreeCADGui.ActiveDocument.ActiveView
        if view:
            view.viewIsometric()
            view.fitAll()
    except Exception:
        pass


def _compact_combo(combo: QtWidgets.QComboBox) -> QtWidgets.QComboBox:
    combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(12)
    combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
    return combo


def _load_active_dome_config() -> Optional[GeodesicDomeConfig]:
    study = get_active_tensile_study()
    if study is None:
        return None
    raw = str(getattr(study, "GeodesicDomeConfigJSON", "") or "")
    if not raw:
        return None
    try:
        return GeodesicDomeConfig.from_dict(json.loads(raw))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Live Color-Coded Polar Strut Preview Widget (Inside Dock)
# ---------------------------------------------------------------------------

class _DomePolarMiniCanvas(QtWidgets.QWidget):
    """Live 2D azimuthal strut-type color map rendered inside the Geodesic Dome Studio dock."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._res: Optional[GeodesicDomeResult] = None
        self.setMinimumHeight(188)
        self.setMaximumHeight(205)
        self.setToolTip(
            "Live color-coded geodesic strut map (azimuthal top-down projection). "
            "Each strut color matches its fabrication group (A, B, C...) on Sheet 1 & Sheet 2."
        )

    def set_result(self, res: Optional[GeodesicDomeResult]) -> None:
        self._res = res
        self.update()

    def paintEvent(self, event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = self.rect()
        p.fillRect(r, QtGui.QColor("#0f172a"))
        p.setPen(QtGui.QPen(QtGui.QColor("#334155"), 1.0))
        p.drawRect(r.adjusted(0, 0, -1, -1))

        if self._res is None:
            p.setPen(QtGui.QColor("#94a3b8"))
            p.drawText(r, QtCore.Qt.AlignCenter, "Select a preset or click Rebuild 3D Dome")
            return

        res = self._res
        verts = res.outer_vertices_m
        cz = res.sphere_center_z_m
        thetas = []
        azs = []
        for pt in verts:
            dx, dy, dz = pt[0], pt[1], pt[2] - cz
            rn = max(1e-6, math.sqrt(dx * dx + dy * dy + dz * dz))
            thetas.append(math.acos(max(-1.0, min(1.0, dz / rn))))
            azs.append(math.atan2(dy, dx))
        max_th = max(0.35, max(thetas) if thetas else math.pi * 0.5)

        cx = r.width() * 0.36
        cy = r.height() * 0.50
        rad_px = min(r.width() * 0.30, r.height() * 0.41)

        def _proj(vi: int) -> QtCore.QPointF:
            rp = (thetas[vi] / max_th) * rad_px
            return QtCore.QPointF(cx + rp * math.cos(azs[vi]), cy - rp * math.sin(azs[vi]))

        # Subtle face tints (windows blue, door opening red)
        for fi, f in enumerate(res.faces):
            role = res.face_roles[fi]
            if role == "door_opening":
                p.setBrush(QtGui.QColor(220, 38, 38, 60))
            elif role in ("window", "skylight"):
                p.setBrush(QtGui.QColor(56, 189, 248, 55))
            else:
                p.setBrush(QtGui.QColor(30, 41, 59, 130))
            p.setPen(QtCore.Qt.NoPen)
            poly = QtGui.QPolygonF([_proj(vi) for vi in f])
            p.drawPolygon(poly)

        # Draw outer struts colored by type
        col_map = {g.type_code: QtGui.QColor(g.color_hex) for g in res.strut_groups}
        for s in res.struts:
            if s.layer != "outer":
                continue
            col = col_map.get(s.type_code, QtGui.QColor("#e2e8f0"))
            p.setPen(QtGui.QPen(col, 2.0 if s.is_base else 1.5))
            p.drawLine(_proj(s.v0), _proj(s.v1))

        # Draw compact color legend on the right side of the canvas
        lx = int(r.width() * 0.68)
        ly = 16
        f_hdr = p.font()
        f_hdr.setPointSize(8)
        f_hdr.setBold(True)
        p.setFont(f_hdr)
        p.setPen(QtGui.QColor("#38bdf8"))
        p.drawText(lx, ly, f"{len(res.strut_groups)} Strut Types:")

        f_item = p.font()
        f_item.setPointSize(7)
        f_item.setBold(False)
        p.setFont(f_item)
        ly += 14
        for grp in res.strut_groups[:9]:
            p.fillRect(lx, ly - 8, 8, 8, QtGui.QColor(grp.color_hex))
            p.setPen(QtGui.QColor("#e2e8f0"))
            p.drawText(lx + 12, ly, f"{grp.type_code}: {grp.quantity}× {grp.cut_length_mm:.0f}mm")
            ly += 15
        if len(res.strut_groups) > 9:
            p.setPen(QtGui.QColor("#94a3b8"))
            p.drawText(lx, ly, f"+{len(res.strut_groups) - 9} more (Sheet 2)")

        # Bottom status tag
        p.setPen(QtGui.QColor("#94a3b8"))
        p.drawText(
            8,
            r.height() - 6,
            f"Ø{res.config.diameter_m:.1f}m {res.config.frequency}V | U={res.thermal.u_wall_w_m2k:.3f} W/m²K",
        )


# ---------------------------------------------------------------------------
# 4-Sheet Engineering Drawing & Cut-List Preview Dialog
# ---------------------------------------------------------------------------

class GeodesicDrawingsDialog(QtWidgets.QDialog):
    """4-Sheet Blueprint Viewer (Assembly Map, Struts, Panels, Wall/Hubs) + Export & TechDraw."""

    def __init__(self, res: GeodesicDomeResult, parent=None):
        super().__init__(parent)
        self._res = res
        self.setWindowTitle(f"Geodesic Dome Output Drawings — {res.config.name}")
        self.resize(1060, 790)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Header banner
        th = res.thermal
        hdr = QtWidgets.QLabel(
            f"<b>{res.config.name}</b> — {res.config.frequency}V ({res.config.subdivision}) | "
            f"<b>{sum(g.quantity for g in res.strut_groups)} struts</b> ({len(res.strut_groups)} types) | "
            f"<b>{sum(h.quantity for h in res.hub_groups)} hubs</b> | "
            f"<b>{sum(p.quantity for p in res.panel_groups)} panels</b> | "
            f"U<sub>wall</sub> = <b>{th.u_wall_w_m2k:.3f} W/m²K</b> ({th.energy_rating})"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        self._tabs = QtWidgets.QTabWidget()
        root.addWidget(self._tabs, 1)

        s1 = build_dome_sheet1_assembly_map_svg(res)
        s2 = build_dome_sheet2_struts_svg(res)
        s3 = build_dome_sheet3_panels_svg(res)
        s4 = build_dome_sheet4_wall_and_hubs_svg(res)

        self._tabs.addTab(self._build_sheet_tab(s1, self._make_hubs_table(res)), "Sheet 1: Assembly Map")
        self._tabs.addTab(self._build_sheet_tab(s2, self._make_struts_table(res)), "Sheet 2: Strut Lengths && Types")
        self._tabs.addTab(self._build_sheet_tab(s3, self._make_panels_table(res)), "Sheet 3: Panel Cuts && Nesting")
        self._tabs.addTab(self._build_sheet_tab(s4, self._make_wall_table(res)), "Sheet 4: Wall Section && Hubs")

        # Action bar
        btn_row = QtWidgets.QHBoxLayout()
        btn_export = QtWidgets.QPushButton("Export Drawings Package (4 SVGs + HTML + CNC DXF + CSV)...")
        btn_export.setStyleSheet(
            "QPushButton { background:#0284c7; color:#ffffff; font-weight:bold; padding:6px 12px; border-radius:4px; }"
            "QPushButton:hover { background:#0369a1; }"
        )
        btn_export.clicked.connect(self._on_export_package)

        btn_td = QtWidgets.QPushButton("Create Native TechDraw Sheets in Document")
        btn_td.setToolTip("Embeds all 4 engineering SVG drawing sheets into FreeCAD TechDraw pages inside your .FCStd file")
        btn_td.clicked.connect(self._on_create_techdraw)

        btn_close = QtWidgets.QPushButton("Close")
        btn_close.clicked.connect(self.accept)

        btn_row.addWidget(btn_export)
        btn_row.addWidget(btn_td)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_close)
        root.addLayout(btn_row)

    def _build_sheet_tab(self, svg_text: str, table_widget: QtWidgets.QTableWidget) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        if _HAS_SVG_WIDGET:
            svg_w = QtSvgWidgets.QSvgWidget()
            svg_w.load(QtCore.QByteArray(svg_text.encode("utf-8")))
            svg_w.setMinimumHeight(440)
            svg_w.setStyleSheet("background:#ffffff; border:1px solid #cbd5e1;")
            splitter.addWidget(svg_w)
        else:
            lbl = QtWidgets.QLabel("QtSvgWidgets unavailable; click Export Drawings Package to view SVGs/HTML.")
            splitter.addWidget(lbl)

        table_widget.setMinimumHeight(145)
        splitter.addWidget(table_widget)
        splitter.setSizes([500, 170])
        lay.addWidget(splitter)
        return page

    def _make_struts_table(self, res: GeodesicDomeResult) -> QtWidgets.QTableWidget:
        cols = ["Type", "Layer", "Qty", "Profile", "C-to-C (mm)", "Cut Len (mm)", "Bevel/Bend (°)", "Miter (°)", "Rip (°)", "Stock Bars", "Weight (kg)"]
        tbl = QtWidgets.QTableWidget(len(res.strut_groups), len(cols))
        tbl.setHorizontalHeaderLabels(cols)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tbl.horizontalHeader().setStretchLastSection(True)
        for r, g in enumerate(res.strut_groups):
            vals = [
                g.type_code,
                g.layer.upper(),
                str(g.quantity),
                g.profile_name,
                f"{g.center_to_center_mm:.1f}",
                f"{g.cut_length_mm:.1f}",
                f"{g.dihedral_end1_deg:.1f} / {g.dihedral_end2_deg:.1f}",
                f"{g.miter_end1_deg:.1f} / {g.miter_end2_deg:.1f}",
                f"{g.rip_bevel_deg:.1f}",
                f"{g.stock_bars_needed}× {g.stock_bar_length_m:.1f}m ({g.waste_pct:.0f}%)",
                f"{g.total_weight_kg:.1f}",
            ]
            for c, v in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(v)
                if c == 0:
                    item.setBackground(QtGui.QColor(g.color_hex))
                    item.setForeground(QtGui.QColor("#ffffff"))
                tbl.setItem(r, c, item)
        tbl.resizeColumnsToContents()
        return tbl

    def _make_panels_table(self, res: GeodesicDomeResult) -> QtWidgets.QTableWidget:
        cols = ["Panel Code", "Layer", "Qty", "Sides (mm)", "Angles (°)", "Altitude (mm)", "Bevel (°)", "Each (m²)", "Total (m²)", "Sheets / Rolls"]
        tbl = QtWidgets.QTableWidget(len(res.panel_groups), len(cols))
        tbl.setHorizontalHeaderLabels(cols)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tbl.horizontalHeader().setStretchLastSection(True)
        for r, p in enumerate(res.panel_groups):
            vals = [
                p.panel_code,
                p.layer,
                str(p.quantity),
                " × ".join(f"{x:.0f}" for x in p.side_lengths_mm[:3]),
                " / ".join(f"{a:.1f}" for a in p.internal_angles_deg[:3]),
                f"{p.altitude_mm:.1f}",
                f"{p.edge_bevel_deg:.1f}",
                f"{p.area_each_m2:.3f}",
                f"{p.total_area_m2:.2f}",
                f"{p.sheets_needed}× {p.sheet_size_label} ({p.sheet_utilization_pct:.0f}%)",
            ]
            for c, v in enumerate(vals):
                tbl.setItem(r, c, QtWidgets.QTableWidgetItem(v))
        tbl.resizeColumnsToContents()
        return tbl

    def _make_hubs_table(self, res: GeodesicDomeResult) -> QtWidgets.QTableWidget:
        cols = ["Hub Code", "Layer", "Valence", "Qty", "Axial Bend (°)", "Spoke Azimuths (°)", "Hub Ø (mm)", "Connector / Fasteners"]
        tbl = QtWidgets.QTableWidget(len(res.hub_groups), len(cols))
        tbl.setHorizontalHeaderLabels(cols)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tbl.horizontalHeader().setStretchLastSection(True)
        for r, h in enumerate(res.hub_groups):
            vals = [
                h.hub_code,
                h.layer,
                f"{h.valence}-way{' (Base)' if h.is_base else ''}",
                str(h.quantity),
                f"{h.mean_axial_bend_deg:.2f}°",
                ", ".join(f"{a:.0f}°" for a in h.spoke_azimuths_deg),
                f"{h.hub_diameter_mm:.0f}",
                h.bolt_spec,
            ]
            for c, v in enumerate(vals):
                tbl.setItem(r, c, QtWidgets.QTableWidgetItem(v))
        tbl.resizeColumnsToContents()
        return tbl

    def _make_wall_table(self, res: GeodesicDomeResult) -> QtWidgets.QTableWidget:
        cols = ["#", "Wall / Roof Layer", "Thickness (mm)", "λ (W/mK)", "R (m²K/W)", "Vapor Sd (m)", "Mass (kg/m²)"]
        layers = res.thermal.wall_layers
        tbl = QtWidgets.QTableWidget(len(layers), len(cols))
        tbl.setHorizontalHeaderLabels(cols)
        tbl.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tbl.horizontalHeader().setStretchLastSection(True)
        for r, l in enumerate(layers):
            vals = [
                str(l.order),
                l.name,
                f"{l.thickness_mm:.1f}",
                f"{l.lambda_w_mk:.3f}",
                f"{l.r_value_m2k_w:.3f}",
                f"{l.sd_vapor_m:.2f}",
                f"{l.mass_kg_m2:.2f}",
            ]
            for c, v in enumerate(vals):
                tbl.setItem(r, c, QtWidgets.QTableWidgetItem(v))
        tbl.resizeColumnsToContents()
        return tbl

    def select_tab(self, index: int) -> None:
        if 0 <= index < self._tabs.count():
            self._tabs.setCurrentIndex(index)

    def _on_export_package(self) -> None:
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "Select Folder for Geodesic Dome Engineering Drawings Package",
            os.path.expanduser("~"),
        )
        if not out_dir:
            return
        paths = export_dome_drawings_package(self._res, out_dir)
        QtWidgets.QMessageBox.information(
            self,
            "Geodesic Dome Drawings Exported",
            "Exported complete workshop drawing & fabrication package:\n\n"
            f"• 4 Blueprint SVGs (Assembly, Struts, Panels, Wall/Hubs)\n"
            f"• Printable HTML Book: {os.path.basename(paths['html'])}\n"
            f"• 1:1 CNC Parts DXF: {os.path.basename(paths['dxf'])}\n"
            f"• Cut-List & Material BOM CSV: {os.path.basename(paths['csv'])}\n\n"
            f"Folder: {out_dir}",
        )

    def _on_create_techdraw(self) -> None:
        doc = _ensure_doc()
        pages = create_geodesic_techdraw_sheets(doc, self._res)
        if pages:
            QtWidgets.QMessageBox.information(
                self,
                "TechDraw Sheets Created",
                f"Created {len(pages)} native FreeCAD TechDraw pages in '{doc.Name}':\n"
                + "\n".join(f"• {p.Label}" for p in pages),
            )
        else:
            QtWidgets.QMessageBox.warning(
                self,
                "TechDraw Unavailable",
                "Could not create native TechDraw pages in this build. Use 'Export Drawings Package' instead.",
            )


# ---------------------------------------------------------------------------
# Main Native Docked Geodesic Dome Designer Studio
# ---------------------------------------------------------------------------

class GeodesicDomeDesignerDock(QtWidgets.QDockWidget):
    """Native docked Geodesic Dome Studio (Event Domes + Double-Layered Insulated Dome Houses)."""

    def __init__(self, parent=None):
        super().__init__("Geodesic Dome Studio (Event && House)", parent)
        self.setObjectName("GeodesicDomeDesignerDock")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(400)

        self._cfg: GeodesicDomeConfig = create_geodesic_preset_config("house_9m_4v_double_layer")
        self._last_res: Optional[GeodesicDomeResult] = None
        self._syncing_ui = False

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        container = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 10)
        root.setSpacing(7)

        # Top header bar + quick workbench switcher
        hdr_row = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("<b>Geodesic Dome Designer</b>")
        title.setStyleSheet("font-size:13px; color:#38bdf8;")
        btn_mem = QtWidgets.QPushButton("Membrane →")
        btn_mem.setToolTip("Switch to the Membrane (Formfinder & K3-Tent) Workbench")
        btn_mem.clicked.connect(lambda: self._switch_wb("TensileWorkbench"))
        btn_str = QtWidgets.QPushButton("Stretch →")
        btn_str.setToolTip("Switch to the Stretch Tent (Freeform & RHI) Workbench")
        btn_str.clicked.connect(lambda: self._switch_wb("StretchTentWorkbench"))
        hdr_row.addWidget(title)
        hdr_row.addStretch(1)
        hdr_row.addWidget(btn_str)
        hdr_row.addWidget(btn_mem)
        root.addLayout(hdr_row)

        # --- Group 1: Presets & Structural Approach ---
        g_pre = QtWidgets.QGroupBox("1. Presets && Construction Approach")
        fl_pre = QtWidgets.QFormLayout(g_pre)
        fl_pre.setContentsMargins(7, 8, 7, 7)
        fl_pre.setSpacing(5)

        self.cmb_cat = _compact_combo(QtWidgets.QComboBox())
        self.cmb_cat.addItem("All Dome Presets (12 Models)", "all")
        self.cmb_cat.addItem("Geodesic Dome Houses & Greenhouses", "house")
        self.cmb_cat.addItem("Temporary Event & Glamping Domes", "event")
        self.cmb_cat.setToolTip("Filter curated dome presets by Permanent Dome Houses vs Temporary Event Domes")
        self.cmb_cat.currentIndexChanged.connect(self._repopulate_presets)

        self.cmb_preset = _compact_combo(QtWidgets.QComboBox())
        self.cmb_preset.setToolTip("Choose a pre-configured event dome or double-layered residential dome house")
        self.cmb_preset.currentIndexChanged.connect(self._on_preset_changed)

        self.cmb_approach = _compact_combo(QtWidgets.QComboBox())
        for aid, ainfo in DOME_APPROACHES.items():
            self.cmb_approach.addItem(ainfo["name"], aid)
            idx = self.cmb_approach.count() - 1
            self.cmb_approach.setItemData(idx, ainfo["description"], QtCore.Qt.ToolTipRole)
        self.cmb_approach.setToolTip(
            "Select the construction system: Hubless Flattened Steel Tubes (Events), Aluminum Star Hubs, "
            "4-Season Glamping, Double-Layered Offset Timber Shell (Super-Insulated House), "
            "GoodKarma Hubless Timber, Kruschke Timber Hubs, or Double-Layer Fullerene Hex-Pent Shell"
        )
        self.cmb_approach.currentIndexChanged.connect(self._on_approach_changed)

        fl_pre.addRow("Category", self.cmb_cat)
        fl_pre.addRow("Preset", self.cmb_preset)
        fl_pre.addRow("Approach", self.cmb_approach)
        root.addWidget(g_pre)

        # --- Group 2: Geometry, Frequency & Stem Wall ---
        g_geo = QtWidgets.QGroupBox("2. Geometry, Frequency && Stem Wall")
        gl_geo = QtWidgets.QGridLayout(g_geo)
        gl_geo.setContentsMargins(7, 8, 7, 7)
        gl_geo.setSpacing(5)

        self.spn_diam = QtWidgets.QDoubleSpinBox()
        self.spn_diam.setRange(2.5, 40.0)
        self.spn_diam.setSingleStep(0.5)
        self.spn_diam.setSuffix(" m")
        self.spn_diam.setToolTip("Outer geodesic sphere diameter in meters")

        self.spn_freq = QtWidgets.QSpinBox()
        self.spn_freq.setRange(1, 6)
        self.spn_freq.setSuffix("V")
        self.spn_freq.setToolTip("Geodesic subdivision frequency (2V small, 3V/4V standard houses & events, 5V/6V large spans)")

        self.cmb_subdiv = _compact_combo(QtWidgets.QComboBox())
        self.cmb_subdiv.addItem("Class I Alternate", "class1_alternate")
        self.cmb_subdiv.addItem("Class I Kruschke (Flat Base)", "class1_kruschke")
        self.cmb_subdiv.addItem("Class II Triacon", "class2_triacon")
        self.cmb_subdiv.addItem("Dual Honeycomb (Hex-Pent)", "dual_honeycomb")
        self.cmb_subdiv.setToolTip("Geodesic tessellation method (Kruschke aligns odd-V bases flat; Dual creates pentagon/hexagon CLT shells)")

        self.cmb_frac = _compact_combo(QtWidgets.QComboBox())
        for fr_lbl, fr_val in [
            ("3/8 Sphere (Low Pavilion)", "3/8"),
            ("1/2 Hemisphere", "1/2"),
            ("7/12 High Wall", "7/12"),
            ("5/8 Classic House", "5/8"),
            ("3/4 Deep Shelter", "3/4"),
            ("1/1 Full Sphere", "1/1"),
        ]:
            self.cmb_frac.addItem(fr_lbl, fr_val)
        self.cmb_frac.setToolTip("Vertical truncation fraction of the geodesic sphere")

        self.spn_stem = QtWidgets.QDoubleSpinBox()
        self.spn_stem.setRange(0.0, 2.6)
        self.spn_stem.setSingleStep(0.15)
        self.spn_stem.setSuffix(" m")
        self.spn_stem.setToolTip("Vertical insulated stem / riser knee wall height beneath the dome base ring (ideal for dome houses)")

        self.chk_flat_base = QtWidgets.QCheckBox("Align flat base")
        self.chk_flat_base.setToolTip("Projects bottom perimeter vertices onto a dead-flat horizontal plane for foundation/deck mounting")

        gl_geo.addWidget(QtWidgets.QLabel("Diameter"), 0, 0)
        gl_geo.addWidget(self.spn_diam, 0, 1)
        gl_geo.addWidget(QtWidgets.QLabel("Freq"), 0, 2)
        gl_geo.addWidget(self.spn_freq, 0, 3)
        gl_geo.addWidget(QtWidgets.QLabel("Method"), 1, 0)
        gl_geo.addWidget(self.cmb_subdiv, 1, 1, 1, 3)
        gl_geo.addWidget(QtWidgets.QLabel("Fraction"), 2, 0)
        gl_geo.addWidget(self.cmb_frac, 2, 1, 1, 3)
        gl_geo.addWidget(QtWidgets.QLabel("Stem Wall"), 3, 0)
        gl_geo.addWidget(self.spn_stem, 3, 1)
        gl_geo.addWidget(self.chk_flat_base, 3, 2, 1, 2)
        root.addWidget(g_geo)

        # --- Group 3: Double-Layer Shell, Insulation & Wall Assembly ---
        g_ins = QtWidgets.QGroupBox("3. Double-Layer Shell, Insulation && Cladding")
        fl_ins = QtWidgets.QFormLayout(g_ins)
        fl_ins.setContentsMargins(7, 8, 7, 7)
        fl_ins.setSpacing(5)

        dl_row = QtWidgets.QHBoxLayout()
        self.chk_double_layer = QtWidgets.QCheckBox("Double-Layer Offset Shell")
        self.chk_double_layer.setToolTip(
            "Builds TWO concentric geodesic strut frames (outer + inner offset shell) separated by a continuous "
            "insulation cavity to eliminate thermal bridging in residential dome houses"
        )
        self.spn_cavity = QtWidgets.QDoubleSpinBox()
        self.spn_cavity.setRange(0.0, 420.0)
        self.spn_cavity.setSingleStep(20.0)
        self.spn_cavity.setSuffix(" mm")
        self.spn_cavity.setToolTip("Radial cavity depth between outer and inner concentric geodesic shells (200–320 mm for houses)")
        dl_row.addWidget(self.chk_double_layer)
        dl_row.addWidget(self.spn_cavity)
        fl_ins.addRow("Shell Mode", dl_row)

        self.cmb_profile = _compact_combo(QtWidgets.QComboBox())
        for pid, pinfo in STRUT_PROFILES.items():
            self.cmb_profile.addItem(pinfo["name"], pid)
        self.cmb_profile.setToolTip("Primary outer structural strut profile (steel pipe, aluminum tube, or C24 structural timber)")

        ins_row = QtWidgets.QHBoxLayout()
        self.cmb_insul = _compact_combo(QtWidgets.QComboBox())
        for iid, iinfo in INSULATION_MATERIALS.items():
            self.cmb_insul.addItem(iinfo["name"], iid)
        self.cmb_insul.setToolTip("Insulation core material (wood-fiber, rockwool, cellulose, hemp, PIR, sheep wool, or event winter liner)")
        self.spn_ins_mm = QtWidgets.QDoubleSpinBox()
        self.spn_ins_mm.setRange(0.0, 400.0)
        self.spn_ins_mm.setSingleStep(20.0)
        self.spn_ins_mm.setSuffix(" mm")
        self.spn_ins_mm.setMaximumWidth(86)
        self.spn_ins_mm.setToolTip("Total insulation thickness in millimeters (ISO 6946 U-value updates automatically)")
        ins_row.addWidget(self.cmb_insul, 1)
        ins_row.addWidget(self.spn_ins_mm)

        self.cmb_clad = _compact_combo(QtWidgets.QComboBox())
        for cid, cinfo in CLADDING_MATERIALS.items():
            self.cmb_clad.addItem(cinfo["name"], cid)
        self.cmb_clad.setToolTip("Exterior weather cladding (architectural PVC for events, cedar shingles / metal / larch / EPDM for houses)")

        self.cmb_finish = _compact_combo(QtWidgets.QComboBox())
        for fid, finfo in INTERIOR_FINISHES.items():
            self.cmb_finish.addItem(finfo["name"], fid)
        self.cmb_finish.setToolTip("Interior lining / finish panels (exposed struts, quilted acoustic liner, birch plywood, or gypsum)")

        fl_ins.addRow("Strut Profile", self.cmb_profile)
        fl_ins.addRow("Insulation", ins_row)
        fl_ins.addRow("Cladding", self.cmb_clad)
        fl_ins.addRow("Interior", self.cmb_finish)
        root.addWidget(g_ins)

        # --- Group 4: Architecture, Openings & 3D Inspection ---
        g_arch = QtWidgets.QGroupBox("4. Entrance, Glazing, Loft && 3D View")
        gl_arch = QtWidgets.QGridLayout(g_arch)
        gl_arch.setContentsMargins(7, 8, 7, 7)
        gl_arch.setSpacing(5)

        self.cmb_entrance = _compact_combo(QtWidgets.QComboBox())
        for e_lbl, e_val in [
            ("Gable Dormer Porch (House)", "gable_dormer_porch"),
            ("Arched Door Frame", "arched_door_frame"),
            ("Round Event Tunnel", "round_event_tunnel"),
            ("Double Glass Entry", "double_glass_entry"),
            ("No Entrance Cutout", "none"),
        ]:
            self.cmb_entrance.addItem(e_lbl, e_val)
        self.cmb_entrance.setToolTip("Architectural doorway cutout & projecting porch / event tunnel on the south elevation")

        self.spn_win_pct = QtWidgets.QDoubleSpinBox()
        self.spn_win_pct.setRange(0.0, 45.0)
        self.spn_win_pct.setSingleStep(2.0)
        self.spn_win_pct.setSuffix(" %")
        self.spn_win_pct.setToolTip("Percentage of front-facing shell facets converted to panoramic windows / clear PVC bay")

        self.chk_skylight = QtWidgets.QCheckBox("Top Skylight Oculus")
        self.chk_skylight.setToolTip("Turns the apex pentagon/ring into a glazed roof skylight oculus")

        self.chk_mezz = QtWidgets.QCheckBox("Mezzanine Loft Floor")
        self.chk_mezz.setToolTip("Adds an interior semicircular upper loft floor with posts & guardrail for tall dome houses")

        self.chk_cutaway = QtWidgets.QCheckBox("90° Cutaway (Show Layers)")
        self.chk_cutaway.setToolTip("Peels back front-right cladding in 3D so double-layer struts, insulation & loft are clearly visible")

        self.chk_color_struts = QtWidgets.QCheckBox("Color-Code Strut Types")
        self.chk_color_struts.setToolTip("Colors each strut type (A, B, C...) in 3D to match the workshop blueprint sheets")

        gl_arch.addWidget(QtWidgets.QLabel("Entrance"), 0, 0)
        gl_arch.addWidget(self.cmb_entrance, 0, 1, 1, 2)
        gl_arch.addWidget(QtWidgets.QLabel("Windows"), 1, 0)
        gl_arch.addWidget(self.spn_win_pct, 1, 1)
        gl_arch.addWidget(self.chk_skylight, 1, 2)
        gl_arch.addWidget(self.chk_mezz, 2, 0, 1, 2)
        gl_arch.addWidget(self.chk_cutaway, 2, 2)
        gl_arch.addWidget(self.chk_color_struts, 3, 0, 1, 3)
        root.addWidget(g_arch)

        # --- Group 5: Live Polar Strut Map & Engineering Readout ---
        self.polar_canvas = _DomePolarMiniCanvas()
        root.addWidget(self.polar_canvas)

        self.lbl_summary = QtWidgets.QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet(
            "QLabel { background:#0f172a; color:#e2e8f0; border:1px solid #334155; "
            "border-radius:4px; padding:6px; font-size:11px; }"
        )
        root.addWidget(self.lbl_summary)

        # --- Action Buttons ---
        act_grid = QtWidgets.QGridLayout()
        act_grid.setSpacing(6)

        btn_build = QtWidgets.QPushButton("Rebuild 3D Dome")
        btn_build.setStyleSheet(
            "QPushButton { background:#0284c7; color:#ffffff; font-weight:bold; padding:7px; border-radius:4px; }"
            "QPushButton:hover { background:#0369a1; }"
        )
        btn_build.setToolTip("Solve exact strut/panel/thermal engineering and build/update the 3D FreeCAD Geodesic Dome model")
        btn_build.clicked.connect(self.build_active_dome)

        btn_drawings = QtWidgets.QPushButton("Output Drawings (4 Sheets)...")
        btn_drawings.setStyleSheet(
            "QPushButton { background:#0f766e; color:#ffffff; font-weight:bold; padding:7px; border-radius:4px; }"
            "QPushButton:hover { background:#0d9488; }"
        )
        btn_drawings.setToolTip("Preview all 4 workshop output drawings: Assembly Map, Strut Cut Lengths & Angles, Panel Patterns, and Wall/Hub Section")
        btn_drawings.clicked.connect(lambda: self.open_drawings_dialog(1))

        btn_td = QtWidgets.QPushButton("TechDraw Sheets")
        btn_td.setToolTip("Generate 4 native FreeCAD TechDraw::DrawPage sheets inside the active document")
        btn_td.clicked.connect(self.create_techdraw_sheets)

        btn_export = QtWidgets.QPushButton("Export SVG / DXF / CSV...")
        btn_export.setToolTip("Export 4 SVGs, printable multi-page HTML book, 1:1 CNC DXF, and CSV BOM cut-list")
        btn_export.clicked.connect(self.export_drawings_package)

        act_grid.addWidget(btn_build, 0, 0)
        act_grid.addWidget(btn_drawings, 0, 1)
        act_grid.addWidget(btn_td, 1, 0)
        act_grid.addWidget(btn_export, 1, 1)
        root.addLayout(act_grid)

        # Wire live preview updates when core parameters change
        for w_sig in (
            self.spn_diam.valueChanged,
            self.spn_freq.valueChanged,
            self.cmb_subdiv.currentIndexChanged,
            self.cmb_frac.currentIndexChanged,
            self.spn_stem.valueChanged,
            self.chk_flat_base.toggled,
            self.chk_double_layer.toggled,
            self.spn_cavity.valueChanged,
            self.cmb_profile.currentIndexChanged,
            self.cmb_insul.currentIndexChanged,
            self.spn_ins_mm.valueChanged,
            self.cmb_clad.currentIndexChanged,
            self.cmb_finish.currentIndexChanged,
            self.cmb_entrance.currentIndexChanged,
            self.spn_win_pct.valueChanged,
            self.chk_skylight.toggled,
            self.chk_mezz.toggled,
            self.chk_cutaway.toggled,
            self.chk_color_struts.toggled,
        ):
            w_sig.connect(self._on_param_edited)

        root.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)

        self._repopulate_presets()
        self._push_cfg_to_ui()
        self._refresh_live_preview()

    def _switch_wb(self, wb_name: str) -> None:
        try:
            FreeCADGui.activateWorkbench(wb_name)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Workbench switch failed: {exc}\n")

    def _repopulate_presets(self) -> None:
        self._syncing_ui = True
        cat = str(self.cmb_cat.currentData() or "all")
        cur_id = self._cfg.preset_id
        self.cmb_preset.clear()
        sel_idx = 0
        for pid, pinfo in DOME_PRESETS.items():
            if cat != "all" and pinfo.get("category") != cat:
                continue
            self.cmb_preset.addItem(pinfo["name"], pid)
            if pid == cur_id:
                sel_idx = self.cmb_preset.count() - 1
        if self.cmb_preset.count() > 0:
            self.cmb_preset.setCurrentIndex(sel_idx)
        self._syncing_ui = False

    def _set_combo_by_data(self, combo: QtWidgets.QComboBox, val: str) -> None:
        idx = combo.findData(val)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _push_cfg_to_ui(self) -> None:
        self._syncing_ui = True
        c = self._cfg
        self._set_combo_by_data(self.cmb_preset, c.preset_id)
        self._set_combo_by_data(self.cmb_approach, c.approach)
        self.spn_diam.setValue(float(c.diameter_m))
        self.spn_freq.setValue(int(c.frequency))
        self._set_combo_by_data(self.cmb_subdiv, c.subdivision)
        self._set_combo_by_data(self.cmb_frac, c.sphere_fraction)
        self.spn_stem.setValue(float(c.stem_wall_height_m))
        self.chk_flat_base.setChecked(bool(c.align_flat_base))
        self.chk_double_layer.setChecked(bool(c.double_layer))
        self.spn_cavity.setValue(float(c.cavity_depth_mm))
        self.spn_cavity.setEnabled(bool(c.double_layer))
        self._set_combo_by_data(self.cmb_profile, c.profile_id)
        self._set_combo_by_data(self.cmb_insul, c.insulation_id)
        self.spn_ins_mm.setValue(float(c.insulation_thickness_mm))
        self._set_combo_by_data(self.cmb_clad, c.cladding_id)
        self._set_combo_by_data(self.cmb_finish, c.interior_finish_id)
        self._set_combo_by_data(self.cmb_entrance, c.entrance_type)
        self.spn_win_pct.setValue(float(c.panoramic_window_pct))
        self.chk_skylight.setChecked(bool(c.skylight_oculus))
        self.chk_mezz.setChecked(bool(c.include_mezzanine))
        self.chk_cutaway.setChecked(bool(c.cutaway_mode))
        self.chk_color_struts.setChecked(bool(c.color_code_struts))
        self._syncing_ui = False

    def _pull_ui_to_cfg(self) -> None:
        c = self._cfg
        c.approach = str(self.cmb_approach.currentData() or c.approach)
        c.diameter_m = float(self.spn_diam.value())
        c.frequency = int(self.spn_freq.value())
        c.subdivision = str(self.cmb_subdiv.currentData() or c.subdivision)
        c.sphere_fraction = str(self.cmb_frac.currentData() or c.sphere_fraction)
        c.stem_wall_height_m = float(self.spn_stem.value())
        c.align_flat_base = bool(self.chk_flat_base.isChecked())
        c.double_layer = bool(self.chk_double_layer.isChecked())
        c.cavity_depth_mm = float(self.spn_cavity.value()) if c.double_layer else 0.0
        c.profile_id = str(self.cmb_profile.currentData() or c.profile_id)
        c.insulation_id = str(self.cmb_insul.currentData() or c.insulation_id)
        c.insulation_thickness_mm = float(self.spn_ins_mm.value())
        c.cladding_id = str(self.cmb_clad.currentData() or c.cladding_id)
        c.interior_finish_id = str(self.cmb_finish.currentData() or c.interior_finish_id)
        c.entrance_type = str(self.cmb_entrance.currentData() or c.entrance_type)
        c.panoramic_window_pct = float(self.spn_win_pct.value())
        c.skylight_oculus = bool(self.chk_skylight.isChecked())
        c.include_mezzanine = bool(self.chk_mezz.isChecked())
        c.cutaway_mode = bool(self.chk_cutaway.isChecked())
        c.color_code_struts = bool(self.chk_color_struts.isChecked())

    def _on_preset_changed(self) -> None:
        if self._syncing_ui:
            return
        pid = str(self.cmb_preset.currentData() or "")
        if not pid or pid not in DOME_PRESETS:
            return
        self._cfg = create_geodesic_preset_config(pid)
        self._push_cfg_to_ui()
        self._refresh_live_preview()

    def _on_approach_changed(self) -> None:
        if self._syncing_ui:
            return
        aid = str(self.cmb_approach.currentData() or "")
        ainfo = DOME_APPROACHES.get(aid)
        if ainfo:
            self._cfg.approach = aid
            self._cfg.profile_id = str(ainfo["default_profile"])
            self._cfg.cladding_id = str(ainfo["default_cladding"])
            self._cfg.insulation_id = str(ainfo["default_insulation"])
            self._cfg.insulation_thickness_mm = float(ainfo["default_insulation_mm"])
            self._cfg.double_layer = bool(ainfo["default_double_layer"])
            self._cfg.cavity_depth_mm = float(ainfo["default_cavity_mm"])
            if aid == "house_double_layer_honeycomb":
                self._cfg.subdivision = "dual_honeycomb"
            elif self._cfg.subdivision == "dual_honeycomb":
                self._cfg.subdivision = "class1_alternate"
            if ainfo["category"] == "event":
                self._cfg.glazing_id = "clear_pvc_window"
                self._cfg.interior_finish_id = "oxford_acoustic_liner" if aid == "glamping_insulated_pvc" else "exposed_frame"
            else:
                self._cfg.glazing_id = "triple_glazed_u07"
                self._cfg.interior_finish_id = "birch_ply_12mm"
            self._push_cfg_to_ui()
            self._refresh_live_preview()

    def _on_param_edited(self) -> None:
        if self._syncing_ui:
            return
        self.spn_cavity.setEnabled(self.chk_double_layer.isChecked())
        self._pull_ui_to_cfg()
        self._refresh_live_preview()

    def _refresh_live_preview(self) -> None:
        try:
            self._last_res = solve_geodesic_dome(self._cfg)
            res = self._last_res
            self.polar_canvas.set_result(res)
            th = res.thermal
            self.lbl_summary.setText(
                f"<b>Floor:</b> {res.floor_area_m2:.1f} m²"
                + (f" + <b>Loft:</b> {res.mezzanine_area_m2:.1f} m²" if res.mezzanine_area_m2 > 1.0 else "")
                + f" | <b>Height:</b> {res.total_height_m:.2f} m | <b>Vol:</b> {res.interior_volume_m3:.0f} m³<br/>"
                f"<b>Parts:</b> {sum(g.quantity for g in res.strut_groups)} struts ({len(res.strut_groups)} types) | "
                f"{sum(h.quantity for h in res.hub_groups)} hubs | {sum(p.quantity for p in res.panel_groups)} panels<br/>"
                f"<b>Thermal:</b> U<sub>wall</sub> = <b>{th.u_wall_w_m2k:.3f}</b> W/m²K (R={th.r_wall_effective_m2k_w:.2f}) | "
                f"<b>{th.energy_rating}</b><br/>"
                f"<b>Mass:</b> {res.total_shell_weight_kg:.0f} kg | <b>Anchor:</b> ≥ {res.recommended_anchor_per_base_hub_kn:.1f} kN/hub"
            )
        except Exception as exc:
            self.lbl_summary.setText(f"Preview error: {exc}")

    def load_preset_and_build(self, preset_id: str) -> Optional[GeodesicDomeResult]:
        if preset_id in DOME_PRESETS:
            self._cfg = create_geodesic_preset_config(preset_id)
            self._push_cfg_to_ui()
        return self.build_active_dome()

    def sync_from_active_document(self) -> None:
        cfg = _load_active_dome_config()
        if cfg is not None:
            self._cfg = cfg
            self._push_cfg_to_ui()
        self._refresh_live_preview()

    def build_active_dome(self) -> Optional[GeodesicDomeResult]:
        self._pull_ui_to_cfg()
        doc = _ensure_doc()

        def _work(cb):
            res = solve_geodesic_dome(self._cfg, progress_cb=lambda p, m: cb(int(0.4 * p), m))
            _, res2 = build_geodesic_dome_scene(
                doc,
                self._cfg,
                dome_res=res,
                study_name="GeodesicDomeStudy",
                recompute_doc=True,
                progress_cb=lambda p, m: cb(40 + int(0.6 * p), m),
            )
            return res2

        res = run_with_tensile_progress(
            "Build 3D Geodesic Dome",
            _work,
            parent=self,
            subtitle=f"{self._cfg.name} — Ø{self._cfg.diameter_m:.1f} m {self._cfg.frequency}V",
            auto_close=True,
            summary_fn=lambda r: r.diagnostics,
        )
        if res is not None:
            self._last_res = res
            self.polar_canvas.set_result(res)
            self._refresh_live_preview()
            _fit_view()
        return res

    def toggle_cutaway(self) -> None:
        self.chk_cutaway.setChecked(not self.chk_cutaway.isChecked())
        self.build_active_dome()

    def open_drawings_dialog(self, initial_tab: int = 1) -> Optional[GeodesicDrawingsDialog]:
        self._pull_ui_to_cfg()
        res = self._last_res or solve_geodesic_dome(self._cfg)
        dlg = GeodesicDrawingsDialog(res, parent=FreeCADGui.getMainWindow())
        dlg.select_tab(initial_tab)
        dlg.exec()
        return dlg

    def create_techdraw_sheets(self) -> None:
        self._pull_ui_to_cfg()
        res = self._last_res or solve_geodesic_dome(self._cfg)
        doc = _ensure_doc()
        pages = create_geodesic_techdraw_sheets(doc, res)
        if pages:
            QtWidgets.QMessageBox.information(
                self,
                "TechDraw Sheets Created",
                f"Added {len(pages)} Geodesic Dome TechDraw pages to '{doc.Name}'.",
            )

    def export_drawings_package(self) -> None:
        self._pull_ui_to_cfg()
        res = self._last_res or solve_geodesic_dome(self._cfg)
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "Select Folder for Geodesic Dome Engineering Package",
            os.path.expanduser("~"),
        )
        if not out_dir:
            return
        paths = export_dome_drawings_package(res, out_dir)
        QtWidgets.QMessageBox.information(
            self,
            "Geodesic Dome Package Exported",
            f"Exported 4 SVGs, HTML Book, 1:1 CNC DXF & CSV Cut-List to:\n{out_dir}\n\n"
            f"Main HTML: {os.path.basename(paths['html'])}",
        )


def show_geodesic_designer_dock(sync_doc: bool = True) -> GeodesicDomeDesignerDock:
    global _GEODOME_DOCK
    mw = FreeCADGui.getMainWindow()
    if _GEODOME_DOCK is None:
        _GEODOME_DOCK = GeodesicDomeDesignerDock(mw)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _GEODOME_DOCK)
    _GEODOME_DOCK.show()
    _GEODOME_DOCK.raise_()
    if sync_doc:
        _GEODOME_DOCK.sync_from_active_document()
    return _GEODOME_DOCK


def hide_geodesic_designer_dock() -> None:
    global _GEODOME_DOCK
    if _GEODOME_DOCK is not None:
        _GEODOME_DOCK.hide()
