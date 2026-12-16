# SPDX-License-Identifier: LGPL-2.1-or-later

"""Native Docked Freeform & RHI Stretch Tent Studio (QDockWidget) + 2-Page CMT Viewer.

Replaces popup-centric stretch tent creation with a fast, FreeCAD-integrated docked studio
supporting palette drag-and-drop (and 1-click placement) onto an interactive 2D CMT plan canvas,
Freeform/RHI fabric & colour selection, custom-fit polygons, Keder rails, modular Clear PVC / V3
doorway sidewalls, multi-tent Keder Gutter V3 coupling, and 2-page 1500 mm roll-strip CMT sheets.
"""

from __future__ import annotations

import html as _html
import json
import math
import os
from typing import Dict, List, Optional, Tuple

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import get_active_tensile_study
from tensile_core.cmt_sheet import (
    CmtSheetSpec,
    build_cmt_page1_svg,
    build_cmt_page2_svg,
    compute_cmt_specification,
    export_cmt_drawing_svg_and_html,
)
from tensile_core.stretch_tent import (
    STRETCH_FABRIC_COLORS,
    STRETCH_FABRIC_GRADES,
    STRETCH_LUG_COLORS,
    STRETCH_PRESETS,
    STRETCH_PRESET_CATEGORIES,
    STRETCH_RIGGING_STYLES,
    StretchFormFindingResult,
    StretchPoleSpec,
    StretchTentConfig,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    reset_stretch_rigging_overrides,
    resolve_stretch_fabric_color,
    solve_stretch_form_finding,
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


_STRETCH_DOCK: Optional["StretchTentDesignerDock"] = None
_MIME_STRETCH_ITEM = "application/x-freecad-stretch-item"


def _ensure_doc():
    doc = FreeCAD.ActiveDocument
    if doc is None:
        doc = FreeCAD.newDocument("StretchTentProject")
    return doc


def _fit_view():
    try:
        view = FreeCADGui.ActiveDocument.ActiveView
        if view:
            view.viewIsometric()
            view.fitAll()
    except Exception:
        pass


def _is_stretch_study(study) -> bool:
    if study is None:
        return False
    ptype = str(getattr(study, "TensileStudyType", "") or "")
    return ptype.startswith("stretch_") or bool(getattr(study, "StretchConfigJSON", ""))


def _load_active_stretch_config() -> Optional[StretchTentConfig]:
    study = get_active_tensile_study()
    if not _is_stretch_study(study):
        return None
    raw = str(getattr(study, "StretchConfigJSON", "") or "")
    if not raw:
        return None
    try:
        return StretchTentConfig.from_dict(json.loads(raw))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Draggable Rigging & Canopy Palette Tiles
# ---------------------------------------------------------------------------

class _DraggablePaletteButton(QtWidgets.QPushButton):
    """Compact palette tile supporting both drag-and-drop onto the 2D CMT canvas and 1-click apply."""

    def __init__(self, item_key: str, title: str, badge: str, tooltip: str, parent=None):
        super().__init__(f"{badge}  {title}", parent)
        self._item_key = item_key
        self._drag_start_pos: Optional[QtCore.QPoint] = None
        self.setToolTip(tooltip)
        self.setCursor(QtCore.Qt.OpenHandCursor)
        self.setMinimumHeight(26)
        self.setStyleSheet(
            "QPushButton { text-align:left; padding:3px 7px; border-radius:4px; "
            "background:#1e293b; color:#e2e8f0; border:1px solid #334155; font-size:11px; }"
            "QPushButton:hover { background:#334155; border:1px solid #38bdf8; }"
        )

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self._drag_start_pos = event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (
            (event.buttons() & QtCore.Qt.LeftButton)
            and self._drag_start_pos is not None
            and (event.pos() - self._drag_start_pos).manhattanLength() >= QtWidgets.QApplication.startDragDistance()
        ):
            drag = QtGui.QDrag(self)
            mime = QtCore.QMimeData()
            mime.setData(_MIME_STRETCH_ITEM, self._item_key.encode("utf-8"))
            mime.setText(self._item_key)
            drag.setMimeData(mime)
            drag.exec_(QtCore.Qt.CopyAction)
            self._drag_start_pos = None
            return
        super().mouseMoveEvent(event)


# ---------------------------------------------------------------------------
# Embedded Interactive 2D CMT Plan & Roll-Strip Drop Canvas
# ---------------------------------------------------------------------------

class _CmtDropPlanCanvas(QtWidgets.QWidget):
    """Interactive 2D top-down plan + optional 1500 mm roll-strip overlay with drop targets."""

    itemDropped = QtCore.Signal(str, float, float, str)  # (item_key, x_m, y_m, nearest_edge)
    poleMoved = QtCore.Signal(str, float, float)  # (pole_id, x_m, y_m)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMinimumHeight(210)
        self.setMaximumHeight(245)
        self._config: Optional[StretchTentConfig] = None
        self._cmt: Optional[CmtSheetSpec] = None
        self._show_strips = False
        self._hover_xy_m: Optional[Tuple[float, float]] = None
        self._hover_edge: str = ""
        self._dragging_pole_id: Optional[str] = None
        self.setToolTip(
            "<b>Interactive 2D CMT Plan && Drop Canvas</b><br>"
            "Drag rigging tiles (Center Poles, Keder Rails, Sidewalls, Storm Belts, Connect 2nd Tent) "
            "directly onto interior points or perimeter edges.<br>"
            "You can also click and drag any existing <b>King (K)</b> or <b>Queen (Q)</b> center pole in 2D."
        )

    def set_data(self, config: Optional[StretchTentConfig], cmt: Optional[CmtSheetSpec], show_strips: bool = False):
        self._config = config
        self._cmt = cmt
        self._show_strips = bool(show_strips)
        self.update()

    def _compute_transform(self) -> Tuple[float, float, float, float, float]:
        w_px = max(120.0, float(self.width()))
        h_px = max(120.0, float(self.height()))
        if self._cmt is not None and self._cmt.polygon_pts_m:
            xs = [p[0] for p in self._cmt.polygon_pts_m]
            ys = [p[1] for p in self._cmt.polygon_pts_m]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
        elif self._config is not None:
            hw = 0.5 * float(self._config.width_m)
            hl = 0.5 * float(self._config.length_m)
            min_x, max_x, min_y, max_y = -hw, hw, -hl, hl
        else:
            min_x, max_x, min_y, max_y = -7.5, 7.5, -5.25, 5.25
        span_x = max(2.0, max_x - min_x)
        span_y = max(2.0, max_y - min_y)
        pad = 26.0
        scale = min((w_px - 2.0 * pad) / span_x, (h_px - 2.0 * pad) / span_y)
        cx_m = 0.5 * (min_x + max_x)
        cy_m = 0.5 * (min_y + max_y)
        return w_px * 0.5, h_px * 0.5, scale, cx_m, cy_m

    def _to_px(self, xm: float, ym: float) -> QtCore.QPointF:
        cx_p, cy_p, sc, cx_m, cy_m = self._compute_transform()
        return QtCore.QPointF(cx_p + (xm - cx_m) * sc, cy_p - (ym - cy_m) * sc)

    def _to_m(self, pt_px: QtCore.QPointF) -> Tuple[float, float]:
        cx_p, cy_p, sc, cx_m, cy_m = self._compute_transform()
        xm = cx_m + (float(pt_px.x()) - cx_p) / max(sc, 1e-6)
        ym = cy_m - (float(pt_px.y()) - cy_p) / max(sc, 1e-6)
        return xm, ym

    def _nearest_edge(self, xm: float, ym: float) -> str:
        if self._config is None:
            return "south"
        hw = max(0.5, 0.5 * float(self._config.width_m))
        hl = max(0.5, 0.5 * float(self._config.length_m))
        d_s = abs(ym + hl)
        d_n = abs(ym - hl)
        d_w = abs(xm + hw)
        d_e = abs(xm - hw)
        best = min((d_s, "south"), (d_n, "north"), (d_w, "west"), (d_e, "east"), key=lambda x: x[0])
        return best[1]

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(_MIME_STRETCH_ITEM) or event.mimeData().hasText():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        pos_f = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        xm, ym = self._to_m(pos_f)
        self._hover_xy_m = (xm, ym)
        self._hover_edge = self._nearest_edge(xm, ym)
        self.update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._hover_xy_m = None
        self._hover_edge = ""
        self.update()

    def dropEvent(self, event):
        pos_f = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        xm, ym = self._to_m(pos_f)
        edge = self._nearest_edge(xm, ym)
        if event.mimeData().hasFormat(_MIME_STRETCH_ITEM):
            key = bytes(event.mimeData().data(_MIME_STRETCH_ITEM)).decode("utf-8", errors="replace")
        else:
            key = str(event.mimeData().text() or "")
        self._hover_xy_m = None
        self._hover_edge = ""
        self.update()
        if key:
            self.itemDropped.emit(key, float(xm), float(ym), edge)
            event.acceptProposedAction()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self._config is not None:
            pos_f = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
            for p in self._config.poles:
                pp = self._to_px(p.x_m, p.y_m)
                if math.hypot(pp.x() - pos_f.x(), pp.y() - pos_f.y()) <= 11.0:
                    self._dragging_pole_id = p.pole_id
                    self.setCursor(QtCore.Qt.ClosedHandCursor)
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging_pole_id and self._config is not None:
            pos_f = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
            xm, ym = self._to_m(pos_f)
            for p in self._config.poles:
                if p.pole_id == self._dragging_pole_id:
                    p.x_m = round(max(-0.45 * self._config.width_m, min(0.45 * self._config.width_m, xm)), 2)
                    p.y_m = round(max(-0.45 * self._config.length_m, min(0.45 * self._config.length_m, ym)), 2)
                    break
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging_pole_id and self._config is not None:
            pid = self._dragging_pole_id
            self._dragging_pole_id = None
            self.setCursor(QtCore.Qt.ArrowCursor)
            for p in self._config.poles:
                if p.pole_id == pid:
                    self.poleMoved.emit(pid, float(p.x_m), float(p.y_m))
                    break
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QtGui.QColor("#0f172a"))

        # Subtle reference grid
        painter.setPen(QtGui.QPen(QtGui.QColor("#1e293b"), 1))
        for gx in range(0, self.width(), 24):
            painter.drawLine(gx, 0, gx, self.height())
        for gy in range(0, self.height(), 24):
            painter.drawLine(0, gy, self.width(), gy)

        if self._config is None or self._cmt is None:
            painter.setPen(QtGui.QColor("#94a3b8"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Select or Drop Preset to Start")
            return

        # Optional 1500 mm CMT roll-strip bands
        if self._show_strips and self._cmt.strips:
            ys = [p[1] for p in self._cmt.polygon_pts_m]
            y_lo, y_hi = min(ys) - 0.2, max(ys) + 0.2
            p_top = self._to_px(0.0, y_hi).y()
            p_bot = self._to_px(0.0, y_lo).y()
            for st in self._cmt.strips:
                x0_px = self._to_px(st.x_left_mm / 1000.0, 0.0).x()
                x1_px = self._to_px(st.x_right_mm / 1000.0, 0.0).x()
                col = QtGui.QColor(56, 189, 248, 36 if st.strip_index % 2 else 20)
                painter.fillRect(QtCore.QRectF(x0_px, p_top, max(2.0, x1_px - x0_px), max(4.0, p_bot - p_top)), col)
                painter.setPen(QtGui.QPen(QtGui.QColor("#0284c7"), 1, QtCore.Qt.DashLine))
                painter.drawLine(QtCore.QPointF(x0_px, p_top), QtCore.QPointF(x0_px, p_bot))

        # Canopy polygon fill in active fabric tint
        _, rgb = resolve_stretch_fabric_color(self._config.fabric_color)
        fill_col = QtGui.QColor(int(rgb[0] * 255), int(rgb[1] * 255), int(rgb[2] * 255), 115)
        qpoly = QtGui.QPolygonF([self._to_px(p[0], p[1]) for p in self._cmt.polygon_pts_m])
        painter.setBrush(QtGui.QBrush(fill_col))
        painter.setPen(QtGui.QPen(QtGui.QColor("#cbd5e1"), 1.6))
        painter.drawPolygon(qpoly)

        # Edge highlights: Keder rail (blue), Sidewall (emerald), Coupled unit (amber), Hover highlight (cyan)
        keder_set = {str(k).lower() for k in (self._config.keder_edges or [])}
        coupled_sides = {str(c.get("side", "")).lower() for c in (self._config.coupled_tents or [])}
        for edge in self._cmt.edges:
            elbl = edge.label.lower()
            ep0 = self._to_px(edge.p0_xy_m[0], edge.p0_xy_m[1])
            ep1 = self._to_px(edge.p1_xy_m[0], edge.p1_xy_m[1])
            if elbl in keder_set or "all" in keder_set:
                painter.setPen(QtGui.QPen(QtGui.QColor("#3b82f6"), 3.2))
                painter.drawLine(ep0, ep1)
            if elbl in coupled_sides:
                painter.setPen(QtGui.QPen(QtGui.QColor("#f59e0b"), 3.4))
                painter.drawLine(ep0, ep1)
            elif self._config.side_modes.get(elbl) == "sidewall":
                painter.setPen(QtGui.QPen(QtGui.QColor("#10b981"), 2.8))
                painter.drawLine(ep0, ep1)
            if self._hover_edge and elbl == self._hover_edge:
                painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 3.5))
                painter.drawLine(ep0, ep1)

        # Center poles (King = red/amber Alu mushroom, Queen = orange)
        painter.setFont(QtGui.QFont("Arial", 8, QtGui.QFont.Bold))
        for p in self._config.poles:
            pp = self._to_px(p.x_m, p.y_m)
            is_king = p.role == "king"
            r = 6.5 if is_king else 4.8
            painter.setBrush(QtGui.QBrush(QtGui.QColor("#f97316" if is_king else "#fbbf24")))
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.3))
            painter.drawEllipse(pp, r, r)
            painter.setPen(QtGui.QColor("#f8fafc"))
            painter.drawText(QtCore.QPointF(pp.x() + 7, pp.y() + 3), f"{p.pole_id}")

        # Active drop preview crosshair
        if self._hover_xy_m is not None:
            hp = self._to_px(*self._hover_xy_m)
            painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 1.5, QtCore.Qt.DashLine))
            painter.drawEllipse(hp, 9, 9)

        # Compact bottom-left telemetry legend
        painter.setFont(QtGui.QFont("Arial", 8))
        painter.setPen(QtGui.QColor("#94a3b8"))
        painter.drawText(
            6,
            self.height() - 6,
            f"{self._config.width_m:.1f}×{self._config.length_m:.1f}m | {len(self._config.poles)} poles | Drop items or drag poles",
        )


# ---------------------------------------------------------------------------
# Custom-Fit Polygon Editor Dialog
# ---------------------------------------------------------------------------

class _CustomFitPolygonDialog(QtWidgets.QDialog):
    """Quick editor for trapezoidal / 5-pt pentagon / multi-corner custom-fit footprints & Keder edges."""

    def __init__(self, config: StretchTentConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom-Fit Polygon & Keder Edge Finishes")
        self.resize(440, 380)
        self._config = config
        self._build_ui()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(
            QtWidgets.QLabel(
                "<b>Enter Corner Coordinates (X, Y in meters)</b> — clockwise or CCW around canopy center.<br>"
                "<span style='color:#94a3b8'>Example: Žižkov 27×30.8m trapezoid or 5-point pentagon; leave empty for standard rectangle.</span>"
            )
        )
        self._text = QtWidgets.QPlainTextEdit()
        pts = self._config.custom_polygon_pts_m or [
            (-0.5 * self._config.width_m, -0.5 * self._config.length_m),
            (0.5 * self._config.width_m, -0.5 * self._config.length_m),
            (0.5 * self._config.width_m, 0.5 * self._config.length_m),
            (-0.5 * self._config.width_m, 0.5 * self._config.length_m),
        ]
        self._text.setPlainText("\n".join(f"{p[0]:.3f}, {p[1]:.3f}" for p in pts))
        lay.addWidget(self._text, 1)

        k_row = QtWidgets.QHBoxLayout()
        k_row.addWidget(QtWidgets.QLabel("30×6 mm Black Keder Edges:"))
        self._k_checks: Dict[str, QtWidgets.QCheckBox] = {}
        k_set = {e.lower() for e in (self._config.keder_edges or [])}
        for ename in ("north", "south", "east", "west"):
            cb = QtWidgets.QCheckBox(ename.title())
            cb.setChecked(ename in k_set or "all" in k_set)
            cb.setToolTip(f"Attach continuous 30×6 mm welded Black Keder Rail (LC116000) along {ename} wall edge.")
            k_row.addWidget(cb)
            self._k_checks[ename] = cb
        lay.addLayout(k_row)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def apply_to_config(self) -> Tuple[List[Tuple[float, float]], List[str]]:
        pts: List[Tuple[float, float]] = []
        for line in self._text.toPlainText().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.replace(";", ",").split(",")
            if len(parts) >= 2:
                try:
                    pts.append((float(parts[0].strip()), float(parts[1].strip())))
                except ValueError:
                    pass
        keder = [e for e, cb in self._k_checks.items() if cb.isChecked()]
        return pts, keder


# ---------------------------------------------------------------------------
# 2-Page Freeform CMT Sheet Preview & Export Dialog
# ---------------------------------------------------------------------------

class CmtSheetPreviewDialog(QtWidgets.QDialog):
    """2-Page Freeform CMT Engineering Drawing, 1500 mm Roll-Strip Table & Hardware Schedule."""

    def __init__(self, config: StretchTentConfig, result: Optional[StretchFormFindingResult] = None, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("Freeform CMT 2-Page Engineering & 1500 mm Roll-Strip Sheet")
        self.resize(960, 720)
        self._config = config
        self._cmt = compute_cmt_specification(config, result)
        self._build_ui()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        hdr = QtWidgets.QLabel(
            f"<b>{_html.escape(self._cmt.title)}</b> — "
            f"Actual: <b>{self._cmt.actual_size_m2:.2f} m²</b> | "
            f"Used (1500 mm Roll): <b>{self._cmt.used_fabric_m2:.2f} m²</b> "
            f"({len(self._cmt.strips)} strips, nest allowance {self._cmt.waste_pct:.1f}%)"
        )
        hdr.setWordWrap(True)
        lay.addWidget(hdr)

        tabs = QtWidgets.QTabWidget()

        # Page 1: Footprint plan SVG + SKU Table
        p1 = QtWidgets.QWidget()
        p1_l = QtWidgets.QVBoxLayout(p1)
        svg1_str = build_cmt_page1_svg(self._cmt)
        if _HAS_SVG_WIDGET:
            svg_w1 = QtSvgWidgets.QSvgWidget()
            svg_w1.load(bytearray(svg1_str, "utf-8"))
            svg_w1.setMinimumHeight(330)
            p1_l.addWidget(svg_w1, 3)
        else:
            lbl1 = QtWidgets.QLabel(f"Page 1 Perimeter: {self._cmt.perimeter_mm:.0f} mm")
            p1_l.addWidget(lbl1)

        sku_tbl = QtWidgets.QTableWidget(len(self._cmt.sku_rows), 5)
        sku_tbl.setHorizontalHeaderLabels(["SKU", "Hardware Component", "Category", "Qty", "Unit"])
        for row_i, row in enumerate(self._cmt.sku_rows):
            sku_tbl.setItem(row_i, 0, QtWidgets.QTableWidgetItem(row.sku))
            sku_tbl.setItem(row_i, 1, QtWidgets.QTableWidgetItem(row.description))
            sku_tbl.setItem(row_i, 2, QtWidgets.QTableWidgetItem(row.category))
            sku_tbl.setItem(row_i, 3, QtWidgets.QTableWidgetItem(str(row.qty)))
            sku_tbl.setItem(row_i, 4, QtWidgets.QTableWidgetItem(row.unit))
        sku_tbl.horizontalHeader().setStretchLastSection(True)
        sku_tbl.resizeColumnsToContents()
        p1_l.addWidget(sku_tbl, 2)
        tabs.addTab(p1, "Page 1: Dimensions && SKU BOM")

        # Page 2: 1500 mm Roll Strips SVG + Cut Length Table
        p2 = QtWidgets.QWidget()
        p2_l = QtWidgets.QVBoxLayout(p2)
        svg2_str = build_cmt_page2_svg(self._cmt)
        if _HAS_SVG_WIDGET:
            svg_w2 = QtSvgWidgets.QSvgWidget()
            svg_w2.load(bytearray(svg2_str, "utf-8"))
            svg_w2.setMinimumHeight(330)
            p2_l.addWidget(svg_w2, 3)

        strip_tbl = QtWidgets.QTableWidget(len(self._cmt.strips), 5)
        strip_tbl.setHorizontalHeaderLabels(["Strip", "Roll Width", "Cut Length (mm)", "Actual (m²)", "Used Roll (m²)"])
        for row_i, st in enumerate(self._cmt.strips):
            strip_tbl.setItem(row_i, 0, QtWidgets.QTableWidgetItem(st.strip_label))
            strip_tbl.setItem(row_i, 1, QtWidgets.QTableWidgetItem(f"{st.strip_width_mm:.0f} mm"))
            strip_tbl.setItem(row_i, 2, QtWidgets.QTableWidgetItem(f"{st.cut_length_mm:.0f} mm"))
            strip_tbl.setItem(row_i, 3, QtWidgets.QTableWidgetItem(f"{st.actual_area_m2:.2f}"))
            strip_tbl.setItem(row_i, 4, QtWidgets.QTableWidgetItem(f"{st.used_area_m2:.2f} ({st.utilization_pct:.0f}%)"))
        strip_tbl.horizontalHeader().setStretchLastSection(True)
        strip_tbl.resizeColumnsToContents()
        p2_l.addWidget(strip_tbl, 2)
        tabs.addTab(p2, "Page 2: 1500 mm Roll Strips")

        lay.addWidget(tabs, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_exp = QtWidgets.QPushButton("Export 2-Page SVG && Printable HTML...")
        btn_exp.setToolTip("Export both vector CMT pages (.svg) and a printable 2-page CMT dossier (.html).")
        btn_exp.clicked.connect(self._on_export)
        btn_row.addWidget(btn_exp)
        btn_row.addStretch(1)
        btn_close = QtWidgets.QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

    def _on_export(self):
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select Output Folder for 2-Page CMT Sheet", os.path.expanduser("~")
        )
        if not out_dir:
            return
        svg_p, html_p = export_cmt_drawing_svg_and_html(self._cmt, out_dir)
        QtWidgets.QMessageBox.information(
            self,
            "CMT Sheet Exported",
            f"Saved 2-Page Freeform CMT files:\n• {svg_p}\n• {html_p}",
        )


# ---------------------------------------------------------------------------
# Main Native Docked Stretch Tent Studio
# ---------------------------------------------------------------------------

class StretchTentDesignerDock(QtWidgets.QDockWidget):
    """Native FreeCAD docked designer for Freeform / RHI Stretch Tents with Drag-and-Drop."""

    def __init__(self, parent=None):
        super().__init__("Stretch Tent Studio (Freeform && RHI)", parent or FreeCADGui.getMainWindow())
        self.setObjectName("StretchTentDesignerDock")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(385)
        self._config: StretchTentConfig = create_stretch_preset_config("modular_medium_10_5x15", apply_preset_defaults=True)
        self._result: Optional[StretchFormFindingResult] = None
        self._updating_ui = False
        self._build_ui()
        self.refresh_from_document()

    def _build_ui(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        container = QtWidgets.QWidget()
        root = QtWidgets.QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Header banner + quick WB switcher
        top_bar = QtWidgets.QHBoxLayout()
        self._hdr_lbl = QtWidgets.QLabel("<b>Freeform Stretch Designer</b>")
        self._hdr_lbl.setStyleSheet("color:#38bdf8;font-size:12px;")
        top_bar.addWidget(self._hdr_lbl, 1)
        btn_mem = QtWidgets.QPushButton("Membrane WB →")
        btn_mem.setToolTip(
            "Switch cleanly to Architectural Membrane Workbench (Formfinder && K3-Tent Hall/Pagoda/Arcum)."
        )
        btn_mem.setMaximumHeight(24)
        btn_mem.clicked.connect(self._switch_to_membrane_wb)
        top_bar.addWidget(btn_mem)
        root.addLayout(top_bar)

        def _compact_combo(cb: QtWidgets.QComboBox) -> QtWidgets.QComboBox:
            cb.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(10)
            return cb

        # 1. Preset Browser & Fabric Spec
        grp_pre = QtWidgets.QGroupBox("Preset Library && Freeform / RHI Finish")
        g_pre = QtWidgets.QFormLayout(grp_pre)
        g_pre.setContentsMargins(6, 6, 6, 6)
        g_pre.setSpacing(4)

        self._cat_combo = _compact_combo(QtWidgets.QComboBox())
        self._cat_combo.setToolTip("Filter tent catalogue by category (Custom Fit, F-Series Festival, Modular, Border Insets, Coupled).")
        self._cat_combo.addItem("All Stretch Presets (35 Models)", "all")
        for cid, clbl in STRETCH_PRESET_CATEGORIES.items():
            self._cat_combo.addItem(clbl, cid)
        self._cat_combo.currentIndexChanged.connect(self._on_category_changed)
        g_pre.addRow("Category:", self._cat_combo)

        self._preset_combo = _compact_combo(QtWidgets.QComboBox())
        self._preset_combo.setToolTip("Select any official Freeform, RHI SF50, Žižkov Custom Fit, SketchUp Catenary, F-Series, or Drifter model.")
        self._preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        g_pre.addRow("Model:", self._preset_combo)

        self._style_combo = _compact_combo(QtWidgets.QComboBox())
        self._style_combo.setToolTip("Select rigging edge style (Corners Down, Flying Canopy, 1 Side Down, Arch Entrances, Enclosed Sidewalls).")
        for sid, (slbl, _smap) in STRETCH_RIGGING_STYLES.items():
            self._style_combo.addItem(slbl, sid)
        self._style_combo.currentIndexChanged.connect(self._on_style_or_finish_changed)
        g_pre.addRow("Rigging:", self._style_combo)

        row_mat = QtWidgets.QHBoxLayout()
        self._grade_combo = _compact_combo(QtWidgets.QComboBox())
        self._grade_combo.setToolTip("Fabric specification & flame-retardancy grade (FreeformFlex V3 720g, M2Pro 730g, RHI SF50 710g, Light 560g).")
        for gid, (glbl, _fid, _gsm) in STRETCH_FABRIC_GRADES.items():
            self._grade_combo.addItem(glbl.split("(")[0].strip(), gid)
        self._grade_combo.currentIndexChanged.connect(self._on_style_or_finish_changed)
        row_mat.addWidget(self._grade_combo, 3)

        self._col_combo = _compact_combo(QtWidgets.QComboBox())
        self._col_combo.setToolTip("Select official canopy fabric colour (Chino, Platinum, White TR, Taupe, Black, etc.).")
        for cid, (clbl, _rgb) in STRETCH_FABRIC_COLORS.items():
            self._col_combo.addItem(clbl, cid)
        self._col_combo.currentIndexChanged.connect(self._on_style_or_finish_changed)
        row_mat.addWidget(self._col_combo, 2)
        g_pre.addRow("Fabric:", row_mat)

        row_lug = QtWidgets.QHBoxLayout()
        self._lug_combo = _compact_combo(QtWidgets.QComboBox())
        self._lug_combo.setToolTip("Perimeter 500 mm twisted lug & patch colour (LB115580 Black, LB115610 Grey, Chino, Taupe, White).")
        for lid, llbl in STRETCH_LUG_COLORS.items():
            self._lug_combo.addItem(llbl, lid)
        self._lug_combo.currentIndexChanged.connect(self._on_style_or_finish_changed)
        row_lug.addWidget(self._lug_combo, 1)

        btn_build = QtWidgets.QPushButton("Rebuild 3D")
        btn_build.setToolTip("Solve knitted 4-way DR equilibrium and regenerate pure parametric CAD + full 3D Freeform hardware.")
        btn_build.setStyleSheet("QPushButton{background:#0284c7;color:white;font-weight:bold;padding:4px 9px;border-radius:4px;}")
        btn_build.clicked.connect(self._rebuild_3d_tent)
        row_lug.addWidget(btn_build)
        g_pre.addRow("Lugs:", row_lug)
        root.addWidget(grp_pre)

        # 2. Drag-and-Drop Rigging & Multi-Tent Palette + Embedded 2D CMT Plan Canvas
        grp_dnd = QtWidgets.QGroupBox("Drag && Drop Kit onto 2D Plan")
        v_dnd = QtWidgets.QVBoxLayout(grp_dnd)
        v_dnd.setContentsMargins(6, 6, 6, 6)
        v_dnd.setSpacing(4)

        palette_items = [
            ("king_pole", "King Pole (250mm)", "▲", "Drag onto interior of canvas (or click) to add a tall King push-up pole with FB110590 250 mm Alu Mushroom."),
            ("queen_pole", "Queen Pole (150mm)", "△", "Drag onto interior of canvas to add a secondary Queen pole for extra drainage pitch."),
            ("pole_top_76", "76mm / 250mm Cap", "◎", "Toggle center cap variant between 76 mm Rubber Cap (FB110580) and 250 mm Alu Dome (FB110590)."),
            ("vbridle", "Window V-Bridle", "▽", "Toggle Freeform 4FS00020 3-leg V-Bridles on 500 mm adjacent lugs to eliminate 720 g/m² border sag."),
            ("inset_rope", "Inset + 8mm Rope", "◠", "Enable scalloped edge inset arches + internal 8 mm boundary rope (LB115900) + M12 bow shackles."),
            ("storm_belt", "Storm Belt 6000daN", "━", "Add an over-canopy 33/40 m PES safety storm belt (FC110160) with twin-peg ground anchors."),
            ("keder_rail", "30×6 Keder Rail", "═", "Drag onto North/South/East/West edge of canvas to attach extruded Black Keder Wall Track (LC116000)."),
            ("sidewall_pvc", "Clear PVC Wall V3", "🪟", "Drag onto any edge to attach Clear PVC Drop-Down V3 window panels + 40 cm 'J' pegs."),
            ("sidewall_door", "V3 Wall + Door", "🚪", "Drag onto any edge to attach opaque V3 canopy sidewall with zippered roll-up entrance doorway."),
            ("connect_tent", "Connect 2nd Tent", "➕", "Drag onto East/West/North/South edge of canvas to couple an adjacent tent via Half-Pipe Joining Gutter V3."),
        ]

        grid_pal = QtWidgets.QGridLayout()
        grid_pal.setSpacing(3)
        for idx, (pkey, plbl, badge, tip) in enumerate(palette_items):
            btn_tile = _DraggablePaletteButton(pkey, plbl, badge, tip)
            btn_tile.clicked.connect(lambda _chk=False, k=pkey: self._apply_palette_action(k, 0.0, 0.0, "east"))
            grid_pal.addWidget(btn_tile, idx // 2, idx % 2)
        v_dnd.addLayout(grid_pal)

        self._canvas = _CmtDropPlanCanvas()
        self._canvas.itemDropped.connect(self._apply_palette_action)
        self._canvas.poleMoved.connect(self._on_canvas_pole_moved)
        v_dnd.addWidget(self._canvas)

        row_cv = QtWidgets.QHBoxLayout()
        self._chk_strips = QtWidgets.QCheckBox("1500 mm Strips")
        self._chk_strips.setToolTip("Overlay Freeform 1500 mm welded fabric roll strips on the 2D plan canvas.")
        self._chk_strips.toggled.connect(self._refresh_canvas_only)
        row_cv.addWidget(self._chk_strips)
        row_cv.addStretch(1)
        btn_reset = QtWidgets.QPushButton("Reset")
        btn_reset.setToolTip("Clear dragged poles, coupled tents, and perimeter overrides back to clean preset defaults.")
        btn_reset.clicked.connect(self._on_reset_edits)
        row_cv.addWidget(btn_reset)
        v_dnd.addLayout(row_cv)
        root.addWidget(grp_dnd)

        # 3. Live CMT & Engineering Telemetry
        self._cmt_lbl = QtWidgets.QLabel("Actual: — m² | Used (1500 mm): — m² | Lugs: —")
        self._cmt_lbl.setWordWrap(True)
        self._cmt_lbl.setStyleSheet(
            "background:#0f172a;color:#cbd5e1;padding:6px 8px;border-radius:4px;font-size:11px;border:1px solid #334155;"
        )
        root.addWidget(self._cmt_lbl)

        # 4. CAD, CMT Sheet, Engineering & Simulation Actions
        grp_act = QtWidgets.QGroupBox("CMT, Site Fit && Engineering")
        g_act = QtWidgets.QGridLayout(grp_act)
        g_act.setSpacing(4)

        actions = [
            ("2-Page CMT Sheet...", "Open Page 1 dimensions/BOM + Page 2 1500 mm roll-strip nesting & export SVG/HTML.", self._open_cmt_dialog),
            ("Custom Fit...", "Edit trapezoid/pentagon vertex coordinates (mm) and Keder rail edges.", self._open_custom_poly_dialog),
            ("Live 3D Drag", "Activate interactive 3D viewport draggers for poles, eave height & anchor pegs.", self._run_live_3d_drag),
            ("Fit Terrain...", "Load site terrain scan, calibrate CorelDraw scale, and auto-fit tent canopy.", self._open_terrain_fit),
            ("Wind && Snow (EU)", "Run EN 1991-1-4 normative wind && snow load calculator for ES / CZ / EU.", lambda: FreeCADGui.runCommand("Tensile_WindCalculator")),
            ("EN 13782 Book...", "Generate official EN 13782 multiview Tent Book engineering compliance report.", self._open_tent_book),
            ("Mesher → FEA/CFD", "Generate structural FEA / CFD wind-tunnel calculation mesh from smooth NURBS tent.", lambda: FreeCADGui.runCommand("Tensile_Mesher")),
            ("Analyzer Window", "Open full multi-tab Stretch Tent physics, knit-lockup && sun-shade window.", lambda: FreeCADGui.runCommand("Tensile_StretchWorkspace")),
        ]
        for idx, (albl, atip, handler) in enumerate(actions):
            b = QtWidgets.QPushButton(albl)
            b.setToolTip(atip)
            b.clicked.connect(handler)
            g_act.addWidget(b, idx // 2, idx % 2)
        root.addWidget(grp_act)

        root.addStretch(1)
        scroll.setWidget(container)
        self.setWidget(scroll)
        self._populate_presets("all")

    def _populate_presets(self, cat_filter: str):
        self._updating_ui = True
        try:
            cur_id = self._config.preset_id if self._config else "modular_medium_10_5x15"
            self._preset_combo.clear()
            for pid, pinfo in STRETCH_PRESETS.items():
                if cat_filter != "all" and str(pinfo.get("category", "")) != cat_filter:
                    continue
                self._preset_combo.addItem(str(pinfo.get("name", pid)), pid)
            idx = self._preset_combo.findData(cur_id)
            if idx >= 0:
                self._preset_combo.setCurrentIndex(idx)
        finally:
            self._updating_ui = False

    def _on_category_changed(self):
        if self._updating_ui:
            return
        self._populate_presets(str(self._cat_combo.currentData() or "all"))
        if self._preset_combo.count() > 0:
            self._on_preset_selected()

    def _on_preset_selected(self):
        if self._updating_ui:
            return
        pid = str(self._preset_combo.currentData() or "modular_medium_10_5x15")
        self._config = create_stretch_preset_config(pid, apply_preset_defaults=True)
        self._sync_controls_from_config()
        self._rebuild_3d_tent()

    def _on_style_or_finish_changed(self):
        if self._updating_ui:
            return
        style = str(self._style_combo.currentData() or "corners_down")
        self._config.rigging_style = style
        _, smodes = STRETCH_RIGGING_STYLES.get(style, STRETCH_RIGGING_STYLES["corners_down"])
        self._config.side_modes = dict(smodes)

        grade_id = str(self._grade_combo.currentData() or "v3_720")
        _glbl, fid, gsm = STRETCH_FABRIC_GRADES.get(grade_id, STRETCH_FABRIC_GRADES["v3_720"])
        self._config.fabric_grade = grade_id
        self._config.fabric_id = fid
        self._config.fabric_weight_g_m2 = gsm
        self._config.fabric_color = str(self._col_combo.currentData() or "chino_sand")
        self._config.lug_color = str(self._lug_combo.currentData() or "black")
        self._rebuild_3d_tent()

    def _sync_controls_from_config(self):
        self._updating_ui = True
        try:
            idx_p = self._preset_combo.findData(self._config.preset_id)
            if idx_p >= 0:
                self._preset_combo.setCurrentIndex(idx_p)
            idx_s = self._style_combo.findData(self._config.rigging_style)
            if idx_s >= 0:
                self._style_combo.setCurrentIndex(idx_s)
            idx_g = self._grade_combo.findData(getattr(self._config, "fabric_grade", "v3_720"))
            if idx_g >= 0:
                self._grade_combo.setCurrentIndex(idx_g)
            _, _rgb = resolve_stretch_fabric_color(self._config.fabric_color)
            idx_c = self._col_combo.findData(self._config.fabric_color)
            if idx_c < 0 and self._config.fabric_color == "chino":
                idx_c = self._col_combo.findData("chino_sand")
            if idx_c >= 0:
                self._col_combo.setCurrentIndex(idx_c)
            idx_l = self._lug_combo.findData(getattr(self._config, "lug_color", "black"))
            if idx_l >= 0:
                self._lug_combo.setCurrentIndex(idx_l)
        finally:
            self._updating_ui = False
        self._refresh_canvas_only()

    def _refresh_canvas_only(self):
        cmt = compute_cmt_specification(self._config, self._result)
        self._canvas.set_data(self._config, cmt, show_strips=self._chk_strips.isChecked())
        k_txt = f" | Keder: {','.join(self._config.keder_edges)}" if self._config.keder_edges else ""
        cp_txt = f" | Coupled: {len(self._config.coupled_tents)}× Gutter V3" if self._config.coupled_tents else ""
        self._cmt_lbl.setText(
            f"<b>Actual:</b> {cmt.actual_size_m2:.1f} m² | <b>Used (1500 mm):</b> {cmt.used_fabric_m2:.1f} m² "
            f"({len(cmt.strips)} strips) | <b>Poles:</b> {len(self._config.poles)}{k_txt}{cp_txt}"
        )

    def _apply_palette_action(self, item_key: str, x_m: float, y_m: float, edge: str):
        cfg = self._config
        if item_key in ("king_pole", "queen_pole"):
            role = "king" if item_key == "king_pole" else "queen"
            idx = sum(1 for p in cfg.poles if p.role == role) + 1
            h_def = max((p.height_m for p in cfg.poles if p.role == role), default=4.8 if role == "king" else 3.6)
            top = "alu_mushroom_250" if role == "king" else "rubber_dome_150"
            base = "universal_slider" if role == "king" else "rubber_foot"
            cx = round(max(-0.42 * cfg.width_m, min(0.42 * cfg.width_m, x_m)), 2)
            cy = round(max(-0.42 * cfg.length_m, min(0.42 * cfg.length_m, y_m)), 2)
            cfg.poles.append(StretchPoleSpec(f"{role[0].upper()}{idx}", role, cx, cy, h_def, top, base))
        elif item_key == "pole_top_76":
            cfg.pole_top_type = "alu_mushroom_250" if cfg.pole_top_type == "rubber_cap_76" else "rubber_cap_76"
        elif item_key == "vbridle":
            cfg.use_window_v_bridles = not bool(cfg.use_window_v_bridles)
        elif item_key == "inset_rope":
            cfg.catenary_boundary_rope = not bool(cfg.catenary_boundary_rope)
            if cfg.catenary_boundary_rope and cfg.border_inset_pct < 2.0:
                cfg.border_inset_pct = 7.5
        elif item_key == "storm_belt":
            cfg.include_storm_belts = True
            cur_sb = int(getattr(cfg, "storm_belt_count", 0) or 0)
            cfg.storm_belt_count = (cur_sb + 1) if cur_sb > 0 else (3 if cfg.width_m >= 12.0 else 2)
        elif item_key == "keder_rail":
            e = edge if edge in ("north", "south", "east", "west") else "north"
            if e in cfg.keder_edges:
                cfg.keder_edges.remove(e)
            else:
                cfg.keder_edges.append(e)
        elif item_key in ("sidewall_pvc", "sidewall_door"):
            e = edge if edge in ("north", "south", "east", "west") else "south"
            cfg.side_modes[e] = "sidewall"
            cfg.sidewall_style = "v3_canopy_door_1" if item_key == "sidewall_door" else "clear_pvc"
        elif item_key == "connect_tent":
            e = edge if edge in ("north", "south", "east", "west") else "east"
            cfg.coupled_tents.append({"preset_id": cfg.preset_id, "side": e})
        self._rebuild_3d_tent()

    def _on_canvas_pole_moved(self, _pole_id: str, _xm: float, _ym: float):
        self._rebuild_3d_tent()

    def _on_reset_edits(self):
        reset_stretch_rigging_overrides(self._config)
        self._config.coupled_tents = []
        self._config.keder_edges = []
        self._config = create_stretch_preset_config(self._config.preset_id, apply_preset_defaults=True)
        self._sync_controls_from_config()
        self._rebuild_3d_tent()

    def _rebuild_3d_tent(self):
        doc = _ensure_doc()

        def _work(progress_cb=None):
            return build_stretch_tent_scene(
                doc=doc,
                config=self._config,
                study_name="TensileStudy",
                pure_parametric=True,
                progress_cb=progress_cb,
            )

        out = run_with_tensile_progress(
            "Solving Freeform Stretch Tent",
            _work,
            initial_message=f"Solving knitted DR equilibrium for {self._config.preset_id}...",
            parent=self,
        )
        if out is not None:
            _study, self._result, _grp = out
            self._refresh_canvas_only()
            _fit_view()

    def refresh_from_document(self):
        cfg = _load_active_stretch_config()
        if cfg is not None:
            self._config = cfg
            self._sync_controls_from_config()
        else:
            self._refresh_canvas_only()

    def _open_cmt_dialog(self):
        dlg = CmtSheetPreviewDialog(self._config, self._result, parent=self)
        dlg.exec_()

    def _open_custom_poly_dialog(self):
        dlg = _CustomFitPolygonDialog(self._config, parent=self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            pts, keder = dlg.apply_to_config()
            if len(pts) >= 3:
                self._config.custom_polygon_pts_m = pts
                self._config.shape = "rect" if len(pts) == 4 else "polygon"
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                self._config.width_m = round(max(xs) - min(xs), 2)
                self._config.length_m = round(max(ys) - min(ys), 2)
            else:
                self._config.custom_polygon_pts_m = []
                self._config.shape = "rect"
            self._config.keder_edges = keder
            self._rebuild_3d_tent()

    def _run_live_3d_drag(self):
        try:
            from .stretch_live_dragger import start_stretch_live_rigging_session

            if get_active_tensile_study() is None or not _is_stretch_study(get_active_tensile_study()):
                self._rebuild_3d_tent()
            start_stretch_live_rigging_session()
        except Exception as exc:
            QtWidgets.QMessageBox.information(self, "Live 3D Drag", f"Open or solve a tent first: {exc}")

    def _open_terrain_fit(self):
        try:
            from .terrain_scan_ui import TerrainScanDialog

            dlg = TerrainScanDialog(self._config, parent=self)
            if dlg.exec_() == QtWidgets.QDialog.Accepted:
                self._config = dlg.result_config()
                self._sync_controls_from_config()
                self._rebuild_3d_tent()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Terrain Fit", f"Terrain dialog failed: {exc}")

    def _open_tent_book(self):
        from tensile_core.stretch_tentbook import generate_en13782_tentbook

        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Select Output Folder for EN 13782 Tent Book", os.path.expanduser("~")
        )
        if not out_dir:
            return
        if self._result is None:
            self._result = solve_stretch_form_finding(self._config)
        res_tb = generate_en13782_tentbook(self._config, self._result, out_dir)
        QtWidgets.QMessageBox.information(
            self,
            "EN 13782 Tent Book Generated",
            f"Saved official EN 13782 Tent Book dossier to:\n{res_tb.html_path}",
        )

    def _switch_to_membrane_wb(self):
        try:
            FreeCADGui.activateWorkbench("TensileWorkbench")
        except Exception:
            pass


def show_stretch_designer_dock(activate: bool = True) -> Optional[StretchTentDesignerDock]:
    global _STRETCH_DOCK
    mw = FreeCADGui.getMainWindow()
    if mw is None:
        return None
    if _STRETCH_DOCK is None:
        _STRETCH_DOCK = StretchTentDesignerDock(mw)
        mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _STRETCH_DOCK)
    _STRETCH_DOCK.refresh_from_document()
    if activate:
        _STRETCH_DOCK.show()
        _STRETCH_DOCK.raise_()
    return _STRETCH_DOCK


def hide_stretch_designer_dock() -> None:
    if _STRETCH_DOCK is not None:
        _STRETCH_DOCK.hide()


def refresh_stretch_designer_dock_if_open() -> None:
    if _STRETCH_DOCK is not None and _STRETCH_DOCK.isVisible():
        _STRETCH_DOCK.refresh_from_document()
