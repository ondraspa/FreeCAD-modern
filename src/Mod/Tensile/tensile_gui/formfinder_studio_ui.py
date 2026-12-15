# SPDX-License-Identifier: LGPL-2.1-or-later

"""Formfinder-style interactive parametric tensile membrane designer dialog.

Provides an intuitive 2D floor plan + live 3D NURBS viewport sculpting experience:
  - Start from 7 Formfinder base templates OR sketch any custom closed polygon.
  - Drag High Masts, Low Anchors, Wall Pins, and Interior Conic Masts in XY/Z.
  - Split any edge dynamically (`+ Split Edge`) and configure per-edge Cable Sag %,
    Fixed Rigid Beam, or Parabolic Arch boundaries independently.
  - Tune anisotropic Warp/Weft prestress and weave direction with real-time smooth
    analytical NURBS updates and zero mesh clutter until the user runs the Mesher.
"""

from __future__ import annotations

import json
import math
from typing import List, Optional, Tuple

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import get_active_tensile_study
from tensile_core.formfinder_studio import (
    FORMFINDER_TEMPLATES,
    FormfinderSolveResult,
    FormfinderSpec,
    add_formfinder_interior_point,
    build_formfinder_scene,
    create_formfinder_from_polygon,
    create_formfinder_template,
    delete_formfinder_point,
    move_formfinder_point,
    set_formfinder_edge_properties,
    set_formfinder_point_height,
    set_formfinder_point_role,
    solve_formfinder_membrane,
    split_formfinder_edge,
)
from tensile_core.materials import CABLE_MATERIALS, MEMBRANE_MATERIALS, POLE_MATERIALS

from .formfinder_live_dragger import toggle_formfinder_3d_dragger
from .progress_dialog import run_with_tensile_progress


class FormfinderPlanCanvas(QtWidgets.QWidget):
    """Interactive 2D Formfinder floor plan canvas with point dragging, edge selection & polygon sketching."""

    spec_changed = QtCore.Signal(bool)  # live_preview flag
    selection_changed = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(430, 355)
        self.setMouseTracking(True)

        self.spec: FormfinderSpec = create_formfinder_template("hypar_4pt")
        self.solve_res: Optional[FormfinderSolveResult] = None

        self.tool_mode: str = "drag"  # "drag", "sketch", "add_mast"
        self.snap_step_m: float = 0.25
        self.selected_point_id: str = "P1"
        self.selected_edge_idx: int = 0

        self._dragging_pid: Optional[str] = None
        self._sketch_pts: List[Tuple[float, float]] = []
        self._hover_world: Optional[Tuple[float, float]] = None

        self._cx_m = 0.0
        self._cy_m = 0.0
        self._scale = 22.0

    def set_data(self, spec: FormfinderSpec, solve_res: Optional[FormfinderSolveResult]) -> None:
        self.spec = spec
        self.solve_res = solve_res
        all_ids = [p.point_id for p in spec.points] + [ip.point_id for ip in spec.interior_points]
        if self.selected_point_id not in all_ids and all_ids:
            self.selected_point_id = all_ids[0]
        if spec.points:
            self.selected_edge_idx = max(0, min(len(spec.points) - 1, self.selected_edge_idx))
        self.update()

    def set_tool_mode(self, mode: str) -> None:
        self.tool_mode = mode
        self._sketch_pts.clear()
        self.setCursor(QtCore.Qt.CrossCursor if mode in ("sketch", "add_mast") else QtCore.Qt.ArrowCursor)
        self.update()

    def finish_sketch_polygon(self) -> bool:
        if len(self._sketch_pts) < 3:
            return False
        poly = [(x, y, 4.4 if i % 2 == 0 else 2.2) for i, (x, y) in enumerate(self._sketch_pts)]
        new_spec = create_formfinder_from_polygon(poly)
        new_spec.material_id = self.spec.material_id
        new_spec.cable_id = self.spec.cable_id
        new_spec.pole_id = self.spec.pole_id
        new_spec.prestress_warp_kn_m = self.spec.prestress_warp_kn_m
        new_spec.prestress_weft_kn_m = self.spec.prestress_weft_kn_m
        self.spec.template_id = new_spec.template_id
        self.spec.name = new_spec.name
        self.spec.points = new_spec.points
        self.spec.edges = new_spec.edges
        self.spec.interior_points = []
        self.selected_point_id = self.spec.points[0].point_id
        self.selected_edge_idx = 0
        self._sketch_pts.clear()
        self.tool_mode = "drag"
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.selection_changed.emit()
        self.spec_changed.emit(False)
        self.update()
        return True

    def _compute_transform(self) -> None:
        xs = [p.x_m for p in self.spec.points] + [ip.x_m for ip in self.spec.interior_points]
        ys = [p.y_m for p in self.spec.points] + [ip.y_m for ip in self.spec.interior_points]
        if not xs:
            xs, ys = [-6.0, 6.0], [-6.0, 6.0]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max(8.0, (max_x - min_x) * 1.48)
        span_y = max(8.0, (max_y - min_y) * 1.48)
        self._cx_m = 0.5 * (min_x + max_x)
        self._cy_m = 0.5 * (min_y + max_y)
        self._scale = min((self.width() - 48.0) / span_x, (self.height() - 48.0) / span_y)

    def _w2s(self, x_m: float, y_m: float) -> QtCore.QPointF:
        sx = 0.5 * self.width() + (x_m - self._cx_m) * self._scale
        sy = 0.5 * self.height() - (y_m - self._cy_m) * self._scale
        return QtCore.QPointF(sx, sy)

    def _s2w(self, pos: QtCore.QPointF) -> Tuple[float, float]:
        x_m = self._cx_m + (pos.x() - 0.5 * self.width()) / max(self._scale, 1e-6)
        y_m = self._cy_m - (pos.y() - 0.5 * self.height()) / max(self._scale, 1e-6)
        return (x_m, y_m)

    def _snap(self, val: float, free: bool) -> float:
        if free or self.snap_step_m <= 1e-6:
            return round(val, 2)
        return round(round(val / self.snap_step_m) * self.snap_step_m, 3)

    def _hit_point(self, pos: QtCore.QPointF) -> Optional[str]:
        best_id = None
        best_d = 15.0
        for p in self.spec.points:
            sp = self._w2s(p.x_m, p.y_m)
            d = math.hypot(sp.x() - pos.x(), sp.y() - pos.y())
            if d < best_d:
                best_d = d
                best_id = p.point_id
        for ip in self.spec.interior_points:
            sp = self._w2s(ip.x_m, ip.y_m)
            d = math.hypot(sp.x() - pos.x(), sp.y() - pos.y())
            if d < best_d:
                best_d = d
                best_id = ip.point_id
        return best_id

    def _hit_edge(self, pos: QtCore.QPointF) -> Optional[int]:
        n = len(self.spec.points)
        if n < 3:
            return None
        best_i = None
        best_d = 12.0
        px, py = pos.x(), pos.y()
        for k in range(n):
            a = self._w2s(self.spec.points[k].x_m, self.spec.points[k].y_m)
            b = self._w2s(self.spec.points[(k + 1) % n].x_m, self.spec.points[(k + 1) % n].y_m)
            vx, vy = b.x() - a.x(), b.y() - a.y()
            l2 = vx * vx + vy * vy
            if l2 < 1e-6:
                continue
            t = max(0.0, min(1.0, ((px - a.x()) * vx + (py - a.y()) * vy) / l2))
            qx, qy = a.x() + t * vx, a.y() + t * vy
            d = math.hypot(px - qx, py - qy)
            if d < best_d:
                best_d = d
                best_i = k
        return best_i

    def mousePressEvent(self, ev: QtGui.QMouseEvent) -> None:
        self._compute_transform()
        pos = ev.position() if hasattr(ev, "position") else QtCore.QPointF(ev.pos())
        free = bool(ev.modifiers() & QtCore.Qt.AltModifier)
        wx, wy = self._s2w(pos)
        wx, wy = self._snap(wx, free), self._snap(wy, free)

        if self.tool_mode == "sketch":
            if ev.button() == QtCore.Qt.RightButton:
                self.finish_sketch_polygon()
                return
            if len(self._sketch_pts) >= 3:
                p0_s = self._w2s(*self._sketch_pts[0])
                if math.hypot(p0_s.x() - pos.x(), p0_s.y() - pos.y()) < 16.0:
                    self.finish_sketch_polygon()
                    return
            self._sketch_pts.append((wx, wy))
            self.update()
            return

        if self.tool_mode == "add_mast":
            if ev.button() == QtCore.Qt.LeftButton:
                new_mid = add_formfinder_interior_point(self.spec, wx, wy, z_m=5.6, role="conic_ring", ring_radius_m=0.45)
                self.selected_point_id = new_mid
                self.tool_mode = "drag"
                self.setCursor(QtCore.Qt.ArrowCursor)
                self.selection_changed.emit()
                self.spec_changed.emit(False)
                self.update()
            return

        # Default "drag" mode
        if ev.button() == QtCore.Qt.LeftButton:
            pid = self._hit_point(pos)
            if pid is not None:
                self.selected_point_id = pid
                self._dragging_pid = pid
                self.selection_changed.emit()
                self.update()
                return
            e_idx = self._hit_edge(pos)
            if e_idx is not None:
                self.selected_edge_idx = e_idx
                self.selection_changed.emit()
                self.update()

    def mouseDoubleClickEvent(self, ev: QtGui.QMouseEvent) -> None:
        if self.tool_mode == "sketch" and len(self._sketch_pts) >= 3:
            self.finish_sketch_polygon()

    def mouseMoveEvent(self, ev: QtGui.QMouseEvent) -> None:
        self._compute_transform()
        pos = ev.position() if hasattr(ev, "position") else QtCore.QPointF(ev.pos())
        free = bool(ev.modifiers() & QtCore.Qt.AltModifier)
        wx, wy = self._s2w(pos)
        wx, wy = self._snap(wx, free), self._snap(wy, free)
        self._hover_world = (wx, wy)

        if self._dragging_pid is not None:
            move_formfinder_point(self.spec, self._dragging_pid, wx, wy)
            self.selection_changed.emit()
            self.spec_changed.emit(True)
            self.update()
        elif self.tool_mode in ("sketch", "add_mast"):
            self.update()

    def mouseReleaseEvent(self, ev: QtGui.QMouseEvent) -> None:
        if self._dragging_pid is not None:
            self._dragging_pid = None
            self.spec_changed.emit(False)
            self.update()

    def wheelEvent(self, ev: QtGui.QWheelEvent) -> None:
        self._compute_transform()
        pos = ev.position() if hasattr(ev, "position") else QtCore.QPointF(ev.pos())
        pid = self._hit_point(pos) or self.selected_point_id
        if not pid:
            return
        delta_m = 0.25 if ev.angleDelta().y() > 0 else -0.25
        cur_z = None
        for p in self.spec.points:
            if p.point_id == pid:
                cur_z = p.z_m
        for ip in self.spec.interior_points:
            if ip.point_id == pid:
                cur_z = ip.z_m
        if cur_z is not None:
            set_formfinder_point_height(self.spec, pid, max(0.2, cur_z + delta_m))
            self.selected_point_id = pid
            self.selection_changed.emit()
            self.spec_changed.emit(False)
            self.update()
            ev.accept()

    def paintEvent(self, ev: QtGui.QPaintEvent) -> None:
        self._compute_transform()
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        w, h = self.width(), self.height()

        # Deep architectural blueprint dark canvas
        painter.fillRect(0, 0, w, h, QtGui.QColor("#0f172a"))

        # 1.0 m world grid
        grid_pen = QtGui.QPen(QtGui.QColor(51, 65, 85, 110), 1.0)
        painter.setPen(grid_pen)
        span_x_m = w / max(self._scale, 1e-6)
        span_y_m = h / max(self._scale, 1e-6)
        gx0 = int(math.floor(self._cx_m - 0.55 * span_x_m))
        gx1 = int(math.ceil(self._cx_m + 0.55 * span_x_m))
        gy0 = int(math.floor(self._cy_m - 0.55 * span_y_m))
        gy1 = int(math.ceil(self._cy_m + 0.55 * span_y_m))
        for gx in range(gx0, gx1 + 1):
            p_top = self._w2s(float(gx), float(gy1))
            p_bot = self._w2s(float(gx), float(gy0))
            painter.drawLine(p_top, p_bot)
        for gy in range(gy0, gy1 + 1):
            p_l = self._w2s(float(gx0), float(gy))
            p_r = self._w2s(float(gx1), float(gy))
            painter.drawLine(p_l, p_r)

        # Origin crosshair
        o_pt = self._w2s(0.0, 0.0)
        painter.setPen(QtGui.QPen(QtGui.QColor(100, 116, 139, 170), 1.0, QtCore.Qt.DashLine))
        painter.drawLine(QtCore.QPointF(o_pt.x() - 12, o_pt.y()), QtCore.QPointF(o_pt.x() + 12, o_pt.y()))
        painter.drawLine(QtCore.QPointF(o_pt.x(), o_pt.y() - 12), QtCore.QPointF(o_pt.x(), o_pt.y() + 12))

        # Draw equilibrium scalloped canopy polygon fill
        if self.solve_res is not None and self.solve_res.mesh is not None:
            mesh = self.solve_res.mesh
            # Draw subtle translucent membrane fill using boundary chains
            poly_pts: List[QtCore.QPointF] = []
            # Draw guy cables first (dashed gray)
            guy_pen = QtGui.QPen(QtGui.QColor("#94a3b8"), 1.2, QtCore.Qt.DashLine)
            painter.setPen(guy_pen)
            for guy in mesh.guy_cables:
                pt_top = mesh.nodes[int(guy.top_node)]
                a_s = self._w2s(float(pt_top[0]), float(pt_top[1]))
                b_s = self._w2s(float(guy.anchor_xyz_m[0]), float(guy.anchor_xyz_m[1]))
                painter.drawLine(a_s, b_s)
                painter.setBrush(QtGui.QColor("#f97316"))
                painter.drawEllipse(b_s, 3.0, 3.0)

            # Collect boundary polyline from equilibrium cables/edges
            edge_curves: List[List[QtCore.QPointF]] = []
            for k in range(len(self.spec.points)):
                cab_name = f"Edge_Cable_{k + 1}"
                beam_name = f"Beam_Edge_{k + 1}"
                arch_name = f"Arch_Edge_{k + 1}"
                chain_nodes = None
                for c in mesh.edge_cables:
                    if c.name == cab_name:
                        chain_nodes = c.node_indices
                        break
                if chain_nodes is None:
                    for pol in mesh.poles:
                        if pol.name in (beam_name, arch_name):
                            chain_nodes = pol.node_indices
                            break
                if chain_nodes:
                    c_pts = [self._w2s(float(mesh.nodes[i, 0]), float(mesh.nodes[i, 1])) for i in chain_nodes]
                else:
                    pa = self.spec.points[k]
                    pb = self.spec.points[(k + 1) % len(self.spec.points)]
                    c_pts = [self._w2s(pa.x_m, pa.y_m), self._w2s(pb.x_m, pb.y_m)]
                edge_curves.append(c_pts)
                poly_pts.extend(c_pts[:-1])

            if len(poly_pts) >= 3:
                qpoly = QtGui.QPolygonF(poly_pts)
                painter.setBrush(QtGui.QColor(56, 189, 248, 52))
                painter.setPen(QtCore.Qt.NoPen)
                painter.drawPolygon(qpoly)

            # Draw weave orientation arrow in center
            ang_w = math.radians(float(self.spec.weave_angle_deg))
            c_s = self._w2s(self._cx_m, self._cy_m)
            dx_w = 24.0 * math.cos(ang_w)
            dy_w = -24.0 * math.sin(ang_w)
            painter.setPen(QtGui.QPen(QtGui.QColor(148, 163, 184, 150), 1.4))
            painter.drawLine(QtCore.QPointF(c_s.x() - dx_w, c_s.y() - dy_w), QtCore.QPointF(c_s.x() + dx_w, c_s.y() + dy_w))

            # Draw individual boundary edges colored by type (and highlight selected edge!)
            self.spec.ensure_edges_synced()
            for k, c_pts in enumerate(edge_curves):
                es = self.spec.edges[k]
                is_sel = (k == self.selected_edge_idx)
                if is_sel:
                    col = QtGui.QColor("#facc15")
                    width = 3.2
                elif es.edge_type == "fixed_beam":
                    col = QtGui.QColor("#94a3b8")
                    width = 2.6
                elif es.edge_type == "arch":
                    col = QtGui.QColor("#fb923c")
                    width = 2.8
                else:
                    col = QtGui.QColor("#38bdf8")
                    width = 2.2
                painter.setPen(QtGui.QPen(col, width))
                path = QtGui.QPainterPath()
                path.moveTo(c_pts[0])
                for pt_c in c_pts[1:]:
                    path.lineTo(pt_c)
                painter.drawPath(path)

                # Small edge label at midpoint
                mid_p = c_pts[len(c_pts) // 2]
                tag = f"E{k + 1} ({es.sag_pct:.0f}%)" if es.edge_type == "cable" else f"E{k + 1} ({es.edge_type[:4]})"
                painter.setFont(QtGui.QFont("Sans", 8))
                painter.setPen(QtGui.QColor("#fde047" if is_sel else "#cbd5e1"))
                painter.drawText(QtCore.QPointF(mid_p.x() + 4, mid_p.y() - 4), tag)

        # Draw perimeter control points
        role_cols = {
            "high_mast": QtGui.QColor("#f59e0b"),
            "low_anchor": QtGui.QColor("#38bdf8"),
            "wall_pin": QtGui.QColor("#cbd5e1"),
        }
        painter.setFont(QtGui.QFont("Sans", 8, QtGui.QFont.Bold))
        for p in self.spec.points:
            sp = self._w2s(p.x_m, p.y_m)
            is_sel = (p.point_id == self.selected_point_id)
            r = 8.0 if is_sel else 6.0
            painter.setBrush(role_cols.get(p.role, QtGui.QColor("#f59e0b")))
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff" if is_sel else "#0f172a"), 2.2 if is_sel else 1.4))
            painter.drawEllipse(sp, r, r)
            painter.setPen(QtGui.QColor("#f8fafc"))
            painter.drawText(QtCore.QPointF(sp.x() + 9, sp.y() - 6), f"{p.point_id} ({p.z_m:.1f}m)")

        # Draw interior high masts / conic rings
        for ip in self.spec.interior_points:
            sp = self._w2s(ip.x_m, ip.y_m)
            is_sel = (ip.point_id == self.selected_point_id)
            if ip.role == "conic_ring":
                r_px = max(8.0, ip.ring_radius_m * self._scale)
                painter.setBrush(QtCore.Qt.NoBrush)
                painter.setPen(QtGui.QPen(QtGui.QColor("#f472b6"), 1.8, QtCore.Qt.DashLine))
                painter.drawEllipse(sp, r_px, r_px)
            painter.setBrush(QtGui.QColor("#ec4899"))
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff" if is_sel else "#0f172a"), 2.2 if is_sel else 1.4))
            painter.drawEllipse(sp, 8.5 if is_sel else 6.5, 8.5 if is_sel else 6.5)
            painter.setPen(QtGui.QColor("#fbcfe8"))
            painter.drawText(QtCore.QPointF(sp.x() + 10, sp.y() + 4), f"{ip.point_id} ({ip.z_m:.1f}m)")

        # Active sketch polygon overlay
        if self.tool_mode == "sketch" and self._sketch_pts:
            painter.setPen(QtGui.QPen(QtGui.QColor("#22c55e"), 2.2, QtCore.Qt.DashLine))
            s_pts = [self._w2s(x, y) for x, y in self._sketch_pts]
            for i in range(len(s_pts) - 1):
                painter.drawLine(s_pts[i], s_pts[i + 1])
            if self._hover_world is not None:
                painter.drawLine(s_pts[-1], self._w2s(*self._hover_world))
            for idx, sp in enumerate(s_pts):
                painter.setBrush(QtGui.QColor("#22c55e" if idx > 0 else "#facc15"))
                painter.drawEllipse(sp, 6.0, 6.0)

        # Header & Legend overlays
        painter.setFont(QtGui.QFont("Sans", 8, QtGui.QFont.Bold))
        painter.setPen(QtGui.QColor("#94a3b8"))
        mode_hint = {
            "drag": "Drag Points (XY) • Wheel = Height (Z) • Click Edge = Sag/Beam/Arch",
            "sketch": f"SKETCH MODE: Click corners ({len(self._sketch_pts)} placed) • Click P1 or Right-Click to close",
            "add_mast": "DROP INTERIOR MAST: Click inside membrane to place new conic/flying mast",
        }.get(self.tool_mode, "")
        painter.drawText(10, 18, mode_hint)
        # Compact color-coded legend (fits comfortably inside canvas width without clipping)
        leg_items = [
            ("#f59e0b", "● High"),
            ("#38bdf8", "● Low"),
            ("#f472b6", "● Mast"),
            ("#38bdf8", "— Cable"),
            ("#fb923c", "— Arch"),
            ("#94a3b8", "(Alt=Free)"),
        ]
        lx = 10
        fm = painter.fontMetrics()
        for col_hex, txt in leg_items:
            painter.setPen(QtGui.QColor(col_hex))
            painter.drawText(lx, h - 9, txt)
            lx += fm.horizontalAdvance(txt) + 12


class FormfinderStudioDialog(QtWidgets.QDialog):
    """Formfinder-style interactive parametric tensile membrane designer workspace."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setWindowTitle("Formfinder Parametric Membrane Studio — Pure NURBS Design")
        self.setMinimumSize(1020, 680)

        self._spec: FormfinderSpec = self._load_initial_spec()
        self._last_res: Optional[FormfinderSolveResult] = None
        self._syncing = False
        self._build_ui()
        self._sync_ui_from_spec()
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _load_initial_spec(self) -> FormfinderSpec:
        study = get_active_tensile_study()
        if study is not None and getattr(study, "FormfinderSpecJSON", ""):
            try:
                return FormfinderSpec.from_dict(json.loads(study.FormfinderSpecJSON))
            except Exception:
                pass
        return create_formfinder_template("hypar_4pt")

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(8)

        hdr = QtWidgets.QLabel(
            "<b style='font-size:14px;'>Formfinder Parametric Membrane Studio</b> "
            "<span style='color:#94a3b8;'>— Drag High/Low Points, Split Edges, Per-Edge Cable Sag &amp; "
            "Smooth Analytical NURBS (Mesh Later via Mesher for FEA / FEM / Fluid CFD)</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(10)

        # ---- LEFT COLUMN: Interactive 2D Plan + Quick Sculpt Bar + Status Card ----
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(6)

        self.canvas = FormfinderPlanCanvas(self)
        self.canvas.spec_changed.connect(self._on_canvas_spec_changed)
        self.canvas.selection_changed.connect(self._sync_point_and_edge_editors)
        left.addWidget(self.canvas, 1)

        # Sculpt Action Toolbar Row 1
        trow1 = QtWidgets.QHBoxLayout()
        trow1.setSpacing(4)
        self.btn_mode_drag = QtWidgets.QPushButton("Select / Drag")
        self.btn_mode_drag.setCheckable(True)
        self.btn_mode_drag.setChecked(True)
        self.btn_mode_drag.clicked.connect(lambda: self._set_canvas_mode("drag"))

        self.btn_mode_sketch = QtWidgets.QPushButton("Sketch Poly")
        self.btn_mode_sketch.setToolTip("Sketch a custom closed boundary polygon directly on the plan canvas")
        self.btn_mode_sketch.setCheckable(True)
        self.btn_mode_sketch.clicked.connect(lambda: self._set_canvas_mode("sketch"))

        self.btn_add_mast = QtWidgets.QPushButton("+ Mast")
        self.btn_add_mast.setToolTip("Drop a new interior conic / flying mast inside the membrane")
        self.btn_add_mast.setCheckable(True)
        self.btn_add_mast.clicked.connect(lambda: self._set_canvas_mode("add_mast"))

        self.btn_split_edge = QtWidgets.QPushButton("+ Split Edge")
        self.btn_split_edge.setToolTip("Insert a new draggable anchor point at the midpoint of the selected edge")
        self.btn_split_edge.clicked.connect(self._on_split_edge)

        self.btn_del_pt = QtWidgets.QPushButton("Delete Pt")
        self.btn_del_pt.clicked.connect(self._on_delete_point)

        for b in (self.btn_mode_drag, self.btn_mode_sketch, self.btn_add_mast, self.btn_split_edge, self.btn_del_pt):
            b.setStyleSheet("padding: 4px 8px;")
            trow1.addWidget(b)
        left.addLayout(trow1)

        # Sculpt Action Toolbar Row 2
        trow2 = QtWidgets.QHBoxLayout()
        trow2.setSpacing(6)
        self.btn_3d_drag = QtWidgets.QPushButton("3D Drag Handles")
        self.btn_3d_drag.setCheckable(True)
        self.btn_3d_drag.clicked.connect(self._on_toggle_3d_dragger)

        self.live_chk = QtWidgets.QCheckBox("Live Smooth NURBS")
        self.live_chk.setChecked(True)

        self.snap_combo = QtWidgets.QComboBox()
        self.snap_combo.addItem("Snap 0.25 m", 0.25)
        self.snap_combo.addItem("Snap 0.50 m", 0.50)
        self.snap_combo.addItem("Snap 0.10 m", 0.10)
        self.snap_combo.addItem("Free (Off)", 0.0)
        self.snap_combo.currentIndexChanged.connect(self._on_snap_changed)

        trow2.addWidget(self.btn_3d_drag)
        trow2.addWidget(self.live_chk)
        trow2.addWidget(self.snap_combo)
        trow2.addStretch(1)
        left.addLayout(trow2)

        # Live Formfinder Readout Card
        self.summary_card = QtWidgets.QLabel()
        self.summary_card.setWordWrap(True)
        self.summary_card.setStyleSheet(
            "background: #0f172a; color: #e2e8f0; border: 1px solid #334155;"
            "border-radius: 6px; padding: 8px 10px; font-size: 11px;"
        )
        left.addWidget(self.summary_card)

        split.addLayout(left, 7)

        # ---- RIGHT COLUMN: 3 Crisp Formfinder Tabs ----
        self.tabs = QtWidgets.QTabWidget()

        # TAB 1: Base Template, Point Coordinates & Per-Edge Sag / Type
        t1 = QtWidgets.QWidget()
        l1 = QtWidgets.QVBoxLayout(t1)
        l1.setSpacing(8)

        tpl_box = QtWidgets.QGroupBox("Formfinder Base Form")
        tpl_f = QtWidgets.QFormLayout(tpl_box)
        self.template_combo = QtWidgets.QComboBox()
        for tid, info in FORMFINDER_TEMPLATES.items():
            self.template_combo.addItem(f"{info['name']} [{info['category']}]", tid)
        self.template_combo.currentIndexChanged.connect(self._on_template_changed)
        tpl_f.addRow("Template:", self.template_combo)
        l1.addWidget(tpl_box)

        pt_box = QtWidgets.QGroupBox("Selected Control Point (Drag or Type)")
        pt_f = QtWidgets.QFormLayout(pt_box)
        self.pt_combo = QtWidgets.QComboBox()
        self.pt_combo.currentIndexChanged.connect(self._on_pt_combo_changed)
        pt_f.addRow("Point:", self.pt_combo)

        self.pt_role_combo = QtWidgets.QComboBox()
        self.pt_role_combo.currentIndexChanged.connect(self._on_point_edited)
        pt_f.addRow("Support Type:", self.pt_role_combo)

        xyz_row = QtWidgets.QHBoxLayout()
        self.pt_x_spin = QtWidgets.QDoubleSpinBox()
        self.pt_y_spin = QtWidgets.QDoubleSpinBox()
        self.pt_z_spin = QtWidgets.QDoubleSpinBox()
        for sp, lo, hi, pref in ((self.pt_x_spin, -60.0, 60.0, "X:"), (self.pt_y_spin, -60.0, 60.0, "Y:"), (self.pt_z_spin, 0.0, 35.0, "Z:")):
            sp.setRange(lo, hi)
            sp.setSingleStep(0.25)
            sp.setDecimals(2)
            sp.setPrefix(pref)
            sp.setSuffix("m")
            sp.valueChanged.connect(self._on_point_edited)
            xyz_row.addWidget(sp)
        pt_f.addRow("Coords:", xyz_row)

        self.pt_aux_spin = QtWidgets.QDoubleSpinBox()
        self.pt_aux_spin.setRange(0.0, 25.0)
        self.pt_aux_spin.setSingleStep(1.0)
        self.pt_aux_spin.setValue(12.0)
        self.pt_aux_spin.valueChanged.connect(self._on_point_edited)
        self.pt_aux_lbl = QtWidgets.QLabel("Mast Rake:")
        pt_f.addRow(self.pt_aux_lbl, self.pt_aux_spin)
        l1.addWidget(pt_box)

        edge_box = QtWidgets.QGroupBox("Selected Boundary Edge (Per-Edge Control)")
        ef = QtWidgets.QFormLayout(edge_box)
        self.edge_combo = QtWidgets.QComboBox()
        self.edge_combo.currentIndexChanged.connect(self._on_edge_combo_changed)
        ef.addRow("Edge:", self.edge_combo)

        self.edge_type_combo = QtWidgets.QComboBox()
        self.edge_type_combo.addItem("Cable Edge (Scalloped Catenary)", "cable")
        self.edge_type_combo.addItem("Fixed Rigid Edge (Steel Beam / Wall)", "fixed_beam")
        self.edge_type_combo.addItem("Curved Parabolic Arch Edge", "arch")
        self.edge_type_combo.currentIndexChanged.connect(self._on_edge_edited)
        ef.addRow("Edge Type:", self.edge_type_combo)

        sag_row = QtWidgets.QHBoxLayout()
        self.edge_sag_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.edge_sag_slider.setRange(20, 200)
        self.edge_sag_spin = QtWidgets.QDoubleSpinBox()
        self.edge_sag_spin.setRange(2.0, 20.0)
        self.edge_sag_spin.setSingleStep(0.5)
        self.edge_sag_spin.setSuffix(" %")
        self.edge_sag_slider.valueChanged.connect(lambda v: self.edge_sag_spin.setValue(v / 10.0))
        self.edge_sag_spin.valueChanged.connect(self._on_edge_sag_changed)
        sag_row.addWidget(self.edge_sag_slider, 1)
        sag_row.addWidget(self.edge_sag_spin)
        ef.addRow("Cable Sag:", sag_row)

        self.edge_arch_spin = QtWidgets.QDoubleSpinBox()
        self.edge_arch_spin.setRange(0.2, 8.0)
        self.edge_arch_spin.setSingleStep(0.2)
        self.edge_arch_spin.setSuffix(" m")
        self.edge_arch_spin.valueChanged.connect(self._on_edge_edited)
        ef.addRow("Arch Rise:", self.edge_arch_spin)
        l1.addWidget(edge_box)
        l1.addStretch(1)
        self.tabs.addTab(t1, "1. Form && Points")

        # TAB 2: Material, Anisotropic Prestress & Pure Parametric CAD Options
        t2 = QtWidgets.QWidget()
        f2 = QtWidgets.QFormLayout(t2)
        f2.setSpacing(8)

        self.mat_combo = QtWidgets.QComboBox()
        for m in MEMBRANE_MATERIALS:
            self.mat_combo.addItem(f"{m.name} (Roll {m.roll_width_m:.2f} m)", m.id)
        self.mat_combo.currentIndexChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Membrane:", self.mat_combo)

        self.cable_combo = QtWidgets.QComboBox()
        for c in CABLE_MATERIALS:
            self.cable_combo.addItem(c.name, c.id)
        self.cable_combo.currentIndexChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Edge Cable:", self.cable_combo)

        self.pole_combo = QtWidgets.QComboBox()
        for p in POLE_MATERIALS:
            self.pole_combo.addItem(p.name, p.id)
        self.pole_combo.currentIndexChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Mast / Arch:", self.pole_combo)

        self.warp_spin = QtWidgets.QDoubleSpinBox()
        self.warp_spin.setRange(0.2, 20.0)
        self.warp_spin.setSingleStep(0.5)
        self.warp_spin.setSuffix(" kN/m")
        self.warp_spin.valueChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Warp Prestress:", self.warp_spin)

        self.weft_spin = QtWidgets.QDoubleSpinBox()
        self.weft_spin.setRange(0.2, 20.0)
        self.weft_spin.setSingleStep(0.5)
        self.weft_spin.setSuffix(" kN/m")
        self.weft_spin.valueChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Weft Prestress:", self.weft_spin)

        self.weave_spin = QtWidgets.QDoubleSpinBox()
        self.weave_spin.setRange(0.0, 180.0)
        self.weave_spin.setSingleStep(15.0)
        self.weave_spin.setSuffix("°")
        self.weave_spin.valueChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Weave Angle:", self.weave_spin)

        self.pressure_spin = QtWidgets.QDoubleSpinBox()
        self.pressure_spin.setRange(0.0, 1500.0)
        self.pressure_spin.setSingleStep(50.0)
        self.pressure_spin.setSuffix(" Pa")
        self.pressure_spin.valueChanged.connect(self._on_material_prestress_changed)
        f2.addRow("Pneumatic P:", self.pressure_spin)

        self.dens_spin = QtWidgets.QSpinBox()
        self.dens_spin.setRange(6, 20)
        self.dens_spin.setValue(12)
        self.dens_spin.valueChanged.connect(self._on_material_prestress_changed)
        f2.addRow("NURBS Poles:", self.dens_spin)

        hw_row = QtWidgets.QHBoxLayout()
        self.auto_masts_chk = QtWidgets.QCheckBox("Auto Steel Masts")
        self.auto_masts_chk.setChecked(True)
        self.auto_masts_chk.toggled.connect(self._on_material_prestress_changed)
        self.auto_guys_chk = QtWidgets.QCheckBox("Auto Guy Cables")
        self.auto_guys_chk.setChecked(True)
        self.auto_guys_chk.toggled.connect(self._on_material_prestress_changed)
        hw_row.addWidget(self.auto_masts_chk)
        hw_row.addWidget(self.auto_guys_chk)
        f2.addRow("3D Hardware:", hw_row)

        cad_note = QtWidgets.QLabel(
            "<span style='color:#38bdf8;'><b>Pure Parametric NURBS CAD Mode:</b></span> "
            "Generates a clean analytical B-Spline CAD surface + 3D masts/cables with "
            "<b>zero mesh clutter</b>. Use the <b>Mesher</b> button whenever ready for FEA, Modern FEM, or Fluid CFD."
        )
        cad_note.setWordWrap(True)
        f2.addRow("", cad_note)

        self.tabs.addTab(t2, "2. Prestress")

        # TAB 3: Support Reactions & Formfinder Hardware Sizing
        t3 = QtWidgets.QWidget()
        l3 = QtWidgets.QVBoxLayout(t3)
        self.react_table = QtWidgets.QTableWidget(0, 5)
        self.react_table.setHorizontalHeaderLabels(["Point", "Role", "Z (m)", "R (kN)", "Recommended Size"])
        self.react_table.horizontalHeader().setStretchLastSection(True)
        self.react_table.verticalHeader().setVisible(False)
        self.react_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l3.addWidget(self.react_table, 1)

        btn_mesh_tab = QtWidgets.QPushButton("Open Mesher → FEA / Modern FEM / Fluid CFD...")
        btn_mesh_tab.setMinimumHeight(32)
        btn_mesh_tab.clicked.connect(self._open_mesher_dialog)
        l3.addWidget(btn_mesh_tab)
        self.tabs.addTab(t3, "3. Forces && Sizing")

        split.addWidget(self.tabs, 5)
        root.addLayout(split, 1)

        # Bottom Action Footer
        foot = QtWidgets.QHBoxLayout()
        self.btn_build = QtWidgets.QPushButton("Solve Form && Build Smooth NURBS CAD")
        self.btn_build.setMinimumHeight(34)
        self.btn_build.setStyleSheet(
            "QPushButton { background: #0284c7; color: #ffffff; font-weight: bold; border-radius: 5px; padding: 6px 14px; }"
            "QPushButton:hover { background: #0369a1; }"
        )
        self.btn_build.clicked.connect(lambda: self._solve_and_update_3d(live_preview=False, show_progress=True))

        self.btn_mesher = QtWidgets.QPushButton("Mesher → FEA / FEM / CFD...")
        self.btn_mesher.setMinimumHeight(34)
        self.btn_mesher.setStyleSheet(
            "QPushButton { background: #059669; color: #ffffff; font-weight: bold; border-radius: 5px; padding: 6px 12px; }"
            "QPushButton:hover { background: #047857; }"
        )
        self.btn_mesher.clicked.connect(self._open_mesher_dialog)

        btn_close = QtWidgets.QPushButton("Close")
        btn_close.setMinimumHeight(34)
        btn_close.clicked.connect(self.accept)

        foot.addWidget(self.btn_build, 2)
        foot.addWidget(self.btn_mesher, 1)
        foot.addWidget(btn_close)
        root.addLayout(foot)

    def _set_canvas_mode(self, mode: str) -> None:
        self.btn_mode_drag.setChecked(mode == "drag")
        self.btn_mode_sketch.setChecked(mode == "sketch")
        self.btn_add_mast.setChecked(mode == "add_mast")
        self.canvas.set_tool_mode(mode)

    def _on_snap_changed(self) -> None:
        self.canvas.snap_step_m = float(self.snap_combo.currentData() or 0.0)

    def _sync_ui_from_spec(self) -> None:
        self._syncing = True
        try:
            idx_t = self.template_combo.findData(self._spec.template_id)
            if idx_t >= 0:
                self.template_combo.setCurrentIndex(idx_t)

            for combo, val in (
                (self.mat_combo, self._spec.material_id),
                (self.cable_combo, self._spec.cable_id),
                (self.pole_combo, self._spec.pole_id),
            ):
                i = combo.findData(val)
                if i >= 0:
                    combo.setCurrentIndex(i)

            self.warp_spin.setValue(float(self._spec.prestress_warp_kn_m))
            self.weft_spin.setValue(float(self._spec.prestress_weft_kn_m))
            self.weave_spin.setValue(float(self._spec.weave_angle_deg))
            self.pressure_spin.setValue(float(self._spec.internal_pressure_pa))
            self.dens_spin.setValue(int(self._spec.grid_density))
            self.auto_masts_chk.setChecked(bool(self._spec.auto_masts))
            self.auto_guys_chk.setChecked(bool(self._spec.auto_guys))
        finally:
            self._syncing = False
        self._sync_point_and_edge_editors()

    def _sync_point_and_edge_editors(self) -> None:
        self._syncing = True
        try:
            # Repopulate Point selector
            self.pt_combo.clear()
            for p in self._spec.points:
                self.pt_combo.addItem(f"{p.point_id} — Perimeter ({p.role})", p.point_id)
            for ip in self._spec.interior_points:
                self.pt_combo.addItem(f"{ip.point_id} — Interior ({ip.role})", ip.point_id)
            idx_p = self.pt_combo.findData(self.canvas.selected_point_id)
            if idx_p >= 0:
                self.pt_combo.setCurrentIndex(idx_p)
            elif self.pt_combo.count() > 0:
                self.pt_combo.setCurrentIndex(0)
                self.canvas.selected_point_id = str(self.pt_combo.currentData())

            pid = self.canvas.selected_point_id
            found_perim = next((p for p in self._spec.points if p.point_id == pid), None)
            found_int = next((ip for ip in self._spec.interior_points if ip.point_id == pid), None)

            self.pt_role_combo.clear()
            if found_perim is not None:
                self.pt_role_combo.addItem("High Mast (Steel Pole + Guys)", "high_mast")
                self.pt_role_combo.addItem("Low Anchor (Tie-Down / Short Post)", "low_anchor")
                self.pt_role_combo.addItem("Wall / Facade Pin Bracket", "wall_pin")
                ir = self.pt_role_combo.findData(found_perim.role)
                if ir >= 0:
                    self.pt_role_combo.setCurrentIndex(ir)
                self.pt_x_spin.setValue(found_perim.x_m)
                self.pt_y_spin.setValue(found_perim.y_m)
                self.pt_z_spin.setValue(found_perim.z_m)
                self.pt_aux_lbl.setText("Mast Rake:")
                self.pt_aux_spin.setRange(0.0, 25.0)
                self.pt_aux_spin.setSingleStep(1.0)
                self.pt_aux_spin.setSuffix("°")
                self.pt_aux_spin.setValue(found_perim.mast_tilt_deg)
            elif found_int is not None:
                self.pt_role_combo.addItem("Conic Bale Ring + Mast", "conic_ring")
                self.pt_role_combo.addItem("Flying Mast Peak", "flying_mast")
                self.pt_role_combo.addItem("Push-Up Dome Point", "push_up_point")
                ir = self.pt_role_combo.findData(found_int.role)
                if ir >= 0:
                    self.pt_role_combo.setCurrentIndex(ir)
                self.pt_x_spin.setValue(found_int.x_m)
                self.pt_y_spin.setValue(found_int.y_m)
                self.pt_z_spin.setValue(found_int.z_m)
                self.pt_aux_lbl.setText("Ring Radius:")
                self.pt_aux_spin.setRange(0.15, 1.8)
                self.pt_aux_spin.setSingleStep(0.05)
                self.pt_aux_spin.setSuffix(" m")
                self.pt_aux_spin.setValue(found_int.ring_radius_m)

            # Repopulate Edge selector
            self._spec.ensure_edges_synced()
            self.edge_combo.clear()
            n_p = len(self._spec.points)
            for k in range(n_p):
                pa = self._spec.points[k].point_id
                pb = self._spec.points[(k + 1) % n_p].point_id
                self.edge_combo.addItem(f"Edge {k + 1}: {pa} → {pb}", k)
            e_idx = max(0, min(n_p - 1, self.canvas.selected_edge_idx))
            self.edge_combo.setCurrentIndex(e_idx)
            es = self._spec.edges[e_idx]
            ie = self.edge_type_combo.findData(es.edge_type)
            if ie >= 0:
                self.edge_type_combo.setCurrentIndex(ie)
            self.edge_sag_spin.setValue(es.sag_pct)
            self.edge_sag_slider.setValue(int(round(es.sag_pct * 10.0)))
            self.edge_sag_spin.setEnabled(es.edge_type == "cable")
            self.edge_sag_slider.setEnabled(es.edge_type == "cable")
            self.edge_arch_spin.setValue(es.arch_rise_m)
            self.edge_arch_spin.setEnabled(es.edge_type == "arch")
        finally:
            self._syncing = False

    def _on_template_changed(self) -> None:
        if self._syncing:
            return
        tid = str(self.template_combo.currentData() or "hypar_4pt")
        self._spec = create_formfinder_template(tid)
        self.canvas.selected_point_id = self._spec.points[0].point_id
        self.canvas.selected_edge_idx = 0
        self._sync_ui_from_spec()
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_pt_combo_changed(self) -> None:
        if self._syncing:
            return
        pid = self.pt_combo.currentData()
        if pid:
            self.canvas.selected_point_id = str(pid)
            self._sync_point_and_edge_editors()
            self.canvas.update()

    def _on_edge_combo_changed(self) -> None:
        if self._syncing:
            return
        e_idx = self.edge_combo.currentData()
        if e_idx is not None:
            self.canvas.selected_edge_idx = int(e_idx)
            self._sync_point_and_edge_editors()
            self.canvas.update()

    def _on_point_edited(self) -> None:
        if self._syncing:
            return
        pid = self.canvas.selected_point_id
        move_formfinder_point(self._spec, pid, self.pt_x_spin.value(), self.pt_y_spin.value(), self.pt_z_spin.value())
        role = self.pt_role_combo.currentData()
        if role:
            set_formfinder_point_role(self._spec, pid, str(role))
        for p in self._spec.points:
            if p.point_id == pid:
                p.mast_tilt_deg = float(self.pt_aux_spin.value())
        for ip in self._spec.interior_points:
            if ip.point_id == pid:
                ip.ring_radius_m = float(self.pt_aux_spin.value())
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_edge_sag_changed(self, val: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        self.edge_sag_slider.setValue(int(round(val * 10.0)))
        self._syncing = False
        self._on_edge_edited()

    def _on_edge_edited(self) -> None:
        if self._syncing:
            return
        e_idx = self.canvas.selected_edge_idx
        etype = str(self.edge_type_combo.currentData() or "cable")
        set_formfinder_edge_properties(
            self._spec,
            e_idx,
            edge_type=etype,
            sag_pct=self.edge_sag_spin.value(),
            arch_rise_m=self.edge_arch_spin.value(),
        )
        self.edge_sag_spin.setEnabled(etype == "cable")
        self.edge_sag_slider.setEnabled(etype == "cable")
        self.edge_arch_spin.setEnabled(etype == "arch")
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_material_prestress_changed(self) -> None:
        if self._syncing:
            return
        self._spec.material_id = str(self.mat_combo.currentData() or "pvc_type3_1002")
        self._spec.cable_id = str(self.cable_combo.currentData() or "cable_ss_12")
        self._spec.pole_id = str(self.pole_combo.currentData() or "steel_chs_139")
        self._spec.prestress_warp_kn_m = float(self.warp_spin.value())
        self._spec.prestress_weft_kn_m = float(self.weft_spin.value())
        self._spec.weave_angle_deg = float(self.weave_spin.value())
        self._spec.internal_pressure_pa = float(self.pressure_spin.value())
        self._spec.grid_density = int(self.dens_spin.value())
        self._spec.auto_masts = bool(self.auto_masts_chk.isChecked())
        self._spec.auto_guys = bool(self.auto_guys_chk.isChecked())
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_split_edge(self) -> None:
        new_id = split_formfinder_edge(self._spec, self.canvas.selected_edge_idx)
        self.canvas.selected_point_id = new_id
        self._sync_point_and_edge_editors()
        self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_delete_point(self) -> None:
        if delete_formfinder_point(self._spec, self.canvas.selected_point_id):
            self.canvas.selected_point_id = self._spec.points[0].point_id
            self.canvas.selected_edge_idx = 0
            self._sync_point_and_edge_editors()
            self._solve_and_update_3d(live_preview=False, show_progress=False)

    def _on_canvas_spec_changed(self, live_preview: bool) -> None:
        if live_preview and not self.live_chk.isChecked():
            return
        self._solve_and_update_3d(live_preview=live_preview, show_progress=False)

    def _on_toggle_3d_dragger(self) -> None:
        doc = FreeCAD.ActiveDocument
        if doc is None:
            self.btn_3d_drag.setChecked(False)
            return
        study = get_active_tensile_study(doc)
        if study is None:
            self._solve_and_update_3d(live_preview=False, show_progress=False)
            study = get_active_tensile_study(doc)

        def _on_3d_updated(sp: FormfinderSpec, res: FormfinderSolveResult):
            self._spec = sp
            self._last_res = res
            self.canvas.set_data(self._spec, res)
            self._sync_point_and_edge_editors()
            self._update_summary_and_reactions(res)

        active = toggle_formfinder_3d_dragger(doc, study, self._spec, on_updated=_on_3d_updated)
        self.btn_3d_drag.setChecked(active)

    def _solve_and_update_3d(self, live_preview: bool = False, show_progress: bool = False) -> None:
        doc = FreeCAD.ActiveDocument
        if doc is None:
            doc = FreeCAD.newDocument("FormfinderProject")

        if show_progress:
            def _work(cb):
                res = solve_formfinder_membrane(
                    self._spec,
                    live_preview=False,
                    progress_cb=lambda p, m: cb(int(0.75 * p), m),
                )
                build_formfinder_scene(
                    doc,
                    self._spec,
                    solve_res=res,
                    study_name="TensileStudy",
                    pure_parametric=True,
                    progress_cb=cb,
                )
                return res

            res = run_with_tensile_progress(
                "Formfinder Parametric Membrane Solve",
                _work,
                parent=self,
                subtitle=f"{self._spec.name} ({len(self._spec.points)} corners)",
                auto_close=True,
                summary_fn=lambda r: r.summary if r is not None else "Done",
            )
            if res is None:
                return
        else:
            res = solve_formfinder_membrane(self._spec, live_preview=live_preview)
            build_formfinder_scene(
                doc,
                self._spec,
                solve_res=res,
                study_name="TensileStudy",
                pure_parametric=True,
                recompute_doc=not live_preview,
            )

        self._last_res = res
        self.canvas.set_data(self._spec, res)
        self._update_summary_and_reactions(res)

        if not live_preview:
            try:
                from .ui_panels import refresh_tensile_inspector_if_open

                refresh_tensile_inspector_if_open()
            except Exception:
                pass
            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                try:
                    FreeCADGui.ActiveDocument.ActiveView.fitAll()
                except Exception:
                    pass

    def _update_summary_and_reactions(self, res: FormfinderSolveResult) -> None:
        curv_col = "#f59e0b" if res.ponding_warning else "#10b981"
        curv_txt = "Ponding / Flat Risk!" if res.ponding_warning else "Double-Curved Anticlastic OK"
        self.summary_card.setText(
            f"<b style='color:#38bdf8;'>{self._spec.name}</b>  "
            f"<span style='color:#10b981;'>[Pure Parametric NURBS • Zero Mesh Clutter]</span><br>"
            f"Area: <b>{res.area_m2:.1f} m²</b> (Shade {res.projected_area_m2:.1f} m²) | "
            f"Perim: <b>{res.perimeter_m:.1f} m</b> | "
            f"Prestress: <b>{self._spec.prestress_warp_kn_m:.1f}/{self._spec.prestress_weft_kn_m:.1f} kN/m</b> @ {self._spec.weave_angle_deg:.0f}°<br>"
            f"Curvature: <span style='color:{curv_col}; font-weight:bold;'>{curv_txt}</span> | "
            f"Recommended: <b>{res.recommended_mast_profile}</b> &amp; <b>Ø{res.recommended_cable_mm} mm</b> cable ({res.solve_ms:.0f} ms)"
        )

        self.react_table.setRowCount(len(res.reactions))
        for r_i, rc in enumerate(res.reactions):
            vals = [
                rc.point_id,
                rc.role.replace("_", " ").title(),
                f"{rc.xyz_m[2]:.2f}",
                f"{rc.resultant_kn:.1f}",
                f"{rc.recommended_mast} / Ø{rc.recommended_cable_mm}mm",
            ]
            for c_i, txt in enumerate(vals):
                self.react_table.setItem(r_i, c_i, QtWidgets.QTableWidgetItem(txt))
        self.react_table.resizeColumnsToContents()

    def _open_mesher_dialog(self) -> None:
        from .tensile_mesher_ui import TensileMesherDialog

        study = get_active_tensile_study()
        dlg = TensileMesherDialog(parent=self, study=study)
        dlg.exec()
