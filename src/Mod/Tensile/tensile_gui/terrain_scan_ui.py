# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   FreeCAD-modern Tensile Workbench - Scanned Terrain & CorelDRAW Scale  *
# ***************************************************************************
"""Interactive Scanned 3D Terrain Import & CorelDRAW-Style Calibration Dialog.

Supports loading OBJ, STL, PLY, XYZ/CSV/PTS, ESRI ASC DEM, or active FreeCAD
Mesh/Part objects, rescaling the entire terrain by entering the known real-world
size of any 2-point span (2D map click or 3D viewport pick) or by CorelDRAW-style
Object Size Box (W × L × Relief Z with proportional padlock), aligning the scan
under the tent footprint, and triggering Automatic Fit Tent to Terrain.
"""

from __future__ import annotations

import copy
import math
import os
from typing import List, Optional, Tuple

import FreeCAD
import FreeCADGui
import numpy as np
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.terrain_scan import (
    ScannedTerrainData,
    eval_scanned_z,
    eval_scanned_z_array,
    generate_sample_scanned_terrain,
    load_scanned_terrain_file,
    load_scanned_terrain_from_freecad_object,
    recenter_and_zero_terrain,
    rescale_terrain_by_factor,
    rescale_terrain_by_target_dimension,
    rescale_terrain_by_two_points,
)

from .progress_dialog import run_with_tensile_progress


def _dialog_qss() -> str:
    return """
        #TensileScannedTerrainDialog {
            background-color: #111827;
            color: #e5e7eb;
        }
        #TensileScannedTerrainDialog QGroupBox {
            border: 1px solid #334155;
            border-radius: 6px;
            margin-top: 12px;
            padding: 8px 8px 6px 8px;
            font-weight: 600;
            color: #93c5fd;
        }
        #TensileScannedTerrainDialog QGroupBox::title {
            subcontrol-origin: margin;
            subcontrol-position: top left;
            left: 8px;
            top: 0px;
            padding: 0 4px;
            background-color: #111827;
        }
        #TensileScannedTerrainDialog QLabel {
            color: #e2e8f0;
        }
        #TensileScannedTerrainDialog QPushButton {
            background-color: #1e293b;
            color: #f1f5f9;
            border: 1px solid #475569;
            border-radius: 4px;
            padding: 4px 9px;
        }
        #TensileScannedTerrainDialog QPushButton:hover {
            background-color: #334155;
            border-color: #60a5fa;
        }
        #TensileScannedTerrainDialog QPushButton:disabled {
            color: #64748b;
            background-color: #0f172a;
            border-color: #1e293b;
        }
        #TensileScannedTerrainDialog QDoubleSpinBox,
        #TensileScannedTerrainDialog QComboBox {
            background-color: #0f172a;
            color: #f8fafc;
            border: 1px solid #475569;
            border-radius: 4px;
            padding: 2px 5px;
        }
        #TensileScannedTerrainDialog QCheckBox {
            color: #e2e8f0;
        }
    """


def _hypsometric_rgb(t_norm: np.ndarray, shade: np.ndarray, contour_mask: np.ndarray) -> np.ndarray:
    """Map normalized elevation t in [0, 1] + directional hillshade into crisp topographic RGB uint8."""
    stops_t = np.array([0.0, 0.22, 0.48, 0.74, 1.0], dtype=np.float64)
    stops_r = np.array([34.0, 56.0, 118.0, 186.0, 226.0], dtype=np.float64)
    stops_g = np.array([76.0, 128.0, 158.0, 154.0, 208.0], dtype=np.float64)
    stops_b = np.array([108.0, 84.0, 74.0, 88.0, 178.0], dtype=np.float64)

    tc = np.clip(t_norm, 0.0, 1.0)
    r = np.interp(tc, stops_t, stops_r)
    g = np.interp(tc, stops_t, stops_g)
    b = np.interp(tc, stops_t, stops_b)

    # Blend subtle NW hillshade lighting (0.76 .. 1.15)
    sh = np.clip(shade, 0.72, 1.16)
    r = np.clip(r * sh, 0.0, 255.0)
    g = np.clip(g * sh, 0.0, 255.0)
    b = np.clip(b * sh, 0.0, 255.0)

    # Darken iso-elevation contour lines cleanly
    r = np.where(contour_mask, r * 0.42, r)
    g = np.where(contour_mask, g * 0.42, g)
    b = np.where(contour_mask, b * 0.42, b)

    rgb = np.stack([r, g, b], axis=-1).astype(np.uint8)
    return rgb


def _pick_nice_step(span: float, target_ticks: int = 8) -> float:
    if span <= 1.0e-6:
        return 1.0
    raw = span / max(1, target_ticks)
    mag = 10.0 ** math.floor(math.log10(raw))
    for mult in (1.0, 2.0, 2.5, 5.0, 10.0):
        if mag * mult >= raw:
            return mag * mult
    return mag * 10.0


# ---------------------------------------------------------------------------
# Interactive Top-Down Elevation Contour Map & 2-Point Calibration Canvas
# ---------------------------------------------------------------------------

class TerrainCalibrationCanvas(QtWidgets.QWidget):
    """Top-down hillshaded terrain contour map with CorelDRAW 2-point reference ruler & tent footprint overlay."""

    referencePointsChanged = QtCore.Signal()

    def __init__(self, tent_width_m: float = 10.5, tent_length_m: float = 15.0, parent=None):
        super().__init__(parent)
        self.setMinimumSize(460, 440)
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CrossCursor)

        self._scan: Optional[ScannedTerrainData] = None
        self._tent_w: float = max(2.0, float(tent_width_m))
        self._tent_l: float = max(2.0, float(tent_length_m))
        self._pole_xy: List[Tuple[float, float, str]] = []

        self.point_a: Optional[Tuple[float, float]] = None  # world meters (x, y)
        self.point_b: Optional[Tuple[float, float]] = None
        self._hover_xy: Optional[Tuple[float, float]] = None
        self._use_3d_dist: bool = False

        # Cached rendered map raster + world bounds (x0, x1, y0, y1)
        self._cached_img: Optional[QtGui.QImage] = None
        self._cached_bounds: Tuple[float, float, float, float] = (-20.0, 20.0, -20.0, 20.0)
        self._z_range: Tuple[float, float] = (0.0, 1.0)
        self._contour_step: float = 0.25

    def set_tent_context(self, width_m: float, length_m: float, poles: Optional[List[Tuple[float, float, str]]] = None):
        self._tent_w = max(2.0, float(width_m))
        self._tent_l = max(2.0, float(length_m))
        self._pole_xy = list(poles or [])
        self.rebuild_map_cache()
        self.update()

    def set_scan(self, scan: Optional[ScannedTerrainData], reset_points: bool = False):
        self._scan = scan
        if reset_points:
            self.point_a = None
            self.point_b = None
        self.rebuild_map_cache()
        self.update()
        if reset_points:
            self.referencePointsChanged.emit()

    def set_use_3d_distance(self, use_3d: bool):
        self._use_3d_dist = bool(use_3d)
        self.update()

    def set_reference_points(
        self,
        p1: Optional[Tuple[float, float]],
        p2: Optional[Tuple[float, float]],
    ):
        self.point_a = (float(p1[0]), float(p1[1])) if p1 is not None else None
        self.point_b = (float(p2[0]), float(p2[1])) if p2 is not None else None
        self.update()
        self.referencePointsChanged.emit()

    def clear_points(self):
        self.set_reference_points(None, None)

    def measured_distances(self) -> Tuple[Optional[float], Optional[float]]:
        """Return (dist_2d_m, dist_3d_m) between Point A and Point B, or (None, None)."""
        if self.point_a is None or self.point_b is None:
            return None, None
        dx = self.point_b[0] - self.point_a[0]
        dy = self.point_b[1] - self.point_a[1]
        d2 = math.hypot(dx, dy)
        if self._scan is not None:
            za = eval_scanned_z(self.point_a[0], self.point_a[1], self._scan)
            zb = eval_scanned_z(self.point_b[0], self.point_b[1], self._scan)
            d3 = math.sqrt(dx * dx + dy * dy + (zb - za) ** 2)
        else:
            d3 = d2
        return d2, d3

    def _compute_world_bounds(self) -> Tuple[float, float, float, float]:
        hx_t = 0.5 * self._tent_w + 2.5
        hy_t = 0.5 * self._tent_l + 2.5
        x0, x1 = -hx_t, hx_t
        y0, y1 = -hy_t, hy_t
        if self._scan is not None:
            sd = self._scan
            rad = math.radians(float(sd.yaw_deg))
            c, s = math.cos(rad), math.sin(rad)
            corners = [
                (sd.x_min_m, sd.y_min_m),
                (sd.x_max_m, sd.y_min_m),
                (sd.x_max_m, sd.y_max_m),
                (sd.x_min_m, sd.y_max_m),
            ]
            wx = [sd.offset_x_m + c * x - s * y for x, y in corners]
            wy = [sd.offset_y_m + s * x + c * y for x, y in corners]
            x0 = min(x0, min(wx))
            x1 = max(x1, max(wx))
            y0 = min(y0, min(wy))
            y1 = max(y1, max(wy))
        pad_x = max(1.0, 0.08 * (x1 - x0))
        pad_y = max(1.0, 0.08 * (y1 - y0))
        return x0 - pad_x, x1 + pad_x, y0 - pad_y, y1 + pad_y

    def rebuild_map_cache(self):
        self._cached_bounds = self._compute_world_bounds()
        if self._scan is None or not self._scan.z_grid:
            self._cached_img = None
            self._z_range = (0.0, 1.0)
            return

        x0, x1, y0, y1 = self._cached_bounds
        res_x, res_y = 320, 280
        xs = np.linspace(x0, x1, res_x)
        ys = np.linspace(y1, y0, res_y)  # row 0 = North (y1) for QImage top-to-bottom
        XX, YY = np.meshgrid(xs, ys)
        pts = np.column_stack([XX.ravel(), YY.ravel()])
        Z = eval_scanned_z_array(pts, self._scan).reshape((res_y, res_x))

        # Identify pixels strictly inside the scanned bounding box (so outside margin is darker slate)
        sd = self._scan
        dx_l = XX - float(sd.offset_x_m)
        dy_l = YY - float(sd.offset_y_m)
        if abs(sd.yaw_deg) > 1.0e-5:
            rad = math.radians(-float(sd.yaw_deg))
            c, s = math.cos(rad), math.sin(rad)
            lx = c * dx_l - s * dy_l
            ly = s * dx_l + c * dy_l
        else:
            lx, ly = dx_l, dy_l
        in_scan = (
            (lx >= sd.x_min_m)
            & (lx <= sd.x_max_m)
            & (ly >= sd.y_min_m)
            & (ly <= sd.y_max_m)
        )

        z_min = float(np.min(Z[in_scan])) if np.any(in_scan) else float(np.min(Z))
        z_max = float(np.max(Z[in_scan])) if np.any(in_scan) else float(np.max(Z))
        relief = max(1.0e-4, z_max - z_min)
        self._z_range = (z_min, z_max)

        # Directional hillshade (NW light)
        cell_x = max((x1 - x0) / max(1, res_x - 1), 1.0e-4)
        cell_y = max((y1 - y0) / max(1, res_y - 1), 1.0e-4)
        dz_dy, dz_dx = np.gradient(Z, -cell_y, cell_x)
        # Gentle vertical exaggeration for subtle slopes so terrain reads clearly
        exag = 1.6
        nx_v = -dz_dx * exag
        ny_v = -dz_dy * exag
        nz_v = np.ones_like(Z)
        inv_len = 1.0 / np.sqrt(nx_v * nx_v + ny_v * ny_v + nz_v * nz_v)
        # Sun from NW (-0.55, +0.55, +0.63)
        shade = 0.58 + 0.56 * ((-0.55 * nx_v + 0.55 * ny_v + 0.63 * nz_v) * inv_len)

        # Contour lines (~10-14 bands across relief)
        c_step = _pick_nice_step(relief, target_ticks=10)
        self._contour_step = c_step
        band = np.floor((Z - z_min) / max(c_step, 1.0e-5)).astype(np.int32)
        contour = np.zeros_like(in_scan, dtype=bool)
        contour[1:, :] |= band[1:, :] != band[:-1, :]
        contour[:, 1:] |= band[:, 1:] != band[:, :-1]
        contour &= in_scan

        t_norm = (Z - z_min) / relief
        rgb = _hypsometric_rgb(t_norm, shade, contour)

        # Dim out-of-scan margin softly so scan footprint boundary pops cleanly
        rgb = np.where(in_scan[:, :, None], rgb, (rgb.astype(np.float32) * 0.28 + np.array([15, 23, 42]) * 0.72).astype(np.uint8))
        rgb_c = np.ascontiguousarray(rgb)
        img = QtGui.QImage(rgb_c.data, res_x, res_y, res_x * 3, QtGui.QImage.Format_RGB888).copy()
        self._cached_img = img

    def _transform_params(self) -> Tuple[float, float, float, QtCore.QRectF]:
        x0, x1, y0, y1 = self._cached_bounds
        span_x = max(1.0e-3, x1 - x0)
        span_y = max(1.0e-3, y1 - y0)
        pad_l, pad_r, pad_t, pad_b = 14.0, 54.0, 14.0, 32.0
        avail_w = max(80.0, self.width() - pad_l - pad_r)
        avail_h = max(80.0, self.height() - pad_t - pad_b)
        sc = min(avail_w / span_x, avail_h / span_y)
        draw_w = span_x * sc
        draw_h = span_y * sc
        left = pad_l + 0.5 * (avail_w - draw_w)
        top = pad_t + 0.5 * (avail_h - draw_h)
        cx = left - x0 * sc
        cy = top + y1 * sc
        return sc, cx, cy, QtCore.QRectF(left, top, draw_w, draw_h)

    def _world_to_px(self, x_m: float, y_m: float) -> QtCore.QPointF:
        sc, cx, cy, _ = self._transform_params()
        return QtCore.QPointF(cx + x_m * sc, cy - y_m * sc)

    def _px_to_world(self, pos: QtCore.QPointF) -> Tuple[float, float]:
        sc, cx, cy, _ = self._transform_params()
        return (pos.x() - cx) / sc, (cy - pos.y()) / sc

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        self._hover_xy = self._px_to_world(pos)
        self.update()

    def leaveEvent(self, _event):
        self._hover_xy = None
        self.update()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.RightButton:
            self.clear_points()
            return
        if event.button() == QtCore.Qt.LeftButton:
            pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
            wx, wy = self._px_to_world(pos)
            if self.point_a is None or (self.point_a is not None and self.point_b is not None):
                self.point_a = (wx, wy)
                self.point_b = None
            else:
                self.point_b = (wx, wy)
            self.update()
            self.referencePointsChanged.emit()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.fillRect(self.rect(), QtGui.QColor("#0b1220"))

        sc, cx, cy, map_rect = self._transform_params()

        # 1. Blit hillshaded elevation contour raster
        if self._cached_img is not None:
            painter.drawImage(map_rect, self._cached_img)
        else:
            painter.fillRect(map_rect, QtGui.QColor("#131f33"))
            painter.setPen(QtGui.QColor("#94a3b8"))
            painter.drawText(
                map_rect,
                QtCore.Qt.AlignCenter,
                "No scanned terrain loaded yet.\nClick 'Load File (OBJ / STL / PLY / XYZ)' or a Demo Scan on the right.",
            )

        painter.setPen(QtGui.QPen(QtGui.QColor("#334155"), 1.2))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(map_rect)

        # 2. World metric coordinate grid overlay (light dashed lines)
        x0, x1, y0, y1 = self._cached_bounds
        g_step = _pick_nice_step(max(x1 - x0, y1 - y0), target_ticks=8)
        painter.save()
        painter.setClipRect(map_rect)
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 36), 1.0, QtCore.Qt.DotLine))
        kx = math.ceil(x0 / g_step) * g_step
        while kx <= x1:
            px = cx + kx * sc
            painter.drawLine(QtCore.QPointF(px, map_rect.top()), QtCore.QPointF(px, map_rect.bottom()))
            kx += g_step
        ky = math.ceil(y0 / g_step) * g_step
        while ky <= y1:
            py = cy - ky * sc
            painter.drawLine(QtCore.QPointF(map_rect.left(), py), QtCore.QPointF(map_rect.right(), py))
            ky += g_step

        # 3. Scanned terrain outer boundary frame (emerald outline)
        if self._scan is not None:
            sd = self._scan
            rad = math.radians(float(sd.yaw_deg))
            c, s = math.cos(rad), math.sin(rad)
            scan_corners = [
                (sd.x_min_m, sd.y_min_m),
                (sd.x_max_m, sd.y_min_m),
                (sd.x_max_m, sd.y_max_m),
                (sd.x_min_m, sd.y_max_m),
            ]
            poly_sc = QtGui.QPolygonF([
                self._world_to_px(sd.offset_x_m + c * x - s * y, sd.offset_y_m + s * x + c * y)
                for x, y in scan_corners
            ])
            painter.setPen(QtGui.QPen(QtGui.QColor("#34d399"), 1.6, QtCore.Qt.DashLine))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawPolygon(poly_sc)

        # 4. Overlaid Stretch Tent Footprint (centered at world 0,0) so scale vs tent is immediately obvious!
        t_tl = self._world_to_px(-0.5 * self._tent_w, 0.5 * self._tent_l)
        t_br = self._world_to_px(0.5 * self._tent_w, -0.5 * self._tent_l)
        tent_rect = QtCore.QRectF(t_tl, t_br)
        painter.setBrush(QtGui.QColor(56, 189, 248, 42))
        painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 2.0))
        painter.drawRect(tent_rect)

        font_sm = painter.font()
        font_sm.setPointSize(8)
        font_sm.setBold(True)
        painter.setFont(font_sm)
        painter.setPen(QtGui.QColor("#e0f2fe"))
        painter.drawText(
            QtCore.QRectF(tent_rect.left(), tent_rect.top() - 16, max(110.0, tent_rect.width()), 15),
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
            f"Tent {self._tent_w:.1f}×{self._tent_l:.1f} m",
        )
        for px_m, py_m, role in self._pole_xy:
            pt_p = self._world_to_px(px_m, py_m)
            painter.setBrush(QtGui.QColor("#fbbf24" if role == "king" else "#38bdf8"))
            painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.0))
            painter.drawEllipse(pt_p, 4.0 if role == "king" else 3.0, 4.0 if role == "king" else 3.0)

        # 5. CorelDRAW 2-Point Known-Size Ruler Overlay (Point A -> Point B)
        if self.point_a is not None:
            pa = self._world_to_px(self.point_a[0], self.point_a[1])
            pb = self._world_to_px(self.point_b[0], self.point_b[1]) if self.point_b is not None else (
                self._world_to_px(self._hover_xy[0], self._hover_xy[1]) if self._hover_xy is not None else None
            )
            if pb is not None:
                is_live = self.point_b is None
                pen_r = QtGui.QPen(
                    QtGui.QColor("#fbbf24" if not is_live else "#fde047"),
                    2.4 if not is_live else 1.5,
                    QtCore.Qt.SolidLine if not is_live else QtCore.Qt.DashLine,
                )
                painter.setPen(pen_r)
                painter.drawLine(pa, pb)

                # Centered measurement pill along A-B
                if self.point_b is not None:
                    d2, d3 = self.measured_distances()
                    d_show = d3 if self._use_3d_dist else d2
                    lbl = f"A–B: {d_show:.3f} m" + (" (3D)" if self._use_3d_dist else " (2D)")
                else:
                    dx = self._hover_xy[0] - self.point_a[0]
                    dy = self._hover_xy[1] - self.point_a[1]
                    lbl = f"Pick B... {math.hypot(dx, dy):.2f} m"
                mid = QtCore.QPointF(0.5 * (pa.x() + pb.x()), 0.5 * (pa.y() + pb.y()))
                pill = QtCore.QRectF(mid.x() - 62, mid.y() - 22, 124, 18)
                painter.setBrush(QtGui.QColor(15, 23, 42, 225))
                painter.setPen(QtGui.QPen(QtGui.QColor("#fbbf24"), 1.2))
                painter.drawRoundedRect(pill, 4, 4)
                painter.setPen(QtGui.QColor("#fef08a"))
                painter.drawText(pill, QtCore.Qt.AlignCenter, lbl)

            # Target crosshair for Point A
            self._draw_ref_marker(painter, pa, "A", QtGui.QColor("#f59e0b"))
            if self.point_b is not None:
                pb_exact = self._world_to_px(self.point_b[0], self.point_b[1])
                self._draw_ref_marker(painter, pb_exact, "B", QtGui.QColor("#22d3ee"))

        painter.restore()

        # 6. Elevation Color Legend Bar on right gutter
        bar_x = map_rect.right() + 10.0
        bar_w = 12.0
        bar_top = map_rect.top() + 20.0
        bar_h = max(80.0, map_rect.height() - 42.0)
        grad = QtGui.QLinearGradient(bar_x, bar_top + bar_h, bar_x, bar_top)
        grad.setColorAt(0.0, QtGui.QColor(34, 76, 108))
        grad.setColorAt(0.25, QtGui.QColor(56, 128, 84))
        grad.setColorAt(0.50, QtGui.QColor(118, 158, 74))
        grad.setColorAt(0.75, QtGui.QColor(186, 154, 88))
        grad.setColorAt(1.0, QtGui.QColor(226, 208, 178))
        painter.setBrush(grad)
        painter.setPen(QtGui.QPen(QtGui.QColor("#475569"), 1.0))
        painter.drawRect(QtCore.QRectF(bar_x, bar_top, bar_w, bar_h))

        f_leg = painter.font()
        f_leg.setPointSize(7)
        f_leg.setBold(False)
        painter.setFont(f_leg)
        painter.setPen(QtGui.QColor("#cbd5e1"))
        z_lo, z_hi = self._z_range
        painter.drawText(QtCore.QRectF(bar_x - 4, bar_top - 15, 48, 13), QtCore.Qt.AlignLeft, f"{z_hi:+.1f}m")
        painter.drawText(QtCore.QRectF(bar_x - 4, bar_top + bar_h + 2, 48, 13), QtCore.Qt.AlignLeft, f"{z_lo:+.1f}m")
        if self._scan is not None:
            painter.setPen(QtGui.QColor("#94a3b8"))
            painter.drawText(
                QtCore.QRectF(bar_x - 4, bar_top + 0.5 * bar_h - 6, 48, 14),
                QtCore.Qt.AlignLeft,
                f"Δ{self._contour_step:g}m",
            )

        # 7. Bottom status HUD: cursor (X, Y, Z) & dynamic metric scale bar
        hud_y = map_rect.bottom() + 6.0
        bar_m = _pick_nice_step((x1 - x0) * 0.22, target_ticks=1)
        bar_px = max(24.0, min(95.0, bar_m * sc))
        bx1 = map_rect.right()
        bx0 = bx1 - bar_px
        painter.setPen(QtGui.QColor("#94a3b8"))
        if self._hover_xy is not None and self._scan is not None:
            hx, hy = self._hover_xy
            hz = eval_scanned_z(hx, hy, self._scan)
            hud_txt = f"X={hx:+.2f}m, Y={hy:+.2f}m, Z={hz:+.2f}m  |  Click: A→B  •  R-Click: Clear"
        else:
            hud_txt = "Click 2 landmarks (A → B) to calibrate scale  •  Right-click: Clear"
        hud_w = max(80.0, (bx0 - map_rect.left()) - 10.0)
        painter.drawText(QtCore.QRectF(map_rect.left(), hud_y, hud_w, 20), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, hud_txt)

        # Metric scale bar at bottom-right
        by = hud_y + 10.0
        painter.setPen(QtGui.QPen(QtGui.QColor("#e2e8f0"), 2.0))
        painter.drawLine(QtCore.QPointF(bx0, by), QtCore.QPointF(bx1, by))
        painter.drawLine(QtCore.QPointF(bx0, by - 3), QtCore.QPointF(bx0, by + 3))
        painter.drawLine(QtCore.QPointF(bx1, by - 3), QtCore.QPointF(bx1, by + 3))
        painter.drawText(QtCore.QRectF(bx0 - 4, hud_y - 2, bar_px + 8, 12), QtCore.Qt.AlignCenter, f"{bar_m:g} m")

    @staticmethod
    def _draw_ref_marker(painter: QtGui.QPainter, pt: QtCore.QPointF, tag: str, color: QtGui.QColor):
        painter.setPen(QtGui.QPen(color, 2.0))
        painter.setBrush(QtGui.QColor(15, 23, 42, 200))
        painter.drawEllipse(pt, 7.0, 7.0)
        painter.drawLine(QtCore.QPointF(pt.x() - 11, pt.y()), QtCore.QPointF(pt.x() - 4, pt.y()))
        painter.drawLine(QtCore.QPointF(pt.x() + 4, pt.y()), QtCore.QPointF(pt.x() + 11, pt.y()))
        painter.drawLine(QtCore.QPointF(pt.x(), pt.y() - 11), QtCore.QPointF(pt.x(), pt.y() - 4))
        painter.drawLine(QtCore.QPointF(pt.x(), pt.y() + 4), QtCore.QPointF(pt.x(), pt.y() + 11))
        painter.setPen(color)
        painter.drawText(QtCore.QRectF(pt.x() + 9, pt.y() - 14, 18, 16), QtCore.Qt.AlignLeft, tag)


# ---------------------------------------------------------------------------
# Scanned Terrain Importer & CorelDRAW-Style Calibration Dialog
# ---------------------------------------------------------------------------

class ScannedTerrainDialog(QtWidgets.QDialog):
    """Load 3D terrain scans, calibrate scale CorelDRAW-style (2-point known size or W×L×H lock), and Auto-Fit tent."""

    def __init__(
        self,
        initial_scan: Optional[ScannedTerrainData] = None,
        tent_width_m: float = 10.5,
        tent_length_m: float = 15.0,
        pole_xy: Optional[List[Tuple[float, float, str]]] = None,
        initial_eave_strategy: str = "level_horizon",
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("TensileScannedTerrainDialog")
        self.setWindowTitle("Scanned 3D Terrain Loader & CorelDRAW Reference Scale")
        self.resize(1080, 720)
        self.setMinimumSize(940, 620)
        self.setStyleSheet(_dialog_qss())

        self._scan: Optional[ScannedTerrainData] = copy.deepcopy(initial_scan) if initial_scan is not None else None
        self._tent_w = float(tent_width_m)
        self._tent_l = float(tent_length_m)
        self._pole_xy = list(pole_xy or [])
        self._updating_ui = False
        self._last_edited_dim_axis: str = "x"

        # Outputs read by StretchTentWorkspaceDialog on accept()
        self.auto_fit_requested: bool = False
        self.selected_eave_strategy: str = initial_eave_strategy
        self.find_best_footprint_requested: bool = False

        # Optional 3D FreeCAD viewport 2-point picker state
        self._pick3d_view = None
        self._pick3d_cb = None
        self._pick3d_pts: List[Tuple[float, float]] = []

        self._build_ui(initial_eave_strategy)
        self._sync_all_from_scan(reset_points=False)

    @property
    def scanned_terrain(self) -> Optional[ScannedTerrainData]:
        return self._scan

    def _build_ui(self, initial_eave_strategy: str):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Header banner
        hdr = QtWidgets.QLabel(
            "<b>Scanned 3D Terrain &amp; CorelDRAW-Style Calibration</b> — "
            "Load a LiDAR/drone/photogrammetry mesh (OBJ, STL, PLY, XYZ, ASC, or FreeCAD object), "
            "measure any known part (Point A → B) or type real Width/Length/Relief to rescale the entire terrain."
        )
        hdr.setWordWrap(True)
        hdr.setStyleSheet(
            "background: #1e293b; color: #e2e8f0; border: 1px solid #334155; "
            "border-radius: 6px; padding: 7px 10px;"
        )
        root.addWidget(hdr)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)

        # LEFT: Interactive Top-Down Hillshade & 2-Point Reference Ruler Map
        left_col = QtWidgets.QVBoxLayout()
        self.canvas = TerrainCalibrationCanvas(self._tent_w, self._tent_l)
        self.canvas.set_tent_context(self._tent_w, self._tent_l, self._pole_xy)
        self.canvas.referencePointsChanged.connect(self._on_reference_points_changed)
        left_col.addWidget(self.canvas, 1)

        self.info_bar = QtWidgets.QLabel("No scan loaded.")
        self.info_bar.setWordWrap(True)
        self.info_bar.setStyleSheet(
            "background: #0f172a; color: #93c5fd; border: 1px solid #1e293b; "
            "border-radius: 4px; padding: 5px 8px; font-size: 11px;"
        )
        left_col.addWidget(self.info_bar)
        body.addLayout(left_col, 5)

        # RIGHT: Structured Controls Panel (scrollable vertically, never clipped horizontally)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setMinimumWidth(450)
        scroll.setMaximumWidth(500)
        right_w = QtWidgets.QWidget()
        right_col = QtWidgets.QVBoxLayout(right_w)
        right_col.setContentsMargins(2, 0, 8, 0)
        right_col.setSpacing(6)

        # --- Box 1: Load Scanned Terrain ---
        b_load = QtWidgets.QGroupBox("1. Load Scanned Terrain")
        vl_load = QtWidgets.QVBoxLayout(b_load)
        vl_load.setSpacing(5)

        row_up = QtWidgets.QHBoxLayout()
        row_up.addWidget(QtWidgets.QLabel("Up Axis:"))
        self.up_axis_combo = QtWidgets.QComboBox()
        self.up_axis_combo.addItem("Auto-Detect (Z / Y-Up)", "auto")
        self.up_axis_combo.addItem("Z-Up (CAD / Drone / GIS)", "z")
        self.up_axis_combo.addItem("Y-Up (Polycam / iPhone LiDAR)", "y")
        row_up.addWidget(self.up_axis_combo, 1)
        vl_load.addLayout(row_up)

        row_src = QtWidgets.QHBoxLayout()
        btn_file = QtWidgets.QPushButton("Load File (OBJ/STL/PLY/XYZ)...")
        btn_file.setStyleSheet("background-color: #1d4ed8; border-color: #3b82f6; font-weight: 600;")
        btn_file.clicked.connect(self._on_load_file)
        btn_fc = QtWidgets.QPushButton("From 3D Obj")
        btn_fc.setToolTip("Import terrain heightfield from currently selected FreeCAD Mesh or Part object")
        btn_fc.clicked.connect(self._on_load_from_freecad)
        row_src.addWidget(btn_file, 1)
        row_src.addWidget(btn_fc)
        vl_load.addLayout(row_src)

        row_demo = QtWidgets.QHBoxLayout()
        btn_demo_v = QtWidgets.QPushButton("Demo: Vineyard Hill")
        btn_demo_v.clicked.connect(lambda: self._on_load_demo("vineyard_hillside"))
        btn_demo_c = QtWidgets.QPushButton("Demo: Stone Terrace")
        btn_demo_c.clicked.connect(lambda: self._on_load_demo("courtyard_terrace"))
        row_demo.addWidget(btn_demo_v, 1)
        row_demo.addWidget(btn_demo_c, 1)
        vl_load.addLayout(row_demo)
        right_col.addWidget(b_load)

        # --- Box 2: CorelDRAW 2-Point Known Distance Scale ---
        b_ref = QtWidgets.QGroupBox("2. CorelDRAW 2-Point Reference Scale")
        vl_ref = QtWidgets.QVBoxLayout(b_ref)
        vl_ref.setSpacing(5)

        self.ref_pts_lbl = QtWidgets.QLabel("Click Point A and Point B on the map (or pick in 3D view).")
        self.ref_pts_lbl.setWordWrap(True)
        self.ref_pts_lbl.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        vl_ref.addWidget(self.ref_pts_lbl)

        row_pick = QtWidgets.QHBoxLayout()
        self.btn_pick_3d = QtWidgets.QPushButton("Pick 2 Pts in 3D View")
        self.btn_pick_3d.clicked.connect(self._on_start_3d_pick)
        btn_clr_ab = QtWidgets.QPushButton("Clear A/B")
        btn_clr_ab.clicked.connect(self.canvas.clear_points)
        row_pick.addWidget(self.btn_pick_3d, 1)
        row_pick.addWidget(btn_clr_ab)
        vl_ref.addLayout(row_pick)

        fl_ref = QtWidgets.QFormLayout()
        fl_ref.setVerticalSpacing(4)
        self.meas_lbl = QtWidgets.QLabel("— (pick A & B)")
        self.meas_lbl.setStyleSheet("color: #fde047; font-weight: 600;")
        fl_ref.addRow("Measured A–B:", self.meas_lbl)

        self.real_dist_spin = QtWidgets.QDoubleSpinBox()
        self.real_dist_spin.setRange(0.05, 50000.0)
        self.real_dist_spin.setDecimals(3)
        self.real_dist_spin.setSingleStep(0.5)
        self.real_dist_spin.setValue(10.0)
        self.real_dist_spin.setSuffix(" m")
        self.real_dist_spin.valueChanged.connect(self._update_two_point_preview)
        fl_ref.addRow("Known Real Size:", self.real_dist_spin)
        vl_ref.addLayout(fl_ref)

        row_ref_opts = QtWidgets.QHBoxLayout()
        self.chk_3d_slope = QtWidgets.QCheckBox("3D Slope Dist")
        self.chk_3d_slope.toggled.connect(self._on_3d_slope_toggled)
        self.chk_scale_z_ref = QtWidgets.QCheckBox("Scale Z Uniformly")
        self.chk_scale_z_ref.setChecked(True)
        row_ref_opts.addWidget(self.chk_3d_slope)
        row_ref_opts.addWidget(self.chk_scale_z_ref)
        vl_ref.addLayout(row_ref_opts)

        self.factor_preview_lbl = QtWidgets.QLabel("Scale factor preview: pick A & B first")
        self.factor_preview_lbl.setWordWrap(True)
        self.factor_preview_lbl.setStyleSheet("color: #38bdf8; font-size: 11px;")
        vl_ref.addWidget(self.factor_preview_lbl)

        self.btn_apply_2pt = QtWidgets.QPushButton("Rescale Entire Terrain by A–B")
        self.btn_apply_2pt.setStyleSheet("background-color: #b45309; border-color: #f59e0b; font-weight: 600;")
        self.btn_apply_2pt.setEnabled(False)
        self.btn_apply_2pt.clicked.connect(self._on_apply_two_point_scale)
        vl_ref.addWidget(self.btn_apply_2pt)
        right_col.addWidget(b_ref)

        # --- Box 3: CorelDRAW Object Size Box (W × L × Relief Z + Lock Proportions) ---
        b_dim = QtWidgets.QGroupBox("3. CorelDRAW Object Size Box (W × L × Z)")
        vl_dim = QtWidgets.QVBoxLayout(b_dim)
        vl_dim.setSpacing(5)

        self.chk_lock_ratio = QtWidgets.QCheckBox("🔒 Lock Proportions (Uniform Rescale All Axes)")
        self.chk_lock_ratio.setChecked(True)
        self.chk_lock_ratio.setStyleSheet("color: #fbbf24; font-weight: 600;")
        vl_dim.addWidget(self.chk_lock_ratio)

        dim_grid = QtWidgets.QGridLayout()
        dim_grid.setHorizontalSpacing(6)
        dim_grid.setVerticalSpacing(4)

        self.dim_x_spin = QtWidgets.QDoubleSpinBox()
        self.dim_x_spin.setRange(0.1, 100000.0)
        self.dim_x_spin.setDecimals(2)
        self.dim_x_spin.setSuffix(" m")
        self.dim_x_spin.valueChanged.connect(lambda v: self._on_dim_spin_edited("x", v))

        self.dim_y_spin = QtWidgets.QDoubleSpinBox()
        self.dim_y_spin.setRange(0.1, 100000.0)
        self.dim_y_spin.setDecimals(2)
        self.dim_y_spin.setSuffix(" m")
        self.dim_y_spin.valueChanged.connect(lambda v: self._on_dim_spin_edited("y", v))

        self.dim_z_spin = QtWidgets.QDoubleSpinBox()
        self.dim_z_spin.setRange(0.0, 50000.0)
        self.dim_z_spin.setDecimals(2)
        self.dim_z_spin.setSuffix(" m")
        self.dim_z_spin.valueChanged.connect(lambda v: self._on_dim_spin_edited("z", v))

        dim_grid.addWidget(QtWidgets.QLabel("Width (X):"), 0, 0)
        dim_grid.addWidget(self.dim_x_spin, 0, 1)
        dim_grid.addWidget(QtWidgets.QLabel("Length (Y):"), 1, 0)
        dim_grid.addWidget(self.dim_y_spin, 1, 1)
        dim_grid.addWidget(QtWidgets.QLabel("Relief (ΔZ):"), 2, 0)
        dim_grid.addWidget(self.dim_z_spin, 2, 1)
        vl_dim.addLayout(dim_grid)

        self.btn_apply_dims = QtWidgets.QPushButton("Apply Object Size to Entire Terrain")
        self.btn_apply_dims.setStyleSheet("background-color: #0f766e; border-color: #14b8a6; font-weight: 600;")
        self.btn_apply_dims.clicked.connect(self._on_apply_object_size)
        vl_dim.addWidget(self.btn_apply_dims)

        unit_row = QtWidgets.QHBoxLayout()
        for lbl, fac in (("mm→m", 0.001), ("cm→m", 0.01), ("ft→m", 0.3048), ("in→m", 0.0254)):
            b_u = QtWidgets.QPushButton(lbl)
            b_u.setToolTip(f"Multiply entire terrain X, Y, Z by {fac}")
            b_u.clicked.connect(lambda _=False, f=fac, t=lbl: self._on_quick_unit_scale(f, t))
            unit_row.addWidget(b_u)
        vl_dim.addLayout(unit_row)
        right_col.addWidget(b_dim)

        # --- Box 4: Align Scan & Auto-Fit Options ---
        b_pos = QtWidgets.QGroupBox("4. Align Under Tent && Auto-Fit Strategy")
        vl_pos = QtWidgets.QVBoxLayout(b_pos)
        vl_pos.setSpacing(5)

        pos_row = QtWidgets.QHBoxLayout()
        self.off_x_spin = QtWidgets.QDoubleSpinBox()
        self.off_x_spin.setRange(-500.0, 500.0)
        self.off_x_spin.setPrefix("X: ")
        self.off_x_spin.setSuffix("m")
        self.off_x_spin.valueChanged.connect(self._on_pose_changed)
        self.off_y_spin = QtWidgets.QDoubleSpinBox()
        self.off_y_spin.setRange(-500.0, 500.0)
        self.off_y_spin.setPrefix("Y: ")
        self.off_y_spin.setSuffix("m")
        self.off_y_spin.valueChanged.connect(self._on_pose_changed)
        self.yaw_spin = QtWidgets.QDoubleSpinBox()
        self.yaw_spin.setRange(-180.0, 180.0)
        self.yaw_spin.setSingleStep(5.0)
        self.yaw_spin.setPrefix("Yaw: ")
        self.yaw_spin.setSuffix("°")
        self.yaw_spin.valueChanged.connect(self._on_pose_changed)
        pos_row.addWidget(self.off_x_spin)
        pos_row.addWidget(self.off_y_spin)
        pos_row.addWidget(self.yaw_spin)
        vl_pos.addLayout(pos_row)

        btn_center = QtWidgets.QPushButton("Center Scan XY && Zero Ground Elevation")
        btn_center.clicked.connect(self._on_recenter_zero)
        vl_pos.addWidget(btn_center)

        row_strat = QtWidgets.QHBoxLayout()
        row_strat.addWidget(QtWidgets.QLabel("Auto-Fit Eaves:"))
        self.fit_strategy_combo = QtWidgets.QComboBox()
        self.fit_strategy_combo.addItem("Level Horizon Eaves (Tall Downhill Poles)", "level_horizon")
        self.fit_strategy_combo.addItem("Follow Ground Slope (Parallel Eaves)", "follow_terrain")
        self.fit_strategy_combo.addItem("Hybrid Drainage (55% Level / 45% Slope)", "hybrid_drainage")
        idx_s = self.fit_strategy_combo.findData(initial_eave_strategy)
        if idx_s >= 0:
            self.fit_strategy_combo.setCurrentIndex(idx_s)
        row_strat.addWidget(self.fit_strategy_combo, 1)
        vl_pos.addLayout(row_strat)

        self.chk_best_spot = QtWidgets.QCheckBox("Auto-find flattest tent spot && orientation on large scan")
        self.chk_best_spot.setChecked(False)
        vl_pos.addWidget(self.chk_best_spot)
        right_col.addWidget(b_pos)

        right_col.addStretch(1)
        scroll.setWidget(right_w)
        body.addWidget(scroll, 2)
        root.addLayout(body, 1)

        # Footer action bar
        foot = QtWidgets.QHBoxLayout()
        btn_cancel = QtWidgets.QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply_only = QtWidgets.QPushButton("Apply Terrain Only")
        self.btn_apply_only.clicked.connect(self._on_accept_terrain_only)
        self.btn_apply_autofit = QtWidgets.QPushButton("Apply && Auto-Fit Tent to Terrain")
        self.btn_apply_autofit.setStyleSheet(
            "background-color: #15803d; border-color: #22c55e; color: #ffffff; font-weight: 700; padding: 6px 14px;"
        )
        self.btn_apply_autofit.clicked.connect(self._on_accept_and_autofit)
        foot.addWidget(btn_cancel)
        foot.addStretch(1)
        foot.addWidget(self.btn_apply_only)
        foot.addWidget(self.btn_apply_autofit)
        root.addLayout(foot)

    # --- Load handlers ---

    def _on_load_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Open Scanned 3D Terrain Mesh or Point Cloud",
            "",
            "3D Terrain Scans (*.obj *.stl *.ply *.xyz *.csv *.pts *.asc);;All Files (*)",
        )
        if not path:
            return
        up_ax = str(self.up_axis_combo.currentData() or "auto")
        try:
            scan = run_with_tensile_progress(
                "Loading Scanned 3D Terrain",
                lambda cb: load_scanned_terrain_file(path, up_axis=up_ax, progress_cb=cb),
                parent=self,
                auto_close=True,
            )
            self._scan = scan
            self._sync_all_from_scan(reset_points=True)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Terrain Import Error", str(exc))

    def _on_load_from_freecad(self):
        sel = FreeCADGui.Selection.getSelection() if FreeCAD.GuiUp else []
        if not sel:
            QtWidgets.QMessageBox.information(
                self,
                "Select a FreeCAD Object",
                "Select any Mesh::Feature (STL/OBJ/PLY) or Part::Feature ground surface in the 3D view or Model Tree first.",
            )
            return
        try:
            self._scan = load_scanned_terrain_from_freecad_object(sel[0])
            self._sync_all_from_scan(reset_points=True)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "FreeCAD Terrain Import Error", str(exc))

    def _on_load_demo(self, preset: str):
        self._scan = generate_sample_scanned_terrain(preset=preset)
        self._sync_all_from_scan(reset_points=True)

    # --- 3D Viewport 2-Point Picker ---

    def _cleanup_3d_picker(self):
        if self._pick3d_view is not None and self._pick3d_cb is not None:
            try:
                from pivy import coin

                self._pick3d_view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), self._pick3d_cb)
            except Exception:
                pass
        self._pick3d_view = None
        self._pick3d_cb = None
        self._pick3d_pts = []
        self.btn_pick_3d.setText("Pick 2 Pts in 3D View")

    def _on_start_3d_pick(self):
        if self._pick3d_cb is not None:
            self._cleanup_3d_picker()
            return
        if not FreeCAD.GuiUp or FreeCADGui.ActiveDocument is None or FreeCADGui.ActiveDocument.ActiveView is None:
            QtWidgets.QMessageBox.information(
                self,
                "3D View Unavailable",
                "No active 3D viewport found. Click Point A and Point B directly on the elevation map on the left.",
            )
            return
        try:
            from pivy import coin
        except Exception:
            QtWidgets.QMessageBox.information(self, "3D Picker Unavailable", "Pivy Coin3D is unavailable; pick points on the 2D map.")
            return

        view = FreeCADGui.ActiveDocument.ActiveView
        self._pick3d_pts = []
        self._pick3d_view = view
        self.btn_pick_3d.setText("Picking in 3D... (Click A, then B)")
        self.ref_pts_lbl.setText("Click Point A on the 3D terrain mesh in the FreeCAD viewport...")

        def _cb(event_cb):
            ev = event_cb.getEvent()
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1 or ev.getState() != coin.SoButtonEvent.DOWN:
                return
            pos = ev.getPosition()
            info = view.getObjectInfo((int(pos[0]), int(pos[1])))
            if info and "x" in info and "y" in info:
                wx_m = float(info["x"]) * 0.001
                wy_m = float(info["y"]) * 0.001
            else:
                p3 = view.getPoint(int(pos[0]), int(pos[1]))
                wx_m = float(p3.x) * 0.001
                wy_m = float(p3.y) * 0.001
            self._pick3d_pts.append((wx_m, wy_m))
            if len(self._pick3d_pts) == 1:
                self.canvas.set_reference_points(self._pick3d_pts[0], None)
                self.ref_pts_lbl.setText(f"Point A picked ({wx_m:+.2f}, {wy_m:+.2f}) m — click Point B in 3D view...")
            elif len(self._pick3d_pts) >= 2:
                p1, p2 = self._pick3d_pts[0], self._pick3d_pts[1]
                self._cleanup_3d_picker()
                self.canvas.set_reference_points(p1, p2)
                self.raise_()
                self.activateWindow()

        self._pick3d_cb = view.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), _cb)

    def closeEvent(self, event):
        self._cleanup_3d_picker()
        super().closeEvent(event)

    # --- CorelDRAW 2-Point Calibration ---

    def _on_3d_slope_toggled(self, checked: bool):
        self.canvas.set_use_3d_distance(checked)
        self._update_two_point_preview()

    def _on_reference_points_changed(self):
        pa, pb = self.canvas.point_a, self.canvas.point_b
        if pa is None:
            self.ref_pts_lbl.setText("Click Point A and Point B on the elevation map (or Pick 2 Pts in 3D View).")
            self.meas_lbl.setText("— (pick A & B)")
            self.btn_apply_2pt.setEnabled(False)
            self.factor_preview_lbl.setText("Scale factor preview: pick A & B first")
            return
        if pb is None:
            self.ref_pts_lbl.setText(f"Point A = ({pa[0]:+.2f}, {pa[1]:+.2f}) m — click Point B to complete span.")
            self.meas_lbl.setText("Waiting for Point B...")
            self.btn_apply_2pt.setEnabled(False)
            self.factor_preview_lbl.setText("Click Point B on the map...")
            return

        d2, d3 = self.canvas.measured_distances()
        self.ref_pts_lbl.setText(
            f"A = ({pa[0]:+.2f}, {pa[1]:+.2f}) m  →  B = ({pb[0]:+.2f}, {pb[1]:+.2f}) m"
        )
        # Seed Real Size spinbox cleanly to current measured span when first picked
        cur_d = d3 if self.chk_3d_slope.isChecked() else d2
        if cur_d is not None and cur_d > 1.0e-4:
            self._updating_ui = True
            self.real_dist_spin.setValue(round(cur_d, 3))
            self._updating_ui = False
        self._update_two_point_preview()

    def _update_two_point_preview(self):
        d2, d3 = self.canvas.measured_distances()
        if d2 is None or d3 is None or self._scan is None:
            self.btn_apply_2pt.setEnabled(False)
            return
        use_3d = self.chk_3d_slope.isChecked()
        meas = d3 if use_3d else d2
        self.meas_lbl.setText(f"{meas:.3f} m" + (f" (2D: {d2:.3f} m)" if use_3d else f" (3D: {d3:.3f} m)"))
        if meas <= 1.0e-5:
            self.btn_apply_2pt.setEnabled(False)
            return
        real_d = float(self.real_dist_spin.value())
        fac = real_d / meas
        new_w = self._scan.width_m * fac
        new_l = self._scan.length_m * fac
        self.factor_preview_lbl.setText(
            f"Factor: ×{fac:.4f}  →  Entire terrain becomes {new_w:.2f} × {new_l:.2f} m"
        )
        self.btn_apply_2pt.setEnabled(True)

    def _on_apply_two_point_scale(self):
        if self._scan is None or self.canvas.point_a is None or self.canvas.point_b is None:
            return
        pa = self.canvas.point_a
        pb = self.canvas.point_b
        cx = 0.5 * (self._scan.x_min_m + self._scan.x_max_m) + self._scan.offset_x_m
        cy = 0.5 * (self._scan.y_min_m + self._scan.y_max_m) + self._scan.offset_y_m
        try:
            fac = rescale_terrain_by_two_points(
                self._scan,
                pa,
                pb,
                float(self.real_dist_spin.value()),
                include_z_in_measure=self.chk_3d_slope.isChecked(),
                scale_z=self.chk_scale_z_ref.isChecked(),
            )
            # Scale the visual markers A & B cleanly along with the terrain so user sees new real length!
            new_pa = (cx + (pa[0] - cx) * fac, cy + (pa[1] - cy) * fac)
            new_pb = (cx + (pb[0] - cx) * fac, cy + (pb[1] - cy) * fac)
            self.canvas.point_a = new_pa
            self.canvas.point_b = new_pb
            self._sync_all_from_scan(reset_points=False)
            self._update_two_point_preview()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "2-Point Rescale Error", str(exc))

    # --- CorelDRAW Object Size Box (W × L × Z + Lock Proportions) ---

    def _on_dim_spin_edited(self, axis: str, new_val: float):
        if self._updating_ui or self._scan is None:
            return
        self._last_edited_dim_axis = axis
        if not self.chk_lock_ratio.isChecked():
            return
        cur_w = max(self._scan.width_m, 1.0e-5)
        cur_l = max(self._scan.length_m, 1.0e-5)
        cur_z = self._scan.relief_m
        if axis == "x":
            fac = float(new_val) / cur_w
        elif axis == "y":
            fac = float(new_val) / cur_l
        else:
            if cur_z <= 1.0e-5:
                return
            fac = float(new_val) / cur_z

        if fac <= 1.0e-6:
            return
        self._updating_ui = True
        if axis != "x":
            self.dim_x_spin.setValue(cur_w * fac)
        if axis != "y":
            self.dim_y_spin.setValue(cur_l * fac)
        if axis != "z":
            self.dim_z_spin.setValue(cur_z * fac)
        self._updating_ui = False

    def _on_apply_object_size(self):
        if self._scan is None:
            return
        lock = self.chk_lock_ratio.isChecked()
        try:
            if lock:
                ax = self._last_edited_dim_axis
                val_map = {"x": self.dim_x_spin.value(), "y": self.dim_y_spin.value(), "z": self.dim_z_spin.value()}
                rescale_terrain_by_target_dimension(self._scan, ax, float(val_map[ax]), lock_aspect=True)
            else:
                fx = float(self.dim_x_spin.value()) / max(self._scan.width_m, 1.0e-5)
                fy = float(self.dim_y_spin.value()) / max(self._scan.length_m, 1.0e-5)
                fz = (
                    float(self.dim_z_spin.value()) / max(self._scan.relief_m, 1.0e-5)
                    if (self._scan.relief_m > 1.0e-5 and self.dim_z_spin.value() > 1.0e-5)
                    else 1.0
                )
                rescale_terrain_by_factor(
                    self._scan,
                    fx,
                    fy,
                    fz,
                    note=f"Non-uniform W×L×Z ({self.dim_x_spin.value():.2f}×{self.dim_y_spin.value():.2f}×{self.dim_z_spin.value():.2f} m)",
                )
            self._sync_all_from_scan(reset_points=True)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Object Size Scale Error", str(exc))

    def _on_quick_unit_scale(self, factor: float, label: str):
        if self._scan is None:
            return
        rescale_terrain_by_factor(self._scan, factor, factor, factor, note=f"Unit preset {label} (×{factor:g})")
        self._sync_all_from_scan(reset_points=True)

    # --- Alignment Under Tent ---

    def _on_pose_changed(self):
        if self._updating_ui or self._scan is None:
            return
        self._scan.offset_x_m = float(self.off_x_spin.value())
        self._scan.offset_y_m = float(self.off_y_spin.value())
        self._scan.yaw_deg = float(self.yaw_spin.value())
        self.canvas.rebuild_map_cache()
        self.canvas.update()
        self._update_info_bar()

    def _on_recenter_zero(self):
        if self._scan is None:
            return
        recenter_and_zero_terrain(self._scan)
        self._sync_all_from_scan(reset_points=True)

    # --- State Synchronization ---

    def _sync_all_from_scan(self, reset_points: bool = False):
        self._updating_ui = True
        has_scan = self._scan is not None and bool(self._scan.z_grid)
        for w in (
            self.dim_x_spin,
            self.dim_y_spin,
            self.dim_z_spin,
            self.btn_apply_dims,
            self.off_x_spin,
            self.off_y_spin,
            self.yaw_spin,
            self.btn_apply_only,
            self.btn_apply_autofit,
        ):
            w.setEnabled(has_scan)
        if has_scan:
            sd = self._scan
            self.dim_x_spin.setValue(sd.width_m)
            self.dim_y_spin.setValue(sd.length_m)
            self.dim_z_spin.setValue(sd.relief_m)
            self.off_x_spin.setValue(sd.offset_x_m)
            self.off_y_spin.setValue(sd.offset_y_m)
            self.yaw_spin.setValue(sd.yaw_deg)
        self._updating_ui = False

        self.canvas.set_scan(self._scan, reset_points=reset_points)
        self._update_info_bar()
        self._update_two_point_preview()

    def _update_info_bar(self):
        if self._scan is None or not self._scan.z_grid:
            self.info_bar.setText("No scan loaded — load an OBJ / STL / PLY / XYZ / ASC file or click a Demo Scan.")
            return
        sd = self._scan
        self.info_bar.setText(
            f"{sd.source_name}  |  Size: {sd.width_m:.2f} × {sd.length_m:.2f} m  |  "
            f"Z: [{sd.z_min_m:+.2f}, {sd.z_max_m:+.2f}] m (Δ{sd.relief_m:.2f} m)  |  {sd.calibration_note}"
        )

    def _on_accept_terrain_only(self):
        self._cleanup_3d_picker()
        self.auto_fit_requested = False
        self.selected_eave_strategy = str(self.fit_strategy_combo.currentData() or "level_horizon")
        self.find_best_footprint_requested = self.chk_best_spot.isChecked()
        self.accept()

    def _on_accept_and_autofit(self):
        self._cleanup_3d_picker()
        self.auto_fit_requested = True
        self.selected_eave_strategy = str(self.fit_strategy_combo.currentData() or "level_horizon")
        self.find_best_footprint_requested = self.chk_best_spot.isChecked()
        self.accept()
