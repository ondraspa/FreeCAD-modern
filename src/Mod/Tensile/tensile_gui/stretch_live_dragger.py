# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   FreeCAD-modern Tensile Workbench - Live 3D Rigging Dragger & Solver   *
# ***************************************************************************
"""Interactive Coin3D/Pivy 3D Viewport Rigging Dragger with Live Warm Solver.

Lets users directly click & drag any stretch-tent rigging element in 3D:
  - Internal King / Queen push-up poles: vertical cone height handle + floor XY move ring
  - Perimeter outer poles (and low corner/side ties!): vertical height handle to pull up/shorten,
    perimeter patch slider diamond to jump along 500 mm webbing patches, and foot ball to adjust rake
  - Closed-side Soldier poles: vertical height handle + floor XY move handle
  - Ground anchors (Y25 pegs / V-forks / Twin-Peg plates): XY ground drag with 0.45 m magnetic snapping
    onto peer ground anchors (shared multi-guy anchoring) or site_anchor_points

While dragging, a warm-started ~28-iteration knitted DR solve updates a <1 ms Coin3D shaded preview
mesh + guy/pole wireframe and live HUD callout at interactive frame rates; on mouse release, the full
340-iter Smooth NURBS surface and OCCT 3D hardware kit commit cleanly inside a FreeCAD undo transaction.
"""

from dataclasses import dataclass, field
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from tensile_core.stretch_physics import eval_terrain_z
from tensile_core.stretch_tent import (
    StretchFormFindingResult,
    StretchPoleSpec,
    StretchTentConfig,
    move_stretch_ground_anchor,
    move_stretch_internal_pole,
    move_stretch_outer_pole_to_patch,
    set_stretch_outer_pole_base_xy,
    set_stretch_pole_height,
    solve_stretch_form_finding,
)
from tensile_core.tent_snap import (
    TentSnapConfig,
    TentSnapResult,
    TentStickySnapState,
    compute_tent_height_snap,
    compute_tent_patch_alignment_snap,
    compute_tent_rake_snap,
    compute_tent_xy_snap,
)


@dataclass
class RigHandle3D:
    handle_id: str
    kind: str  # center_pole_height, center_pole_move, outer_pole_height, outer_pole_patch, outer_pole_base, soldier_height, soldier_move, ground_anchor
    target_id: str
    station_id: str
    override_key: str
    pos_m: Tuple[float, float, float]
    base_pos_m: Tuple[float, float, float]
    normal_xy: Tuple[float, float] = (0.0, 0.0)
    value_m: float = 0.0
    label: str = ""
    pick_radius_px: float = 18.0
    meta: Dict[str, Any] = field(default_factory=dict)


_KIND_COLORS: Dict[str, Tuple[float, float, float]] = {
    "center_pole_height": (0.22, 0.74, 0.97),  # sky blue cone
    "center_pole_move": (0.13, 0.83, 0.93),    # bright cyan floor disc
    "outer_pole_height": (0.98, 0.75, 0.14),   # warm amber cone
    "outer_pole_patch": (0.18, 0.85, 0.72),    # teal webbing-patch diamond
    "outer_pole_base": (0.98, 0.55, 0.18),     # orange foot ball
    "soldier_height": (0.75, 0.52, 0.99),      # violet cone
    "soldier_move": (0.65, 0.38, 0.95),        # violet floor disc
    "ground_anchor": (0.29, 0.87, 0.50),       # emerald peg handle
}


def build_rig_handles(
    config: StretchTentConfig,
    res: Optional[StretchFormFindingResult],
) -> List[RigHandle3D]:
    """Build deterministic 3D interactive handles for all stretch-tent poles, patches & ground anchors."""
    handles: List[RigHandle3D] = []
    if res is None or res.mesh is None:
        return handles

    terrain = config.terrain
    obstacles = config.obstacles or []
    params = dict(getattr(res.mesh, "params", None) or {})
    side_pole_dicts = list(params.get("side_poles") or [])
    sp_by_station: Dict[str, StretchPoleSpec] = {}
    for sd in side_pole_dicts:
        try:
            sp = StretchPoleSpec.from_dict(sd)
            key = sp.station_id or sp.pole_id
            if key:
                sp_by_station[key] = sp
        except Exception:
            pass

    # 1. Internal King & Queen poles (height cone + floor XY move ring)
    for p in config.poles or []:
        if p.role not in ("king", "queen"):
            continue
        zg = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
        z_top = zg + float(p.height_m)
        handles.append(
            RigHandle3D(
                handle_id=f"cph:{p.pole_id}",
                kind="center_pole_height",
                target_id=p.pole_id,
                station_id=p.pole_id,
                override_key=p.pole_id,
                pos_m=(float(p.x_m), float(p.y_m), z_top + 0.22),
                base_pos_m=(float(p.x_m), float(p.y_m), zg),
                normal_xy=(0.0, 0.0),
                value_m=float(p.height_m),
                label=f"{p.pole_id} ({p.role.title()} {p.height_m:.2f} m)",
                pick_radius_px=20.0,
            )
        )
        handles.append(
            RigHandle3D(
                handle_id=f"cpm:{p.pole_id}",
                kind="center_pole_move",
                target_id=p.pole_id,
                station_id=p.pole_id,
                override_key=p.pole_id,
                pos_m=(float(p.x_m), float(p.y_m), zg + 0.07),
                base_pos_m=(float(p.x_m), float(p.y_m), zg),
                normal_xy=(0.0, 0.0),
                value_m=0.0,
                label=f"{p.pole_id} Floor Pos",
                pick_radius_px=18.0,
            )
        )

    # 2. All perimeter stations (active side/corner poles AND low touchdown corners/ties)
    seen_stations: set = set()
    anchor_checks = list(getattr(res, "anchor_checks", None) or [])
    for ac in anchor_checks:
        st_id = str(getattr(ac, "station_id", "") or "")
        if not st_id or ac.side == "coupled_seam" or ac.anchor_kind == "coupled_seam":
            continue
        if st_id not in seen_stations:
            seen_stations.add(st_id)
            sp = sp_by_station.get(st_id)
            pt_top = ac.top_xyz_m
            zg_t = eval_terrain_z(pt_top[0], pt_top[1], terrain, obstacles)
            h_eff = float(sp.height_m) if sp is not None else max(0.15, float(pt_top[2]) - zg_t)
            if sp is not None and math.hypot(sp.normal_xy[0], sp.normal_xy[1]) > 1e-6:
                nrm = (float(sp.normal_xy[0]), float(sp.normal_xy[1]))
            else:
                mag_r = math.hypot(pt_top[0], pt_top[1])
                nrm = (float(pt_top[0] / mag_r), float(pt_top[1] / mag_r)) if mag_r > 1e-5 else (1.0, 0.0)

            pole_lbl = sp.pole_id if sp is not None else st_id
            handles.append(
                RigHandle3D(
                    handle_id=f"oph:{st_id}",
                    kind="outer_pole_height",
                    target_id=st_id,
                    station_id=st_id,
                    override_key=st_id,
                    pos_m=(float(pt_top[0]), float(pt_top[1]), float(pt_top[2]) + (0.18 if sp else 0.22)),
                    base_pos_m=(float(pt_top[0]), float(pt_top[1]), zg_t),
                    normal_xy=nrm,
                    value_m=h_eff,
                    label=f"{pole_lbl} [{st_id}] ({h_eff:.2f} m)" if sp else f"{st_id} (low hem {h_eff:.2f} m -> drag up to pole)",
                    pick_radius_px=18.0,
                    meta={"side": ac.side, "is_pole": sp is not None},
                )
            )
            if sp is not None:
                # Perimeter patch slider handle (offset slightly outward below cap so easy to pick)
                z_slider = max(zg_t + 0.35, float(pt_top[2]) - 0.32)
                handles.append(
                    RigHandle3D(
                        handle_id=f"opp:{st_id}",
                        kind="outer_pole_patch",
                        target_id=st_id,
                        station_id=st_id,
                        override_key=st_id,
                        pos_m=(float(pt_top[0] + nrm[0] * 0.26), float(pt_top[1] + nrm[1] * 0.26), z_slider),
                        base_pos_m=(float(pt_top[0]), float(pt_top[1]), zg_t),
                        normal_xy=nrm,
                        value_m=float(getattr(sp, "tilt_out_deg", 12.0)),
                        label=f"{pole_lbl} -> 500 mm Patch Slide",
                        pick_radius_px=17.0,
                        meta={"side": sp.edge_side or ac.side, "top_xy": (float(pt_top[0]), float(pt_top[1]))},
                    )
                )
                # Outer pole base foot handle (radial drag to vary pole rake / tilt_out_deg)
                lean_m = float(sp.height_m) * math.sin(math.radians(float(sp.tilt_out_deg)))
                bx = float(pt_top[0]) - nrm[0] * lean_m
                by = float(pt_top[1]) - nrm[1] * lean_m
                zgb = eval_terrain_z(bx, by, terrain, obstacles)
                handles.append(
                    RigHandle3D(
                        handle_id=f"opb:{st_id}",
                        kind="outer_pole_base",
                        target_id=st_id,
                        station_id=st_id,
                        override_key=st_id,
                        pos_m=(bx, by, zgb + 0.06),
                        base_pos_m=(bx, by, zgb),
                        normal_xy=nrm,
                        value_m=float(sp.height_m),
                        label=f"{pole_lbl} Foot Rake ({sp.tilt_out_deg:.1f}°)",
                        pick_radius_px=16.0,
                        meta={"top_xy": (float(pt_top[0]), float(pt_top[1]))},
                    )
                )

        # 3. Ground anchor peg / plate handle
        okey = str(getattr(ac, "override_key", "") or f"{st_id}:{ac.anchor_kind}")
        gx, gy, gz = ac.ground_xyz_m
        handles.append(
            RigHandle3D(
                handle_id=f"ga:{okey}",
                kind="ground_anchor",
                target_id=okey,
                station_id=st_id,
                override_key=okey,
                pos_m=(float(gx), float(gy), float(gz) + 0.08),
                base_pos_m=(float(gx), float(gy), float(gz)),
                normal_xy=(0.0, 0.0),
                value_m=float(ac.pullout_kgf),
                label=f"{ac.anchor_id} ({ac.pullout_kgf:.0f} kgf)",
                pick_radius_px=17.0,
                meta={"top_xyz": ac.top_xyz_m, "anchor_kind": ac.anchor_kind},
            )
        )

    # 4. Closed-side Soldier poles
    for sd in list(params.get("soldier_poles") or []):
        try:
            sol = StretchPoleSpec.from_dict(sd)
        except Exception:
            continue
        zgs = eval_terrain_z(sol.x_m, sol.y_m, terrain, obstacles)
        z_top = zgs + float(sol.height_m)
        handles.append(
            RigHandle3D(
                handle_id=f"sph:{sol.pole_id}",
                kind="soldier_height",
                target_id=sol.pole_id,
                station_id=sol.pole_id,
                override_key=sol.pole_id,
                pos_m=(float(sol.x_m), float(sol.y_m), z_top + 0.16),
                base_pos_m=(float(sol.x_m), float(sol.y_m), zgs),
                normal_xy=tuple(sol.normal_xy),
                value_m=float(sol.height_m),
                label=f"{sol.pole_id} (Soldier {sol.height_m:.2f} m)",
                pick_radius_px=17.0,
            )
        )
        handles.append(
            RigHandle3D(
                handle_id=f"spm:{sol.pole_id}",
                kind="soldier_move",
                target_id=sol.pole_id,
                station_id=sol.pole_id,
                override_key=sol.pole_id,
                pos_m=(float(sol.x_m), float(sol.y_m), zgs + 0.06),
                base_pos_m=(float(sol.x_m), float(sol.y_m), zgs),
                normal_xy=tuple(sol.normal_xy),
                value_m=0.0,
                label=f"{sol.pole_id} Soldier Pos",
                pick_radius_px=16.0,
            )
        )

    return handles


def _closest_z_to_ray(ray_p0: np.ndarray, ray_dir: np.ndarray, line_xy: Tuple[float, float]) -> float:
    """Return Z on vertical line (hx, hy, z) closest to 3D mouse ray (meters)."""
    dz = float(ray_dir[2])
    denom = 1.0 - dz * dz
    if denom < 1.0e-4:
        return float(ray_p0[2])
    w0 = np.array([line_xy[0] - ray_p0[0], line_xy[1] - ray_p0[1], -ray_p0[2]], dtype=np.float64)
    e_val = float(np.dot(ray_dir, w0))
    return float((dz * e_val + ray_p0[2]) / denom)


def _intersect_ray_plane_z(ray_p0: np.ndarray, ray_dir: np.ndarray, plane_z: float) -> Optional[Tuple[float, float]]:
    """Intersect 3D ray (meters) with horizontal plane z = plane_z."""
    dz = float(ray_dir[2])
    if abs(dz) < 1.0e-4:
        return None
    s = (plane_z - float(ray_p0[2])) / dz
    if s < 0.0:
        return None
    return (float(ray_p0[0] + s * ray_dir[0]), float(ray_p0[1] + s * ray_dir[1]))


class StretchLiveRiggingDragger:
    """Manages 3D Coin3D drag handles, live preview geometry, Pivy picking, and throttled DR solves."""

    def __init__(
        self,
        config: Optional[StretchTentConfig] = None,
        res: Optional[StretchFormFindingResult] = None,
        on_live_update: Optional[Callable[[StretchFormFindingResult, str], None]] = None,
        on_commit_update: Optional[Callable[[StretchTentConfig, StretchFormFindingResult, str], None]] = None,
        on_selection_hint: Optional[Callable[[RigHandle3D], None]] = None,
        snap_config: Optional[TentSnapConfig] = None,
    ):
        self.config: Optional[StretchTentConfig] = config
        self.res: Optional[StretchFormFindingResult] = res
        self.on_live_update = on_live_update
        self.on_commit_update = on_commit_update
        self.on_selection_hint = on_selection_hint
        self.snap_config: TentSnapConfig = snap_config if snap_config is not None else TentSnapConfig()

        self.active: bool = False
        self.live_solver_enabled: bool = True
        self.handles: List[RigHandle3D] = []
        self._hovered_id: Optional[str] = None
        self._dragging: Optional[RigHandle3D] = None
        self._drag_start_val: float = 0.0
        self._drag_start_z_hit: float = 0.0
        self._drag_start_xy_hit: Optional[Tuple[float, float]] = None
        self._drag_start_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._last_nodes: Optional[np.ndarray] = res.mesh.nodes.copy() if (res is not None and res.mesh is not None) else None
        self._hud_text: str = ""
        self._snap_info: str = ""
        self._snap_xy: Optional[Tuple[float, float]] = None
        self._sticky_snap: TentStickySnapState = TentStickySnapState()
        self._last_snap: Optional[TentSnapResult] = None

        self._view: Any = None
        self._scene_root: Any = None
        self._dragger_root: Any = None
        self._handles_sep: Any = None
        self._preview_sep: Any = None
        self._candidate_sep: Any = None
        self._snap_sep: Any = None
        self._handle_coord_nodes: Dict[str, Any] = {}
        self._handle_mat_nodes: Dict[str, Any] = {}
        self._handle_stem_coords: Dict[str, Any] = {}
        self._hidden_doc_objs: List[Tuple[Any, bool]] = []

        self._cb_mouse: Any = None
        self._cb_move: Any = None
        self._solve_timer: Any = None
        self._hud_frame: Any = None
        self._hud_label: Any = None

    def set_data(self, config: StretchTentConfig, res: Optional[StretchFormFindingResult]) -> None:
        self.config = config
        self.res = res
        if res is not None and res.mesh is not None:
            self._last_nodes = res.mesh.nodes.copy()
        if self.active:
            self._rebuild_handles_scene()

    def attach(self, doc: Any = None) -> bool:
        import FreeCAD
        import FreeCADGui
        from PySide import QtCore, QtWidgets

        if not FreeCAD.GuiUp:
            return False

        gdoc = FreeCADGui.ActiveDocument
        if gdoc is None:
            return False
        view = gdoc.ActiveView
        if view is None:
            return False

        if self.active and self._view is view:
            self._rebuild_handles_scene()
            return True

        self.detach()
        from pivy import coin

        self._view = view
        self._scene_root = view.getSceneGraph()
        if self._scene_root is None:
            return False

        self._dragger_root = coin.SoSeparator()
        self._dragger_root.setName("TensileStretchLiveDraggerRoot")
        self._preview_sep = coin.SoSeparator()
        self._candidate_sep = coin.SoSeparator()
        self._snap_sep = coin.SoSeparator()
        self._handles_sep = coin.SoSeparator()
        self._dragger_root.addChild(self._preview_sep)
        self._dragger_root.addChild(self._candidate_sep)
        self._dragger_root.addChild(self._snap_sep)
        self._dragger_root.addChild(self._handles_sep)
        self._scene_root.addChild(self._dragger_root)

        self._cb_mouse = view.addEventCallbackPivy(
            coin.SoMouseButtonEvent.getClassTypeId(),
            self._on_mouse_button,
        )
        self._cb_move = view.addEventCallbackPivy(
            coin.SoLocation2Event.getClassTypeId(),
            self._on_mouse_move,
        )

        self._solve_timer = QtCore.QTimer()
        self._solve_timer.setSingleShot(True)
        self._solve_timer.setInterval(30)
        self._solve_timer.timeout.connect(self._on_solve_tick)

        self._ensure_hud_widget(QtWidgets, QtCore)
        self.active = True
        self._rebuild_handles_scene()
        return True

    def detach(self) -> None:
        self._stop_solve_timer()
        self._dragging = None
        self._hovered_id = None
        self._restore_doc_visibility()

        if self._view is not None:
            try:
                from pivy import coin

                if self._cb_mouse is not None:
                    self._view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), self._cb_mouse)
                if self._cb_move is not None:
                    self._view.removeEventCallbackPivy(coin.SoLocation2Event.getClassTypeId(), self._cb_move)
            except Exception:
                pass

        if self._scene_root is not None and self._dragger_root is not None:
            try:
                self._scene_root.removeChild(self._dragger_root)
            except Exception:
                pass

        if self._hud_frame is not None:
            try:
                self._hud_frame.hide()
                self._hud_frame.deleteLater()
            except Exception:
                pass

        self._cb_mouse = None
        self._cb_move = None
        self._view = None
        self._scene_root = None
        self._dragger_root = None
        self._handles_sep = None
        self._preview_sep = None
        self._candidate_sep = None
        self._snap_sep = None
        self._handle_coord_nodes.clear()
        self._handle_mat_nodes.clear()
        self._handle_stem_coords.clear()
        self._hud_frame = None
        self._hud_label = None
        self.active = False

    def _stop_solve_timer(self) -> None:
        if self._solve_timer is not None:
            try:
                self._solve_timer.stop()
            except Exception:
                pass

    def _ensure_hud_widget(self, QtWidgets: Any, QtCore: Any) -> None:
        import FreeCADGui

        parent_w = None
        try:
            mw = FreeCADGui.getMainWindow()
            if mw is not None:
                mdi = mw.findChild(QtWidgets.QMdiArea)
                sub = mdi.activeSubWindow() if mdi is not None else None
                if sub is not None and sub.widget() is not None:
                    parent_w = sub.widget()
                elif sub is not None:
                    parent_w = sub
                else:
                    parent_w = mw
        except Exception:
            parent_w = None
        if parent_w is None:
            return

        frame = QtWidgets.QFrame(parent_w)
        frame.setObjectName("StretchLiveRigHUD")
        frame.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        frame.setStyleSheet(
            "#StretchLiveRigHUD {"
            "  background-color: rgba(15, 23, 42, 236);"
            "  border: 1.5px solid #38BDF8;"
            "  border-radius: 7px;"
            "}"
        )
        lay = QtWidgets.QVBoxLayout(frame)
        lay.setContentsMargins(10, 6, 10, 6)
        lbl = QtWidgets.QLabel("")
        lbl.setStyleSheet(
            "color: #F8FAFC; font-family: monospace; font-size: 11px; font-weight: 600; background: transparent;"
        )
        lay.addWidget(lbl)
        frame.move(14, 54)
        frame.hide()
        self._hud_frame = frame
        self._hud_label = lbl

    def show_hud(self, text: str) -> None:
        self._hud_text = text
        if self._hud_frame is not None and self._hud_label is not None:
            if text:
                self._hud_label.setText(text)
                self._hud_frame.adjustSize()
                self._hud_frame.show()
                self._hud_frame.raise_()
            else:
                self._hud_frame.hide()

    def _rebuild_handles_scene(self) -> None:
        if not self.active or self._handles_sep is None or self.config is None or self.res is None:
            return
        from pivy import coin

        self.handles = build_rig_handles(self.config, self.res)
        self._handles_sep.removeAllChildren()
        self._handle_coord_nodes.clear()
        self._handle_mat_nodes.clear()
        self._handle_stem_coords.clear()

        for h in self.handles:
            sep = coin.SoSeparator()
            # Optional vertical stem connecting handle to base anchor
            stem_sep = coin.SoSeparator()
            stem_mat = coin.SoMaterial()
            r, g, b = _KIND_COLORS.get(h.kind, (0.95, 0.85, 0.25))
            stem_mat.diffuseColor = (r, g, b)
            stem_mat.emissiveColor = (r * 0.45, g * 0.45, b * 0.45)
            stem_sep.addChild(stem_mat)
            stem_ds = coin.SoDrawStyle()
            stem_ds.lineWidth = 2.0
            stem_sep.addChild(stem_ds)
            stem_coords = coin.SoCoordinate3()
            stem_coords.point.setValues(
                0,
                2,
                [
                    [h.base_pos_m[0] * 1000.0, h.base_pos_m[1] * 1000.0, h.base_pos_m[2] * 1000.0],
                    [h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0],
                ],
            )
            stem_sep.addChild(stem_coords)
            stem_line = coin.SoLineSet()
            stem_line.numVertices.setValue(2)
            stem_sep.addChild(stem_line)
            sep.addChild(stem_sep)

            # Handle head geometry
            head_sep = coin.SoSeparator()
            mat = coin.SoMaterial()
            is_hi = (h.handle_id == self._hovered_id) or (
                self._dragging is not None and h.handle_id == self._dragging.handle_id
            )
            if is_hi:
                mat.diffuseColor = (1.0, 0.96, 0.35)
                mat.emissiveColor = (0.65, 0.55, 0.08)
            else:
                mat.diffuseColor = (r, g, b)
                mat.emissiveColor = (r * 0.35, g * 0.35, b * 0.35)
            head_sep.addChild(mat)

            xf = coin.SoTranslation()
            xf.translation = (h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0)
            head_sep.addChild(xf)

            if h.kind in ("center_pole_height", "outer_pole_height", "soldier_height"):
                rot = coin.SoRotationXYZ()
                rot.axis = coin.SoRotationXYZ.X
                rot.angle = math.pi / 2.0
                head_sep.addChild(rot)
                cone = coin.SoCone()
                cone.bottomRadius = 215.0 if h.kind == "center_pole_height" else 175.0
                cone.height = 440.0 if h.kind == "center_pole_height" else 350.0
                head_sep.addChild(cone)
            elif h.kind in ("center_pole_move", "soldier_move"):
                rot = coin.SoRotationXYZ()
                rot.axis = coin.SoRotationXYZ.X
                rot.angle = math.pi / 2.0
                head_sep.addChild(rot)
                cyl = coin.SoCylinder()
                cyl.radius = 300.0 if h.kind == "center_pole_move" else 235.0
                cyl.height = 95.0
                head_sep.addChild(cyl)
            elif h.kind == "outer_pole_patch":
                cube = coin.SoCube()
                cube.width = 270.0
                cube.height = 270.0
                cube.depth = 270.0
                head_sep.addChild(cube)
            else:
                sph = coin.SoSphere()
                sph.radius = 215.0 if h.kind == "ground_anchor" else 185.0
                head_sep.addChild(sph)

            sep.addChild(head_sep)
            self._handles_sep.addChild(sep)
            self._handle_coord_nodes[h.handle_id] = xf
            self._handle_mat_nodes[h.handle_id] = mat
            self._handle_stem_coords[h.handle_id] = stem_coords

    def _update_single_handle_visual(self, h: RigHandle3D) -> None:
        xf = self._handle_coord_nodes.get(h.handle_id)
        if xf is not None:
            xf.translation = (h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0)
        sc = self._handle_stem_coords.get(h.handle_id)
        if sc is not None:
            sc.point.setValues(
                0,
                2,
                [
                    [h.base_pos_m[0] * 1000.0, h.base_pos_m[1] * 1000.0, h.base_pos_m[2] * 1000.0],
                    [h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0],
                ],
            )

    def _update_candidate_and_snap_overlays(self) -> None:
        if not self.active:
            return
        from pivy import coin

        if self._candidate_sep is not None:
            self._candidate_sep.removeAllChildren()
            active_patch_h = None
            if self._dragging is not None and self._dragging.kind == "outer_pole_patch":
                active_patch_h = self._dragging
            elif self._hovered_id:
                active_patch_h = next(
                    (h for h in self.handles if h.handle_id == self._hovered_id and h.kind == "outer_pole_patch"),
                    None,
                )
            if (
                active_patch_h is not None
                and self.res is not None
                and self.res.mesh is not None
            ):
                side_target = str(active_patch_h.meta.get("side", ""))
                patches = list((self.res.mesh.params or {}).get("perimeter_patches") or [])
                for ptch in patches:
                    if side_target and str(ptch.get("side", "")) != side_target:
                        continue
                    if "x_m" not in ptch or "y_m" not in ptch:
                        continue
                    px_m = float(ptch["x_m"])
                    py_m = float(ptch["y_m"])
                    pz_m = float(ptch.get("z_m", 0.0))
                    s_cand = coin.SoSeparator()
                    m_cand = coin.SoMaterial()
                    m_cand.diffuseColor = (0.15, 0.95, 0.55)
                    m_cand.emissiveColor = (0.08, 0.55, 0.25)
                    s_cand.addChild(m_cand)
                    t_cand = coin.SoTranslation()
                    t_cand.translation = (px_m * 1000.0, py_m * 1000.0, pz_m * 1000.0)
                    s_cand.addChild(t_cand)
                    sp_cand = coin.SoSphere()
                    sp_cand.radius = 120.0
                    s_cand.addChild(sp_cand)
                    self._candidate_sep.addChild(s_cand)

        if self._snap_sep is not None:
            self._snap_sep.removeAllChildren()
            if self.config is not None:
                guide_colors = {
                    "centerline": (0.22, 0.74, 0.97),  # bright sky cyan
                    "align": (0.22, 0.74, 0.97),       # sky cyan H/V guide
                    "midpoint": (0.98, 0.80, 0.14),    # SolidWorks warm gold
                    "equal_step": (0.98, 0.80, 0.14),  # golden equal-bay vector
                    "symmetry": (0.75, 0.52, 0.99),    # vivid mirror violet
                    "clearance": (0.13, 0.85, 0.48),   # emerald 5.0 m safe spacing
                    "perp_guy": (0.13, 0.85, 0.48),    # emerald 90° guy ray
                    "height_match": (0.98, 0.80, 0.14),  # golden pole-top elevation beam
                }
                marker_colors = {
                    "point": (1.0, 0.58, 0.06),       # SolidWorks warm orange
                    "midpoint": (1.0, 0.78, 0.12),    # golden midpoint
                    "diamond": (1.0, 0.72, 0.10),     # intersection/special diamond
                    "ring": (0.10, 0.96, 1.0),        # bright cyan shared anchor
                    "clearance": (0.13, 0.88, 0.48),  # emerald safe spacing
                    "symmetry": (0.78, 0.54, 1.0),    # violet symmetry
                    "grid": (0.38, 0.72, 0.98),       # soft blue grid tick
                }

                def _draw_3d_line(p0_m, p1_m, rgb, width: float = 2.6, dashed: bool = True):
                    s_l = coin.SoSeparator()
                    m_l = coin.SoMaterial()
                    m_l.diffuseColor = rgb
                    m_l.emissiveColor = (rgb[0] * 0.65, rgb[1] * 0.65, rgb[2] * 0.65)
                    s_l.addChild(m_l)
                    ds_l = coin.SoDrawStyle()
                    ds_l.lineWidth = width
                    if dashed:
                        ds_l.linePattern = 0xF0F0
                    s_l.addChild(ds_l)
                    c_l = coin.SoCoordinate3()
                    c_l.point.setValues(
                        0,
                        2,
                        [
                            [p0_m[0] * 1000.0, p0_m[1] * 1000.0, p0_m[2] * 1000.0],
                            [p1_m[0] * 1000.0, p1_m[1] * 1000.0, p1_m[2] * 1000.0],
                        ],
                    )
                    s_l.addChild(c_l)
                    ls_l = coin.SoLineSet()
                    ls_l.numVertices.setValue(2)
                    s_l.addChild(ls_l)
                    self._snap_sep.addChild(s_l)

                def _draw_ground_circle(cx_m: float, cy_m: float, rad_m: float, rgb, width: float = 3.2, dashed: bool = False):
                    sz_c = eval_terrain_z(cx_m, cy_m, self.config.terrain, self.config.obstacles or [])
                    s_c = coin.SoSeparator()
                    m_c = coin.SoMaterial()
                    m_c.diffuseColor = rgb
                    m_c.emissiveColor = (rgb[0] * 0.65, rgb[1] * 0.65, rgb[2] * 0.65)
                    s_c.addChild(m_c)
                    ds_c = coin.SoDrawStyle()
                    ds_c.lineWidth = width
                    if dashed:
                        ds_c.linePattern = 0xCCCC
                    s_c.addChild(ds_c)
                    n_seg = 48 if rad_m > 1.5 else 24
                    pts_c = []
                    for k in range(n_seg + 1):
                        ang = 2.0 * math.pi * k / float(n_seg)
                        px_k = cx_m + rad_m * math.cos(ang)
                        py_k = cy_m + rad_m * math.sin(ang)
                        pz_k = eval_terrain_z(px_k, py_k, self.config.terrain, self.config.obstacles or []) + 0.08
                        pts_c.append([px_k * 1000.0, py_k * 1000.0, max(sz_c + 0.06, pz_k) * 1000.0])
                    c_c = coin.SoCoordinate3()
                    c_c.point.setValues(0, len(pts_c), pts_c)
                    s_c.addChild(c_c)
                    l_c = coin.SoLineSet()
                    l_c.numVertices.setValue(len(pts_c))
                    s_c.addChild(l_c)
                    self._snap_sep.addChild(s_c)

                snap = self._last_snap
                if snap is not None and snap.has_snap:
                    terrain = self.config.terrain
                    obstacles = self.config.obstacles or []
                    # 2D ground-projected inference guide lines
                    for g in snap.guides:
                        col = guide_colors.get(g.kind, (0.22, 0.74, 0.97))
                        z0 = eval_terrain_z(g.p0_m[0], g.p0_m[1], terrain, obstacles) + 0.09
                        z1 = eval_terrain_z(g.p1_m[0], g.p1_m[1], terrain, obstacles) + 0.09
                        _draw_3d_line((g.p0_m[0], g.p0_m[1], z0), (g.p1_m[0], g.p1_m[1], z1), col, width=2.8, dashed=True)

                    # 3D horizontal height-match elevation beams connecting pole tops
                    for p0_3d, p1_3d, g_kind, _g_lbl in snap.guides_3d:
                        col = guide_colors.get(g_kind, (0.98, 0.80, 0.14))
                        _draw_3d_line(p0_3d, p1_3d, col, width=3.2, dashed=True)

                    # Reference circles (5.0 m safe spacing ring or shared anchor ring)
                    for circ in snap.circles:
                        if circ.kind == "clearance_5m":
                            _draw_ground_circle(circ.center_m[0], circ.center_m[1], circ.radius_m, (0.13, 0.88, 0.48), width=2.6, dashed=True)
                        else:
                            _draw_ground_circle(circ.center_m[0], circ.center_m[1], circ.radius_m, (0.10, 0.96, 1.0), width=4.2, dashed=False)

                    # Glowing snap target marker on the locked snap location
                    if snap.marker_style not in ("none", "grid"):
                        mcol = marker_colors.get(snap.marker_style, (1.0, 0.58, 0.06))
                        sx_m, sy_m = snap.pos_xy
                        if snap.height_m is not None and self._dragging is not None:
                            sz_m = self._dragging.base_pos_m[2] + snap.height_m
                        else:
                            sz_m = eval_terrain_z(sx_m, sy_m, terrain, obstacles) + 0.12
                        s_mk = coin.SoSeparator()
                        m_mk = coin.SoMaterial()
                        m_mk.diffuseColor = mcol
                        m_mk.emissiveColor = (mcol[0] * 0.72, mcol[1] * 0.72, mcol[2] * 0.72)
                        s_mk.addChild(m_mk)
                        t_mk = coin.SoTranslation()
                        t_mk.translation = (sx_m * 1000.0, sy_m * 1000.0, sz_m * 1000.0)
                        s_mk.addChild(t_mk)
                        if snap.marker_style in ("midpoint", "diamond"):
                            rot_mk = coin.SoRotationXYZ()
                            rot_mk.axis = coin.SoRotationXYZ.Z
                            rot_mk.angle = math.pi / 4.0
                            s_mk.addChild(rot_mk)
                            cb_mk = coin.SoCube()
                            cb_mk.width = 210.0
                            cb_mk.height = 210.0
                            cb_mk.depth = 120.0
                            s_mk.addChild(cb_mk)
                        else:
                            sp_mk = coin.SoSphere()
                            sp_mk.radius = 140.0
                            s_mk.addChild(sp_mk)
                        self._snap_sep.addChild(s_mk)
                elif self._snap_xy is not None:
                    _draw_ground_circle(self._snap_xy[0], self._snap_xy[1], 0.48, (0.10, 0.96, 1.0), width=4.2, dashed=False)

    def _hide_doc_objects_for_live_drag(self) -> None:
        if self._hidden_doc_objs:
            return
        try:
            import FreeCAD

            doc = FreeCAD.ActiveDocument
            if doc is None:
                return
            for obj in doc.Objects:
                if not hasattr(obj, "ViewObject") or obj.ViewObject is None:
                    continue
                if obj.Name.startswith("TensileStudy") or getattr(obj, "Name", "") in (
                    "TensileStudy_MembraneSurface",
                    "TensileStudy_MembraneShell",
                    "TensileStudy_CalculationMesh",
                    "TensileStudy_Rigging",
                ):
                    was_vis = bool(obj.ViewObject.Visibility)
                    self._hidden_doc_objs.append((obj, was_vis))
                    obj.ViewObject.Visibility = False
        except Exception:
            pass

    def _restore_doc_visibility(self) -> None:
        for obj, was_vis in self._hidden_doc_objs:
            try:
                if obj is not None and hasattr(obj, "ViewObject") and obj.ViewObject is not None:
                    obj.ViewObject.Visibility = was_vis
            except Exception:
                pass
        self._hidden_doc_objs.clear()
        if self._preview_sep is not None:
            try:
                self._preview_sep.removeAllChildren()
            except Exception:
                pass

    def update_live_preview(self, res: StretchFormFindingResult) -> None:
        """Render shaded live canopy + poles/guys in Coin3D (<1 ms) while dragging."""
        if not self.active or self._preview_sep is None or res is None or res.mesh is None:
            return
        from pivy import coin

        self._hide_doc_objects_for_live_drag()
        self._preview_sep.removeAllChildren()

        mesh = res.mesh
        nodes_mm = np.asarray(mesh.nodes, dtype=np.float64) * 1000.0
        tris = np.asarray(mesh.triangles, dtype=np.int32)

        # Two-sided smooth canopy shader
        sh_sep = coin.SoSeparator()
        sh_hints = coin.SoShapeHints()
        sh_hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        sh_hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        sh_sep.addChild(sh_hints)

        mat_m = coin.SoMaterial()
        mat_m.diffuseColor = (0.93, 0.90, 0.82)
        mat_m.specularColor = (0.20, 0.20, 0.22)
        mat_m.shininess = 0.25
        mat_m.transparency = 0.14
        sh_sep.addChild(mat_m)

        coord = coin.SoCoordinate3()
        coord.point.setValues(0, len(nodes_mm), nodes_mm.tolist())
        sh_sep.addChild(coord)

        idx_list: List[int] = []
        for a, b, c in tris:
            idx_list.extend([int(a), int(b), int(c), -1])
        faces = coin.SoIndexedFaceSet()
        faces.coordIndex.setValues(0, len(idx_list), idx_list)
        sh_sep.addChild(faces)
        self._preview_sep.addChild(sh_sep)

        # Rigging lines: poles (teal-silver), guys + V-bridles (orange/cyan)
        line_sep = coin.SoSeparator()
        ds_l = coin.SoDrawStyle()
        ds_l.lineWidth = 2.5
        line_sep.addChild(ds_l)
        mat_l = coin.SoMaterial()
        mat_l.diffuseColor = (0.20, 0.78, 0.96)
        mat_l.emissiveColor = (0.10, 0.40, 0.52)
        line_sep.addChild(mat_l)

        pts_line: List[List[float]] = []
        idx_line: List[int] = []
        k_pt = 0
        for p in mesh.poles or []:
            if len(p.extra_coords_m) >= 2:
                pts_line.append([c * 1000.0 for c in p.extra_coords_m[0]])
                pts_line.append([c * 1000.0 for c in p.extra_coords_m[-1]])
                idx_line.extend([k_pt, k_pt + 1, -1])
                k_pt += 2

        for ac in res.anchor_checks or []:
            t_xyz = [c * 1000.0 for c in ac.top_xyz_m]
            g_xyz = [c * 1000.0 for c in ac.ground_xyz_m]
            if ac.o_ring_xyz_m is not None:
                o_xyz = [c * 1000.0 for c in ac.o_ring_xyz_m]
                pts_line.extend([t_xyz, o_xyz, o_xyz, g_xyz])
                idx_line.extend([k_pt, k_pt + 1, -1, k_pt + 2, k_pt + 3, -1])
                k_pt += 4
                if ac.bridle_left_xyz_m is not None:
                    pts_line.extend([[c * 1000.0 for c in ac.bridle_left_xyz_m], o_xyz])
                    idx_line.extend([k_pt, k_pt + 1, -1])
                    k_pt += 2
                if ac.bridle_right_xyz_m is not None:
                    pts_line.extend([[c * 1000.0 for c in ac.bridle_right_xyz_m], o_xyz])
                    idx_line.extend([k_pt, k_pt + 1, -1])
                    k_pt += 2
            else:
                pts_line.extend([t_xyz, g_xyz])
                idx_line.extend([k_pt, k_pt + 1, -1])
                k_pt += 2

        if pts_line:
            lc = coin.SoCoordinate3()
            lc.point.setValues(0, len(pts_line), pts_line)
            line_sep.addChild(lc)
            ls = coin.SoIndexedLineSet()
            ls.coordIndex.setValues(0, len(idx_line), idx_line)
            line_sep.addChild(ls)
            self._preview_sep.addChild(line_sep)

    def _coin_view_volume_and_size(self) -> Optional[Tuple[Any, float, float]]:
        try:
            viewer = self._view.getViewer()
            rm = viewer.getSoRenderManager()
            cam = rm.getCamera()
            vr = rm.getViewportRegion()
            vp_px = vr.getViewportSizePixels()
            vw, vh = float(vp_px[0]), float(vp_px[1])
            if vw <= 0.0 or vh <= 0.0:
                sz = self._view.getSize()
                vw, vh = float(sz[0]), float(sz[1])
            if cam is None or vw <= 0.0 or vh <= 0.0:
                return None
            aspect = float(vr.getViewportAspectRatio())
            if aspect <= 0.0:
                aspect = vw / vh
            return cam.getViewVolume(aspect), vw, vh
        except Exception:
            return None

    def _screen_ray_m(self, pos_coin: Tuple[int, int]) -> Tuple[np.ndarray, np.ndarray]:
        from pivy import coin

        vinfo = self._coin_view_volume_and_size()
        if vinfo is not None:
            vol, vw, vh = vinfo
            u = float(pos_coin[0]) / vw
            v = float(pos_coin[1]) / vh
            p1, p2 = vol.projectPointToLine(coin.SbVec2f(u, v))
            r0 = np.array([float(p1[0]), float(p1[1]), float(p1[2])], dtype=np.float64) * 1.0e-3
            r1 = np.array([float(p2[0]), float(p2[1]), float(p2[2])], dtype=np.float64) * 1.0e-3
        else:
            p1, p2 = self._view.projectPointToLine(int(pos_coin[0]), int(pos_coin[1]))
            r0 = np.array([p1.x, p1.y, p1.z], dtype=np.float64) * 1.0e-3
            r1 = np.array([p2.x, p2.y, p2.z], dtype=np.float64) * 1.0e-3
        d = r1 - r0
        nrm = float(np.linalg.norm(d))
        if nrm > 1.0e-9:
            d /= nrm
        return r0, d

    def _project_world_to_coin_px(self, pos_m: Tuple[float, float, float]) -> Optional[Tuple[float, float]]:
        from pivy import coin

        vinfo = self._coin_view_volume_and_size()
        if vinfo is None:
            return None
        vol, vw, vh = vinfo
        s_norm = vol.projectToScreen(coin.SbVec3f(pos_m[0] * 1000.0, pos_m[1] * 1000.0, pos_m[2] * 1000.0))
        return (float(s_norm[0]) * vw, float(s_norm[1]) * vh)

    def _pick_handle(self, pos_coin: Tuple[int, int]) -> Optional[RigHandle3D]:
        best_h: Optional[RigHandle3D] = None
        best_score = 1.0e9
        sx, sy = float(pos_coin[0]), float(pos_coin[1])
        for h in self.handles:
            px = self._project_world_to_coin_px(h.pos_m)
            if px is None:
                continue
            d_px = math.hypot(px[0] - sx, px[1] - sy)
            if d_px <= h.pick_radius_px:
                # Slight priority to height / patch handles when overlapping
                prio = 0.0 if h.kind.endswith("height") else (1.5 if h.kind == "outer_pole_patch" else 3.0)
                score = d_px + prio
                if score < best_score:
                    best_score = score
                    best_h = h
        return best_h

    def _on_mouse_button(self, event_cb: Any) -> None:
        from pivy import coin

        ev = event_cb.getEvent()
        if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1:
            return

        pos = ev.getPosition()
        p_xy = (int(pos[0]), int(pos[1]))
        if ev.getState() == coin.SoMouseButtonEvent.DOWN:
            if ev.wasAltDown() or ev.wasCtrlDown():
                return
            hit = self._pick_handle(p_xy)
            if hit is None:
                return
            r0, rd = self._screen_ray_m(p_xy)
            self._dragging = hit
            self._drag_start_val = hit.value_m
            self._drag_start_pos = hit.pos_m
            self._snap_info = ""
            self._snap_xy = None
            self._last_snap = None
            self._sticky_snap.reset()
            self._drag_start_z_hit = _closest_z_to_ray(r0, rd, (hit.pos_m[0], hit.pos_m[1]))
            self._drag_start_xy_hit = _intersect_ray_plane_z(r0, rd, hit.pos_m[2]) or (hit.pos_m[0], hit.pos_m[1])
            self._update_candidate_and_snap_overlays()
            self.show_hud(f"DRAGGING {hit.label}  |  Hold Alt: Free")
            if self.on_selection_hint is not None:
                try:
                    self.on_selection_hint(hit)
                except Exception:
                    pass
            self._refresh_hover_materials()
            event_cb.setHandled()
        elif ev.getState() == coin.SoMouseButtonEvent.UP and self._dragging is not None:
            self._commit_drag()
            event_cb.setHandled()

    def _on_mouse_move(self, event_cb: Any) -> None:
        ev = event_cb.getEvent()
        pos = ev.getPosition()
        p_xy = (int(pos[0]), int(pos[1]))

        if self._dragging is None:
            hit = self._pick_handle(p_xy)
            new_id = hit.handle_id if hit is not None else None
            if new_id != self._hovered_id:
                self._hovered_id = new_id
                self._refresh_hover_materials()
                if hit is not None:
                    self.show_hud(f"HOVER: {hit.label}  |  Left-Drag in 3D (Smart Snap)")
                else:
                    self.show_hud("")
            return

        if self.config is None:
            return

        h = self._dragging
        r0, rd = self._screen_ray_m(p_xy)
        hud_msg = f"{h.label}"
        bypass_snap = bool(ev.wasAltDown())
        self._last_snap = None
        self._snap_xy = None

        if h.kind in ("center_pole_height", "outer_pole_height", "soldier_height"):
            z_now = _closest_z_to_ray(r0, rd, (h.pos_m[0], h.pos_m[1]))
            dz = z_now - self._drag_start_z_hit
            new_h = self._drag_start_val + dz
            h_snap = compute_tent_height_snap(
                new_h,
                h.kind,
                h.target_id,
                (h.pos_m[0], h.pos_m[1]),
                h.base_pos_m[2],
                self.config,
                res=self.res,
                snap_cfg=self.snap_config,
                sticky=self._sticky_snap,
                bypass=bypass_snap,
            )
            snapped_h = h_snap.height_m if h_snap.height_m is not None else new_h
            applied_h = set_stretch_pole_height(self.config, h.target_id, snapped_h, res=self.res)
            h.value_m = applied_h
            h.pos_m = (h.pos_m[0], h.pos_m[1], h.base_pos_m[2] + applied_h + 0.18)
            self._last_snap = h_snap if h_snap.has_snap else None
            snap_tag = f"  [{h_snap.badge}]" if h_snap.has_snap else ("  [FREE]" if bypass_snap else "")
            hud_msg = f"{h.target_id} | Height: {applied_h:.2f} m ({dz:+.2f} m){snap_tag}"
        else:
            hit_xy = _intersect_ray_plane_z(r0, rd, self._drag_start_pos[2])
            if hit_xy is not None and self._drag_start_xy_hit is not None:
                dx = hit_xy[0] - self._drag_start_xy_hit[0]
                dy = hit_xy[1] - self._drag_start_xy_hit[1]
                tx = self._drag_start_pos[0] + dx
                ty = self._drag_start_pos[1] + dy
                if h.kind == "center_pole_move":
                    snap = compute_tent_xy_snap(
                        (tx, ty),
                        "center_pole",
                        self.config,
                        res=self.res,
                        exclude_id=h.target_id,
                        snap_cfg=self.snap_config,
                        sticky=self._sticky_snap,
                        bypass=bypass_snap,
                    )
                    sx, sy = snap.pos_xy
                    nx, ny = move_stretch_internal_pole(self.config, h.target_id, sx, sy)
                    zg = eval_terrain_z(nx, ny, self.config.terrain, self.config.obstacles or [])
                    h.pos_m = (nx, ny, zg + 0.07)
                    h.base_pos_m = (nx, ny, zg)
                    self._last_snap = snap if snap.has_snap else None
                    snap_tag = f"  [{snap.badge}]" if snap.has_snap else ("  [FREE]" if bypass_snap else "")
                    hud_msg = f"{h.target_id} | Floor XY: ({nx:.2f}, {ny:.2f}) m{snap_tag}"
                elif h.kind == "soldier_move":
                    snap = compute_tent_xy_snap(
                        (tx, ty),
                        "soldier_pole",
                        self.config,
                        res=self.res,
                        exclude_id=h.target_id,
                        snap_cfg=self.snap_config,
                        sticky=self._sticky_snap,
                        bypass=bypass_snap,
                    )
                    sx, sy = snap.pos_xy
                    ov_s = dict(self.config.soldier_overrides.get(h.target_id) or {})
                    ov_s["x_m"] = float(sx)
                    ov_s["y_m"] = float(sy)
                    self.config.soldier_overrides[h.target_id] = ov_s
                    zg = eval_terrain_z(sx, sy, self.config.terrain, self.config.obstacles or [])
                    h.pos_m = (sx, sy, zg + 0.06)
                    h.base_pos_m = (sx, sy, zg)
                    self._last_snap = snap if snap.has_snap else None
                    snap_tag = f"  [{snap.badge}]" if snap.has_snap else ("  [FREE]" if bypass_snap else "")
                    hud_msg = f"{h.target_id} (Soldier) | Pos: ({sx:.2f}, {sy:.2f}) m{snap_tag}"
                elif h.kind == "outer_pole_patch":
                    u_val, patch_lbl = move_stretch_outer_pole_to_patch(self.config, h.station_id, (tx, ty), res=self.res)
                    px_s, py_s = tx, ty
                    if self.res is not None and getattr(self.res, "perimeter_patches", None):
                        best_p = min(
                            self.res.perimeter_patches,
                            key=lambda ptch: math.hypot(float(ptch.x_m) - tx, float(ptch.y_m) - ty),
                            default=None,
                        )
                        if best_p is not None:
                            px_s, py_s = float(best_p.x_m), float(best_p.y_m)
                    psnap = compute_tent_patch_alignment_snap(
                        h.station_id,
                        (px_s, py_s),
                        patch_lbl,
                        self.config,
                        res=self.res,
                        snap_cfg=self.snap_config,
                    )
                    self._last_snap = psnap if (not bypass_snap and self.snap_config.enabled) else None
                    h.pos_m = (px_s, py_s, self._drag_start_pos[2])
                    hud_msg = f"{h.station_id} -> [{psnap.badge}] (u={u_val:.3f})"
                elif h.kind == "outer_pole_base":
                    top_xy = h.meta.get("top_xy", (self._drag_start_pos[0], self._drag_start_pos[1]))
                    raw_tilt = set_stretch_outer_pole_base_xy(
                        self.config,
                        h.station_id,
                        (tx, ty),
                        top_xy,
                        h.value_m,
                        h.normal_xy,
                    )
                    rsnap = compute_tent_rake_snap(raw_tilt, snap_cfg=self.snap_config, bypass=bypass_snap)
                    tilt_deg = rsnap.rake_deg if rsnap.rake_deg is not None else raw_tilt
                    if rsnap.has_snap:
                        self.config.perimeter_overrides.setdefault(h.station_id, {})["tilt_out_deg"] = tilt_deg
                        lean_m = float(h.value_m) * math.sin(math.radians(tilt_deg))
                        nmag = math.hypot(h.normal_xy[0], h.normal_xy[1])
                        ux_n, uy_n = (h.normal_xy[0] / nmag, h.normal_xy[1] / nmag) if nmag > 1.0e-6 else (1.0, 0.0)
                        tx = float(top_xy[0]) - ux_n * lean_m
                        ty = float(top_xy[1]) - uy_n * lean_m
                    zg = eval_terrain_z(tx, ty, self.config.terrain, self.config.obstacles or [])
                    h.pos_m = (tx, ty, zg + 0.06)
                    h.base_pos_m = (tx, ty, zg)
                    snap_tag = f"  [{rsnap.badge}]" if rsnap.has_snap else ("  [FREE]" if bypass_snap else "")
                    hud_msg = f"{h.station_id} | Rake Tilt: {tilt_deg:.1f}°{snap_tag}"
                elif h.kind == "ground_anchor":
                    snap = compute_tent_xy_snap(
                        (tx, ty),
                        "ground_anchor",
                        self.config,
                        res=self.res,
                        exclude_id=h.override_key,
                        snap_cfg=self.snap_config,
                        sticky=self._sticky_snap,
                        bypass=bypass_snap,
                    )
                    sx, sy = snap.pos_xy
                    fx, fy, _ = move_stretch_ground_anchor(
                        self.config,
                        h.override_key,
                        (sx, sy),
                        res=self.res,
                        snap_radius_m=0.0,
                    )
                    zg = eval_terrain_z(fx, fy, self.config.terrain, self.config.obstacles or [])
                    h.pos_m = (fx, fy, zg + 0.08)
                    h.base_pos_m = (fx, fy, zg)
                    self._last_snap = snap if snap.has_snap else None
                    self._snap_info = snap.target_id if snap.kind in ("site_anchor", "shared_anchor") else ""
                    self._snap_xy = (fx, fy) if snap.kind in ("site_anchor", "shared_anchor") else None
                    snap_tag = f"  [{snap.badge}]" if snap.has_snap else ("  [FREE]" if bypass_snap else "")
                    hud_msg = f"Anchor {h.target_id} @ ({fx:.2f}, {fy:.2f}) m{snap_tag}"

        self._update_candidate_and_snap_overlays()
        self._update_single_handle_visual(h)
        self.show_hud(hud_msg)
        if self.live_solver_enabled and self._solve_timer is not None:
            if not self._solve_timer.isActive():
                self._solve_timer.start()
        event_cb.setHandled()

    def _on_solve_tick(self) -> None:
        if self.config is None or not self.live_solver_enabled:
            return
        res_live = solve_stretch_form_finding(
            self.config,
            warm_nodes=self._last_nodes,
            live_preview=True,
        )
        self.res = res_live
        self._last_nodes = res_live.mesh.nodes.copy()
        self.update_live_preview(res_live)
        lock_pct = (res_live.knit_zone_summary or {}).get("locked_pct", 0.0)
        hud_full = f"{self._hud_text}  |  Lock-up: {lock_pct:.0f}% (Live DR)"
        self.show_hud(hud_full)
        if self.on_live_update is not None:
            try:
                self.on_live_update(res_live, hud_full)
            except Exception:
                pass

    def _commit_drag(self) -> None:
        self._stop_solve_timer()
        dragged = self._dragging
        self._dragging = None
        self._snap_xy = None
        self._last_snap = None
        self._sticky_snap.reset()
        self._update_candidate_and_snap_overlays()
        self._restore_doc_visibility()

        if self.config is not None:
            res_full = solve_stretch_form_finding(
                self.config,
                warm_nodes=self._last_nodes,
                live_preview=False,
            )
            self.res = res_full
            self._last_nodes = res_full.mesh.nodes.copy()
            summary = f"Committed: {dragged.label if dragged else 'rigging'}"
            self.show_hud(summary)
            if self.on_commit_update is not None:
                try:
                    self.on_commit_update(self.config, res_full, summary)
                except Exception:
                    pass
            self._rebuild_handles_scene()

    def _refresh_hover_materials(self) -> None:
        for h in self.handles:
            mat = self._handle_mat_nodes.get(h.handle_id)
            if mat is None:
                continue
            is_hi = (h.handle_id == self._hovered_id) or (
                self._dragging is not None and h.handle_id == self._dragging.handle_id
            )
            if is_hi:
                mat.diffuseColor = (1.0, 0.96, 0.35)
                mat.emissiveColor = (0.65, 0.55, 0.08)
            else:
                r, g, b = _KIND_COLORS.get(h.kind, (0.95, 0.85, 0.25))
                mat.diffuseColor = (r, g, b)
                mat.emissiveColor = (r * 0.35, g * 0.35, b * 0.35)
