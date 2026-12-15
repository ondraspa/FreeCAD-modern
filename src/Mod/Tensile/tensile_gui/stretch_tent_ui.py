# SPDX-License-Identifier: LGPL-2.1-or-later

"""Dedicated Freeform Stretch Tent Design Workspace GUI with live 2D Pole Plan Canvas,
Adjusted Elastic Stretch Form-Finding, and Full Stretch Rigging Kit Configurator.
"""

from __future__ import annotations

import json
import math
import os
from typing import List, Optional

import FreeCAD
import FreeCADGui
import numpy as np
from PySide import QtCore, QtGui, QtWidgets

from tensile_core.cad_builder import (
    create_or_update_tensile_study,
    get_active_tensile_study,
    set_calculation_mesh_visibility,
)
from tensile_core.form_finding import solve_form_finding
from tensile_core.freeform_rigging_catalog import FREEFORM_POLE_SOCK_COLORS
from tensile_core.materials import get_membrane_material
from tensile_core.presets import PRESET_CATALOG, generate_preset
from tensile_core.stretch_physics import (
    SITE_TERRAIN_MODES,
    SiteObstacleSpec,
    SiteTerrainConfig,
    eval_terrain_z_array,
)
from tensile_core.stretch_sun_and_field import (
    SITE_LOCATIONS,
    DailyShadeProfile,
    ShadeSnapshot,
    clear_3d_shade_overlay,
    export_crew_field_sheet_html,
    simulate_daily_shade_profile,
    simulate_shade_at_time,
    update_3d_shade_overlay,
)
from tensile_core.stretch_tent import (
    STRETCH_ANCHOR_SYSTEMS,
    STRETCH_FABRIC_COLORS,
    STRETCH_GUY_SYSTEMS,
    STRETCH_POLE_SYSTEMS,
    STRETCH_PRESETS,
    STRETCH_PRESET_CATEGORIES,
    STRETCH_RIGGING_STYLES,
    StretchFormFindingResult,
    StretchPoleSpec,
    StretchTentConfig,
    _apply_stretch_viewport_colors,
    build_stretch_tent_scene,
    create_stretch_preset_config,
    generate_center_pole_grid,
    move_stretch_ground_anchor,
    move_stretch_internal_pole,
    move_stretch_outer_pole_to_patch,
    reset_stretch_rigging_overrides,
    set_stretch_pole_height,
    solve_stretch_form_finding,
)
from tensile_core.stretch_tentbook import generate_en13782_tentbook
from tensile_core.tensile_fea import run_tensile_fea_for_study
from tensile_core.tent_snap import (
    TentSnapConfig,
    TentSnapResult,
    TentStickySnapState,
    compute_tent_height_snap,
    compute_tent_patch_alignment_snap,
    compute_tent_xy_snap,
)
from tensile_core.terrain_scan import (
    ScannedTerrainData,
    TerrainFitOptions,
    auto_fit_tent_to_terrain,
)

from .progress_dialog import run_with_tensile_progress
from .stretch_live_dragger import RigHandle3D, StretchLiveRiggingDragger
from .terrain_scan_ui import ScannedTerrainDialog, _hypsometric_rgb, _pick_nice_step
from .ui_panels import refresh_tensile_inspector_if_open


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
    """Interactive 2D top-down stretch tent plan supporting dragging of ALL rigging parts & live solver feedback."""

    poleSelected = QtCore.Signal(int)
    poleAdded = QtCore.Signal(float, float, str)
    poleMoved = QtCore.Signal(int, float, float)
    riggingDraggedLive = QtCore.Signal(str)
    riggingDragCommitted = QtCore.Signal(str)
    riggingItemSelected = QtCore.Signal(str, str)

    def __init__(self, parent=None, snap_config: Optional[TentSnapConfig] = None):
        super().__init__(parent)
        self.setMinimumSize(270, 240)
        self.setMouseTracking(True)
        self._config: Optional[StretchTentConfig] = None
        self._result: Optional[StretchFormFindingResult] = None
        self._shade_snapshot: Optional[ShadeSnapshot] = None
        self.snap_config: TentSnapConfig = snap_config if snap_config is not None else TentSnapConfig()
        self._sticky_snap: TentStickySnapState = TentStickySnapState()
        self._active_snap: Optional[TentSnapResult] = None
        self._hover_add_xy: Optional[tuple] = None
        self._selected_idx: int = 0
        self._selected_kind: str = "center_pole"
        self._selected_id: str = ""
        self._add_mode: bool = False
        self._add_role: str = "king"
        self._dragging_idx: int = -1
        self._drag_kind: str = ""
        self._drag_target_id: str = ""
        self._drag_extra: str = ""
        self._drag_height_mode: bool = False
        self._drag_start_px: Optional[QtCore.QPointF] = None
        self._drag_start_h: float = 0.0
        self._drag_moved: bool = False
        self._active_patch_side: str = ""
        self._snap_xy: Optional[tuple] = None
        self._hud_msg: str = ""
        self._terrain_cache_key: Optional[tuple] = None
        self._terrain_cache_img: Optional[QtGui.QImage] = None
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def set_snap_config(self, snap_config: TentSnapConfig) -> None:
        self.snap_config = snap_config
        self._sticky_snap.reset()
        self.update()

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

    def set_shade_snapshot(self, snapshot: Optional[ShadeSnapshot]) -> None:
        self._shade_snapshot = snapshot
        self.update()

    def set_add_mode(self, enabled: bool, role: str = "king") -> None:
        self._add_mode = bool(enabled)
        self._add_role = role if role in ("king", "queen") else "king"
        self._hover_add_xy = None
        self._active_snap = None
        self._sticky_snap.reset()
        self.setCursor(QtCore.Qt.CrossCursor if enabled else QtCore.Qt.PointingHandCursor)
        self.update()

    def leaveEvent(self, event):
        if self._hover_add_xy is not None or (self._add_mode and self._active_snap is not None):
            self._hover_add_xy = None
            if not self._drag_kind:
                self._active_snap = None
            self.update()
        super().leaveEvent(event)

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

    def _screen_capture_m(self, px_tol: float = 12.0) -> float:
        sc, _, _ = self._transform_params()
        return max(0.22, min(0.65, px_tol / max(sc, 2.0)))

    def _world_to_px(self, wx: float, wy: float) -> QtCore.QPointF:
        sc, cx, cy = self._transform_params()
        return QtCore.QPointF(cx + wx * sc, cy - wy * sc)

    def _px_to_world(self, pt: QtCore.QPointF) -> tuple:
        sc, cx, cy = self._transform_params()
        return (pt.x() - cx) / sc, (cy - pt.y()) / sc

    def _station_height_m(self, st_id: str) -> float:
        if self._config is not None:
            ov = (self._config.perimeter_overrides or {}).get(st_id)
            if ov is not None and "height_m" in ov:
                return float(ov["height_m"])
        if self._result is not None and self._result.mesh is not None:
            for sd in (self._result.mesh.params or {}).get("side_poles", []):
                if (sd.get("station_id") or sd.get("pole_id")) == st_id:
                    return float(sd.get("height_m", self._config.eave_height_m if self._config else 2.5))
        return 0.35

    def _hit_test_rigging(self, pos: QtCore.QPointF) -> tuple:
        """Return (kind, idx, target_id, extra, current_h_m) or ('', -1, '', '', 0.0)."""
        if self._config is None:
            return "", -1, "", "", 0.0

        best_i = -1
        best_d = 14.0
        for i, p in enumerate(self._config.poles):
            pp = self._world_to_px(p.x_m, p.y_m)
            d = math.hypot(pp.x() - pos.x(), pp.y() - pos.y())
            if d < best_d:
                best_d = d
                best_i = i
        if best_i >= 0:
            p = self._config.poles[best_i]
            return "center_pole", best_i, p.pole_id, p.role, float(p.height_m)

        if self._result is not None:
            sols = list(getattr(self._result, "soldier_poles", None) or [])
            best_s = None
            best_ds = 12.0
            for sp in sols:
                ps = self._world_to_px(sp.x_m, sp.y_m)
                d = math.hypot(ps.x() - pos.x(), ps.y() - pos.y())
                if d < best_ds:
                    best_ds = d
                    best_s = sp
            if best_s is not None:
                return "soldier_pole", -1, best_s.pole_id, best_s.edge_side, float(best_s.height_m)

            # Outer perimeter poles & hem stations
            seen_st = set()
            best_st = ("", "", 0.0)
            best_dst = 12.0
            for ac in self._result.anchor_checks:
                st_id = str(getattr(ac, "station_id", "") or "")
                if not st_id or st_id in seen_st or ac.side == "coupled_seam":
                    continue
                seen_st.add(st_id)
                pt = self._world_to_px(ac.top_xyz_m[0], ac.top_xyz_m[1])
                d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
                if d < best_dst:
                    best_dst = d
                    best_st = (st_id, ac.side, self._station_height_m(st_id))
            if best_st[0]:
                return "outer_pole", -1, best_st[0], best_st[1], best_st[2]

            # Ground anchors (pegs / V-peg forks / 4-peg corner plates)
            best_ac = None
            best_dg = 11.0
            for ac in self._result.anchor_checks:
                okey = str(getattr(ac, "override_key", "") or "")
                if not okey:
                    continue
                pg = self._world_to_px(ac.ground_xyz_m[0], ac.ground_xyz_m[1])
                d = math.hypot(pg.x() - pos.x(), pg.y() - pos.y())
                if d < best_dg:
                    best_dg = d
                    best_ac = ac
            if best_ac is not None:
                return "ground_anchor", -1, str(best_ac.override_key), best_ac.anchor_id, float(best_ac.pullout_kgf)

        return "", -1, "", "", 0.0

    def mousePressEvent(self, event):
        if self._config is None or event.button() != QtCore.Qt.LeftButton:
            return
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        bypass_snap = bool(event.modifiers() & QtCore.Qt.AltModifier)
        if self._add_mode:
            wx, wy = self._px_to_world(pos)
            snap = compute_tent_xy_snap(
                (wx, wy),
                "add_pole",
                self._config,
                res=self._result,
                exclude_id="",
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                capture_radius_m=self._screen_capture_m(),
                bypass=bypass_snap,
            )
            sx, sy = snap.pos_xy
            sx = max(-0.44 * self._config.width_m, min(0.44 * self._config.width_m, sx))
            sy = max(-0.44 * self._config.length_m, min(0.44 * self._config.length_m, sy))
            self._active_snap = None
            self._hover_add_xy = None
            self._sticky_snap.reset()
            self.poleAdded.emit(round(sx, 2), round(sy, 2), self._add_role)
            return

        kind, idx, tid, extra, cur_h = self._hit_test_rigging(pos)
        if not kind:
            return
        self._drag_kind = kind
        self._dragging_idx = idx
        self._drag_target_id = tid
        self._drag_extra = extra
        self._drag_start_h = cur_h
        self._drag_start_px = pos
        self._drag_height_mode = bool(event.modifiers() & QtCore.Qt.ShiftModifier) and kind != "ground_anchor"
        self._drag_moved = False
        self._selected_kind = kind
        self._selected_id = tid
        self._active_patch_side = extra if (kind == "outer_pole" and not self._drag_height_mode) else ""
        self._snap_xy = None
        self._active_snap = None
        self._sticky_snap.reset()
        if kind == "center_pole" and idx >= 0:
            self._selected_idx = idx
            self.poleSelected.emit(idx)
        self.riggingItemSelected.emit(kind, tid)
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        bypass_snap = bool(event.modifiers() & QtCore.Qt.AltModifier)
        if self._config is None or not self._drag_kind:
            if self._config is not None and self._add_mode:
                wx, wy = self._px_to_world(pos)
                snap = compute_tent_xy_snap(
                    (wx, wy),
                    "add_pole",
                    self._config,
                    res=self._result,
                    exclude_id="",
                    snap_cfg=self.snap_config,
                    sticky=self._sticky_snap,
                    capture_radius_m=self._screen_capture_m(),
                    bypass=bypass_snap,
                )
                sx = max(-0.44 * self._config.width_m, min(0.44 * self._config.width_m, snap.pos_xy[0]))
                sy = max(-0.44 * self._config.length_m, min(0.44 * self._config.length_m, snap.pos_xy[1]))
                self._hover_add_xy = (sx, sy)
                self._active_snap = snap if snap.has_snap else None
                snap_tag = f" [{snap.badge}]" if snap.has_snap else (" [FREE]" if bypass_snap else "")
                self._hud_msg = f"+{self._add_role.upper()} @ ({sx:.2f}, {sy:.2f}) m{snap_tag}"
                self.setCursor(QtCore.Qt.CrossCursor)
                self.update()
                return

            kind, _idx, tid, _ex, cur_h = self._hit_test_rigging(pos)
            if kind:
                self.setCursor(QtCore.Qt.SizeAllCursor)
                if kind in ("center_pole", "soldier_pole", "outer_pole"):
                    self.setToolTip(
                        f"{tid} (H={cur_h:.2f}m) — Drag to move/slide (Smart Snap, Alt: Free), Shift+Drag or Wheel for height"
                    )
                else:
                    self.setToolTip(f"Anchor {tid} — Drag to relocate or smart-snap (Alt: Free)")
            else:
                self.setCursor(QtCore.Qt.CrossCursor if self._add_mode else QtCore.Qt.PointingHandCursor)
            return

        if self._drag_height_mode and self._drag_start_px is not None:
            dy_px = pos.y() - self._drag_start_px.y()
            new_h = self._drag_start_h - dy_px * 0.025
            pole_xy = (0.0, 0.0)
            if self._drag_kind == "center_pole" and 0 <= self._dragging_idx < len(self._config.poles):
                p = self._config.poles[self._dragging_idx]
                pole_xy = (float(p.x_m), float(p.y_m))
            h_snap = compute_tent_height_snap(
                new_h,
                self._drag_kind,
                self._drag_target_id,
                pole_xy,
                0.0,
                self._config,
                res=self._result,
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                bypass=bypass_snap,
            )
            snapped_h = h_snap.height_m if h_snap.height_m is not None else new_h
            applied_h = set_stretch_pole_height(self._config, self._drag_target_id, snapped_h, res=self._result)
            self._drag_moved = True
            self._active_snap = h_snap if h_snap.has_snap else None
            snap_tag = f" [{h_snap.badge}]" if h_snap.has_snap else (" [FREE]" if bypass_snap else "")
            self._hud_msg = f"{self._drag_target_id} H: {applied_h:.2f} m{snap_tag}"
            self.riggingDraggedLive.emit(self._hud_msg)
            self.update()
            return

        wx, wy = self._px_to_world(pos)
        cap_m = self._screen_capture_m()
        self._active_snap = None
        if self._drag_kind == "center_pole" and 0 <= self._dragging_idx < len(self._config.poles):
            snap = compute_tent_xy_snap(
                (wx, wy),
                "center_pole",
                self._config,
                res=self._result,
                exclude_id=self._drag_target_id,
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                capture_radius_m=cap_m,
                bypass=bypass_snap,
            )
            cx, cy = move_stretch_internal_pole(self._config, self._drag_target_id, snap.pos_xy[0], snap.pos_xy[1])
            self._active_snap = snap if snap.has_snap else None
            self._drag_moved = True
            snap_tag = f" [{snap.badge}]" if snap.has_snap else (" [FREE]" if bypass_snap else "")
            self._hud_msg = f"{self._drag_target_id} @ ({cx:.2f}, {cy:.2f}) m{snap_tag}"
        elif self._drag_kind == "soldier_pole":
            snap = compute_tent_xy_snap(
                (wx, wy),
                "soldier_pole",
                self._config,
                res=self._result,
                exclude_id=self._drag_target_id,
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                capture_radius_m=cap_m,
                bypass=bypass_snap,
            )
            cx, cy = move_stretch_internal_pole(self._config, self._drag_target_id, snap.pos_xy[0], snap.pos_xy[1])
            self._active_snap = snap if snap.has_snap else None
            self._drag_moved = True
            snap_tag = f" [{snap.badge}]" if snap.has_snap else (" [FREE]" if bypass_snap else "")
            self._hud_msg = f"{self._drag_target_id} Soldier @ ({cx:.2f}, {cy:.2f}) m{snap_tag}"
        elif self._drag_kind == "outer_pole":
            u_val, patch_lbl = move_stretch_outer_pole_to_patch(
                self._config, self._drag_target_id, (wx, wy), res=self._result
            )
            px_s, py_s = wx, wy
            if self._result is not None and getattr(self._result, "perimeter_patches", None):
                best_p = min(
                    self._result.perimeter_patches,
                    key=lambda ptch: math.hypot(float(ptch.x_m) - wx, float(ptch.y_m) - wy),
                    default=None,
                )
                if best_p is not None:
                    px_s, py_s = float(best_p.x_m), float(best_p.y_m)
            psnap = compute_tent_patch_alignment_snap(
                self._drag_target_id,
                (px_s, py_s),
                patch_lbl,
                self._config,
                res=self._result,
                snap_cfg=self.snap_config,
            )
            self._active_snap = psnap if (not bypass_snap and self.snap_config.enabled) else None
            self._drag_moved = True
            self._hud_msg = f"{self._drag_target_id} -> {psnap.badge or f'u={u_val:.3f}'}"
        elif self._drag_kind == "ground_anchor":
            snap = compute_tent_xy_snap(
                (wx, wy),
                "ground_anchor",
                self._config,
                res=self._result,
                exclude_id=self._drag_target_id,
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                capture_radius_m=cap_m,
                bypass=bypass_snap,
            )
            fx, fy, _ = move_stretch_ground_anchor(
                self._config, self._drag_target_id, snap.pos_xy, res=self._result, snap_radius_m=0.0
            )
            self._active_snap = snap if snap.has_snap else None
            self._snap_xy = (fx, fy) if snap.kind in ("site_anchor", "shared_anchor") else None
            self._drag_moved = True
            snap_tag = f" [{snap.badge}]" if snap.has_snap else (" [FREE]" if bypass_snap else "")
            self._hud_msg = f"Anchor {self._drag_extra} @ ({fx:.2f}, {fy:.2f}) m{snap_tag}"

        self.riggingDraggedLive.emit(self._hud_msg)
        self.update()

    def mouseReleaseEvent(self, event):
        if self._drag_kind and self._config is not None:
            kind = self._drag_kind
            idx = self._dragging_idx
            moved = self._drag_moved
            height_mode = self._drag_height_mode
            msg = self._hud_msg or f"Updated {self._drag_target_id}"
            self._drag_kind = ""
            self._dragging_idx = -1
            self._drag_target_id = ""
            self._drag_height_mode = False
            self._drag_moved = False
            self._active_patch_side = ""
            self._snap_xy = None
            self._active_snap = None
            self._sticky_snap.reset()
            self._hud_msg = ""
            self.update()
            if moved:
                if kind == "center_pole" and (not height_mode) and 0 <= idx < len(self._config.poles):
                    p = self._config.poles[idx]
                    self.poleMoved.emit(idx, float(p.x_m), float(p.y_m))
                self.riggingDragCommitted.emit(msg)

    def wheelEvent(self, event):
        if self._config is None:
            super().wheelEvent(event)
            return
        pos = event.position() if hasattr(event, "position") else QtCore.QPointF(event.pos())
        kind, idx, tid, _ex, cur_h = self._hit_test_rigging(pos)
        if kind in ("center_pole", "soldier_pole", "outer_pole"):
            delta_steps = event.angleDelta().y() / 120.0
            if abs(delta_steps) > 1e-3:
                step_h = 0.25 if (self.snap_config.enabled and self.snap_config.snap_height) else 0.15
                new_h = cur_h + (step_h if delta_steps > 0 else -step_h)
                if self.snap_config.enabled and self.snap_config.snap_height:
                    new_h = round(new_h / 0.25) * 0.25
                applied = set_stretch_pole_height(self._config, tid, new_h, res=self._result)
                if kind == "center_pole" and idx >= 0:
                    self._selected_idx = idx
                    self.poleSelected.emit(idx)
                self.riggingDragCommitted.emit(f"{tid} H -> {applied:.2f} m (wheel)")
                event.accept()
                return
        super().wheelEvent(event)

    def _get_terrain_overlay_image(self, cfg: StretchTentConfig, pw: float, pl: float) -> Optional[QtGui.QImage]:
        ter = getattr(cfg, "terrain", None)
        if ter is None or ter.mode == "flat":
            return None
        scan = ter.scanned_terrain if isinstance(ter.scanned_terrain, dict) else None
        scan_fp = (
            (
                scan.get("source_name"),
                scan.get("x_min_m"),
                scan.get("x_max_m"),
                scan.get("y_min_m"),
                scan.get("y_max_m"),
                scan.get("offset_x_m"),
                scan.get("offset_y_m"),
                scan.get("offset_z_m"),
                scan.get("yaw_deg"),
                scan.get("total_scale_x"),
                scan.get("total_scale_y"),
                scan.get("total_scale_z"),
            )
            if scan
            else None
        )
        key = (
            ter.mode,
            round(float(ter.slope_x_pct), 2),
            round(float(ter.slope_y_pct), 2),
            round(float(ter.step_height_m), 2),
            round(float(ter.roughness_m), 2),
            scan_fp,
            round(float(pw), 2),
            round(float(pl), 2),
        )
        if self._terrain_cache_key == key and self._terrain_cache_img is not None:
            return self._terrain_cache_img

        res_x, res_y = 96, 84
        xs = np.linspace(-0.5 * pw, 0.5 * pw, res_x)
        ys = np.linspace(0.5 * pl, -0.5 * pl, res_y)
        XX, YY = np.meshgrid(xs, ys)
        pts = np.column_stack([XX.ravel(), YY.ravel()])
        Z = eval_terrain_z_array(pts, ter, None).reshape((res_y, res_x))
        z_lo, z_hi = float(np.min(Z)), float(np.max(Z))
        relief = max(1.0e-4, z_hi - z_lo)

        cell_x = max(pw / max(1, res_x - 1), 1.0e-4)
        cell_y = max(pl / max(1, res_y - 1), 1.0e-4)
        dz_dy, dz_dx = np.gradient(Z, -cell_y, cell_x)
        nx_v, ny_v, nz_v = -dz_dx * 1.5, -dz_dy * 1.5, np.ones_like(Z)
        inv_l = 1.0 / np.sqrt(nx_v * nx_v + ny_v * ny_v + nz_v * nz_v)
        shade = 0.62 + 0.50 * ((-0.55 * nx_v + 0.55 * ny_v + 0.63 * nz_v) * inv_l)

        c_step = _pick_nice_step(relief, target_ticks=8)
        band = np.floor((Z - z_lo) / max(c_step, 1.0e-5)).astype(np.int32)
        contour = np.zeros_like(band, dtype=bool)
        contour[1:, :] |= band[1:, :] != band[:-1, :]
        contour[:, 1:] |= band[:, 1:] != band[:, :-1]

        rgb = _hypsometric_rgb((Z - z_lo) / relief, shade, contour)
        rgb_c = np.ascontiguousarray(rgb)
        img = QtGui.QImage(rgb_c.data, res_x, res_y, res_x * 3, QtGui.QImage.Format_RGB888).copy()
        self._terrain_cache_key = key
        self._terrain_cache_img = img
        return img

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)

        # Dark CAD drafting background with true world-metric smart-snap grid & subtle centerlines
        painter.fillRect(self.rect(), QtGui.QColor("#0f172a"))
        if self._config is not None:
            sc_g, cx_g, cy_g = self._transform_params()
            g_step = float(self.snap_config.grid_step_m) if (self.snap_config.enabled and self.snap_config.snap_grid and self.snap_config.grid_step_m > 0.0) else 1.0
            # Keep visual grid lines crisp (>= 10 px spacing) even on 30 m mega-tents
            vis_step = g_step
            while vis_step * sc_g < 10.0:
                vis_step *= 2.0
            major_every = max(2, int(round(2.0 / vis_step))) if vis_step < 1.5 else 2
            x_min_w = -cx_g / sc_g
            x_max_w = (self.width() - cx_g) / sc_g
            y_min_w = (cy_g - self.height()) / sc_g
            y_max_w = cy_g / sc_g

            pen_minor = QtGui.QPen(QtGui.QColor("#172236"), 1.0)
            pen_major = QtGui.QPen(QtGui.QColor("#22324d"), 1.0)
            k0_x = int(math.floor(x_min_w / vis_step))
            k1_x = int(math.ceil(x_max_w / vis_step))
            for kx in range(k0_x, k1_x + 1):
                if kx == 0:
                    continue
                px_x = cx_g + (kx * vis_step) * sc_g
                painter.setPen(pen_major if (kx % major_every == 0) else pen_minor)
                painter.drawLine(QtCore.QPointF(px_x, 0), QtCore.QPointF(px_x, self.height()))
            k0_y = int(math.floor(y_min_w / vis_step))
            k1_y = int(math.ceil(y_max_w / vis_step))
            for ky in range(k0_y, k1_y + 1):
                if ky == 0:
                    continue
                px_y = cy_g - (ky * vis_step) * sc_g
                painter.setPen(pen_major if (ky % major_every == 0) else pen_minor)
                painter.drawLine(QtCore.QPointF(0, px_y), QtCore.QPointF(self.width(), px_y))

            # Subtle dashed tent X=0 / Y=0 centerlines when Smart Snap alignment is active
            if self.snap_config.enabled and self.snap_config.snap_alignment:
                pen_cl = QtGui.QPen(QtGui.QColor(56, 189, 248, 48), 1.0, QtCore.Qt.DashDotLine)
                painter.setPen(pen_cl)
                painter.drawLine(QtCore.QPointF(cx_g, 0), QtCore.QPointF(cx_g, self.height()))
                painter.drawLine(QtCore.QPointF(0, cy_g), QtCore.QPointF(self.width(), cy_g))
        else:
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

        # 1. Required Site Plot rectangle (dashed slate) + subtle terrain elevation contour backdrop
        pw = self._result.plot_width_m if self._result else (w + 2.0 * cfg.guy_offset_m)
        pl = self._result.plot_length_m if self._result else (l + 2.0 * cfg.guy_offset_m)
        p_tl = self._world_to_px(-0.5 * pw, 0.5 * pl)
        p_br = self._world_to_px(0.5 * pw, -0.5 * pl)
        plot_rect = QtCore.QRectF(p_tl, p_br)

        ter_img = self._get_terrain_overlay_image(cfg, pw, pl)
        if ter_img is not None:
            painter.save()
            painter.setOpacity(0.42 if (cfg.terrain and cfg.terrain.mode == "scanned") else 0.30)
            painter.drawImage(plot_rect, ter_img)
            painter.restore()

        pen_plot = QtGui.QPen(QtGui.QColor("#64748b"), 1.2, QtCore.Qt.DashLine)
        painter.setPen(pen_plot)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawRect(plot_rect)

        # 1b. Projected Real-Time Solar Shadow Hull & Sun Indicator beneath tent
        if (
            self._shade_snapshot is not None
            and self._shade_snapshot.solar.daylight
            and len(self._shade_snapshot.shadow_hull_2d_m) >= 3
        ):
            sh_poly = QtGui.QPolygonF(
                [self._world_to_px(x, y) for x, y in self._shade_snapshot.shadow_hull_2d_m]
            )
            painter.setBrush(QtGui.QColor(30, 58, 138, 115))
            painter.setPen(QtGui.QPen(QtGui.QColor("#60a5fa"), 1.4, QtCore.Qt.DashLine))
            painter.drawPolygon(sh_poly)
            sx, sy, _ = self._shade_snapshot.solar.sun_vec_local
            hxy = math.hypot(sx, sy)
            if hxy > 1.0e-3:
                ux_s, uy_s = sx / hxy, sy / hxy
                r_sun = max(0.5 * pw, 0.5 * pl) * 1.05
                sun_pt = self._world_to_px(ux_s * r_sun, uy_s * r_sun)
                rim_pt = self._world_to_px(ux_s * 0.45 * min(w, l), uy_s * 0.45 * min(w, l))
                painter.setPen(QtGui.QPen(QtGui.QColor("#facc15"), 1.6, QtCore.Qt.DotLine))
                painter.drawLine(sun_pt, rim_pt)
                painter.setBrush(QtGui.QColor("#fbbf24"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.0))
                painter.drawEllipse(sun_pt, 5.5, 5.5)
                hr_v = self._shade_snapshot.solar.local_hour
                hh_s = int(hr_v)
                mm_s = int(round((hr_v - hh_s) * 60.0))
                painter.setPen(QtGui.QColor("#fde047"))
                painter.drawText(
                    QtCore.QRectF(sun_pt.x() - 28, sun_pt.y() - 18, 56, 12),
                    QtCore.Qt.AlignCenter,
                    f"☀ {hh_s:02d}:{mm_s:02d}",
                )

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
        if cfg.catenary_boundary_rope:
            painter.setPen(QtGui.QPen(QtGui.QColor("#facc15"), 2.4))
        else:
            painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 2.0))
        painter.drawPolygon(poly)

        # 2b. Site Obstacles (Trees, Walls, Boulders)
        font_sm = painter.font()
        font_sm.setPointSize(7)
        font_sm.setBold(True)
        painter.setFont(font_sm)
        for ob in (cfg.obstacles or []):
            op = self._world_to_px(ob.x_m, ob.y_m)
            if ob.kind == "tree":
                cr_px = max(8.0, ob.width_m * sc)
                tr_px = max(3.5, ob.radius_m * sc)
                painter.setBrush(QtGui.QColor(34, 197, 94, 75))
                painter.setPen(QtGui.QPen(QtGui.QColor("#22c55e"), 1.2, QtCore.Qt.DashLine))
                painter.drawEllipse(op, cr_px, cr_px)
                painter.setBrush(QtGui.QColor("#92400e"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#fef3c7"), 1.0))
                painter.drawEllipse(op, tr_px, tr_px)
                painter.setPen(QtGui.QColor("#86efac"))
                painter.drawText(QtCore.QRectF(op.x() - 28, op.y() - cr_px - 12, 56, 12), QtCore.Qt.AlignCenter, ob.obs_id)
            elif ob.kind == "wall":
                if ob.wall_axis == "y":
                    wx_px = max(5.0, ob.width_m * sc)
                    wy_px = max(12.0, 2.0 * ob.radius_m * sc)
                else:
                    wx_px = max(12.0, 2.0 * ob.radius_m * sc)
                    wy_px = max(5.0, ob.width_m * sc)
                wrect = QtCore.QRectF(op.x() - 0.5 * wx_px, op.y() - 0.5 * wy_px, wx_px, wy_px)
                painter.setBrush(QtGui.QColor(214, 211, 209, 175))
                painter.setPen(QtGui.QPen(QtGui.QColor("#f5f5f4"), 1.4))
                painter.drawRect(wrect)
                painter.setPen(QtGui.QColor("#e7e5e4"))
                painter.drawText(QtCore.QRectF(op.x() - 28, wrect.top() - 12, 56, 12), QtCore.Qt.AlignCenter, ob.obs_id)
            elif ob.kind == "boulder":
                br_px = max(5.5, ob.radius_m * sc)
                painter.setBrush(QtGui.QColor(148, 163, 184, 170))
                painter.setPen(QtGui.QPen(QtGui.QColor("#cbd5e1"), 1.2))
                painter.drawEllipse(op, br_px, br_px)
                painter.setPen(QtGui.QColor("#e2e8f0"))
                painter.drawText(QtCore.QRectF(op.x() - 24, op.y() - br_px - 12, 48, 12), QtCore.Qt.AlignCenter, ob.obs_id)

        # 3. Joining Gutter highlight on Twin Joined tents
        if cfg.shape == "joined_twin":
            g0 = self._world_to_px(0.0, -0.5 * l)
            g1 = self._world_to_px(0.0, 0.5 * l)
            painter.setPen(QtGui.QPen(QtGui.QColor("#0ea5e9"), 3.5))
            painter.drawLine(g0, g1)

        # 3b. 500 mm Reinforced Perimeter Webbing Patches along canopy border
        if self._result is not None and getattr(self._result, "perimeter_patches", None):
            for patch in self._result.perimeter_patches:
                px0, py0 = float(patch.x_m), float(patch.y_m)
                nx, ny = float(patch.normal_xy[0]), float(patch.normal_xy[1])
                p_in = self._world_to_px(px0, py0)
                p_out = self._world_to_px(px0 + 0.34 * nx, py0 + 0.34 * ny)
                if self._active_patch_side and patch.side == self._active_patch_side and patch.role == "lug":
                    painter.setBrush(QtGui.QColor("#22c55e"))
                    painter.setPen(QtGui.QPen(QtGui.QColor("#f0fdf4"), 1.0))
                    painter.drawEllipse(p_in, 3.8, 3.8)
                elif patch.role in ("pole_patch", "corner_patch", "coupled_seam"):
                    painter.setPen(QtGui.QPen(QtGui.QColor("#facc15"), 2.0))
                    painter.drawLine(p_in, p_out)
                    dot_col = "#38bdf8" if patch.role == "pole_patch" else "#f97316"
                    painter.setBrush(QtGui.QColor(dot_col))
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.drawEllipse(p_in, 2.3, 2.3)
                elif patch.role == "bridle_patch":
                    painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 1.3))
                    painter.drawLine(p_in, p_out)
                elif patch.role == "ground_tie":
                    painter.setPen(QtGui.QPen(QtGui.QColor("#fb7185"), 1.3))
                    painter.drawLine(p_in, p_out)
                else:
                    painter.setPen(QtGui.QPen(QtGui.QColor("#64748b"), 0.9))
                    painter.drawLine(p_in, p_out)

        # 4. Guy Ropes, 3-Leg Window V-Bridles, Freeform V-Peg Forks (4FS00043) & 4-Peg Anchor Plates (4FS00260)
        if self._result is not None:
            show_v_fork = bool(getattr(cfg, "use_v_peg_straps", True)) and cfg.anchor_system == "rebar_pegs_y25"
            anc_xy_counts = {}
            for ac in self._result.anchor_checks:
                key_xy = (round(float(ac.ground_xyz_m[0]), 2), round(float(ac.ground_xyz_m[1]), 2))
                anc_xy_counts[key_xy] = anc_xy_counts.get(key_xy, 0) + 1

            for ac in self._result.anchor_checks:
                pt_top = self._world_to_px(ac.top_xyz_m[0], ac.top_xyz_m[1])
                pt_gnd = self._world_to_px(ac.ground_xyz_m[0], ac.ground_xyz_m[1])
                dx_w = float(ac.ground_xyz_m[0] - ac.top_xyz_m[0])
                dy_w = float(ac.ground_xyz_m[1] - ac.top_xyz_m[1])
                d_w = math.hypot(dx_w, dy_w)
                ux_w, uy_w = (dx_w / d_w, dy_w / d_w) if d_w > 1e-4 else (1.0, 0.0)
                lx_w, ly_w = -uy_w, ux_w

                pegs_n = int(getattr(ac, "pegs_used", 2))
                is_v_anchor = (
                    show_v_fork
                    and pegs_n == 2
                    and ac.anchor_kind != "ground_tie"
                    and d_w > 0.75
                )
                is_twin_plate = (
                    (not show_v_fork)
                    and cfg.anchor_system == "rebar_pegs_y25"
                    and pegs_n == 2
                    and ac.anchor_kind != "ground_tie"
                )
                if is_v_anchor:
                    j_x = ac.ground_xyz_m[0] - ux_w * 0.55
                    j_y = ac.ground_xyz_m[1] - uy_w * 0.55
                    pt_end = self._world_to_px(j_x, j_y)
                else:
                    pt_end = pt_gnd

                if ac.o_ring_xyz_m is not None:
                    pt_or = self._world_to_px(ac.o_ring_xyz_m[0], ac.o_ring_xyz_m[1])
                    painter.setPen(QtGui.QPen(QtGui.QColor("#38bdf8"), 1.2))
                    painter.drawLine(pt_top, pt_or)
                    if ac.bridle_left_xyz_m is not None:
                        pt_bl = self._world_to_px(ac.bridle_left_xyz_m[0], ac.bridle_left_xyz_m[1])
                        painter.drawLine(pt_bl, pt_or)
                    if ac.bridle_right_xyz_m is not None:
                        pt_br = self._world_to_px(ac.bridle_right_xyz_m[0], ac.bridle_right_xyz_m[1])
                        painter.drawLine(pt_br, pt_or)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#e2e8f0"), 1.5))
                    painter.drawLine(pt_or, pt_end)
                    painter.setBrush(QtGui.QColor("#0f172a"))
                    painter.setPen(QtGui.QPen(QtGui.QColor("#facc15"), 1.2))
                    painter.drawEllipse(pt_or, 2.4, 2.4)
                    painter.setBrush(QtGui.QColor("#38bdf8"))
                    painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.2))
                    painter.drawEllipse(pt_top, 4.0, 4.0)
                elif ac.anchor_kind == "ground_tie":
                    painter.setPen(QtGui.QPen(QtGui.QColor("#fb7185"), 1.3))
                    painter.drawLine(pt_top, pt_gnd)
                else:
                    painter.setPen(QtGui.QPen(QtGui.QColor("#cbd5e1"), 1.3))
                    painter.drawLine(pt_top, pt_end)

                st_id = str(getattr(ac, "station_id", "") or "")
                st_ov = (cfg.perimeter_overrides or {}).get(st_id)
                if st_ov is not None:
                    h_ov = self._station_height_m(st_id)
                    painter.setBrush(QtGui.QColor("#f59e0b"))
                    painter.setPen(QtGui.QPen(QtGui.QColor("#fef08a"), 1.5))
                    painter.drawEllipse(pt_top, 4.6, 4.6)
                    painter.setPen(QtGui.QColor("#fde047"))
                    painter.drawText(
                        QtCore.QRectF(pt_top.x() - 22, pt_top.y() - 16, 44, 12),
                        QtCore.Qt.AlignCenter,
                        f"{h_ov:.1f}m",
                    )

                if is_v_anchor:
                    p_l = self._world_to_px(ac.ground_xyz_m[0] - lx_w * 0.42, ac.ground_xyz_m[1] - ly_w * 0.42)
                    p_r = self._world_to_px(ac.ground_xyz_m[0] + lx_w * 0.42, ac.ground_xyz_m[1] + ly_w * 0.42)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#f97316"), 1.2))
                    painter.drawLine(pt_end, p_l)
                    painter.drawLine(pt_end, p_r)
                    painter.setBrush(QtGui.QColor("#f97316"))
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.drawEllipse(p_l, 2.2, 2.2)
                    painter.drawEllipse(p_r, 2.2, 2.2)
                elif is_twin_plate:
                    p_l = self._world_to_px(ac.ground_xyz_m[0] - lx_w * 0.18, ac.ground_xyz_m[1] - ly_w * 0.18)
                    p_r = self._world_to_px(ac.ground_xyz_m[0] + lx_w * 0.18, ac.ground_xyz_m[1] + ly_w * 0.18)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#94a3b8"), 1.6))
                    painter.drawLine(p_l, p_r)
                    painter.setBrush(QtGui.QColor("#f97316"))
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.drawEllipse(p_l, 2.0, 2.0)
                    painter.drawEllipse(p_r, 2.0, 2.0)
                elif pegs_n >= 4:
                    # 4-Peg Anchor Base Plate (4FS00260) square symbol
                    painter.setBrush(QtGui.QColor("#94a3b8"))
                    painter.setPen(QtGui.QPen(QtGui.QColor("#f8fafc"), 0.9))
                    painter.drawRect(QtCore.QRectF(pt_gnd.x() - 3.6, pt_gnd.y() - 3.6, 7.2, 7.2))
                elif ac.anchor_kind == "ground_tie":
                    painter.setBrush(QtGui.QColor("#fb7185"))
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.drawEllipse(pt_gnd, 2.3, 2.3)
                else:
                    # Single Y25 peg or ballast block directly at anchor point
                    acol = QtGui.QColor("#f97316") if pegs_n == 1 else QtGui.QColor("#38bdf8")
                    painter.setBrush(acol)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 0.8))
                    painter.drawEllipse(pt_gnd, 2.8, 2.8)

                key_xy = (round(float(ac.ground_xyz_m[0]), 2), round(float(ac.ground_xyz_m[1]), 2))
                if anc_xy_counts.get(key_xy, 0) >= 2 and ac.anchor_kind != "ground_tie":
                    painter.setBrush(QtCore.Qt.NoBrush)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#22d3ee"), 1.6))
                    painter.drawEllipse(pt_gnd, 7.2, 7.2)

            if self._snap_xy is not None:
                ps = self._world_to_px(self._snap_xy[0], self._snap_xy[1])
                painter.setBrush(QtGui.QColor(34, 211, 238, 45))
                painter.setPen(QtGui.QPen(QtGui.QColor("#22d3ee"), 2.0))
                painter.drawEllipse(ps, 10.5, 10.5)

        # 4b. Over-Canopy 6000 daN Safety Storm Belts
        if self._result is not None and getattr(self._result, "storm_belts", None):
            sb_pen = QtGui.QPen(QtGui.QColor("#f97316"), 2.1, QtCore.Qt.DashLine)
            for sb in self._result.storm_belts:
                p_a = self._world_to_px(sb.start_anchor_xyz_m[0], sb.start_anchor_xyz_m[1])
                p_b = self._world_to_px(sb.end_anchor_xyz_m[0], sb.end_anchor_xyz_m[1])
                painter.setPen(sb_pen)
                painter.drawLine(p_a, p_b)
                painter.setBrush(QtGui.QColor("#f97316"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 0.8))
                for anc_pt in (p_a, p_b):
                    painter.drawRect(QtCore.QRectF(anc_pt.x() - 3.2, anc_pt.y() - 3.2, 6.4, 6.4))

        # 5. Side Mode Badges (N / S / E / W)
        mode_colors = {
            "up": "#38bdf8",
            "arch": "#2dd4bf",
            "down": "#fb7185",
            "sidewall": "#a78bfa",
        }
        if cfg.shape != "octa":
            for sname, wx, wy in (
                ("north", 0.0, 0.5 * l + 1.45),
                ("south", 0.0, -0.5 * l - 1.45),
                ("east", 0.5 * w + 1.55, 0.0),
                ("west", -0.5 * w - 1.55, 0.0),
            ):
                m = cfg.side_modes.get(sname, "up")
                pt = self._world_to_px(wx, wy)
                painter.setPen(QtGui.QColor(mode_colors.get(m, "#cbd5e1")))
                lbl = f"{sname[0].upper()}:{m.upper()}"
                painter.drawText(QtCore.QRectF(pt.x() - 36, pt.y() - 8, 72, 16), QtCore.Qt.AlignCenter, lbl)

        # 5b. 5.0 m Minimum Spacing Violation Connectors between too-close center poles!
        for i in range(len(cfg.poles)):
            for j in range(i + 1, len(cfg.poles)):
                pi, pj = cfg.poles[i], cfg.poles[j]
                d_ij = math.hypot(pi.x_m - pj.x_m, pi.y_m - pj.y_m)
                if d_ij < 4.95:
                    p1 = self._world_to_px(pi.x_m, pi.y_m)
                    p2 = self._world_to_px(pj.x_m, pj.y_m)
                    painter.setPen(QtGui.QPen(QtGui.QColor("#f43f5e"), 2.0, QtCore.Qt.DashLine))
                    painter.drawLine(p1, p2)
                    mid = QtCore.QPointF(0.5 * (p1.x() + p2.x()), 0.5 * (p1.y() + p2.y()) - 10.0)
                    painter.setPen(QtGui.QColor("#fda4af"))
                    painter.drawText(QtCore.QRectF(mid.x() - 38, mid.y() - 7, 76, 14), QtCore.Qt.AlignCenter, f"{d_ij:.1f}m < 5m!")

        # 5c. 1.5 m-Inset Side Wall Soldier Poles (on closed/down sides)
        if self._result is not None and getattr(self._result, "soldier_poles", None):
            for sp in self._result.soldier_poles:
                p_sol = self._world_to_px(sp.x_m, sp.y_m)
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.3))
                painter.setBrush(QtGui.QColor("#10b981"))
                painter.drawEllipse(p_sol, 5.0, 5.0)
                painter.setPen(QtGui.QColor("#6ee7b7"))
                painter.drawText(
                    QtCore.QRectF(p_sol.x() - 26, p_sol.y() + 6, 52, 12),
                    QtCore.Qt.AlignCenter,
                    sp.pole_id,
                )

        # 6. Internal King (250mm gold) & Queen (150mm amber) Push-Up Poles + Live Slip Vectors
        pole_stab = self._result.pole_stability if self._result is not None else {}
        dense_poles = len(cfg.poles) >= 10
        for i, p in enumerate(cfg.poles):
            pp = self._world_to_px(p.x_m, p.y_m)
            rad = (6.5 if dense_poles else 8.8) if p.role == "king" else (5.0 if dense_poles else 6.6)
            ps = pole_stab.get(p.pole_id)
            is_slip = ps is not None and ps.status == "SLIP RISK"
            is_marg = ps is not None and ps.status == "MARGINAL"

            # Draw subtle 5.0 m clearance warning ring when pole violates spacing rule
            if ps is not None and (not ps.spacing_ok) and not dense_poles:
                r_warn = 2.5 * sc
                painter.setBrush(QtGui.QColor(244, 63, 94, 24))
                painter.setPen(QtGui.QPen(QtGui.QColor("#fb7185"), 1.1, QtCore.Qt.DotLine))
                painter.drawEllipse(pp, r_warn, r_warn)

            # Draw bold crimson 2D slip vector arrow when pole leans/slips!
            if ps is not None and math.hypot(ps.slip_vec_xy_m[0], ps.slip_vec_xy_m[1]) > 0.04:
                sdx, sdy = ps.slip_vec_xy_m
                mag = math.hypot(sdx, sdy)
                ux, uy = sdx / mag, sdy / mag
                arrow_len_m = min(2.4, max(1.1, mag * 2.0))
                tip = self._world_to_px(p.x_m + ux * arrow_len_m, p.y_m + uy * arrow_len_m)
                painter.setPen(QtGui.QPen(QtGui.QColor("#ff2d55"), 2.8))
                painter.drawLine(pp, tip)
                ang_px = math.atan2(tip.y() - pp.y(), tip.x() - pp.x())
                ah = 8.5
                w1 = QtCore.QPointF(tip.x() - ah * math.cos(ang_px - 0.5), tip.y() - ah * math.sin(ang_px - 0.5))
                w2 = QtCore.QPointF(tip.x() - ah * math.cos(ang_px + 0.5), tip.y() - ah * math.sin(ang_px + 0.5))
                painter.setBrush(QtGui.QColor("#ff2d55"))
                painter.drawPolygon(QtGui.QPolygonF([tip, w1, w2]))

            if is_slip:
                col = QtGui.QColor("#ef4444")
            elif is_marg:
                col = QtGui.QColor("#f59e0b")
            else:
                col = QtGui.QColor("#facc15") if p.role == "king" else QtGui.QColor("#fb923c")

            if i == self._selected_idx:
                painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 2.4))
            else:
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.3))
            painter.setBrush(col)
            painter.drawEllipse(pp, rad, rad)
            painter.setPen(QtGui.QColor("#fecdd3") if is_slip else QtGui.QColor("#f8fafc"))
            tag = p.pole_id if dense_poles else (f"{p.pole_id} {p.height_m:.1f}m" + (" SLIP!" if is_slip else ""))
            lbl_y = (pp.y() - rad - 13) if (is_slip and i % 2 == 1) else (pp.y() + rad + 1)
            painter.drawText(
                QtCore.QRectF(pp.x() - 36, lbl_y, 72, 12),
                QtCore.Qt.AlignCenter,
                tag,
            )

        # 6b. Live Smart-Snap Inference Guides, Clearance Rings, Target Marker, Ghost Pole & Floating Badge
        self._paint_snap_overlay(painter, sc)

        # 7. Legend, Terrain Badge & Mode Header
        painter.setPen(QtGui.QColor("#cbd5e1"))
        if self._add_mode:
            mode_txt = f"CLICK TO DROP {self._add_role.upper()} POLE (Smart Snap | Alt: Free)"
        else:
            mode_txt = f"Plot: {pw:.1f} × {pl:.1f} m  |  Smart Snap (Alt: Free)  |  Wheel: H"
        painter.drawText(8, 14, mode_txt)
        y_sub = 19.0
        if cfg.terrain is not None and cfg.terrain.mode != "flat":
            t_badge = f"Site: {cfg.terrain.mode.replace('_', ' ').upper()}"
            if abs(cfg.terrain.slope_x_pct) > 0.1 or abs(cfg.terrain.slope_y_pct) > 0.1:
                t_badge += f" ({cfg.terrain.slope_x_pct:+.0f}% X / {cfg.terrain.slope_y_pct:+.0f}% Y)"
            painter.setPen(QtGui.QColor("#86efac"))
            painter.drawText(8, 27, t_badge)
            y_sub = 31.0
        if self._hud_msg:
            hud_w = min(float(self.width()) - 16.0, max(230.0, len(self._hud_msg) * 6.3 + 16.0))
            hud_rect = QtCore.QRectF(8.0, y_sub, hud_w, 18.0)
            painter.setBrush(QtGui.QColor(15, 23, 42, 236))
            border_c = "#facc15" if (self._active_snap is not None and self._active_snap.has_snap) else "#38bdf8"
            painter.setPen(QtGui.QPen(QtGui.QColor(border_c), 1.3))
            painter.drawRoundedRect(hud_rect, 4.0, 4.0)
            painter.setPen(QtGui.QColor("#f8fafc"))
            painter.drawText(hud_rect.adjusted(6, 0, -6, 0), QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self._hud_msg)
        painter.setPen(QtGui.QColor("#facc15"))
        legend_txt = (
            "● Poles (Drag | Wheel H)  ━ Inset Rope  ∧ V-Pegs  ◆ Smart Snap (Alt: Free)"
            if cfg.catenary_boundary_rope
            else "● Poles (Drag | Wheel H)  ∧ V-Pegs  ◆ Smart Snap (Alt: Free)"
        )
        painter.drawText(8, self.height() - 6, legend_txt)

    def _paint_snap_overlay(self, painter: QtGui.QPainter, sc: float) -> None:
        """Render SolidWorks-style magnetic inference guidelines, clearance arcs, markers & badge pills."""
        # Ghost pole preview while hovering in +King / +Queen add mode
        if self._add_mode and self._hover_add_xy is not None:
            gp = self._world_to_px(self._hover_add_xy[0], self._hover_add_xy[1])
            g_rad = 8.8 if self._add_role == "king" else 6.6
            g_col = QtGui.QColor(250, 204, 21, 130) if self._add_role == "king" else QtGui.QColor(251, 146, 60, 130)
            painter.setBrush(g_col)
            painter.setPen(QtGui.QPen(QtGui.QColor("#fef08a"), 1.6, QtCore.Qt.DashLine))
            painter.drawEllipse(gp, g_rad, g_rad)

        snap = self._active_snap
        if snap is None or not snap.has_snap:
            return

        guide_palette = {
            "centerline": QtGui.QColor("#38bdf8"),
            "align": QtGui.QColor("#38bdf8"),
            "midpoint": QtGui.QColor("#facc15"),
            "equal_step": QtGui.QColor("#facc15"),
            "symmetry": QtGui.QColor("#c084fc"),
            "clearance": QtGui.QColor("#22c55e"),
            "perp_guy": QtGui.QColor("#22c55e"),
        }
        marker_palette = {
            "point": QtGui.QColor("#f97316"),      # SolidWorks warm orange
            "midpoint": QtGui.QColor("#facc15"),   # SolidWorks golden square
            "diamond": QtGui.QColor("#fbbf24"),    # Intersection/special diamond
            "ring": QtGui.QColor("#22d3ee"),       # Cyan shared anchor ring
            "clearance": QtGui.QColor("#22c55e"),  # Emerald 5.0 m safe spacing
            "symmetry": QtGui.QColor("#c084fc"),   # Violet mirror symmetry
            "grid": QtGui.QColor("#60a5fa"),       # Soft blue grid crosshair
        }

        # 1. Reference Circles (5.0 m safe pole spacing ring or shared anchor ring)
        for circ in snap.circles:
            cp = self._world_to_px(circ.center_m[0], circ.center_m[1])
            r_px = max(8.0, circ.radius_m * sc)
            if circ.kind == "clearance_5m":
                painter.setBrush(QtGui.QColor(34, 197, 94, 18))
                painter.setPen(QtGui.QPen(QtGui.QColor("#22c55e"), 1.5, QtCore.Qt.DashLine))
                painter.drawEllipse(cp, r_px, r_px)
            else:
                painter.setBrush(QtGui.QColor(34, 211, 238, 42))
                painter.setPen(QtGui.QPen(QtGui.QColor("#22d3ee"), 2.0))
                painter.drawEllipse(cp, max(10.0, r_px), max(10.0, r_px))

        # 2. Dashed Inference Guidelines + Inline Dimension Labels (de-duplicated against marker & co-located guides)
        pt = self._world_to_px(snap.pos_xy[0], snap.pos_xy[1])
        font_g = painter.font()
        font_g.setPointSize(7)
        font_g.setBold(True)
        painter.setFont(font_g)
        drawn_label_pts: List[QtCore.QPointF] = []
        for g in snap.guides:
            col = guide_palette.get(g.kind, QtGui.QColor("#38bdf8"))
            p0 = self._world_to_px(g.p0_m[0], g.p0_m[1])
            p1 = self._world_to_px(g.p1_m[0], g.p1_m[1])
            pen_style = QtCore.Qt.DashDotLine if g.kind == "centerline" else QtCore.Qt.DashLine
            painter.setPen(QtGui.QPen(col, 1.7, pen_style))
            painter.drawLine(p0, p1)
            # Subtle source dot at the reference anchor
            if g.kind != "centerline":
                painter.setBrush(col)
                painter.setPen(QtCore.Qt.NoPen)
                painter.drawEllipse(p0, 2.8, 2.8)
            if g.label and math.hypot(p1.x() - p0.x(), p1.y() - p0.y()) >= 34.0:
                mid = QtCore.QPointF(0.5 * (p0.x() + p1.x()), 0.5 * (p0.y() + p1.y()))
                too_close_to_marker = math.hypot(mid.x() - pt.x(), mid.y() - pt.y()) < 16.0
                too_close_to_prev = any(
                    math.hypot(mid.x() - prev.x(), mid.y() - prev.y()) < 22.0 for prev in drawn_label_pts
                )
                if not too_close_to_marker and not too_close_to_prev:
                    drawn_label_pts.append(mid)
                    fm_g = painter.fontMetrics()
                    lw = max(36.0, float(fm_g.horizontalAdvance(g.label)) + 10.0)
                    lrect = QtCore.QRectF(mid.x() - 0.5 * lw, mid.y() - 7.5, lw, 14.0)
                    painter.setBrush(QtGui.QColor(15, 23, 42, 224))
                    painter.setPen(QtGui.QPen(col, 0.9))
                    painter.drawRoundedRect(lrect, 3.0, 3.0)
                    painter.setPen(col)
                    painter.drawText(lrect, QtCore.Qt.AlignCenter, g.label)

        # 3. SolidWorks-style Glowing Snap Target Marker
        mcol = marker_palette.get(snap.marker_style, QtGui.QColor("#f97316"))
        if snap.marker_style == "midpoint":
            painter.setBrush(mcol)
            painter.setPen(QtGui.QPen(QtGui.QColor("#0f172a"), 1.3))
            painter.drawRect(QtCore.QRectF(pt.x() - 5.0, pt.y() - 5.0, 10.0, 10.0))
        elif snap.marker_style in ("diamond", "symmetry"):
            dm = QtGui.QPolygonF([
                QtCore.QPointF(pt.x(), pt.y() - 6.5),
                QtCore.QPointF(pt.x() + 6.5, pt.y()),
                QtCore.QPointF(pt.x(), pt.y() + 6.5),
                QtCore.QPointF(pt.x() - 6.5, pt.y()),
            ])
            painter.setBrush(mcol)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.3))
            painter.drawPolygon(dm)
        elif snap.marker_style == "ring":
            painter.setBrush(QtGui.QColor(34, 211, 238, 45))
            painter.setPen(QtGui.QPen(mcol, 2.2))
            painter.drawEllipse(pt, 10.5, 10.5)
        elif snap.marker_style == "clearance":
            painter.setBrush(QtGui.QColor(34, 197, 94, 55))
            painter.setPen(QtGui.QPen(mcol, 2.0))
            painter.drawEllipse(pt, 7.5, 7.5)
            painter.drawLine(QtCore.QPointF(pt.x() - 9.5, pt.y()), QtCore.QPointF(pt.x() + 9.5, pt.y()))
            painter.drawLine(QtCore.QPointF(pt.x(), pt.y() - 9.5), QtCore.QPointF(pt.x(), pt.y() + 9.5))
        elif snap.marker_style == "grid":
            painter.setPen(QtGui.QPen(mcol, 1.5))
            painter.drawLine(QtCore.QPointF(pt.x() - 6.0, pt.y()), QtCore.QPointF(pt.x() + 6.0, pt.y()))
            painter.drawLine(QtCore.QPointF(pt.x(), pt.y() - 6.0), QtCore.QPointF(pt.x(), pt.y() + 6.0))
        elif snap.marker_style == "point":
            painter.setBrush(mcol)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.5))
            painter.drawEllipse(pt, 5.2, 5.2)

        # 4. Crisp Floating Snap Badge Pill next to the snapped point (clamped inside canvas)
        if snap.badge:
            fm = painter.fontMetrics()
            bw = max(56.0, float(fm.horizontalAdvance(snap.badge)) + 14.0)
            bh = 16.0
            bx = pt.x() + 11.0
            by = pt.y() - 22.0
            if bx + bw > self.width() - 6.0:
                bx = pt.x() - bw - 11.0
            if by < 20.0:
                by = pt.y() + 11.0
            bx = max(6.0, min(float(self.width()) - bw - 6.0, bx))
            by = max(20.0, min(float(self.height()) - bh - 18.0, by))
            brect = QtCore.QRectF(bx, by, bw, bh)
            painter.setBrush(QtGui.QColor(15, 23, 42, 238))
            painter.setPen(QtGui.QPen(mcol, 1.3))
            painter.drawRoundedRect(brect, 4.0, 4.0)
            painter.setPen(QtGui.QColor("#f8fafc"))
            painter.drawText(brect, QtCore.Qt.AlignCenter, snap.badge)


# ---------------------------------------------------------------------------
# Dedicated Freeform Stretch Tent Design Workspace Dialog
# ---------------------------------------------------------------------------

_ACTIVE_STRETCH_WORKSPACE: Optional["StretchTentWorkspaceDialog"] = None


def show_stretch_tent_workspace(parent=None, preset_id: Optional[str] = None) -> "StretchTentWorkspaceDialog":
    """Open or raise the non-modal Stretch Tent Design Workspace alongside the 3D viewport."""
    global _ACTIVE_STRETCH_WORKSPACE
    if _ACTIVE_STRETCH_WORKSPACE is not None:
        try:
            if preset_id:
                _ACTIVE_STRETCH_WORKSPACE.load_preset(preset_id)
            _ACTIVE_STRETCH_WORKSPACE.show()
            _ACTIVE_STRETCH_WORKSPACE.raise_()
            _ACTIVE_STRETCH_WORKSPACE.activateWindow()
            return _ACTIVE_STRETCH_WORKSPACE
        except RuntimeError:
            _ACTIVE_STRETCH_WORKSPACE = None
    dlg = StretchTentWorkspaceDialog(parent or FreeCADGui.getMainWindow(), initial_preset_id=preset_id)
    _ACTIVE_STRETCH_WORKSPACE = dlg
    dlg.show()
    dlg.raise_()
    return dlg


class StretchTentWorkspaceDialog(QtWidgets.QDialog):
    """Integrated Freeform Stretch Tent Design Studio inside Mod/Tensile."""

    def __init__(self, parent=None, initial_preset_id: Optional[str] = None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("TensileStretchWorkspaceDialog")
        self.setWindowTitle("Freeform Stretch Tent Design Workspace")
        self.setWindowFlag(QtCore.Qt.Window, True)
        self.setModal(False)
        self.setMinimumSize(780, 620)
        self.resize(820, 650)
        self.setStyleSheet(_ws_qss())

        self._doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("StretchTentProject")
        self._study = get_active_tensile_study(self._doc)
        self._initial_preset_id = initial_preset_id
        self._config = self._load_initial_config()
        self._snap_config = TentSnapConfig()
        self._preset_owned_site = bool(
            STRETCH_PRESETS.get(self._config.preset_id, {}).get("default_terrain")
            or STRETCH_PRESETS.get(self._config.preset_id, {}).get("default_obstacles")
        )
        self._last_res: Optional[StretchFormFindingResult] = None
        self._last_rig = None
        self._warm_nodes = None
        self._last_shade: Optional[ShadeSnapshot] = None
        self._last_daily_shade: Optional[DailyShadeProfile] = None
        self._selected_pole_idx = 0
        self._updating = False

        self._dragger = StretchLiveRiggingDragger(
            config=self._config,
            res=None,
            on_live_update=self._on_3d_dragger_live,
            on_commit_update=self._on_3d_dragger_commit,
            on_selection_hint=self._on_3d_dragger_selected,
            snap_config=self._snap_config,
        )
        self._canvas_live_timer = QtCore.QTimer(self)
        self._canvas_live_timer.setSingleShot(True)
        self._canvas_live_timer.setInterval(35)
        self._canvas_live_timer.timeout.connect(self._on_canvas_live_tick)

        self._spin_debounce_timer = QtCore.QTimer(self)
        self._spin_debounce_timer.setSingleShot(True)
        self._spin_debounce_timer.setInterval(160)
        self._spin_debounce_timer.timeout.connect(self._on_spin_debounce_tick)

        self._build_ui()
        self._sync_ui_from_config()
        self._solve_and_update_3d(fit_view=True)
        if FreeCAD.GuiUp and self.drag_3d_btn.isChecked():
            self.toggle_3d_dragger(True)

    def _load_initial_config(self) -> StretchTentConfig:
        if getattr(self, "_initial_preset_id", None):
            return create_stretch_preset_config(self._initial_preset_id, apply_preset_defaults=True)
        if self._study is not None and getattr(self._study, "StretchConfigJSON", ""):
            try:
                return StretchTentConfig.from_dict(json.loads(self._study.StretchConfigJSON))
            except Exception:
                pass
        return create_stretch_preset_config("classic_15x20", apply_preset_defaults=True)

    def load_preset(self, preset_id: str) -> None:
        """Load any Freeform Stretch Tent preset by ID and refresh 3D view & 2D plan."""
        idx = self.preset_combo.findData(preset_id)
        if idx >= 0:
            self._updating = True
            self.preset_combo.setCurrentIndex(idx)
            self._updating = False
        self._apply_preset_selection(preset_id)

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(6)
        root.setContentsMargins(10, 8, 10, 8)

        hdr = QtWidgets.QLabel(
            "<b>Freeform Stretch Tent Design Workspace</b> "
            "<span style='color:#94a3b8'>— Unlimited Center Poles, Live 3D/2D Rigging Dragger, Smart Snapping &amp; Knitted Lock-Up Solver</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(8)

        # ---- LEFT COLUMN: Live 2D Pole Plan Canvas + Smart Snap + Multi-Pole Generator + KPI Summary ----
        left_col = QtWidgets.QVBoxLayout()
        left_col.setSpacing(6)

        self.plan_box = QtWidgets.QGroupBox("2D Pole, V-Peg && Site Plan")
        pl = QtWidgets.QVBoxLayout(self.plan_box)
        pl.setContentsMargins(6, 8, 6, 6)
        pl.setSpacing(4)
        self.canvas = StretchPlanCanvas(snap_config=self._snap_config)
        self.canvas.setMinimumSize(250, 225)
        self.canvas.poleSelected.connect(self._on_canvas_pole_selected)
        self.canvas.poleAdded.connect(self._on_canvas_pole_added)
        self.canvas.poleMoved.connect(self._on_canvas_pole_moved)
        self.canvas.riggingDraggedLive.connect(self._on_canvas_rigging_dragged_live)
        self.canvas.riggingDragCommitted.connect(self._on_canvas_rigging_committed)
        self.canvas.riggingItemSelected.connect(self._on_canvas_item_selected)
        pl.addWidget(self.canvas, 1)

        plan_btns = QtWidgets.QHBoxLayout()
        plan_btns.setSpacing(4)
        self.add_king_btn = QtWidgets.QPushButton("+ King")
        self.add_king_btn.setCheckable(True)
        self.add_king_btn.setToolTip("Toggle continuous click-to-drop mode to place unlimited Center King Poles (with Smart Snap preview)")
        self.add_king_btn.toggled.connect(lambda chk: self._toggle_add_pole_mode(chk, "king"))
        self.add_queen_btn = QtWidgets.QPushButton("+ Queen")
        self.add_queen_btn.setCheckable(True)
        self.add_queen_btn.setToolTip("Toggle continuous click-to-drop mode to place unlimited Center Queen Poles (with Smart Snap preview)")
        self.add_queen_btn.toggled.connect(lambda chk: self._toggle_add_pole_mode(chk, "queen"))
        self.del_pole_btn = QtWidgets.QPushButton("Delete")
        self.del_pole_btn.clicked.connect(self._delete_selected_pole)
        plan_btns.addWidget(self.add_king_btn)
        plan_btns.addWidget(self.add_queen_btn)
        plan_btns.addWidget(self.del_pole_btn)
        pl.addLayout(plan_btns)

        live_rig_row = QtWidgets.QHBoxLayout()
        live_rig_row.setSpacing(5)
        has_active_view = bool(
            FreeCAD.GuiUp and FreeCADGui.ActiveDocument and getattr(FreeCADGui.ActiveDocument, "ActiveView", None)
        )
        self.drag_3d_btn = QtWidgets.QPushButton("3D Drag Handles")
        self.drag_3d_btn.setCheckable(True)
        self.drag_3d_btn.setChecked(has_active_view)
        self.drag_3d_btn.setToolTip(
            "Show interactive 3D drag cones/diamonds/pegs in viewport (height, patch slide, base rake, ground anchor smart snap)"
        )
        self.drag_3d_btn.toggled.connect(self.toggle_3d_dragger)
        self.live_solver_chk = QtWidgets.QCheckBox("Live Solver")
        self.live_solver_chk.setChecked(True)
        self.live_solver_chk.setToolTip("Warm-started ~28-iteration knitted DR shape preview while dragging (<50 ms)")
        self.live_solver_chk.toggled.connect(self._on_live_solver_toggled)
        self.reset_rig_btn = QtWidgets.QPushButton("Reset Rig")
        self.reset_rig_btn.setToolTip("Reset custom perimeter pole heights, patch slides, and ground anchor overrides")
        self.reset_rig_btn.clicked.connect(self._reset_rigging_overrides)
        live_rig_row.addWidget(self.drag_3d_btn, 1)
        live_rig_row.addWidget(self.live_solver_chk)
        live_rig_row.addWidget(self.reset_rig_btn)
        pl.addLayout(live_rig_row)

        # Smart Snapping bar (SolidWorks-style live inference guides, symmetry, 5m clearance, height & metric grid)
        snap_row = QtWidgets.QHBoxLayout()
        snap_row.setSpacing(4)
        self.smart_snap_chk = QtWidgets.QCheckBox("Smart Snap")
        self.smart_snap_chk.setChecked(True)
        self.smart_snap_chk.setToolTip(
            "SolidWorks-style live magnetic snapping across 2D plan & 3D viewport: "
            "centerlines, H/V pole alignment, midpoints, equal bay spacing, mirror symmetry, "
            "5.0 m safe clearance ring, 90° guy rays, peer pole height matching & metric grid (hold Alt to bypass)"
        )
        self.smart_snap_chk.toggled.connect(self._on_smart_snap_changed)

        self.snap_grid_combo = QtWidgets.QComboBox()
        self.snap_grid_combo.addItem("Grid 0.50m", 0.50)
        self.snap_grid_combo.addItem("Grid 0.25m", 0.25)
        self.snap_grid_combo.addItem("Grid 1.00m", 1.00)
        self.snap_grid_combo.addItem("Grid Off", 0.0)
        self.snap_grid_combo.setToolTip("Metric drafting grid increment for unlocked snap axes")
        self.snap_grid_combo.currentIndexChanged.connect(self._on_smart_snap_changed)

        self.snap_rules_btn = QtWidgets.QToolButton()
        self.snap_rules_btn.setText("Snap Rules")
        self.snap_rules_btn.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.snap_rules_btn.setToolTip("Configure individual smart-snapping inference rules")
        snap_menu = QtWidgets.QMenu(self.snap_rules_btn)
        self._snap_rule_actions = {}
        for attr, lbl in (
            ("snap_alignment", "Centerlines && H/V Pole Alignment"),
            ("snap_symmetry", "Mirror Symmetry, Midpoints && Equal Spacing"),
            ("snap_clearance", "5.0 m Safe Pole Clearance Ring"),
            ("snap_anchors", "Shared Anchors, 500 mm Patches && 90° Guy Rays"),
            ("snap_height", "Pole Height Match && 0.25 m Modular Steps"),
        ):
            act = snap_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(bool(getattr(self._snap_config, attr, True)))
            act.toggled.connect(self._on_smart_snap_changed)
            self._snap_rule_actions[attr] = act
        snap_menu.addSeparator()
        hint_act = snap_menu.addAction("Tip: Hold Alt while dragging to bypass snap")
        hint_act.setEnabled(False)
        self.snap_rules_btn.setMenu(snap_menu)

        snap_row.addWidget(self.smart_snap_chk)
        snap_row.addWidget(self.snap_grid_combo, 1)
        snap_row.addWidget(self.snap_rules_btn)
        pl.addLayout(snap_row)

        grid_row = QtWidgets.QHBoxLayout()
        grid_row.setSpacing(3)
        self.grid_cols_spin = QtWidgets.QSpinBox()
        self.grid_cols_spin.setRange(1, 8)
        self.grid_cols_spin.setValue(3)
        self.grid_cols_spin.setPrefix("C:")
        self.grid_cols_spin.setToolTip("Number of center-pole columns along tent width (X)")
        self.grid_rows_spin = QtWidgets.QSpinBox()
        self.grid_rows_spin.setRange(1, 6)
        self.grid_rows_spin.setValue(2)
        self.grid_rows_spin.setPrefix("R:")
        self.grid_rows_spin.setToolTip("Number of center-pole rows along tent length (Y)")
        self.grid_pattern_combo = QtWidgets.QComboBox()
        self.grid_pattern_combo.addItem("Grid", "grid")
        self.grid_pattern_combo.addItem("Ridge+Q", "ridge_plus_queens")
        self.grid_pattern_combo.addItem("Stagger", "staggered")
        btn_apply_grid = QtWidgets.QPushButton("Auto Grid")
        btn_apply_grid.setToolTip("Generate a custom multi-pole center layout (1..48 poles; add more anytime with +King/+Queen)")
        btn_apply_grid.clicked.connect(self._apply_center_pole_grid)
        grid_row.addWidget(self.grid_cols_spin)
        grid_row.addWidget(self.grid_rows_spin)
        grid_row.addWidget(self.grid_pattern_combo, 1)
        grid_row.addWidget(btn_apply_grid)
        pl.addLayout(grid_row)
        left_col.addWidget(self.plan_box, 1)

        self.kpi_card = QtWidgets.QLabel()
        self.kpi_card.setWordWrap(True)
        self.kpi_card.setMinimumHeight(130)
        self.kpi_card.setStyleSheet(
            "background:#0f172a;color:#f8fafc;padding:7px 9px;border-radius:6px;font-size:11px;"
        )
        left_col.addWidget(self.kpi_card)
        split.addLayout(left_col, 4)

        # ---- RIGHT COLUMN: 5 Clean Tabs (Shape, Rigging, Poles, Site, Sun & Crew) ----
        self.tabs = QtWidgets.QTabWidget()

        # TAB 1: Shape, Fabric & Rigging Style
        t1 = QtWidgets.QWidget()
        f1 = QtWidgets.QFormLayout(t1)
        f1.setVerticalSpacing(6)

        model_row = QtWidgets.QHBoxLayout()
        model_row.setSpacing(4)
        self.preset_combo = QtWidgets.QComboBox()
        self.preset_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset_combo.setMinimumContentsLength(12)
        for pid, pinfo in STRETCH_PRESETS.items():
            self.preset_combo.addItem(pinfo["name"], pid)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.btn_preset_gallery = QtWidgets.QPushButton("Gallery...")
        self.btn_preset_gallery.setToolTip("Open the categorized 30-Preset Tent & Stretch Membrane Gallery")
        self.btn_preset_gallery.clicked.connect(self._open_preset_gallery)
        model_row.addWidget(self.preset_combo, 1)
        model_row.addWidget(self.btn_preset_gallery)
        f1.addRow("Model:", model_row)

        dim_row = QtWidgets.QHBoxLayout()
        self.w_spin = QtWidgets.QDoubleSpinBox()
        self.w_spin.setRange(4.5, 60.0)
        self.w_spin.setSuffix(" m")
        self.w_spin.valueChanged.connect(self._on_geometry_spin_changed)
        self.l_spin = QtWidgets.QDoubleSpinBox()
        self.l_spin.setRange(4.5, 60.0)
        self.l_spin.setSuffix(" m")
        self.l_spin.valueChanged.connect(self._on_geometry_spin_changed)
        self.eave_spin = QtWidgets.QDoubleSpinBox()
        self.eave_spin.setRange(1.8, 4.8)
        self.eave_spin.setSingleStep(0.1)
        self.eave_spin.setSuffix(" m")
        self.eave_spin.valueChanged.connect(self._on_geometry_spin_changed)
        dim_row.addWidget(QtWidgets.QLabel("W:"))
        dim_row.addWidget(self.w_spin)
        dim_row.addWidget(QtWidgets.QLabel("L:"))
        dim_row.addWidget(self.l_spin)
        dim_row.addWidget(QtWidgets.QLabel("H:"))
        dim_row.addWidget(self.eave_spin)
        f1.addRow("Size:", dim_row)

        self.style_combo = QtWidgets.QComboBox()
        self.style_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.style_combo.setMinimumContentsLength(14)
        for sid, (slbl, _) in STRETCH_RIGGING_STYLES.items():
            self.style_combo.addItem(slbl, sid)
        self.style_combo.currentIndexChanged.connect(self._on_rigging_style_changed)
        f1.addRow("Style:", self.style_combo)

        # Per-side override dropdowns (clean 2x2 grid so full labels always show!)
        side_grid = QtWidgets.QGridLayout()
        side_grid.setHorizontalSpacing(6)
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

        fab_row = QtWidgets.QHBoxLayout()
        fab_row.setSpacing(4)
        self.fabric_combo = QtWidgets.QComboBox()
        self.fabric_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fabric_combo.setMinimumContentsLength(12)
        self.fabric_combo.addItem("Freeform® F3 Pro 4-Way FR (720 g/m²)", "stretch_v3_720")
        self.fabric_combo.addItem("Knitted 4-Way Heavy 730 g/m² (~18%)", "stretch_m2pro_730")
        self.fabric_combo.addItem("Knitted 4-Way Light 560 g/m² (~22%)", "stretch_light_560")
        self.fabric_combo.addItem("Knitted 2-Way Aniso 740 g/m² (14%/22%)", "stretch_2way_740")
        self.fabric_combo.currentIndexChanged.connect(self._on_fabric_changed)
        self.fabric_gsm_spin = QtWidgets.QDoubleSpinBox()
        self.fabric_gsm_spin.setRange(450.0, 1100.0)
        self.fabric_gsm_spin.setDecimals(0)
        self.fabric_gsm_spin.setSingleStep(10.0)
        self.fabric_gsm_spin.setValue(720.0)
        self.fabric_gsm_spin.setSuffix(" g/m²")
        self.fabric_gsm_spin.setToolTip(
            "Canopy fabric areal weight (standard Freeform® F3 Pro = 720 g/m²) used for self-weight gravity droop & pole dead loads"
        )
        self.fabric_gsm_spin.valueChanged.connect(self._on_side_override_changed)
        fab_row.addWidget(self.fabric_combo, 1)
        fab_row.addWidget(self.fabric_gsm_spin)
        f1.addRow("Fabric:", fab_row)

        col_row = QtWidgets.QHBoxLayout()
        self.color_combo = QtWidgets.QComboBox()
        self.color_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.color_combo.setMinimumContentsLength(10)
        for cid, (cname, _rgb) in STRETCH_FABRIC_COLORS.items():
            self.color_combo.addItem(cname, cid)
        self.view_mode_combo = QtWidgets.QComboBox()
        self.view_mode_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.view_mode_combo.setMinimumContentsLength(12)
        self.view_mode_combo.addItem("Fabric Shade (NURBS)", "fabric")
        self.view_mode_combo.addItem("Knit Lock-Up Heatmap", "knit_lockup")
        self.view_mode_combo.addItem("Biaxial Strain % Map", "stretch_strain")
        self.view_mode_combo.addItem("Rain Ponding Basins", "rain_ponding")
        self.view_mode_combo.currentIndexChanged.connect(self._on_view_mode_changed)
        col_row.addWidget(self.color_combo, 1)
        col_row.addWidget(self.view_mode_combo, 1)
        f1.addRow("View:", col_row)

        opts_row = QtWidgets.QHBoxLayout()
        opts_row.setSpacing(6)
        self.prestretch_spin = QtWidgets.QDoubleSpinBox()
        self.prestretch_spin.setRange(1.0, 22.0)
        self.prestretch_spin.setValue(12.0)
        self.prestretch_spin.setSingleStep(1.0)
        self.prestretch_spin.setSuffix(" %")
        self.prestretch_spin.setToolTip(
            "Perimeter ratchet tension stretch driving knitted fabric into its ~18-22% stitch lock-up zone"
        )
        self.prestretch_spin.valueChanged.connect(self._on_geometry_spin_changed)
        self.catenary_chk = QtWidgets.QCheckBox("Inset Arches + Border Rope")
        self.catenary_chk.setToolTip(
            "Scalloped little arches (insets) between outer poles with an internal Ø12 mm border rope stretched as needed"
        )
        self.catenary_chk.toggled.connect(self._on_border_inset_toggled)
        opts_row.addWidget(self.prestretch_spin)
        opts_row.addWidget(self.catenary_chk)
        f1.addRow("Ratchet:", opts_row)

        inset_row = QtWidgets.QHBoxLayout()
        inset_row.setSpacing(6)
        self.inset_pct_spin = QtWidgets.QDoubleSpinBox()
        self.inset_pct_spin.setRange(0.0, 15.0)
        self.inset_pct_spin.setDecimals(1)
        self.inset_pct_spin.setSingleStep(0.5)
        self.inset_pct_spin.setValue(7.5)
        self.inset_pct_spin.setPrefix("Inset: ")
        self.inset_pct_spin.setSuffix(" %")
        self.inset_pct_spin.setToolTip(
            "Scallop inset depth between outer poles (% of bay span) shaping the little upward arches along open borders"
        )
        self.inset_pct_spin.valueChanged.connect(self._on_side_override_changed)

        self.border_rope_kn_spin = QtWidgets.QDoubleSpinBox()
        self.border_rope_kn_spin.setRange(0.4, 6.0)
        self.border_rope_kn_spin.setDecimals(1)
        self.border_rope_kn_spin.setSingleStep(0.2)
        self.border_rope_kn_spin.setValue(2.4)
        self.border_rope_kn_spin.setPrefix("Rope: ")
        self.border_rope_kn_spin.setSuffix(" kN")
        self.border_rope_kn_spin.setToolTip(
            "Tension pulled on the internal Ø12 mm braided border rope (tighten to pull the 720 g/m² inset arches taut)"
        )
        self.border_rope_kn_spin.valueChanged.connect(self._on_side_override_changed)
        inset_row.addWidget(self.inset_pct_spin, 1)
        inset_row.addWidget(self.border_rope_kn_spin, 1)
        f1.addRow("Insets:", inset_row)

        self.show_calc_mesh_chk = QtWidgets.QCheckBox("Show Calculation Mesh (FEA / Form-Finding)")
        self.show_calc_mesh_chk.setChecked(False)
        self.show_calc_mesh_chk.toggled.connect(self._on_toggle_calc_mesh)
        f1.addRow("Surface:", self.show_calc_mesh_chk)

        self.tabs.addTab(t1, "1. Shape")

        # TAB 2: Poles & Freeform® 3D Rigging Hardware Suite
        t2 = QtWidgets.QWidget()
        l2 = QtWidgets.QVBoxLayout(t2)
        l2.setSpacing(5)

        rig_form = QtWidgets.QFormLayout()
        rig_form.setVerticalSpacing(4)
        self.pole_sys_combo = QtWidgets.QComboBox()
        self.pole_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pole_sys_combo.setMinimumContentsLength(14)
        for ps_id, ps_info in STRETCH_POLE_SYSTEMS.items():
            self.pole_sys_combo.addItem(ps_info["name"], ps_id)
        rig_form.addRow("Pole Set:", self.pole_sys_combo)

        self.anchor_sys_combo = QtWidgets.QComboBox()
        self.anchor_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.anchor_sys_combo.setMinimumContentsLength(14)
        for as_id, as_info in STRETCH_ANCHOR_SYSTEMS.items():
            self.anchor_sys_combo.addItem(as_info["name"], as_id)
        rig_form.addRow("Anchors:", self.anchor_sys_combo)

        self.guy_sys_combo = QtWidgets.QComboBox()
        self.guy_sys_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.guy_sys_combo.setMinimumContentsLength(14)
        for gs_id, gs_info in STRETCH_GUY_SYSTEMS.items():
            self.guy_sys_combo.addItem(gs_info["name"], gs_id)
        rig_form.addRow("Guy Lines:", self.guy_sys_combo)

        peg_corner_row = QtWidgets.QHBoxLayout()
        peg_corner_row.setSpacing(4)
        self.pegs_per_guy_combo = QtWidgets.QComboBox()
        self.pegs_per_guy_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pegs_per_guy_combo.setMinimumContentsLength(8)
        self.pegs_per_guy_combo.addItem("Pegs: Auto (V/Load)", "auto")
        self.pegs_per_guy_combo.addItem("1 Peg / Rope", "one_peg")
        self.pegs_per_guy_combo.addItem("2 Pegs / Rope", "two_pegs")
        self.pegs_per_guy_combo.setToolTip(
            "Choose 1 single Y25 rebar peg or 2 twin pegs (V-peg strap / pegging plate) on each guy rope or ratchet"
        )
        self.pegs_per_guy_combo.currentIndexChanged.connect(self._on_side_override_changed)

        self.corner_mode_combo = QtWidgets.QComboBox()
        self.corner_mode_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.corner_mode_combo.setMinimumContentsLength(10)
        self.corner_mode_combo.addItem("Corners: Auto", "auto")
        self.corner_mode_combo.addItem("1 Rope + 1 Peg", "single_rope_1peg")
        self.corner_mode_combo.addItem("1 Rope + 2 Pegs", "single_rope_2peg")
        self.corner_mode_combo.addItem("Dual 90° Ropes", "dual_ortho")
        self.corner_mode_combo.setToolTip(
            "Configure tent corners: single 45° diagonal rope with 1 peg or 2 pegs, or dual 90° ropes on raised corners"
        )
        self.corner_mode_combo.currentIndexChanged.connect(self._on_side_override_changed)
        peg_corner_row.addWidget(self.pegs_per_guy_combo, 1)
        peg_corner_row.addWidget(self.corner_mode_combo, 1)
        rig_form.addRow("Pegs/Crn:", peg_corner_row)

        outer_bay_row = QtWidgets.QHBoxLayout()
        outer_bay_row.setSpacing(6)
        self.outer_spacing_spin = QtWidgets.QDoubleSpinBox()
        self.outer_spacing_spin.setRange(3.5, 6.0)
        self.outer_spacing_spin.setSingleStep(0.5)
        self.outer_spacing_spin.setDecimals(2)
        self.outer_spacing_spin.setValue(5.0)
        self.outer_spacing_spin.setSuffix(" m")
        self.outer_spacing_spin.setToolTip(
            "Outer pole separation along the perimeter rim (3.5–6.0 m). Outer poles always land directly on 500 mm rim patches, with V-bridles clipped to the immediate ±500 mm adjacent patches."
        )
        self.outer_spacing_spin.valueChanged.connect(self._on_side_override_changed)
        rim_note = QtWidgets.QLabel("500 mm patches • V-bridle @ ±1 patch")
        rim_note.setStyleSheet("color: #94a3b8; font-size: 10px;")
        outer_bay_row.addWidget(self.outer_spacing_spin)
        outer_bay_row.addWidget(rim_note, 1)
        rig_form.addRow("Outer Bay:", outer_bay_row)

        sock_floor_row = QtWidgets.QHBoxLayout()
        sock_floor_row.setSpacing(4)
        self.pole_sock_combo = QtWidgets.QComboBox()
        self.pole_sock_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pole_sock_combo.setMinimumContentsLength(10)
        for sk_id, (sk_lbl, _rgb) in FREEFORM_POLE_SOCK_COLORS.items():
            self.pole_sock_combo.addItem(sk_lbl, sk_id)
        self.pole_sock_combo.currentIndexChanged.connect(self._on_side_override_changed)
        self.floor_deck_combo = QtWidgets.QComboBox()
        self.floor_deck_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.floor_deck_combo.setMinimumContentsLength(10)
        self.floor_deck_combo.addItem("No Floor / Turf", "none")
        self.floor_deck_combo.addItem("Ground Sheet", "groundsheet")
        self.floor_deck_combo.addItem("Timber Deck", "timber_deck")
        self.floor_deck_combo.setToolTip("Freeform® Protective Ground Sheet [FR100285] or Wooden Event Deck")
        self.floor_deck_combo.currentIndexChanged.connect(self._on_side_override_changed)
        sock_floor_row.addWidget(self.pole_sock_combo, 1)
        sock_floor_row.addWidget(self.floor_deck_combo, 1)
        rig_form.addRow("Finish:", sock_floor_row)

        wall_storm_row = QtWidgets.QHBoxLayout()
        wall_storm_row.setSpacing(6)
        self.sidewall_style_combo = QtWidgets.QComboBox()
        self.sidewall_style_combo.addItem("Clear PVC V3", "clear_pvc")
        self.sidewall_style_combo.addItem("Solid Fabric V3", "solid_fabric")
        self.sidewall_style_combo.setToolTip("Drop-Down Side V3 Panel Style [SIDEWALL_V3_CLEAR] + 40 cm J-Pegs [4FS00225]")
        self.sidewall_style_combo.currentIndexChanged.connect(self._on_side_override_changed)
        self.v_bridle_chk = QtWidgets.QCheckBox("V-Bridles")
        self.v_bridle_chk.setChecked(True)
        self.v_bridle_chk.setToolTip(
            "3-Leg Window V-Bridles [4FS00020] clipped to the ±500 mm rim patches directly next to each outer pole"
        )
        self.v_bridle_chk.toggled.connect(self._on_side_override_changed)
        self.storm_chk = QtWidgets.QCheckBox("Storm Belts")
        self.storm_chk.setToolTip("Include Over-Canopy 6000 daN Safety Storm Belt Set [FR101055]")
        self.storm_chk.toggled.connect(self._on_side_override_changed)
        wall_storm_row.addWidget(self.sidewall_style_combo, 1)
        wall_storm_row.addWidget(self.v_bridle_chk)
        wall_storm_row.addWidget(self.storm_chk)
        rig_form.addRow("Walls:", wall_storm_row)

        hw_grid = QtWidgets.QGridLayout()
        hw_grid.setHorizontalSpacing(8)
        hw_grid.setVerticalSpacing(2)
        self.v_peg_chk = QtWidgets.QCheckBox("V-Peg Straps")
        self.v_peg_chk.setToolTip("Signature Freeform® V-Shaped Twin-Peg Webbing Straps [4FS00043] + Twin Angled Y25 Pegs")
        self.v_peg_chk.setChecked(True)
        self.v_peg_chk.toggled.connect(self._on_side_override_changed)
        self.swivel_base_chk = QtWidgets.QCheckBox("Outer Swivel Plates")
        self.swivel_base_chk.setToolTip("Universal Base Plates [4FS00242] + Swivel Base Cups [4FS00265] on outer poles")
        self.swivel_base_chk.toggled.connect(self._on_side_override_changed)
        self.covers_chk = QtWidgets.QCheckBox("Ratchet/Peg Covers")
        self.covers_chk.setToolTip("Matching fabric Ratchet Covers [4FS00074], Peg Covers [PEGC0001] & Mushroom Grip Covers [GL114800]")
        self.covers_chk.setChecked(True)
        self.covers_chk.toggled.connect(self._on_side_override_changed)
        self.scale_fig_chk = QtWidgets.QCheckBox("1.78m Scale Figure")
        self.scale_fig_chk.setToolTip("Show 1.78 m standing rigger human reference figure for headroom perception")
        self.scale_fig_chk.setChecked(True)
        self.scale_fig_chk.toggled.connect(self._on_side_override_changed)
        hw_grid.addWidget(self.v_peg_chk, 0, 0)
        hw_grid.addWidget(self.swivel_base_chk, 0, 1)
        hw_grid.addWidget(self.covers_chk, 1, 0)
        hw_grid.addWidget(self.scale_fig_chk, 1, 1)
        rig_form.addRow("3D Kit:", hw_grid)
        l2.addLayout(rig_form)

        # Selected Internal Pole Editor (2 crisp rows so Role dropdown is never truncated!)
        pedit_box = QtWidgets.QGroupBox("Selected Push-Up Pole Editor")
        pe_v = QtWidgets.QVBoxLayout(pedit_box)
        pe_v.setSpacing(4)
        pe_r1 = QtWidgets.QHBoxLayout()
        self.p_role_combo = QtWidgets.QComboBox()
        self.p_role_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.p_role_combo.setMinimumContentsLength(14)
        self.p_role_combo.addItem("King Pole (250 mm Alu Mushroom)", "king")
        self.p_role_combo.addItem("Queen Pole (150 mm Rubber Dome)", "queen")
        btn_apply_pole = QtWidgets.QPushButton("Apply Edit")
        btn_apply_pole.clicked.connect(self._apply_selected_pole_edit)
        pe_r1.addWidget(self.p_role_combo, 1)
        pe_r1.addWidget(btn_apply_pole)
        pe_v.addLayout(pe_r1)

        pe_r2 = QtWidgets.QHBoxLayout()
        self.p_x_spin = QtWidgets.QDoubleSpinBox()
        self.p_x_spin.setRange(-35.0, 35.0)
        self.p_x_spin.setSingleStep(0.25)
        self.p_x_spin.setPrefix("X:")
        self.p_x_spin.setSuffix("m")
        self.p_y_spin = QtWidgets.QDoubleSpinBox()
        self.p_y_spin.setRange(-35.0, 35.0)
        self.p_y_spin.setSingleStep(0.25)
        self.p_y_spin.setPrefix("Y:")
        self.p_y_spin.setSuffix("m")
        self.p_h_spin = QtWidgets.QDoubleSpinBox()
        self.p_h_spin.setRange(2.0, 9.0)
        self.p_h_spin.setSingleStep(0.1)
        self.p_h_spin.setPrefix("H:")
        self.p_h_spin.setSuffix("m")
        pe_r2.addWidget(self.p_x_spin)
        pe_r2.addWidget(self.p_y_spin)
        pe_r2.addWidget(self.p_h_spin)
        pe_v.addLayout(pe_r2)
        l2.addWidget(pedit_box)

        # Stretch Rigging BOM Table (displays authentic Freeform® SKUs)
        self.bom_table = QtWidgets.QTableWidget(0, 4)
        self.bom_table.setHorizontalHeaderLabels(["Freeform® Rigging SKU & Component", "Qty", "WLL", "kg"])
        bh = self.bom_table.horizontalHeader()
        bh.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        bh.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        bh.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.bom_table.verticalHeader().setVisible(False)
        self.bom_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.bom_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l2.addWidget(self.bom_table, 1)
        self.tabs.addTab(t2, "2. Rigging")

        # TAB 3: Pole Overflow / Slip, Wind Gust & Rain Ponding Checks
        t3 = QtWidgets.QWidget()
        l3 = QtWidgets.QVBoxLayout(t3)
        l3.setSpacing(6)

        self.pole_table = QtWidgets.QTableWidget(0, 5)
        self.pole_table.setHorizontalHeaderLabels(["Pole", "Dist/Edge", "Ovfl/Slip", "Load/Gust", "Status"])
        ph = self.pole_table.horizontalHeader()
        ph.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        ph.setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        ph.setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        self.pole_table.verticalHeader().setVisible(False)
        self.pole_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.pole_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l3.addWidget(self.pole_table, 1)

        self.physics_summary_lbl = QtWidgets.QLabel()
        self.physics_summary_lbl.setWordWrap(True)
        self.physics_summary_lbl.setStyleSheet(
            "background:#0f172a;color:#e2e8f0;padding:7px 9px;border-radius:6px;font-size:10.8px;"
        )
        l3.addWidget(self.physics_summary_lbl)

        handoff_box = QtWidgets.QGroupBox("Mesher, FEA / Modern FEM / CFD && Compliance (EU / CZ / ES)")
        hl = QtWidgets.QHBoxLayout(handoff_box)
        btn_mesher = QtWidgets.QPushButton("Mesher (FEA/CFD)...")
        btn_mesher.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_Mesher"))
        btn_wind = QtWidgets.QPushButton("Wind / Snow...")
        btn_wind.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_WindCalculator"))
        btn_fea = QtWidgets.QPushButton("CalculiX FEA")
        btn_fea.clicked.connect(self._run_calculix_fea)
        btn_rep = QtWidgets.QPushButton("Norm Report...")
        btn_rep.clicked.connect(lambda: FreeCADGui.runCommand("Tensile_ComplianceReport"))
        btn_tb = QtWidgets.QPushButton("Tentbook...")
        btn_tb.clicked.connect(lambda: self._export_en13782_tentbook())
        hl.addWidget(btn_mesher)
        hl.addWidget(btn_wind)
        hl.addWidget(btn_fea)
        hl.addWidget(btn_rep)
        hl.addWidget(btn_tb)
        l3.addWidget(handoff_box)
        self.tabs.addTab(t3, "3. Poles")

        # TAB 4: Non-Flat Site Terrain, Obstacles, Rigging Sequence & Physics Controls
        t4 = QtWidgets.QWidget()
        l4 = QtWidgets.QVBoxLayout(t4)
        l4.setSpacing(6)

        seq_box = QtWidgets.QGroupBox("3-Stage Rigging Sequence")
        seq_f = QtWidgets.QFormLayout(seq_box)
        seq_f.setVerticalSpacing(4)
        self.stage_combo = QtWidgets.QComboBox()
        self.stage_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.stage_combo.setMinimumContentsLength(14)
        self.stage_combo.addItem("Stage 1: Staked on Ground (Flat Layout)", 1)
        self.stage_combo.addItem("Stage 2: Poles Lifted (Soft Shaping)", 2)
        self.stage_combo.addItem("Stage 3: Ratchet Tensioned (Knit Lock-Up)", 3)
        self.stage_combo.currentIndexChanged.connect(self._on_side_override_changed)
        seq_f.addRow("Stage:", self.stage_combo)
        l4.addWidget(seq_box)

        ter_box = QtWidgets.QGroupBox("Non-Flat && Scanned 3D Site Terrain")
        ter_f = QtWidgets.QFormLayout(ter_box)
        ter_f.setVerticalSpacing(4)
        self.terrain_mode_combo = QtWidgets.QComboBox()
        self.terrain_mode_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.terrain_mode_combo.setMinimumContentsLength(14)
        for tkey, tlbl in SITE_TERRAIN_MODES.items():
            self.terrain_mode_combo.addItem(tlbl, tkey)
        self.terrain_mode_combo.currentIndexChanged.connect(self._on_terrain_mode_changed)
        ter_f.addRow("Ground:", self.terrain_mode_combo)

        sl_row = QtWidgets.QHBoxLayout()
        self.slope_x_spin = QtWidgets.QDoubleSpinBox()
        self.slope_x_spin.setRange(-20.0, 20.0)
        self.slope_x_spin.setSingleStep(1.0)
        self.slope_x_spin.setPrefix("X: ")
        self.slope_x_spin.setSuffix("%")
        self.slope_y_spin = QtWidgets.QDoubleSpinBox()
        self.slope_y_spin.setRange(-20.0, 20.0)
        self.slope_y_spin.setSingleStep(1.0)
        self.slope_y_spin.setPrefix("Y: ")
        self.slope_y_spin.setSuffix("%")
        sl_row.addWidget(self.slope_x_spin)
        sl_row.addWidget(self.slope_y_spin)
        ter_f.addRow("Slope:", sl_row)

        rg_row = QtWidgets.QHBoxLayout()
        self.step_h_spin = QtWidgets.QDoubleSpinBox()
        self.step_h_spin.setRange(-2.0, 2.0)
        self.step_h_spin.setSingleStep(0.2)
        self.step_h_spin.setPrefix("Step: ")
        self.step_h_spin.setSuffix("m")
        self.rough_spin = QtWidgets.QDoubleSpinBox()
        self.rough_spin.setRange(0.0, 1.2)
        self.rough_spin.setSingleStep(0.1)
        self.rough_spin.setPrefix("Rough: ")
        self.rough_spin.setSuffix("m")
        rg_row.addWidget(self.step_h_spin)
        rg_row.addWidget(self.rough_spin)
        ter_f.addRow("Profile:", rg_row)

        self.scan_status_lbl = QtWidgets.QLabel("Parametric ground — click 'Load Scan / Scale...' for OBJ/STL/PLY/XYZ.")
        self.scan_status_lbl.setWordWrap(False)
        self.scan_status_lbl.setFixedHeight(24)
        self.scan_status_lbl.setStyleSheet(
            "color: #93c5fd; background: #0f172a; border: 1px solid #334155; "
            "border-radius: 4px; padding: 2px 6px; font-size: 11px;"
        )
        ter_f.addRow(self.scan_status_lbl)

        scan_btn_row = QtWidgets.QHBoxLayout()
        self.btn_load_scan = QtWidgets.QPushButton("Load Scan / Scale...")
        self.btn_load_scan.setToolTip(
            "Load scanned 3D terrain (OBJ, STL, PLY, XYZ, ASC or FreeCAD object) and rescale CorelDRAW-style by known real size"
        )
        self.btn_load_scan.setStyleSheet(
            "background-color: #1d4ed8; color: #ffffff; border: 1px solid #3b82f6; font-weight: 600; padding: 4px 8px;"
        )
        self.btn_load_scan.clicked.connect(self._open_scanned_terrain_dialog)
        self.fit_eave_combo = QtWidgets.QComboBox()
        self.fit_eave_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.fit_eave_combo.setMinimumContentsLength(10)
        self.fit_eave_combo.addItem("Level Eaves", "level_horizon")
        self.fit_eave_combo.addItem("Follow Ground", "follow_terrain")
        self.fit_eave_combo.addItem("Hybrid Drain", "hybrid_drainage")
        scan_btn_row.addWidget(self.btn_load_scan, 1)
        scan_btn_row.addWidget(self.fit_eave_combo, 1)
        ter_f.addRow("Scan/Fit:", scan_btn_row)

        self.btn_auto_fit_terrain = QtWidgets.QPushButton("Auto-Fit Tent to Terrain")
        self.btn_auto_fit_terrain.setToolTip(
            "Automatically fit center & outer pole heights, slope-compensated guy anchors, and verify canopy headroom on the active terrain"
        )
        self.btn_auto_fit_terrain.setStyleSheet(
            "background-color: #15803d; color: #ffffff; border: 1px solid #22c55e; font-weight: 700; padding: 5px 10px;"
        )
        self.btn_auto_fit_terrain.clicked.connect(lambda: self._run_auto_fit_terrain())
        ter_f.addRow(self.btn_auto_fit_terrain)
        l4.addWidget(ter_box)

        obs_box = QtWidgets.QGroupBox("Site Obstacles (Trees, Walls && Boulders)")
        obs_v = QtWidgets.QVBoxLayout(obs_box)
        obs_v.setSpacing(4)
        obs_btns = QtWidgets.QHBoxLayout()
        btn_tree = QtWidgets.QPushButton("+ Tree")
        btn_tree.clicked.connect(lambda: self._add_quick_obstacle("tree"))
        btn_wall = QtWidgets.QPushButton("+ Wall")
        btn_wall.clicked.connect(lambda: self._add_quick_obstacle("wall"))
        btn_rock = QtWidgets.QPushButton("+ Boulder")
        btn_rock.clicked.connect(lambda: self._add_quick_obstacle("boulder"))
        btn_clr_obs = QtWidgets.QPushButton("Clear")
        btn_clr_obs.clicked.connect(self._clear_obstacles)
        obs_btns.addWidget(btn_tree)
        obs_btns.addWidget(btn_wall)
        obs_btns.addWidget(btn_rock)
        obs_btns.addWidget(btn_clr_obs)
        obs_v.addLayout(obs_btns)
        self.obs_list = QtWidgets.QListWidget()
        self.obs_list.setMaximumHeight(52)
        obs_v.addWidget(self.obs_list)
        l4.addWidget(obs_box)

        phys_box = QtWidgets.QGroupBox("Wind Gust, Pole Lean && Ponding Checks")
        phys_v = QtWidgets.QVBoxLayout(phys_box)
        phys_v.setSpacing(4)
        g_row = QtWidgets.QHBoxLayout()
        g_row.addWidget(QtWidgets.QLabel("Gust:"))
        self.gust_spin = QtWidgets.QDoubleSpinBox()
        self.gust_spin.setRange(40.0, 130.0)
        self.gust_spin.setSingleStep(5.0)
        self.gust_spin.setValue(80.0)
        self.gust_spin.setSuffix(" km/h")
        g_row.addWidget(self.gust_spin)
        self.sim_slip_chk = QtWidgets.QCheckBox("Simulate Pole Lean/Slip")
        self.sim_slip_chk.setChecked(True)
        g_row.addWidget(self.sim_slip_chk)
        phys_v.addLayout(g_row)

        chk_row = QtWidgets.QHBoxLayout()
        self.gust_chk = QtWidgets.QCheckBox("Wind Gust Unload")
        self.gust_chk.setChecked(True)
        self.pond_chk = QtWidgets.QCheckBox("Rain Ponding FSI")
        self.pond_chk.setChecked(True)
        chk_row.addWidget(self.gust_chk)
        chk_row.addWidget(self.pond_chk)
        phys_v.addLayout(chk_row)
        l4.addWidget(phys_box)
        l4.addStretch(1)

        self.tabs.addTab(t4, "4. Site")

        # TAB 5: Sun-Path & Real-Time Shade Projection + Printable Crew Field Sheet
        t5 = QtWidgets.QWidget()
        l5 = QtWidgets.QVBoxLayout(t5)
        l5.setSpacing(6)

        sun_box = QtWidgets.QGroupBox("Sun-Path && Real-Time 3D Shade Simulator")
        sf = QtWidgets.QFormLayout(sun_box)
        sf.setVerticalSpacing(5)

        self.loc_combo = QtWidgets.QComboBox()
        self.loc_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.loc_combo.setMinimumContentsLength(14)
        for lid, lspec in SITE_LOCATIONS.items():
            self.loc_combo.addItem(lspec.label, lid)
        loc_idx = self.loc_combo.findData("madrid_es")
        if loc_idx >= 0:
            self.loc_combo.setCurrentIndex(loc_idx)
        self.loc_combo.currentIndexChanged.connect(self._on_sun_params_changed)
        sf.addRow("Site:", self.loc_combo)

        date_row = QtWidgets.QHBoxLayout()
        date_row.setSpacing(4)
        self.month_combo = QtWidgets.QComboBox()
        for m_num, m_lbl in ((5, "May"), (6, "Jun"), (7, "Jul"), (8, "Aug"), (9, "Sep"), (10, "Oct")):
            self.month_combo.addItem(f"{m_lbl} ({m_num})", m_num)
        self.month_combo.setCurrentIndex(2)  # July
        self.month_combo.currentIndexChanged.connect(self._on_sun_params_changed)

        self.orient_spin = QtWidgets.QSpinBox()
        self.orient_spin.setRange(0, 355)
        self.orient_spin.setSingleStep(15)
        self.orient_spin.setPrefix("N +")
        self.orient_spin.setSuffix("°")
        self.orient_spin.valueChanged.connect(self._on_sun_params_changed)

        self.show_3d_sun_chk = QtWidgets.QCheckBox("3D Shadow")
        self.show_3d_sun_chk.setChecked(False)
        self.show_3d_sun_chk.toggled.connect(self._on_sun_params_changed)

        date_row.addWidget(self.month_combo)
        date_row.addWidget(self.orient_spin)
        date_row.addWidget(self.show_3d_sun_chk)
        sf.addRow("Date:", date_row)

        hr_row = QtWidgets.QHBoxLayout()
        self.hour_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.hour_slider.setRange(16, 40)  # 08:00 .. 20:00 in 0.5h steps
        self.hour_slider.setValue(33)  # 16:30
        self.hour_slider.setTickInterval(2)
        self.hour_slider.setTickPosition(QtWidgets.QSlider.TicksBelow)
        self.hour_slider.valueChanged.connect(self._on_sun_params_changed)
        self.hour_lbl = QtWidgets.QLabel("<b>16:30</b>")
        self.hour_lbl.setMinimumWidth(42)
        hr_row.addWidget(self.hour_slider, 1)
        hr_row.addWidget(self.hour_lbl)
        sf.addRow("Time:", hr_row)

        self.sun_summary_lbl = QtWidgets.QLabel("Move Time slider or toggle 3D Shadow to project canopy shade.")
        self.sun_summary_lbl.setWordWrap(True)
        self.sun_summary_lbl.setStyleSheet(
            "background:#0f172a;color:#e2e8f0;padding:6px 8px;border-radius:6px;font-size:10.8px;"
        )
        sf.addRow(self.sun_summary_lbl)
        l5.addWidget(sun_box)

        self.shade_table = QtWidgets.QTableWidget(0, 4)
        self.shade_table.setHorizontalHeaderLabels(["Hour", "Sun Alt / Az", "Guest Floor Shaded", "Shadow Area"])
        sh_h = self.shade_table.horizontalHeader()
        sh_h.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        sh_h.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        sh_h.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        sh_h.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.shade_table.verticalHeader().setVisible(False)
        self.shade_table.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.shade_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        l5.addWidget(self.shade_table, 1)

        crew_box = QtWidgets.QGroupBox("Field Crew Stakeout && Rigging Sheet")
        cr_l = QtWidgets.QHBoxLayout(crew_box)
        self.btn_drop_sun = QtWidgets.QPushButton("Drop Sun Side")
        self.btn_drop_sun.clicked.connect(self._drop_sun_facing_side)
        self.btn_crew_html = QtWidgets.QPushButton("Export Crew Sheet (HTML + SVG)...")
        self.btn_crew_html.clicked.connect(self._export_crew_sheet)
        cr_l.addWidget(self.btn_drop_sun)
        cr_l.addWidget(self.btn_crew_html, 1)
        l5.addWidget(crew_box)

        self.tabs.addTab(t5, "5. Sun && Crew")

        split.addWidget(self.tabs, 6)
        root.addLayout(split, 1)

        # ---- BOTTOM ACTION BAR ----
        foot = QtWidgets.QHBoxLayout()
        self.solve_btn = QtWidgets.QPushButton("Solve Knitted Stretch Physics && Build 3D Rig")
        self.solve_btn.setStyleSheet("font-weight:bold;padding:8px;")
        self.solve_btn.clicked.connect(
            lambda: self._solve_and_update_3d(fit_view=True, show_progress=True, auto_close_progress=False)
        )
        self.crew_foot_btn = QtWidgets.QPushButton("Crew Sheet...")
        self.crew_foot_btn.clicked.connect(self._export_crew_sheet)
        self.tentbook_foot_btn = QtWidgets.QPushButton("EN 13782 Tentbook...")
        self.tentbook_foot_btn.clicked.connect(lambda: self._export_en13782_tentbook())
        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        foot.addWidget(self.solve_btn, 1)
        foot.addWidget(self.crew_foot_btn)
        foot.addWidget(self.tentbook_foot_btn)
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
            (self.pole_sock_combo, getattr(c, "pole_sock_color", "none")),
            (self.floor_deck_combo, getattr(c, "include_groundsheet_deck", "none")),
            (self.sidewall_style_combo, getattr(c, "sidewall_style", "clear_pvc")),
            (self.stage_combo, int(c.rigging_stage)),
            (self.terrain_mode_combo, c.terrain.mode if c.terrain else "flat"),
            (self.pegs_per_guy_combo, str(getattr(c, "pegs_per_guy", "auto") or "auto")),
            (self.corner_mode_combo, str(getattr(c, "corner_guy_mode", "auto") or "auto")),
        ):
            idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.w_spin.setValue(c.width_m)
        self.l_spin.setValue(c.length_m)
        self.eave_spin.setValue(c.eave_height_m)
        sp_bay_ui = float(getattr(c, "outer_pole_spacing_m", 0.0) or 0.0)
        self.outer_spacing_spin.setValue(sp_bay_ui if sp_bay_ui >= 3.5 else 5.0)
        mat_default_gsm = float(get_membrane_material(c.fabric_id).weight_g_m2)
        eff_gsm_ui = float(c.fabric_weight_g_m2) if float(getattr(c, "fabric_weight_g_m2", 0.0)) > 1.0 else mat_default_gsm
        self.fabric_gsm_spin.setValue(eff_gsm_ui)
        self.prestretch_spin.setValue(c.pre_stretch_pct)
        self.catenary_chk.setChecked(c.catenary_boundary_rope)
        self.inset_pct_spin.setValue(float(getattr(c, "border_inset_pct", 7.5)))
        self.border_rope_kn_spin.setValue(float(getattr(c, "border_rope_tension_kn", 2.4)))
        self.inset_pct_spin.setEnabled(bool(c.catenary_boundary_rope))
        self.border_rope_kn_spin.setEnabled(bool(c.catenary_boundary_rope))
        self.v_bridle_chk.setChecked(bool(getattr(c, "use_window_v_bridles", True)) and not c.catenary_boundary_rope)
        self.storm_chk.setChecked(c.include_storm_belts)
        self.v_peg_chk.setChecked(bool(getattr(c, "use_v_peg_straps", True)))
        self.swivel_base_chk.setChecked(bool(getattr(c, "use_outer_swivel_bases", False)))
        self.covers_chk.setChecked(bool(getattr(c, "include_peg_and_ratchet_covers", True)))
        self.scale_fig_chk.setChecked(bool(getattr(c, "show_scale_figure", True)))
        if c.terrain is not None:
            self.slope_x_spin.setValue(c.terrain.slope_x_pct)
            self.slope_y_spin.setValue(c.terrain.slope_y_pct)
            self.step_h_spin.setValue(c.terrain.step_height_m)
            self.rough_spin.setValue(c.terrain.roughness_m)
        is_scanned = bool(c.terrain is not None and c.terrain.mode == "scanned")
        for w_p in (self.slope_x_spin, self.slope_y_spin, self.step_h_spin, self.rough_spin):
            w_p.setEnabled(not is_scanned)
        self._update_scan_status_label()
        self.gust_spin.setValue(c.wind_gust_kmh)
        self.sim_slip_chk.setChecked(c.simulate_pole_slip)
        self.gust_chk.setChecked(c.run_wind_gust_check)
        self.pond_chk.setChecked(c.run_ponding_check)
        for sname, cb in self.side_combos.items():
            idx = cb.findData(c.side_modes.get(sname, "up"))
            if idx >= 0:
                cb.setCurrentIndex(idx)
        self._sync_selected_pole_fields()
        self._sync_obstacle_list()
        self._update_plan_box_title()
        self._updating = False

    def _update_scan_status_label(self):
        ter = getattr(self._config, "terrain", None)
        if ter is not None and ter.mode == "scanned" and ter.scanned_terrain:
            sd = ScannedTerrainData.from_dict(ter.scanned_terrain)
            if sd is not None:
                short_name = sd.source_name.replace("Demo Scan — ", "")
                if len(short_name) > 22:
                    short_name = short_name[:20] + "…"
                self.scan_status_lbl.setText(
                    f"<b>{short_name}</b> • {sd.width_m:.1f}×{sd.length_m:.1f}m • ΔZ {sd.relief_m:.2f}m (×{sd.total_scale_x:.2f})"
                )
                self.scan_status_lbl.setToolTip(
                    f"{sd.source_name}\nSize: {sd.width_m:.2f} × {sd.length_m:.2f} m | Relief: {sd.relief_m:.2f} m\n"
                    f"Calibration: {sd.calibration_note}"
                )
                return
        if ter is not None and ter.mode != "flat":
            self.scan_status_lbl.setText(f"Parametric: {SITE_TERRAIN_MODES.get(ter.mode, ter.mode)}")
            self.scan_status_lbl.setToolTip("Use Auto-Fit Tent to Terrain below to fit poles & guy anchors.")
        else:
            self.scan_status_lbl.setText("Flat ground — click 'Load Scan / Scale...' for OBJ/STL/PLY/XYZ.")
            self.scan_status_lbl.setToolTip("Load a scanned 3D terrain mesh or point cloud and rescale CorelDRAW-style.")

    def _update_plan_box_title(self):
        n_k = sum(1 for p in self._config.poles if p.role == "king")
        n_q = sum(1 for p in self._config.poles if p.role == "queen")
        self.plan_box.setTitle(f"2D Pole && V-Peg Plan ({n_k + n_q} Center: {n_k}K / {n_q}Q)")

    def _sync_obstacle_list(self):
        self.obs_list.clear()
        for ob in (self._config.obstacles or []):
            if ob.kind == "tree":
                txt = f"{ob.obs_id} (Tree) @ ({ob.x_m:.1f}, {ob.y_m:.1f})m — H={ob.height_m:.1f}m, R={ob.width_m:.1f}m"
            elif ob.kind == "wall":
                txt = f"{ob.obs_id} (Wall) @ ({ob.x_m:.1f}, {ob.y_m:.1f})m — L={2*ob.radius_m:.1f}m, H={ob.height_m:.1f}m"
            else:
                txt = f"{ob.obs_id} (Rock) @ ({ob.x_m:.1f}, {ob.y_m:.1f})m — R={ob.radius_m:.1f}m, H={ob.height_m:.1f}m"
            self.obs_list.addItem(txt)
        if not self._config.obstacles:
            self.obs_list.addItem("(No site obstacles — use + Tree / + Wall / + Boulder above)")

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
        c.fabric_weight_g_m2 = float(self.fabric_gsm_spin.value())
        c.fabric_color = str(self.color_combo.currentData())
        c.pole_system = str(self.pole_sys_combo.currentData())
        c.anchor_system = str(self.anchor_sys_combo.currentData())
        c.guy_system = str(self.guy_sys_combo.currentData())
        c.pegs_per_guy = str(self.pegs_per_guy_combo.currentData() or "auto")
        c.corner_guy_mode = str(self.corner_mode_combo.currentData() or "auto")
        sp_ui = float(self.outer_spacing_spin.value())
        c.outer_pole_spacing_m = 0.0 if (c.shape == "f_series" and abs(sp_ui - 5.0) < 0.05) else sp_ui
        c.pole_sock_color = str(self.pole_sock_combo.currentData() or "none")
        c.include_groundsheet_deck = str(self.floor_deck_combo.currentData() or "none")
        c.sidewall_style = str(self.sidewall_style_combo.currentData() or "clear_pvc")
        c.use_window_v_bridles = self.v_bridle_chk.isChecked()
        c.use_v_peg_straps = self.v_peg_chk.isChecked()
        c.use_outer_swivel_bases = self.swivel_base_chk.isChecked()
        c.include_peg_and_ratchet_covers = self.covers_chk.isChecked()
        c.show_scale_figure = self.scale_fig_chk.isChecked()
        c.pre_stretch_pct = float(self.prestretch_spin.value())
        c.catenary_boundary_rope = self.catenary_chk.isChecked()
        c.border_inset_pct = float(self.inset_pct_spin.value())
        c.border_rope_tension_kn = float(self.border_rope_kn_spin.value())
        c.include_storm_belts = self.storm_chk.isChecked()
        c.rigging_stage = int(self.stage_combo.currentData() or 3)
        prev_scan = c.terrain.scanned_terrain if c.terrain is not None else None
        c.terrain = SiteTerrainConfig(
            mode=str(self.terrain_mode_combo.currentData() or "flat"),
            slope_x_pct=float(self.slope_x_spin.value()),
            slope_y_pct=float(self.slope_y_spin.value()),
            step_height_m=float(self.step_h_spin.value()),
            step_x_m=0.0,
            roughness_m=float(self.rough_spin.value()),
            scanned_terrain=prev_scan,
        )
        c.wind_gust_kmh = float(self.gust_spin.value())
        c.simulate_pole_slip = self.sim_slip_chk.isChecked()
        c.run_wind_gust_check = self.gust_chk.isChecked()
        c.run_ponding_check = self.pond_chk.isChecked()
        for sname, cb in self.side_combos.items():
            c.side_modes[sname] = str(cb.currentData())

    def _on_border_inset_toggled(self, checked: bool):
        self.inset_pct_spin.setEnabled(bool(checked))
        self.border_rope_kn_spin.setEnabled(bool(checked))
        if self._updating:
            return
        if checked and self.v_bridle_chk.isChecked():
            self._updating = True
            self.v_bridle_chk.setChecked(False)
            self._updating = False
        self._solve_and_update_3d(fit_view=False)

    def _on_fabric_changed(self):
        if self._updating:
            return
        fid = str(self.fabric_combo.currentData() or "stretch_v3_720")
        mat = get_membrane_material(fid)
        self._updating = True
        self.fabric_gsm_spin.setValue(float(mat.weight_g_m2))
        self._updating = False
        self._solve_and_update_3d(fit_view=False)

    def _on_preset_changed(self):
        if self._updating:
            return
        pid = str(self.preset_combo.currentData())
        self._apply_preset_selection(pid)

    def _apply_preset_selection(self, pid: str) -> None:
        old_terrain = self._config.terrain
        old_obs = list(self._config.obstacles)
        spec = STRETCH_PRESETS.get(pid, STRETCH_PRESETS["modular_medium_10_5x15"])
        preset_has_site = bool(spec.get("default_terrain") or spec.get("default_obstacles"))
        self._config = create_stretch_preset_config(
            preset_id=pid,
            apply_preset_defaults=True,
        )
        if not preset_has_site and not self._preset_owned_site:
            self._config.terrain = old_terrain
            self._config.obstacles = old_obs
        self._preset_owned_site = preset_has_site
        self._warm_nodes = None
        self._selected_pole_idx = 0
        self._sync_ui_from_config()
        self._solve_and_update_3d(fit_view=True)

    def _open_preset_gallery(self):
        show_tent_preset_gallery(self)

    def _on_rigging_style_changed(self):
        if self._updating:
            return
        sid = str(self.style_combo.currentData())
        _, smodes = STRETCH_RIGGING_STYLES.get(sid, STRETCH_RIGGING_STYLES["corners_down"])
        self._updating = True
        self._config.rigging_style = sid
        self._config.side_modes = dict(smodes)
        self._warm_nodes = None
        reset_stretch_rigging_overrides(self._config)
        for sname, cb in self.side_combos.items():
            idx = cb.findData(smodes.get(sname, "up"))
            if idx >= 0:
                cb.setCurrentIndex(idx)
        self._updating = False
        self._solve_and_update_3d(fit_view=False)

    def _on_terrain_mode_changed(self):
        if self._updating:
            return
        self._preset_owned_site = False
        tmode = str(self.terrain_mode_combo.currentData() or "flat")
        if tmode == "scanned" and not (self._config.terrain and self._config.terrain.scanned_terrain):
            if not self._open_scanned_terrain_dialog():
                self._updating = True
                idx_f = self.terrain_mode_combo.findData(self._config.terrain.mode if self._config.terrain else "flat")
                if idx_f >= 0:
                    self.terrain_mode_combo.setCurrentIndex(idx_f)
                self._updating = False
            return

        self._updating = True
        if tmode == "sloped_hill" and abs(self.slope_x_spin.value()) < 0.5 and abs(self.slope_y_spin.value()) < 0.5:
            self.slope_x_spin.setValue(9.0)
            self.slope_y_spin.setValue(4.0)
        elif tmode == "terraced_patio" and abs(self.step_h_spin.value()) < 0.1:
            self.step_h_spin.setValue(0.8)
            self.slope_x_spin.setValue(2.0)
        elif tmode == "rough_ground" and self.rough_spin.value() < 0.05:
            self.slope_x_spin.setValue(7.0)
            self.rough_spin.setValue(0.45)
        elif tmode == "flat":
            self.slope_x_spin.setValue(0.0)
            self.slope_y_spin.setValue(0.0)
            self.step_h_spin.setValue(0.0)
            self.rough_spin.setValue(0.0)
        is_scanned = tmode == "scanned"
        for w_p in (self.slope_x_spin, self.slope_y_spin, self.step_h_spin, self.rough_spin):
            w_p.setEnabled(not is_scanned)
        self._updating = False
        self._pull_config_from_ui()
        self._update_scan_status_label()
        self._solve_and_update_3d(fit_view=True)

    def _open_scanned_terrain_dialog(self) -> bool:
        """Open the Scanned 3D Terrain Loader & CorelDRAW-Style Calibration dialog."""
        self._pull_config_from_ui()
        init_scan = (
            ScannedTerrainData.from_dict(self._config.terrain.scanned_terrain)
            if (self._config.terrain and self._config.terrain.scanned_terrain)
            else None
        )
        pole_xy = [(p.x_m, p.y_m, p.role) for p in (self._config.poles or [])]
        cur_strat = str(self.fit_eave_combo.currentData() or "level_horizon")
        dlg = ScannedTerrainDialog(
            initial_scan=init_scan,
            tent_width_m=self._config.width_m,
            tent_length_m=self._config.length_m,
            pole_xy=pole_xy,
            initial_eave_strategy=cur_strat,
            parent=self,
        )
        if dlg.exec() != QtWidgets.QDialog.Accepted or dlg.scanned_terrain is None:
            return False

        self._preset_owned_site = False
        if self._config.terrain is None:
            self._config.terrain = SiteTerrainConfig()
        self._config.terrain.mode = "scanned"
        self._config.terrain.scanned_terrain = dlg.scanned_terrain.to_dict()
        idx_s = self.fit_eave_combo.findData(dlg.selected_eave_strategy)
        if idx_s >= 0:
            self.fit_eave_combo.setCurrentIndex(idx_s)
        self._sync_ui_from_config()

        if dlg.auto_fit_requested:
            self._run_auto_fit_terrain(
                eave_strategy=dlg.selected_eave_strategy,
                find_best_footprint=dlg.find_best_footprint_requested,
            )
        else:
            self._warm_nodes = None
            self._solve_and_update_3d(fit_view=True)
        return True

    def _run_auto_fit_terrain(
        self,
        eave_strategy: Optional[str] = None,
        find_best_footprint: bool = False,
        auto_close_progress: bool = False,
    ):
        """Automatically fit pole heights, eaves, and slope-compensated guy anchors to the active terrain."""
        self._canvas_live_timer.stop()
        self._spin_debounce_timer.stop()
        self._pull_config_from_ui()
        strat = str(eave_strategy or self.fit_eave_combo.currentData() or "level_horizon")
        opts = TerrainFitOptions(
            eave_strategy=strat,
            auto_find_best_footprint=bool(find_best_footprint),
            auto_adjust_guy_offsets=True,
            snap_modular_poles=True,
        )
        color_mode = str(self.view_mode_combo.currentData() or "fabric")
        show_calc = self.show_calc_mesh_chk.isChecked()
        tmode = self._config.terrain.mode if self._config.terrain else "flat"

        try:
            def _do_fit(cb):
                res_fit, fit_info = auto_fit_tent_to_terrain(
                    self._config,
                    options=opts,
                    progress_cb=(lambda p, m: cb(int(0.82 * p), m)) if cb is not None else None,
                )
                study, res_out, rig_out = build_stretch_tent_scene(
                    self._doc,
                    self._config,
                    stretch_res=res_fit,
                    study_name="TensileStudy",
                    color_mode=color_mode,
                    show_calculation_mesh=show_calc,
                    progress_cb=(lambda p, m: cb(82 + int(0.18 * p), m)) if cb is not None else None,
                )
                return study, res_out, rig_out, fit_info

            study, res, rig, fit_info = run_with_tensile_progress(
                "Auto-Fit Stretch Tent to 3D Terrain",
                _do_fit,
                parent=self,
                subtitle=(
                    f"Terrain: {SITE_TERRAIN_MODES.get(tmode, tmode)} | Strategy: {strat.replace('_', ' ')} | "
                    f"Tent {self._config.width_m:.1f} × {self._config.length_m:.1f} m"
                ),
                auto_close=auto_close_progress,
                summary_fn=lambda out: out[3].summary,
            )

            self._study = study
            self._last_res = res
            self._last_rig = rig
            self._warm_nodes = res.mesh.nodes.copy()
            self._sync_ui_from_config()
            self.canvas.set_state(self._config, res, self._selected_pole_idx)
            self._populate_metrics(res, rig)
            self._refresh_sun_shade()
            if self._dragger is not None:
                self._dragger.set_data(self._config, res)
            refresh_tensile_inspector_if_open()

            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
                FreeCADGui.ActiveDocument.ActiveView.fitAll()

            warn_txt = f" | ⚠ {'; '.join(fit_info.warnings)}" if fit_info.warnings else ""
            self.status_lbl.setText(f"{fit_info.summary}{warn_txt}")
        except Exception as exc:
            self.status_lbl.setText(f"Auto-Fit Terrain Error: {exc}")

    def _add_quick_obstacle(self, kind: str):
        n = len(self._config.obstacles) + 1
        hw = 0.5 * self._config.width_m
        hl = 0.5 * self._config.length_m
        if kind == "tree":
            ob = SiteObstacleSpec(
                obs_id=f"Tree{n}",
                kind="tree",
                x_m=round(-0.48 * hw if n % 2 else 0.55 * hw, 1),
                y_m=round(0.48 * hl, 1),
                radius_m=0.32,
                height_m=5.8,
                width_m=2.0,
                crown_base_z_m=2.7,
            )
        elif kind == "wall":
            ob = SiteObstacleSpec(
                obs_id=f"Wall{n}",
                kind="wall",
                x_m=round(0.32 * hw, 1),
                y_m=round(-0.34 * hl, 1),
                radius_m=2.8,
                height_m=2.2,
                width_m=0.35,
                wall_axis="x",
            )
        else:
            ob = SiteObstacleSpec(
                obs_id=f"Rock{n}",
                kind="boulder",
                x_m=round(-0.30 * hw, 1),
                y_m=round(-0.28 * hl, 1),
                radius_m=1.1,
                height_m=0.75,
            )
        self._config.obstacles.append(ob)
        self._sync_obstacle_list()
        self._solve_and_update_3d(fit_view=False)

    def _clear_obstacles(self):
        self._config.obstacles.clear()
        self._sync_obstacle_list()
        self._solve_and_update_3d(fit_view=False)

    def _on_side_override_changed(self):
        if self._updating:
            return
        self._solve_and_update_3d(fit_view=False)

    def _on_view_mode_changed(self):
        if self._updating:
            return
        if self._study is not None and self._last_res is not None:
            mode = str(self.view_mode_combo.currentData() or "fabric")
            _apply_stretch_viewport_colors(self._study, self._last_res, color_mode=mode)
        else:
            self._solve_and_update_3d(fit_view=False)

    def _toggle_add_pole_mode(self, checked: bool, role: str):
        if checked:
            if role == "king" and self.add_queen_btn.isChecked():
                self.add_queen_btn.blockSignals(True)
                self.add_queen_btn.setChecked(False)
                self.add_queen_btn.blockSignals(False)
            elif role == "queen" and self.add_king_btn.isChecked():
                self.add_king_btn.blockSignals(True)
                self.add_king_btn.setChecked(False)
                self.add_king_btn.blockSignals(False)
            self.canvas.set_add_mode(True, role=role)
            self.status_lbl.setText(
                f"Continuous +{role.upper()} add mode active: click inside tent plan as many times as desired."
            )
        else:
            if not self.add_king_btn.isChecked() and not self.add_queen_btn.isChecked():
                self.canvas.set_add_mode(False)

    def _on_canvas_pole_selected(self, idx: int):
        self._selected_pole_idx = idx
        self._sync_selected_pole_fields()

    def _on_canvas_pole_moved(self, idx: int, wx: float, wy: float):
        if 0 <= idx < len(self._config.poles):
            self._selected_pole_idx = idx
            self._config.poles[idx].x_m = wx
            self._config.poles[idx].y_m = wy
            self._sync_selected_pole_fields()

    def _on_canvas_item_selected(self, kind: str, target_id: str):
        if kind == "center_pole":
            for i, p in enumerate(self._config.poles):
                if p.pole_id == target_id:
                    self._selected_pole_idx = i
                    self._sync_selected_pole_fields()
                    break
        self.status_lbl.setText(f"Selected {kind.replace('_', ' ')}: {target_id}")

    def _on_canvas_rigging_dragged_live(self, hud_msg: str):
        self._sync_selected_pole_fields()
        self.status_lbl.setText(f"Live Drag: {hud_msg}")
        if self.live_solver_chk.isChecked():
            if not self._canvas_live_timer.isActive():
                self._canvas_live_timer.start()

    def _on_canvas_live_tick(self):
        if not self.live_solver_chk.isChecked():
            return
        try:
            res_live = solve_stretch_form_finding(
                self._config,
                warm_nodes=self._warm_nodes,
                live_preview=True,
            )
            self._last_res = res_live
            self._warm_nodes = res_live.mesh.nodes.copy()
            self.canvas.set_state(self._config, res_live, self._selected_pole_idx)
            self._populate_metrics(res_live, self._last_rig)
            if self._dragger is not None and self._dragger.active:
                self._dragger.config = self._config
                self._dragger.res = res_live
                self._dragger._last_nodes = self._warm_nodes
                self._dragger.update_live_preview(res_live)
        except Exception as exc:
            self.status_lbl.setText(f"Live Solver Warning: {exc}")

    def _on_canvas_rigging_committed(self, msg: str):
        self._commit_rigging_change(msg)

    def _on_live_solver_toggled(self, checked: bool):
        if self._dragger is not None:
            self._dragger.live_solver_enabled = bool(checked)

    def _on_smart_snap_changed(self, *_args):
        enabled = bool(self.smart_snap_chk.isChecked())
        self._snap_config.enabled = enabled
        g_step = float(self.snap_grid_combo.currentData() or 0.0)
        self._snap_config.grid_step_m = g_step
        self._snap_config.snap_grid = g_step > 0.0
        for attr, act in getattr(self, "_snap_rule_actions", {}).items():
            setattr(self._snap_config, attr, bool(act.isChecked()))
        self.snap_grid_combo.setEnabled(enabled)
        self.snap_rules_btn.setEnabled(enabled)
        self.canvas.set_snap_config(self._snap_config)
        if self._dragger is not None:
            self._dragger.snap_config = self._snap_config
            self._dragger._sticky_snap.reset()
        if enabled:
            grid_txt = f"{g_step:.2f} m grid" if g_step > 0.0 else "grid off"
            self.status_lbl.setText(
                f"Smart Snap ON ({grid_txt}) — alignment, symmetry, midpoints, 5.0 m safe ring, 90° guy rays & pole heights active (hold Alt to bypass)."
            )
        else:
            self.status_lbl.setText("Smart Snap OFF — free drag in 2D plan and 3D viewport.")

    def toggle_3d_dragger(self, checked: bool):
        self.drag_3d_btn.blockSignals(True)
        self.drag_3d_btn.setChecked(bool(checked))
        self.drag_3d_btn.blockSignals(False)
        if self._dragger is None:
            return
        self._dragger.live_solver_enabled = bool(self.live_solver_chk.isChecked())
        if checked:
            self._dragger.set_data(self._config, self._last_res)
            ok = self._dragger.attach(self._doc)
            if ok:
                self.status_lbl.setText(
                    "3D Drag Handles active: drag pole cones (height), cyan floor discs (XY), teal diamonds (500mm patches), or green pegs (snap)."
                )
            else:
                self.drag_3d_btn.blockSignals(True)
                self.drag_3d_btn.setChecked(False)
                self.drag_3d_btn.blockSignals(False)
        else:
            self._dragger.detach()
            self.status_lbl.setText("3D Drag Handles hidden.")

    def _reset_rigging_overrides(self):
        reset_stretch_rigging_overrides(self._config)
        self._warm_nodes = None
        self._solve_and_update_3d(fit_view=False)
        self.status_lbl.setText("Reset all perimeter pole heights, patch slides, soldier, and ground anchor overrides.")

    def _on_geometry_spin_changed(self):
        if self._updating or not self.live_solver_chk.isChecked():
            return
        self._spin_debounce_timer.start()

    def _on_spin_debounce_tick(self):
        self._warm_nodes = None
        self._solve_and_update_3d(fit_view=False, show_progress=False)

    def _on_3d_dragger_selected(self, hit: RigHandle3D):
        self._on_canvas_item_selected(
            "center_pole" if hit.kind.startswith("center_pole") else hit.kind,
            hit.target_id,
        )

    def _on_3d_dragger_live(self, res_live: StretchFormFindingResult, hud_msg: str):
        self._last_res = res_live
        self._warm_nodes = res_live.mesh.nodes.copy()
        self._updating = True
        self._sync_selected_pole_fields()
        self._updating = False
        self.canvas.set_state(self._config, res_live, self._selected_pole_idx)
        self._populate_metrics(res_live, self._last_rig)
        self.status_lbl.setText(hud_msg)

    def _on_3d_dragger_commit(self, config: StretchTentConfig, res_full: StretchFormFindingResult, msg: str):
        self._config = config
        self._commit_rigging_change(msg, pre_solved=res_full)

    def _commit_rigging_change(self, msg: str = "", pre_solved: Optional[StretchFormFindingResult] = None) -> None:
        self._canvas_live_timer.stop()
        self._spin_debounce_timer.stop()
        try:
            self._doc.openTransaction("Edit Stretch Tent Rigging")
            res = (
                pre_solved
                if pre_solved is not None
                else solve_stretch_form_finding(
                    self._config,
                    warm_nodes=self._warm_nodes,
                    live_preview=False,
                )
            )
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
            self._warm_nodes = res.mesh.nodes.copy()
            self._doc.commitTransaction()

            self._updating = True
            self._sync_selected_pole_fields()
            self._updating = False
            self.canvas.set_state(self._config, res, self._selected_pole_idx)
            self._populate_metrics(res, rig)
            self._refresh_sun_shade()
            if self._dragger is not None:
                self._dragger.set_data(self._config, res)
            refresh_tensile_inspector_if_open()
            self.status_lbl.setText(f"{msg} | {res.diagnostics}" if msg else res.diagnostics)
        except Exception as exc:
            try:
                self._doc.abortTransaction()
            except Exception:
                pass
            self.status_lbl.setText(f"Stretch Commit Error: {exc}")

    def _on_canvas_pole_added(self, wx: float, wy: float, role: str = "king"):
        if role == "king":
            n_k = sum(1 for p in self._config.poles if p.role == "king") + 1
            king_h = max(
                float(self.eave_spin.value()) + 1.5,
                max((p.height_m for p in self._config.poles if p.role == "king"), default=4.8),
            )
            self._config.poles.append(
                StretchPoleSpec(f"K{n_k}", "king", wx, wy, round(king_h, 2), "alu_mushroom_250", "universal_slider")
            )
        else:
            n_q = sum(1 for p in self._config.poles if p.role == "queen") + 1
            queen_h = max(
                float(self.eave_spin.value()) + 0.85,
                max((p.height_m for p in self._config.poles if p.role == "queen"), default=3.6),
            )
            self._config.poles.append(
                StretchPoleSpec(f"Q{n_q}", "queen", wx, wy, round(queen_h, 2), "rubber_dome_150", "rubber_foot")
            )
        self._selected_pole_idx = len(self._config.poles) - 1
        self._sync_selected_pole_fields()
        self._update_plan_box_title()
        self._solve_and_update_3d(fit_view=False)

    def _apply_center_pole_grid(self):
        self._pull_config_from_ui()
        cols = int(self.grid_cols_spin.value())
        rows = int(self.grid_rows_spin.value())
        pattern = str(self.grid_pattern_combo.currentData() or "grid")
        king_h = max(
            float(self._config.eave_height_m) + 1.6,
            max((p.height_m for p in self._config.poles if p.role == "king"), default=5.0),
        )
        queen_h = max(float(self._config.eave_height_m) + 0.85, king_h - 1.1)
        self._config.poles = generate_center_pole_grid(
            width_m=self._config.width_m,
            length_m=self._config.length_m,
            cols=cols,
            rows=rows,
            king_height_m=round(king_h, 2),
            queen_height_m=round(queen_h, 2),
            pattern=pattern,
        )
        self._selected_pole_idx = 0
        self._sync_selected_pole_fields()
        self._update_plan_box_title()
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
        self._update_plan_box_title()
        self._solve_and_update_3d(fit_view=False)

    def _delete_selected_pole(self):
        if len(self._config.poles) <= 1:
            self.status_lbl.setText("At least 1 internal push-up pole must remain in a stretch tent.")
            return
        self._config.poles.pop(self._selected_pole_idx)
        self._selected_pole_idx = max(0, self._selected_pole_idx - 1)
        self._sync_selected_pole_fields()
        self._update_plan_box_title()
        self._solve_and_update_3d(fit_view=False)

    def _on_toggle_calc_mesh(self, checked: bool):
        if self._updating or self._study is None:
            return
        set_calculation_mesh_visibility(self._study, checked)
        if self._last_res is not None:
            mode = str(self.view_mode_combo.currentData() or "fabric")
            _apply_stretch_viewport_colors(self._study, self._last_res, color_mode=mode)

    def _solve_and_update_3d(
        self,
        fit_view: bool = False,
        show_progress: bool = True,
        auto_close_progress: bool = True,
    ):
        self._canvas_live_timer.stop()
        self._spin_debounce_timer.stop()
        self._pull_config_from_ui()
        self._update_plan_box_title()
        color_mode = str(self.view_mode_combo.currentData() or "fabric")
        show_calc = self.show_calc_mesh_chk.isChecked()
        try:
            def _do_solve(cb):
                res_loc = solve_stretch_form_finding(
                    self._config,
                    warm_nodes=self._warm_nodes,
                    live_preview=False,
                    progress_cb=(lambda p, m: cb(int(0.84 * p), m)) if cb is not None else None,
                )
                return build_stretch_tent_scene(
                    self._doc,
                    self._config,
                    stretch_res=res_loc,
                    study_name="TensileStudy",
                    color_mode=color_mode,
                    show_calculation_mesh=show_calc,
                    progress_cb=cb,
                )

            if show_progress:
                study, res, rig = run_with_tensile_progress(
                    "Freeform Stretch Tent Knitted Physics & 3D Rig",
                    _do_solve,
                    parent=self,
                    subtitle=(
                        f"{self._config.preset_id} | {self._config.width_m:.1f} × {self._config.length_m:.1f} m | "
                        f"{len(self._config.poles)} internal poles | {float(self._config.fabric_weight_g_m2 or 720.0):.0f} g/m²"
                    ),
                    auto_close=auto_close_progress,
                    summary_fn=lambda out: (
                        f"Area={out[1].ff_result.surface_area_m2:.1f} m², Peak Strain={out[1].peak_stretch_pct:.1f}%, "
                        f"Border Droop={out[1].border_eave_droop_mm:.0f} mm, {out[2].objects_created} rigging parts"
                    ),
                )
            else:
                study, res, rig = _do_solve(None)

            self._study = study
            self._last_res = res
            self._last_rig = rig
            self._warm_nodes = res.mesh.nodes.copy()
            self.canvas.set_state(self._config, res, self._selected_pole_idx)
            self._populate_metrics(res, rig)
            self._refresh_sun_shade()
            if self._dragger is not None:
                self._dragger.set_data(self._config, res)
            refresh_tensile_inspector_if_open()

            if FreeCAD.GuiUp and FreeCADGui.ActiveDocument and FreeCADGui.ActiveDocument.ActiveView:
                if fit_view:
                    FreeCADGui.ActiveDocument.ActiveView.viewIsometric()
                    FreeCADGui.ActiveDocument.ActiveView.fitAll()
            self.status_lbl.setText(res.diagnostics)
        except Exception as exc:
            self.status_lbl.setText(f"Stretch Form-Finding Error: {exc}")

    def _populate_metrics(self, res: StretchFormFindingResult, rig):
        import html as _html

        st_col = "#4ade80" if res.stretch_ok else "#fb7185"
        kz = res.knit_zone_summary or {}
        locked_pct = kz.get("locked_pct", 0.0)
        slack_pct = kz.get("slack_pct", 0.0)

        slip_col = "#fb7185" if res.any_pole_slip_risk else "#4ade80"
        slip_txt = "⚠ POLE SLIP / UNLOAD" if res.any_pole_slip_risk else "All Poles LOCKED"

        if res.wind_gust is not None:
            wg = res.wind_gust
            wg_col = "#4ade80" if wg.safe else "#fb7185"
            wg_txt = f"{wg.wind_speed_kmh:.0f}km/h: {wg.max_gust_deflection_mm:.0f}mm ({'OK' if wg.safe else 'UNLOAD!'})"
        else:
            wg_col = "#94a3b8"
            wg_txt = "Off"

        if res.ponding is not None:
            pr = res.ponding
            dr_col = "#4ade80" if pr.safe else "#fb7185"
            dr_txt = f"{pr.pond_volume_liters:.0f}L ({'Drain OK' if pr.safe else 'PONDING!'})"
        else:
            dr_col = "#4ade80"
            dr_txt = "Drain OK"

        eff_gsm = float(getattr(res, "fabric_weight_g_m2", 720.0) or 720.0)
        eave_droop = float(getattr(res, "border_eave_droop_mm", 0.0) or 0.0)
        raw_droop = float(getattr(res, "border_droop_no_bridle_mm", 0.0) or 0.0)
        arch_rise = float(getattr(res, "border_inset_arch_rise_mm", 0.0) or 0.0)
        rope_kn = float(getattr(res, "border_rope_tension_kn", 0.0) or 0.0)
        use_vb = bool(getattr(self._config, "use_window_v_bridles", True))
        if self._config.catenary_boundary_rope:
            if eave_droop >= 65.0:
                droop_col = "#fbbf24"
                droop_txt = f"Inset +{arch_rise:.0f}mm | Rope {rope_kn:.1f}kN (Sag {eave_droop:.0f}mm)"
            else:
                droop_col = "#4ade80"
                droop_txt = f"Inset +{arch_rise:.0f}mm | Rope {rope_kn:.1f}kN ({eave_droop:.0f}mm)"
        elif use_vb:
            droop_col = "#4ade80" if eave_droop < 65.0 else "#fbbf24"
            vb_stretch = float(getattr(res, "v_bridle_rope_stretch_mm", 0.0) or 0.0)
            droop_txt = (
                f"{eave_droop:.0f} mm (V-Bridle +{vb_stretch:.0f}mm rope stretch)"
                if vb_stretch > 40.0
                else f"{eave_droop:.0f} mm (V-Bridle)"
            )
        elif eave_droop >= 85.0:
            droop_col = "#fb7185"
            droop_txt = f"{eave_droop:.0f} mm (⚠ Hang — Fit V-Bridles!)"
        else:
            droop_col = "#fbbf24"
            droop_txt = f"{eave_droop:.0f} mm (No V-Bridle)"

        stage_lbl = {1: "Stage 1: Staked", 2: "Stage 2: Poles Up", 3: "Stage 3: Ratchet Locked"}.get(res.rigging_stage, "Stage 3")
        self.kpi_card.setText(
            f"<b style='color:#38bdf8'>{_html.escape(STRETCH_PRESETS.get(self._config.preset_id, {}).get('name', 'Stretch Tent'))}</b> "
            f"<span style='color:#94a3b8'>[{stage_lbl}]</span><br>"
            f"Fabric: <b>{eff_gsm:.0f} g/m²</b> ({res.fabric_mass_kg:.0f} kg) | "
            f"Border: <b style='color:{droop_col}'>{droop_txt}</b><br>"
            f"Knit Lock-Up: <b style='color:#facc15'>{locked_pct:.0f}% Locked</b> / "
            f"<span style='color:#60a5fa'>{slack_pct:.0f}% Slack</span> | "
            f"Peak=<b style='color:{st_col}'>{res.peak_stretch_pct:.1f}%</b><br>"
            f"Stability: <b style='color:{slip_col}'>{slip_txt}</b> | "
            f"Rain: <b style='color:{dr_col}'>{dr_txt}</b><br>"
            f"Wind Gust: <b style='color:{wg_col}'>{wg_txt}</b> | "
            f"Peg Pull=<b>{res.max_peg_pullout_kgf:.0f} kgf</b><br>"
            f"<span style='color:#94a3b8'>Usable {res.usable_area_m2:.0f} m² ({res.seated_dinner_pax} din / {res.cocktail_pax} cockt) | Rig {rig.total_system_mass_kg:.0f} kg</span>"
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

        # Populate Pole Overflow / Slip / Wind Gust Check table
        self.pole_table.setRowCount(len(res.pole_checks))
        status_colors = {
            "LOCKED": "#4ade80",
            "ANCHORED": "#94a3b8",
            "SOLDIER": "#34d399",
            "MARGINAL": "#f59e0b",
            "SLIP RISK": "#fb7185",
            "UNLOAD RISK": "#fb7185",
        }
        for r, pc in enumerate(res.pole_checks):
            self.pole_table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"{pc.pole_id} ({pc.height_m:.1f}m)"))
            if pc.role in ("king", "queen"):
                dist_txt = (
                    f"{pc.nearest_pole_dist_m:.1f}/{pc.nearest_edge_dist_m:.1f}m"
                    if pc.nearest_pole_dist_m < 50.0
                    else f"—/{pc.nearest_edge_dist_m:.1f}m"
                )
                ov_txt = f"{pc.min_overflow_deg:.0f}° / {pc.slip_ratio:.2f}×" + (
                    f" ({pc.predicted_lean_deg:.0f}°)" if pc.predicted_lean_deg > 0.5 else ""
                )
                lg_txt = f"{pc.axial_load_kn:.1f}/{pc.wind_gust_load_kn:.1f}kN"
            elif pc.role == "soldier":
                dist_txt = "1.5m Inset"
                ov_txt = "Wall Dome"
                lg_txt = f"{pc.axial_load_kn:.1f}kN (FoS {pc.buckling_fos:.0f})"
            else:
                dist_txt = "Perim."
                ov_txt = "Pinned Lug"
                lg_txt = f"{pc.axial_load_kn:.1f}kN (FoS {pc.buckling_fos:.0f})"
            self.pole_table.setItem(r, 1, QtWidgets.QTableWidgetItem(dist_txt))
            self.pole_table.setItem(r, 2, QtWidgets.QTableWidgetItem(ov_txt))
            self.pole_table.setItem(r, 3, QtWidgets.QTableWidgetItem(lg_txt))
            st_it = QtWidgets.QTableWidgetItem(pc.stability_status)
            st_it.setForeground(QtGui.QColor(status_colors.get(pc.stability_status, "#e2e8f0")))
            if pc.warning:
                st_it.setToolTip(pc.warning)
            self.pole_table.setItem(r, 4, st_it)
        self.pole_table.resizeRowsToContents()

        # Populate live Wind Gust, Rain Ponding & Border Gravity / Inset Arch banner on Tab 3
        lines = []
        if self._config.catenary_boundary_rope:
            lines.append(
                f"<b>Border Insets + Internal Rope ({eff_gsm:.0f} g/m²):</b> "
                f"{self._config.border_inset_pct:.1f}% scallop insets rise +{arch_rise:.0f} mm into arches between outer poles; "
                f"internal Ø12 mm rope ({res.border_rope_length_m:.1f} m @ {rope_kn:.1f} kN) holds droop to {eave_droop:.0f} mm."
            )
        elif (not use_vb) and eave_droop >= 85.0:
            lines.append(
                f"<span style='color:#fb7185'><b>Border Gravity Hang ({eff_gsm:.0f} g/m²):</b> "
                f"Open border drops {eave_droop:.0f} mm between outer poles without 3-Leg Window V-Bridles! "
                f"Enable <b>V-Bridles</b> or <b>Inset Arches + Border Rope</b>.</span>"
            )
        elif use_vb and raw_droop > eave_droop + 30.0:
            lines.append(
                f"<b>Border Tensioning ({eff_gsm:.0f} g/m², {res.fabric_mass_kg:.0f} kg):</b> "
                f"3-Leg Window V-Bridles [4FS00020] cut border hang from {raw_droop:.0f} mm down to {eave_droop:.0f} mm."
            )
        if res.wind_gust is not None:
            lines.append(f"<b>Wind Gust:</b> {_html.escape(res.wind_gust.summary)}")
        if res.ponding is not None:
            lines.append(f"<b>Rain Ponding:</b> {_html.escape(res.ponding.summary)}")
        if res.obstacle_warnings:
            lines.append(
                f"<span style='color:#fbbf24'><b>Site Alerts:</b> {_html.escape(' | '.join(res.obstacle_warnings))}</span>"
            )
        pole_warns = [f"{pc.pole_id}: {pc.warning}" for pc in res.pole_checks if pc.warning]
        if pole_warns:
            lines.append(
                f"<span style='color:#fb7185'><b>Pole Alerts:</b> {_html.escape(' | '.join(pole_warns[:2]))}</span>"
            )
        if not lines:
            lines.append("All knitted lock-up, pole overflow, wind gust, and drainage checks nominal.")
        self.physics_summary_lbl.setText("<br>".join(lines))

    def _run_calculix_fea(self):
        if self._study is None:
            return
        self.status_lbl.setText("Running CalculiX *NLGEOM on active Stretch Tent under Wind Uplift...")
        try:
            fea = run_with_tensile_progress(
                "Stretch Tent CalculiX *NLGEOM Wind Uplift FEA",
                lambda cb: run_tensile_fea_for_study(self._study, load_case="ec1_wind_uplift", progress_cb=cb),
                parent=self,
                subtitle=f"{self._config.width_m:.1f} × {self._config.length_m:.1f} m | Eurocode 1 Wind Uplift",
                auto_close=False,
                summary_fn=lambda r: (
                    f"Max Disp={r.max_displacement_mm:.1f} mm, Peak Tension={r.peak_membrane_kn_m:.2f} kN/m, "
                    f"FoS={r.membrane_fos:.2f}"
                ),
            )
            refresh_tensile_inspector_if_open()
            self.status_lbl.setText(
                f"CalculiX converged! Max Disp={fea.max_displacement_mm:.1f} mm, "
                f"Peak Tension={fea.peak_membrane_kn_m:.2f} kN/m, Membrane FoS={fea.membrane_fos:.2f}."
            )
        except Exception as exc:
            self.status_lbl.setText(f"FEA Error: {exc}")

    def _on_sun_params_changed(self):
        if self._updating:
            return
        hr_val = self.hour_slider.value() * 0.5
        hh = int(hr_val)
        mm = int(round((hr_val - hh) * 60.0))
        self.hour_lbl.setText(f"<b>{hh:02d}:{mm:02d}</b>")
        self._refresh_sun_shade()

    def _refresh_sun_shade(self):
        if self._last_res is None:
            return
        loc_id = str(self.loc_combo.currentData() or "madrid_es")
        loc = SITE_LOCATIONS.get(loc_id, SITE_LOCATIONS["madrid_es"])
        month = int(self.month_combo.currentData() or 7)
        north_rot = float(self.orient_spin.value())
        hr_val = self.hour_slider.value() * 0.5
        hh = int(hr_val)
        mm = int(round((hr_val - hh) * 60.0))
        self.hour_lbl.setText(f"<b>{hh:02d}:{mm:02d}</b>")

        snap = simulate_shade_at_time(
            self._config,
            self._last_res,
            lat_deg=loc.lat_deg,
            lon_deg=loc.lon_deg,
            month=month,
            day=15,
            local_hour=hr_val,
            utc_offset_h=loc.utc_offset_h,
            north_rotation_deg=north_rot,
        )
        daily = simulate_daily_shade_profile(
            self._config,
            self._last_res,
            location_label=loc.label,
            lat_deg=loc.lat_deg,
            lon_deg=loc.lon_deg,
            month=month,
            day=15,
            utc_offset_h=loc.utc_offset_h,
            north_rotation_deg=north_rot,
        )
        self._last_shade = snap
        self._last_daily_shade = daily

        import html as _html

        sh_col = "#4ade80" if snap.guest_floor_shaded_pct >= 75.0 else ("#fbbf24" if snap.guest_floor_shaded_pct >= 50.0 else "#fb7185")
        drop_txt = f"Drop {snap.recommended_drop_side.upper()} side" if snap.recommended_drop_side != "none" else "Full Shade OK"
        self.sun_summary_lbl.setText(
            f"<b style='color:#fbbf24'>☀ {hh:02d}:{mm:02d}</b> ({_html.escape(loc.label)})<br>"
            f"Alt: <b>{snap.solar.altitude_deg:.1f}°</b> · Az: <b>{snap.solar.azimuth_deg:.0f}°</b> | "
            f"Guest Shade: <b style='color:{sh_col}'>{snap.guest_floor_shaded_pct:.0f}%</b> ({snap.shaded_ground_area_m2:.0f} m²) | "
            f"<b>{drop_txt}</b>"
        )

        self.shade_table.setRowCount(len(daily.points))
        for r, pt in enumerate(daily.points):
            self.shade_table.setItem(r, 0, QtWidgets.QTableWidgetItem(f"{pt.hour:02.0f}:00"))
            self.shade_table.setItem(r, 1, QtWidgets.QTableWidgetItem(f"{pt.altitude_deg:.0f}° / {pt.azimuth_deg:.0f}°"))
            g_col = "#4ade80" if pt.guest_shaded_pct >= 75.0 else ("#fbbf24" if pt.guest_shaded_pct >= 50.0 else "#fb7185")
            pct_it = QtWidgets.QTableWidgetItem(f"{pt.guest_shaded_pct:.0f}%")
            pct_it.setForeground(QtGui.QColor(g_col))
            self.shade_table.setItem(r, 2, pct_it)
            self.shade_table.setItem(r, 3, QtWidgets.QTableWidgetItem(f"{pt.shaded_area_m2:.0f} m²"))
        self.shade_table.resizeRowsToContents()

        show_sun = self.show_3d_sun_chk.isChecked()
        self.canvas.set_shade_snapshot(snap if show_sun else None)
        if show_sun:
            update_3d_shade_overlay(self._doc, self._study, snap, config=self._config)
        else:
            clear_3d_shade_overlay(self._doc)

    def _drop_sun_facing_side(self):
        if self._last_shade is None:
            self._refresh_sun_shade()
        if self._last_shade is None:
            return
        side = self._last_shade.recommended_drop_side
        if side == "none":
            sx, sy, _ = self._last_shade.solar.sun_vec_local
            if abs(sx) >= abs(sy):
                side = "east" if sx > 0 else "west"
            else:
                side = "north" if sy > 0 else "south"
        cb = self.side_combos.get(side)
        if cb is not None:
            self._updating = True
            idx = cb.findData("down")
            if idx >= 0:
                cb.setCurrentIndex(idx)
            self._updating = False
            self._solve_and_update_3d(fit_view=False)
            self.status_lbl.setText(f"Dropped {side.upper()} perimeter side toward low sun angle.")

    def _export_crew_sheet(self):
        if self._last_res is None or self._last_rig is None:
            self.status_lbl.setText("Solve the stretch tent model first before exporting the Crew Field Sheet.")
            return
        if self._last_shade is None or self._last_daily_shade is None:
            self._refresh_sun_shade()
        default_name = f"crew_field_sheet_{self._config.preset_id}.html"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export Printable Crew Field Rigging Sheet & Stakeout Plan",
            default_name,
            "HTML Field Sheet (*.html)",
        )
        if path:
            export_crew_field_sheet_html(
                self._config,
                self._last_res,
                self._last_rig,
                path,
                shade_snapshot=self._last_shade,
                daily_profile=self._last_daily_shade,
            )
            self.status_lbl.setText(f"Exported Printable Crew Field Sheet (HTML + SVG Stakeout Plan) -> {path}")

    def _export_en13782_tentbook(self, out_dir: Optional[str] = None):
        if self._last_res is None:
            self.status_lbl.setText("Solve the stretch tent model first before exporting the EN 13782 Tentbook.")
            return None
        if not out_dir:
            out_dir = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Select Output Folder for EN 13782 Structural Tentbook"
            )
        if not out_dir:
            return None
        loc_id = str(self.loc_combo.currentData() or "madrid_es")
        country = "ES" if loc_id.endswith("_es") else ("CZ" if loc_id.endswith("_cz") else "EU")
        proj_name = f"Stretch Tent {self._config.width_m:.1f}x{self._config.length_m:.1f}m"
        try:
            def _tb_task(cb):
                cb(15, f"Generating EN 13782 Structural Tentbook ({country}) for {proj_name}...")
                cb(45, "Computing multi-view SVG blueprints, pole buckling & anchor reaction tables...")
                tb_out = generate_en13782_tentbook(
                    self._config,
                    self._last_res,
                    rigging=self._last_rig,
                    output_dir=out_dir,
                    country=country,
                    project_name=proj_name,
                    export_pdf=True,
                )
                cb(100, f"EN 13782 Tentbook written -> {tb_out.html_path}")
                return tb_out

            tb = run_with_tensile_progress(
                f"Export EN 13782 Structural Tentbook ({country})",
                _tb_task,
                parent=self,
                subtitle=f"{proj_name} -> {out_dir}",
                auto_close=False,
                summary_fn=lambda r: f"Max UC={r.max_uc:.2f} ({'PASS' if r.overall_ok else 'REVIEW'}) -> {os.path.basename(r.html_path)}",
            )
            verdict = "PASS" if tb.overall_ok else "REVIEW"
            self.status_lbl.setText(
                f"Exported EN 13782 Tentbook (Max UC={tb.max_uc:.2f}, {verdict}) -> {tb.html_path}"
            )
            return tb
        except Exception as exc:
            self.status_lbl.setText(f"Tentbook Export Error: {exc}")
            return None

    def _cleanup_live_session(self):
        global _ACTIVE_STRETCH_WORKSPACE
        self._canvas_live_timer.stop()
        self._spin_debounce_timer.stop()
        if getattr(self, "_dragger", None) is not None:
            self._dragger.detach()
        if _ACTIVE_STRETCH_WORKSPACE is self:
            _ACTIVE_STRETCH_WORKSPACE = None

    def closeEvent(self, event):
        self._cleanup_live_session()
        super().closeEvent(event)

    def reject(self):
        self._cleanup_live_session()
        super().reject()


# ---------------------------------------------------------------------------
# Categorized 30-Preset Tent & Stretch Membrane Gallery Dialog
# ---------------------------------------------------------------------------

class TentPresetGalleryDialog(QtWidgets.QDialog):
    """Filterable gallery of all 23 Freeform Stretch Tent presets + 7 Architectural/Camping Membranes."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self._parent_ws = parent if isinstance(parent, StretchTentWorkspaceDialog) else None
        self.setObjectName("TentPresetGalleryDialog")
        self.setWindowTitle("Tensile & Freeform Stretch Tent Preset Gallery (30 Presets)")
        self.setMinimumSize(760, 520)
        self.resize(820, 560)
        self._entries: List[dict] = self._collect_entries()
        self._build_ui()
        self._populate_list()

    @staticmethod
    def _collect_entries() -> List[dict]:
        entries: List[dict] = []
        for pid, pinfo in STRETCH_PRESETS.items():
            cat_id = str(pinfo.get("category", "modular"))
            entries.append(
                {
                    "kind": "stretch",
                    "id": pid,
                    "title": str(pinfo["name"]),
                    "category": cat_id,
                    "category_label": STRETCH_PRESET_CATEGORIES.get(cat_id, "Stretch Tent"),
                    "spec": pinfo,
                }
            )
        for key, title, family in PRESET_CATALOG:
            entries.append(
                {
                    "kind": "arch",
                    "id": key,
                    "title": f"{title} [{family}]",
                    "category": "arch",
                    "category_label": f"Architectural / Camping Membrane — {family}",
                    "family": family,
                }
            )
        return entries

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(8)
        root.setContentsMargins(12, 10, 12, 10)

        hdr = QtWidgets.QLabel(
            "<b>Complete Freeform Stretch Tent &amp; Tensile Membrane Preset Gallery</b><br>"
            "<span style='color:#94a3b8'>One-click load Modular sizes, EN 13782 Tentbooks, Border Inset Arches, "
            "720 g/m² V-Bridles, Octa-380 / F-600 / F-1000 Festival tents, Žižkov Multi-Pole, Hillside &amp; Architectural Membranes.</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        filt_row = QtWidgets.QHBoxLayout()
        filt_row.setSpacing(6)
        self.category_combo = QtWidgets.QComboBox()
        total_cnt = len(self._entries)
        self.category_combo.addItem(f"All Tents & Membranes ({total_cnt})", "all")
        for cid, clbl in STRETCH_PRESET_CATEGORIES.items():
            cnt = sum(1 for e in self._entries if e["category"] == cid)
            self.category_combo.addItem(f"{clbl} ({cnt})", cid)
        arch_cnt = sum(1 for e in self._entries if e["category"] == "arch")
        self.category_combo.addItem(f"Architectural & Camping Membranes ({arch_cnt})", "arch")
        self.category_combo.currentIndexChanged.connect(self._populate_list)

        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Filter presets (e.g. inset, 720, octa, f-600, twin, hillside, hypar)...")
        self.search_edit.textChanged.connect(self._populate_list)

        filt_row.addWidget(QtWidgets.QLabel("Category:"))
        filt_row.addWidget(self.category_combo, 1)
        filt_row.addWidget(self.search_edit, 1)
        root.addLayout(filt_row)

        split = QtWidgets.QHBoxLayout()
        split.setSpacing(10)

        self.preset_list = QtWidgets.QListWidget()
        self.preset_list.setAlternatingRowColors(True)
        self.preset_list.currentItemChanged.connect(self._on_item_changed)
        self.preset_list.itemDoubleClicked.connect(self._on_double_click)
        split.addWidget(self.preset_list, 5)

        right_col = QtWidgets.QVBoxLayout()
        right_col.setSpacing(8)
        self.detail_lbl = QtWidgets.QLabel()
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        self.detail_lbl.setStyleSheet(
            "background:#0f172a;color:#e2e8f0;padding:12px;border-radius:8px;font-size:12px;"
        )
        self.detail_lbl.setMinimumWidth(290)
        right_col.addWidget(self.detail_lbl, 1)

        self.btn_build = QtWidgets.QPushButton("Build 3D Tent in Document")
        self.btn_build.setMinimumHeight(34)
        self.btn_build.setStyleSheet("font-weight:bold;")
        self.btn_build.clicked.connect(self._on_build_clicked)

        self.btn_studio = QtWidgets.QPushButton("Open in Stretch Studio + 3D Drag")
        self.btn_studio.setMinimumHeight(36)
        self.btn_studio.setStyleSheet("background:#0284c7;color:#ffffff;font-weight:bold;border-radius:5px;")
        self.btn_studio.clicked.connect(self._on_open_studio_clicked)

        btn_close = QtWidgets.QPushButton("Close")
        btn_close.clicked.connect(self.reject)

        right_col.addWidget(self.btn_build)
        right_col.addWidget(self.btn_studio)
        right_col.addWidget(btn_close)
        split.addLayout(right_col, 4)

        root.addLayout(split, 1)
        self.status_lbl = QtWidgets.QLabel("")
        root.addWidget(self.status_lbl)

    def _populate_list(self):
        cat = str(self.category_combo.currentData() or "all")
        q = self.search_edit.text().strip().lower()
        self.preset_list.clear()
        for ent in self._entries:
            if cat != "all" and ent["category"] != cat:
                continue
            if q:
                hay = f"{ent['id']} {ent['title']} {ent['category_label']} {ent.get('spec', {}).get('description', '')}".lower()
                if q not in hay:
                    continue
            prefix = "[Stretch]" if ent["kind"] == "stretch" else "[Membrane]"
            it = QtWidgets.QListWidgetItem(f"{prefix}  {ent['title']}")
            it.setData(QtCore.Qt.UserRole, ent)
            self.preset_list.addItem(it)
        if self.preset_list.count() > 0:
            self.preset_list.setCurrentRow(0)
        else:
            self.detail_lbl.setText("<b>No matching presets.</b>")
            self.btn_build.setEnabled(False)
            self.btn_studio.setEnabled(False)

    def _current_entry(self) -> Optional[dict]:
        it = self.preset_list.currentItem()
        if it is None:
            return None
        return it.data(QtCore.Qt.UserRole)

    def _on_item_changed(self, current, _previous):
        ent = current.data(QtCore.Qt.UserRole) if current is not None else None
        if not ent:
            return
        self.btn_build.setEnabled(True)
        if ent["kind"] == "stretch":
            pid = ent["id"]
            cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)
            spec = ent["spec"]
            area = cfg.width_m * cfg.length_m
            n_k = sum(1 for p in cfg.poles if p.role == "king")
            n_q = sum(1 for p in cfg.poles if p.role == "queen")
            edge_desc = (
                f"Scalloped Inset Arches ({cfg.border_inset_pct:.1f}%) + Ø12 mm Border Rope ({cfg.border_rope_tension_kn:.1f} kN)"
                if cfg.catenary_boundary_rope
                else (
                    "3-Leg Window V-Bridles [4FS00020] (Anti-Sag Borders)"
                    if cfg.use_window_v_bridles
                    else "Unbridled Eaves (Natural 720 g/m² Border Hang Reference)"
                )
            )
            extras = []
            if cfg.include_storm_belts:
                extras.append("6000 daN Storm Belts")
            if cfg.joined_units > 1:
                extras.append(f"{cfg.joined_units} Joined Units + Waterproof Gutter")
            if cfg.include_groundsheet_deck != "none":
                extras.append(cfg.include_groundsheet_deck.replace("_", " ").title())
            if cfg.perimeter_overrides or cfg.ground_anchor_overrides:
                extras.append(f"Pre-Rigged Overrides ({len(cfg.perimeter_overrides)} poles, {len(cfg.ground_anchor_overrides)} pegs)")
            if cfg.terrain and cfg.terrain.mode != "flat":
                extras.append(f"Terrain: {cfg.terrain.mode} ({cfg.terrain.slope_x_pct:+.1f}% X)")
            if cfg.obstacles:
                extras.append(f"{len(cfg.obstacles)} Site Obstacles")
            style_lbl = STRETCH_RIGGING_STYLES.get(cfg.rigging_style, (cfg.rigging_style, {}))[0]
            self.detail_lbl.setText(
                f"<h3 style='margin:0 0 6px 0;color:#38bdf8'>{ent['title']}</h3>"
                f"<div style='color:#94a3b8;margin-bottom:8px'>{ent['category_label']}</div>"
                f"<b>ID:</b> <code>{pid}</code><br>"
                f"<b>Footprint:</b> {cfg.width_m:.1f} m × {cfg.length_m:.1f} m (~{area:.0f} m²) | Eave {cfg.eave_height_m:.2f} m<br>"
                f"<b>Center Poles:</b> {n_k} King + {n_q} Queen ({len(cfg.poles)} internal)<br>"
                f"<b>Rigging Style:</b> {style_lbl}<br>"
                f"<b>Edge System:</b> {edge_desc}<br>"
                f"<b>Fabric Weight:</b> {float(cfg.fabric_weight_g_m2) or 720.0:.0f} g/m² ({cfg.fabric_id})<br>"
                + (f"<b>Included Kit:</b> {', '.join(extras)}<br>" if extras else "")
                + f"<hr style='border-color:#334155'>"
                + f"<span>{spec.get('description', '')}</span>"
            )
            self.btn_studio.setEnabled(True)
            self.btn_studio.setToolTip("Open this preset inside Freeform Stretch Tent Studio with interactive 2D/3D rigging drag")
        else:
            key = ent["id"]
            self.detail_lbl.setText(
                f"<h3 style='margin:0 0 6px 0;color:#a78bfa'>{ent['title']}</h3>"
                f"<div style='color:#94a3b8;margin-bottom:8px'>{ent['category_label']}</div>"
                f"<b>ID:</b> <code>{key}</code><br>"
                f"<b>Solver:</b> Hybrid Force Density Method (FDM) + Nonlinear Dynamic Relaxation (DR)<br>"
                f"<b>Surface:</b> Parametric Smooth C2 NURBS + Hidden FEA Mesh<br>"
                f"<b>Downstream:</b> CalculiX *NLGEOM FEA, Wind CFD &amp; Geodesic CNC Cutting Patterns<hr style='border-color:#334155'>"
                f"Click <b>Build 3D Tent in Document</b> to solve and create this parametric architectural membrane study."
            )
            self.btn_studio.setEnabled(False)
            self.btn_studio.setToolTip(
                "Stretch Studio & Live 3D Rig Dragger target Freeform Stretch Tent presets; use 'Build 3D Tent in Document' for rigid architectural membranes."
            )

    def _on_double_click(self, _item):
        ent = self._current_entry()
        if ent is None:
            return
        if ent["kind"] == "stretch":
            self._on_open_studio_clicked()
        else:
            self._on_build_clicked()

    def _on_build_clicked(self):
        ent = self._current_entry()
        if ent is None:
            return
        doc = FreeCAD.ActiveDocument or FreeCAD.newDocument("TensileProject")
        if ent["kind"] == "stretch":
            pid = ent["id"]
            if self._parent_ws is not None:
                self._parent_ws.load_preset(pid)
                self.status_lbl.setText(f"Loaded '{ent['title']}' into active Stretch Studio.")
                self.accept()
                return
            cfg = create_stretch_preset_config(pid, apply_preset_defaults=True)

            def _build_stretch(cb):
                res = solve_stretch_form_finding(cfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                build_stretch_tent_scene(doc, cfg, stretch_res=res, study_name="TensileStudy", progress_cb=cb)
                return res

            run_with_tensile_progress(
                f"Build Stretch Preset — {ent['title']}",
                _build_stretch,
                parent=self,
                subtitle=f"{cfg.width_m:.1f} × {cfg.length_m:.1f} m | {len(cfg.poles)} internal poles | {float(cfg.fabric_weight_g_m2 or 720.0):.0f} g/m²",
                auto_close=False,
                summary_fn=lambda r: f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%",
            )
            self.status_lbl.setText(f"Built 3D Stretch Tent '{ent['title']}' in {doc.Name}.")
            refresh_tensile_inspector_if_open()
        else:
            def _build_arch(cb):
                cb(5, f"Generating '{ent['title']}' architectural membrane preset...")
                mesh = generate_preset(ent["id"])
                ff = solve_form_finding(mesh, progress_cb=lambda p, m: cb(8 + int(0.80 * p), m))
                cb(90, "Building smooth C2 NURBS surface & 3D masts/cables/anchors...")
                create_or_update_tensile_study(doc, ff.mesh, ff_result=ff)
                cb(100, f"Built '{ent['title']}': Area={ff.surface_area_m2:.1f} m², Residual={ff.residual_ratio:.1e}")
                return ff

            run_with_tensile_progress(
                f"Build Membrane Preset — {ent['title']}",
                _build_arch,
                parent=self,
                auto_close=False,
                summary_fn=lambda r: f"Area={r.surface_area_m2:.1f} m², Anticlastic={r.anticlastic_fraction * 100:.0f}%",
            )
            self.status_lbl.setText(f"Built 3D Membrane Tent '{ent['title']}' in {doc.Name}.")
            refresh_tensile_inspector_if_open()
        try:
            view = FreeCADGui.ActiveDocument.ActiveView
            if view:
                view.viewIsometric()
                view.fitAll()
        except Exception:
            pass
        self.accept()

    def _on_open_studio_clicked(self):
        ent = self._current_entry()
        if ent is None or ent["kind"] != "stretch":
            return
        pid = ent["id"]
        if self._parent_ws is not None:
            self._parent_ws.load_preset(pid)
            self.accept()
            return
        self.accept()
        ws = show_stretch_tent_workspace(FreeCADGui.getMainWindow(), preset_id=pid)
        if ws is not None and FreeCAD.GuiUp and hasattr(ws, "toggle_3d_dragger"):
            ws.toggle_3d_dragger(True)


def show_tent_preset_gallery(parent=None) -> TentPresetGalleryDialog:
    """Open the categorized 30-Preset Tent & Stretch Membrane Gallery dialog."""
    dlg = TentPresetGalleryDialog(parent or FreeCADGui.getMainWindow())
    dlg.exec()
    return dlg



