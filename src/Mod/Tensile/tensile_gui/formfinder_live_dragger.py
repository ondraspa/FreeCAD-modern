# SPDX-License-Identifier: LGPL-2.1-or-later

"""Live Coin3D 3D viewport dragger for Formfinder parametric membranes.

Allows dragging any perimeter corner point (High Mast, Low Anchor, Wall Pin) or
interior conic/flying mast directly in the 3D FreeCAD viewport horizontally (XY)
or vertically (Z elevation) with live smooth NURBS surface & mast updates.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from typing import Callable, List, Optional, Tuple

import FreeCAD
import FreeCADGui
from pivy import coin
from PySide import QtCore, QtWidgets

from tensile_core.cad_builder import _study_sync_guard, get_active_tensile_study
from tensile_core.formfinder_studio import (
    FormfinderSolveResult,
    FormfinderSpec,
    build_formfinder_scene,
    move_formfinder_point,
    set_formfinder_point_height,
    solve_formfinder_membrane,
)


@dataclass
class FormfinderHandle3D:
    """Single 3D draggable Coin3D grip for a Formfinder control point."""

    handle_id: str
    point_id: str
    axis_mode: str  # "xy" or "z"
    pos_m: Tuple[float, float, float]
    radius_m: float
    color_rgb: Tuple[float, float, float]
    label: str


def build_formfinder_handles(spec: FormfinderSpec) -> List[FormfinderHandle3D]:
    """Generate headless 3D handle descriptors (XY sphere + Z cone) for every Formfinder point."""
    handles: List[FormfinderHandle3D] = []
    role_colors = {
        "high_mast": (0.98, 0.72, 0.14),
        "low_anchor": (0.18, 0.78, 0.96),
        "wall_pin": (0.76, 0.80, 0.86),
    }
    for pt in spec.points:
        col = role_colors.get(pt.role, (0.98, 0.72, 0.14))
        handles.append(
            FormfinderHandle3D(
                handle_id=f"ff_xy:{pt.point_id}",
                point_id=pt.point_id,
                axis_mode="xy",
                pos_m=(pt.x_m, pt.y_m, pt.z_m),
                radius_m=0.22,
                color_rgb=col,
                label=f"{pt.point_id} XY ({pt.x_m:.2f}, {pt.y_m:.2f})",
            )
        )
        handles.append(
            FormfinderHandle3D(
                handle_id=f"ff_z:{pt.point_id}",
                point_id=pt.point_id,
                axis_mode="z",
                pos_m=(pt.x_m, pt.y_m, pt.z_m + 0.55),
                radius_m=0.18,
                color_rgb=(0.98, 0.42, 0.18),
                label=f"{pt.point_id} Z ({pt.z_m:.2f} m)",
            )
        )

    for ip in spec.interior_points:
        handles.append(
            FormfinderHandle3D(
                handle_id=f"ff_xy:{ip.point_id}",
                point_id=ip.point_id,
                axis_mode="xy",
                pos_m=(ip.x_m, ip.y_m, ip.z_m),
                radius_m=0.25,
                color_rgb=(0.92, 0.32, 0.76),
                label=f"{ip.point_id} XY ({ip.x_m:.2f}, {ip.y_m:.2f})",
            )
        )
        handles.append(
            FormfinderHandle3D(
                handle_id=f"ff_z:{ip.point_id}",
                point_id=ip.point_id,
                axis_mode="z",
                pos_m=(ip.x_m, ip.y_m, ip.z_m + 0.65),
                radius_m=0.20,
                color_rgb=(0.98, 0.42, 0.18),
                label=f"{ip.point_id} Z ({ip.z_m:.2f} m)",
            )
        )
    return handles


class FormfinderLive3DDragger:
    """Interactive Coin3D viewport dragger for Formfinder parametric membranes."""

    def __init__(
        self,
        doc,
        study,
        spec: FormfinderSpec,
        on_updated: Optional[Callable[[FormfinderSpec, FormfinderSolveResult], None]] = None,
    ):
        self.doc = doc
        self.study = study
        self.spec = spec
        self.on_updated = on_updated
        self.active = False

        self._view = None
        self._parent_node = None
        self._root_sep = None
        self._ev_cb = None
        self._handles: List[FormfinderHandle3D] = []
        self._drag_handle: Optional[FormfinderHandle3D] = None
        self._drag_plane_z_mm = 0.0
        self._last_solve_ms = 0.0
        self._hud_lbl: Optional[QtWidgets.QLabel] = None

    @staticmethod
    def _get_overlay_parent(view):
        sg = view.getSceneGraph()
        if sg is None:
            return None
        # Attach inside SoFCUnifiedSelection when present so handles inherit FreeCAD's exact
        # camera, lighting, depth buffer, and offscreen saveImage traversal.
        if sg.getNumChildren() >= 2:
            c1 = sg.getChild(1)
            if hasattr(c1, "addChild") and "Selection" in c1.getTypeId().getName().getString():
                return c1
        return sg

    def start(self) -> bool:
        if not FreeCAD.GuiUp or self.doc is None:
            return False
        gdoc = FreeCADGui.getDocument(self.doc.Name)
        if gdoc is None or gdoc.ActiveView is None:
            return False
        view = gdoc.ActiveView
        parent = self._get_overlay_parent(view)
        if parent is None:
            return False

        self.stop()
        self._view = view
        self._parent_node = parent
        self._root_sep = coin.SoSeparator()
        self._root_sep.setName("TensileFormfinderLiveDraggerRoot")
        self._parent_node.addChild(self._root_sep)
        self._rebuild_handles_coin()

        self._ev_cb = self._view.addEventCallbackPivy(
            coin.SoEvent.getClassTypeId(),
            self._on_coin_event,
        )
        self.active = True
        self._show_hud("Formfinder 3D Live Drag: Drag spheres (XY) or orange cones (Z height) • Esc to exit")
        return True

    def stop(self) -> None:
        if self._view is not None and self._ev_cb is not None:
            try:
                self._view.removeEventCallbackPivy(coin.SoEvent.getClassTypeId(), self._ev_cb)
            except Exception:
                pass
            self._ev_cb = None
        if self._parent_node is not None and self._root_sep is not None:
            try:
                self._parent_node.removeChild(self._root_sep)
            except Exception:
                pass
        self._root_sep = None
        self._parent_node = None
        self._drag_handle = None
        self.active = False
        self._hide_hud()

    def sync_spec(self, spec: FormfinderSpec) -> None:
        self.spec = spec
        if self.active and self._root_sep is not None:
            self._rebuild_handles_coin()

    def _show_hud(self, text: str) -> None:
        try:
            mw = FreeCADGui.getMainWindow()
            if self._hud_lbl is None:
                self._hud_lbl = QtWidgets.QLabel(mw)
                self._hud_lbl.setStyleSheet(
                    "background: rgba(15,23,42,225); color: #e2e8f0; border: 1px solid #38bdf8;"
                    "border-radius: 6px; padding: 6px 12px; font-weight: 600; font-size: 12px;"
                )
            self._hud_lbl.setText(text)
            self._hud_lbl.adjustSize()
            self._hud_lbl.move(max(16, (mw.width() - self._hud_lbl.width()) // 2), 92)
            self._hud_lbl.show()
            self._hud_lbl.raise_()
        except Exception:
            pass

    def _hide_hud(self) -> None:
        if self._hud_lbl is not None:
            try:
                self._hud_lbl.hide()
                self._hud_lbl.deleteLater()
            except Exception:
                pass
            self._hud_lbl = None

    def _rebuild_handles_coin(self) -> None:
        if self._root_sep is None:
            return
        self._root_sep.removeAllChildren()
        self._handles = build_formfinder_handles(self.spec)

        xy_map = {h.point_id: h.pos_m for h in self._handles if h.axis_mode == "xy"}

        for h in self._handles:
            sep = coin.SoSeparator()
            is_sel = self._drag_handle is not None and self._drag_handle.handle_id == h.handle_id
            col = (1.0, 0.96, 0.25) if is_sel else h.color_rgb

            # Draw bright vertical stem connecting XY anchor sphere up to Z elevation cone
            if h.axis_mode == "z" and h.point_id in xy_map:
                base = xy_map[h.point_id]
                stem_sep = coin.SoSeparator()
                s_mat = coin.SoMaterial()
                s_mat.diffuseColor = col
                s_mat.emissiveColor = (col[0] * 0.55, col[1] * 0.55, col[2] * 0.55)
                stem_sep.addChild(s_mat)
                s_ds = coin.SoDrawStyle()
                s_ds.lineWidth = 2.8
                stem_sep.addChild(s_ds)
                s_pts = coin.SoCoordinate3()
                s_pts.point.setValues(
                    0,
                    2,
                    [
                        [base[0] * 1000.0, base[1] * 1000.0, base[2] * 1000.0],
                        [h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0],
                    ],
                )
                stem_sep.addChild(s_pts)
                s_ln = coin.SoLineSet()
                s_ln.numVertices.setValue(2)
                stem_sep.addChild(s_ln)
                sep.addChild(stem_sep)

            head_sep = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor = col
            mat.emissiveColor = (col[0] * 0.45, col[1] * 0.45, col[2] * 0.45)
            head_sep.addChild(mat)

            tr = coin.SoTranslation()
            tr.translation = (h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0)
            head_sep.addChild(tr)

            if h.axis_mode == "z":
                rot = coin.SoRotationXYZ()
                rot.axis = coin.SoRotationXYZ.X
                rot.angle = math.pi * 0.5
                head_sep.addChild(rot)
                cone = coin.SoCone()
                cone.bottomRadius = max(210.0, h.radius_m * 1150.0)
                cone.height = max(460.0, h.radius_m * 2500.0)
                head_sep.addChild(cone)
            else:
                sph = coin.SoSphere()
                sph.radius = max(240.0, h.radius_m * 1150.0)
                head_sep.addChild(sph)

            sep.addChild(head_sep)
            self._root_sep.addChild(sep)

    def _screen_ray(self, pos_px) -> Optional[Tuple[FreeCAD.Vector, FreeCAD.Vector]]:
        try:
            p_near = self._view.getPoint(int(pos_px[0]), int(pos_px[1]))
            cam = self._view.getCameraNode()
            cpos = cam.position.getValue()
            eye = FreeCAD.Vector(float(cpos[0]), float(cpos[1]), float(cpos[2]))
            vdir = p_near - eye
            if vdir.Length < 1e-6:
                return None
            vdir.normalize()
            return (eye, vdir)
        except Exception:
            return None

    def _pick_handle(self, pos_px) -> Optional[FormfinderHandle3D]:
        ray = self._screen_ray(pos_px)
        if ray is None:
            return None
        origin, rdir = ray
        best_h = None
        best_dist = 1e18
        for h in self._handles:
            pt = FreeCAD.Vector(h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0, h.pos_m[2] * 1000.0)
            v = pt - origin
            t = v.dot(rdir)
            if t <= 0.0:
                continue
            closest = origin + rdir * t
            d_perp = (pt - closest).Length
            tol_mm = max(320.0, h.radius_m * 2000.0)
            if d_perp <= tol_mm and d_perp < best_dist:
                best_dist = d_perp
                best_h = h
        return best_h

    def _on_coin_event(self, event_cb) -> None:
        ev = event_cb.getEvent()
        if isinstance(ev, coin.SoKeyboardEvent):
            if ev.getState() == coin.SoButtonEvent.DOWN and ev.getKey() == coin.SoKeyboardEvent.ESCAPE:
                self.stop()
                event_cb.setHandled()
            return

        pos_px = ev.getPosition().getValue()

        if isinstance(ev, coin.SoMouseButtonEvent):
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1:
                return
            if ev.getState() == coin.SoButtonEvent.DOWN:
                picked = self._pick_handle(pos_px)
                if picked is not None:
                    self._drag_handle = picked
                    self._drag_plane_z_mm = picked.pos_m[2] * 1000.0
                    self._rebuild_handles_coin()
                    self._show_hud(f"Dragging {picked.label}...")
                    event_cb.setHandled()
            elif ev.getState() == coin.SoButtonEvent.UP and self._drag_handle is not None:
                self._drag_handle = None
                self._apply_solve(live_preview=False)
                self._rebuild_handles_coin()
                self._show_hud("Formfinder 3D Live Drag: Drag spheres (XY) or orange cones (Z height) • Esc to exit")
                event_cb.setHandled()
            return

        if isinstance(ev, coin.SoLocation2Event) and self._drag_handle is not None:
            ray = self._screen_ray(pos_px)
            if ray is None:
                return
            origin, rdir = ray
            h = self._drag_handle
            snap_step = 0.25 if not ev.wasAltDown() else 0.01

            if h.axis_mode == "xy":
                if abs(rdir.z) > 1e-4:
                    t = (self._drag_plane_z_mm - origin.z) / rdir.z
                    if t > 0.0:
                        hit = origin + rdir * t
                        nx = round((hit.x / 1000.0) / snap_step) * snap_step
                        ny = round((hit.y / 1000.0) / snap_step) * snap_step
                        move_formfinder_point(self.spec, h.point_id, nx, ny)
                        self._show_hud(f"{h.point_id}: X={nx:.2f} m, Y={ny:.2f} m (Alt = free)")
                        self._apply_solve(live_preview=True)
            else:
                # Project mouse ray onto vertical line through (h.pos_m.x, h.pos_m.y)
                px_mm, py_mm = h.pos_m[0] * 1000.0, h.pos_m[1] * 1000.0
                # Closest point on vertical line P(z) = (px, py, z) to ray origin + t * rdir
                denom = rdir.x * rdir.x + rdir.y * rdir.y
                if denom > 1e-6:
                    t = ((px_mm - origin.x) * rdir.x + (py_mm - origin.y) * rdir.y) / denom
                    if t > 0.0:
                        hit = origin + rdir * t
                        nz = max(0.2, min(28.0, round((hit.z / 1000.0 - 0.55) / snap_step) * snap_step))
                        set_formfinder_point_height(self.spec, h.point_id, nz)
                        self._show_hud(f"{h.point_id}: Z={nz:.2f} m (Alt = free)")
                        self._apply_solve(live_preview=True)

            self._rebuild_handles_coin()
            event_cb.setHandled()

    def _apply_solve(self, live_preview: bool) -> None:
        try:
            res = solve_formfinder_membrane(self.spec, live_preview=live_preview)
            build_formfinder_scene(
                self.doc,
                self.spec,
                solve_res=res,
                study_name=self.study.Name,
                pure_parametric=True,
                recompute_doc=not live_preview,
            )
            if self.on_updated is not None:
                self.on_updated(self.spec, res)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Formfinder live drag solve warning: {exc}\n")


_ACTIVE_FF_DRAGGER: Optional[FormfinderLive3DDragger] = None


def toggle_formfinder_3d_dragger(
    doc=None,
    study=None,
    spec: Optional[FormfinderSpec] = None,
    on_updated: Optional[Callable[[FormfinderSpec, FormfinderSolveResult], None]] = None,
) -> bool:
    """Toggle the live Coin3D Formfinder point dragger on the active Formfinder membrane study."""
    global _ACTIVE_FF_DRAGGER

    if _ACTIVE_FF_DRAGGER is not None and _ACTIVE_FF_DRAGGER.active:
        _ACTIVE_FF_DRAGGER.stop()
        _ACTIVE_FF_DRAGGER = None
        return False

    doc = doc or FreeCAD.ActiveDocument
    study = study or get_active_tensile_study(doc)
    if doc is None or study is None:
        return False
    if spec is None:
        raw = getattr(study, "FormfinderSpecJSON", "")
        if not raw:
            return False
        spec = FormfinderSpec.from_dict(json.loads(raw))

    dragger = FormfinderLive3DDragger(doc, study, spec, on_updated=on_updated)
    if dragger.start():
        _ACTIVE_FF_DRAGGER = dragger
        return True
    return False
