# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   FreeCAD-modern Tensile Workbench - Smart Magnetic Snapping Engine     *
# ***************************************************************************
"""Pure, GUI-independent SolidWorks-style magnetic snapping engine for tent rigging design.

Mirrors the tiered sticky-hysteresis architecture of Sketcher's `MagneticSnapEngine`,
adapted for real-world Freeform stretch tent & tensile membrane engineering:
  - Tier 1 (Exact Target Points): Tent origin/center (0, 0), Site Anchor Points (walls/bollards),
    Shared Peer Ground Anchors, Midpoints between peer poles, Equal-Bay-Spacing continuations,
    and Mirror Symmetry positions across tent centerlines.
  - Tier 2 (Dynamic Inference Guidelines): Horizontal & Vertical alignment guides to tent
    centerlines (X=0, Y=0), peer internal poles, mirror axes, outer perimeter pole stations,
    uniform perimeter peg lines, and 90-degree perpendicular guy-line rays from outer poles.
  - Tier 3 (Engineering Clearance Rings): 5.0 m safe pole-to-pole spacing circle snap
    (including exact Circle ∩ H/V Guide intersection when one axis is already locked!).
  - Tier 4 (Metric Drafting Grid): Configurable 0.25 / 0.50 / 1.00 m grid fallback on unlocked axes.
  - Vertical Height Snap: Match peer pole heights (with 3D elevation guide), eave height,
    ground touchdown (0.20 m), or 0.25 m Freeform modular 6005-T6 aluminum pole increments.
  - Outer Pole Rake Snap: Standard rigging rake angles (0°, 10°, 12° Freeform std, 15°, 20°).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, List, Optional, Tuple


@dataclass
class TentSnapConfig:
    """User-configurable smart snapping options shared by 2D Plan Canvas & 3D Rig Dragger."""

    enabled: bool = True
    snap_alignment: bool = True
    snap_symmetry: bool = True
    snap_clearance: bool = True
    snap_anchors: bool = True
    snap_height: bool = True
    snap_grid: bool = True
    grid_step_m: float = 0.50
    safe_pole_spacing_m: float = 5.0
    capture_radius_m: float = 0.38


@dataclass
class TentSnapGuide:
    """2D dashed inference guideline connecting a reference anchor to the snapped position."""

    p0_m: Tuple[float, float]
    p1_m: Tuple[float, float]
    kind: str  # centerline, align, midpoint, equal_step, symmetry, clearance, perp_guy
    label: str = ""


@dataclass
class TentSnapCircle:
    """2D/3D reference circle drawn when snapping onto a clearance ring or shared anchor."""

    center_m: Tuple[float, float]
    radius_m: float
    kind: str  # clearance_5m, shared_anchor


@dataclass
class TentSnapResult:
    """Deterministic output of a single XY, height, patch, or rake smart-snap query."""

    kind: str = "none"
    pos_xy: Tuple[float, float] = (0.0, 0.0)
    snapped_x: bool = False
    snapped_y: bool = False
    height_m: Optional[float] = None
    rake_deg: Optional[float] = None
    badge: str = ""
    target_id: str = ""
    marker_style: str = "none"  # none, point, midpoint, diamond, ring, clearance, symmetry, grid
    guides: List[TentSnapGuide] = field(default_factory=list)
    guides_3d: List[Tuple[Tuple[float, float, float], Tuple[float, float, float], str, str]] = field(
        default_factory=list
    )
    circles: List[TentSnapCircle] = field(default_factory=list)

    @property
    def has_snap(self) -> bool:
        return self.kind != "none"


@dataclass
class TentStickySnapState:
    """Sticky hysteresis memory across mouse-move frames to prevent snap-boundary jitter."""

    locked_kind: str = "none"
    locked_target_id: str = ""
    locked_pos: Tuple[float, float] = (0.0, 0.0)

    locked_x: bool = False
    x_val: float = 0.0
    x_anchor: Tuple[float, float] = (0.0, 0.0)
    x_kind: str = ""
    x_label: str = ""

    locked_y: bool = False
    y_val: float = 0.0
    y_anchor: Tuple[float, float] = (0.0, 0.0)
    y_kind: str = ""
    y_label: str = ""

    locked_h: bool = False
    h_val: float = 0.0
    h_kind: str = ""
    h_label: str = ""
    h_peer_top_3d: Optional[Tuple[float, float, float]] = None

    def reset(self) -> None:
        self.locked_kind = "none"
        self.locked_target_id = ""
        self.locked_pos = (0.0, 0.0)
        self.locked_x = False
        self.x_val = 0.0
        self.x_anchor = (0.0, 0.0)
        self.x_kind = ""
        self.x_label = ""
        self.locked_y = False
        self.y_val = 0.0
        self.y_anchor = (0.0, 0.0)
        self.y_kind = ""
        self.y_label = ""
        self.locked_h = False
        self.h_val = 0.0
        self.h_kind = ""
        self.h_label = ""
        self.h_peer_top_3d = None


_HYSTERESIS_RELEASE_RATIO = 1.55
_STANDARD_RAKE_ANGLES_DEG = (0.0, 10.0, 12.0, 15.0, 20.0)


def _clamp_internal_xy(config: Any, x_m: float, y_m: float) -> Tuple[float, float]:
    w = float(getattr(config, "width_m", 15.0))
    l = float(getattr(config, "length_m", 15.0))
    if getattr(config, "shape", "") == "octa":
        r_lim = 0.44 * w
        r = math.hypot(x_m, y_m)
        if r > r_lim and r > 1.0e-6:
            return x_m * (r_lim / r), y_m * (r_lim / r)
        return x_m, y_m
    return (
        max(-0.45 * w, min(0.45 * w, x_m)),
        max(-0.45 * l, min(0.45 * l, y_m)),
    )


def _inside_tent_interior(config: Any, x_m: float, y_m: float) -> bool:
    w = float(getattr(config, "width_m", 15.0))
    l = float(getattr(config, "length_m", 15.0))
    if getattr(config, "shape", "") == "octa":
        return math.hypot(x_m, y_m) <= 0.45 * w + 1.0e-6
    return abs(x_m) <= 0.45 * w + 1.0e-6 and abs(y_m) <= 0.45 * l + 1.0e-6


def _extract_peer_poles(config: Any, exclude_id: str) -> List[Tuple[str, float, float, float, str]]:
    """Return list of `(pole_id, x_m, y_m, height_m, role)` for internal poles excluding `exclude_id`."""
    out: List[Tuple[str, float, float, float, str]] = []
    for p in (getattr(config, "poles", None) or []):
        pid = str(getattr(p, "pole_id", ""))
        if pid == exclude_id:
            continue
        out.append((pid, float(p.x_m), float(p.y_m), float(p.height_m), str(getattr(p, "role", "king"))))
    return out


def _extract_outer_stations(res: Any, exclude_id: str = "") -> List[Tuple[str, float, float, float, Tuple[float, float]]]:
    """Return `(station_id, x_m, y_m, height_m, normal_xy)` for active outer side poles."""
    out: List[Tuple[str, float, float, float, Tuple[float, float]]] = []
    if res is None or getattr(res, "mesh", None) is None:
        return out
    params = getattr(res.mesh, "params", None) or {}
    for sd in (params.get("side_poles") or []):
        st_id = str(sd.get("station_id") or sd.get("pole_id") or "")
        if not st_id or st_id == exclude_id:
            continue
        nrm = sd.get("normal_xy") or (0.0, 0.0)
        out.append(
            (
                st_id,
                float(sd.get("x_m", 0.0)),
                float(sd.get("y_m", 0.0)),
                float(sd.get("height_m", 2.4)),
                (float(nrm[0]), float(nrm[1])),
            )
        )
    return out


def compute_tent_xy_snap(
    input_xy: Tuple[float, float],
    drag_kind: str,
    config: Any,
    res: Any = None,
    *,
    exclude_id: str = "",
    snap_cfg: Optional[TentSnapConfig] = None,
    sticky: Optional[TentStickySnapState] = None,
    capture_radius_m: Optional[float] = None,
    bypass: bool = False,
) -> TentSnapResult:
    """Compute SolidWorks-style magnetic XY smart snap for poles, soldiers, add-pole mode, or ground anchors.

    Parameters
    ----------
    input_xy : (x_m, y_m)
        Raw cursor coordinates in tent world meters.
    drag_kind : str
        One of ``"center_pole"``, ``"add_pole"``, ``"soldier_pole"``, ``"ground_anchor"``.
    config : StretchTentConfig
        Active stretch tent configuration.
    res : StretchFormFindingResult | None
        Most recent solved result (provides outer stations, anchor checks, patches).
    exclude_id : str
        Pole ID or anchor override_key being dragged so it does not snap to itself.
    snap_cfg : TentSnapConfig | None
        Snap feature toggles & grid step.
    sticky : TentStickySnapState | None
        Optional sticky hysteresis state across frames.
    capture_radius_m : float | None
        Override magnetic capture radius in meters (e.g. derived from 12 px canvas screen tolerance).
    bypass : bool
        When True (e.g. user holds Alt), returns raw position with zero snapping.
    """
    ix, iy = float(input_xy[0]), float(input_xy[1])
    cfg = snap_cfg or TentSnapConfig()
    if bypass or (not cfg.enabled) or config is None:
        if sticky is not None:
            sticky.reset()
        return TentSnapResult(kind="none", pos_xy=(ix, iy))

    span_ref = max(float(getattr(config, "width_m", 15.0)), float(getattr(config, "length_m", 15.0)))
    base_cap = (
        float(capture_radius_m)
        if capture_radius_m is not None
        else max(0.24, min(0.58, cfg.capture_radius_m * (span_ref / 15.0) ** 0.45))
    )
    pt_cap = base_cap * 1.18
    pt_rel = pt_cap * _HYSTERESIS_RELEASE_RATIO
    axis_cap = base_cap * 0.86
    axis_rel = axis_cap * _HYSTERESIS_RELEASE_RATIO
    ring_cap = base_cap * 0.78

    is_internal = drag_kind in ("center_pole", "add_pole", "soldier_pole")
    is_anchor = drag_kind == "ground_anchor"
    peers = _extract_peer_poles(config, exclude_id)
    outers = _extract_outer_stations(res, exclude_id=exclude_id)
    w_half = 0.5 * float(getattr(config, "width_m", 15.0))
    l_half = 0.5 * float(getattr(config, "length_m", 15.0))

    # ------------------------------------------------------------------
    # TIER 1: Exact Target Points (Site Anchors, Shared Pegs, Origin,
    #         Midpoints, Equal-Bay Continuation, Exact Mirror Symmetry)
    # ------------------------------------------------------------------
    point_candidates: List[
        Tuple[float, int, str, str, Tuple[float, float], str, str, List[TentSnapGuide], List[TentSnapCircle]]
    ] = []

    if is_anchor and cfg.snap_anchors:
        anc_cap = max(0.45, pt_cap)
        for pt in (getattr(config, "site_anchor_points", None) or []):
            px, py = float(pt.get("x_m", 0.0)), float(pt.get("y_m", 0.0))
            sid = str(pt.get("id", "SiteAnchor"))
            d = math.hypot(px - ix, py - iy)
            is_locked = (
                sticky is not None
                and sticky.locked_kind == "site_anchor"
                and sticky.locked_target_id == sid
            )
            thresh = anc_cap * _HYSTERESIS_RELEASE_RATIO if is_locked else anc_cap
            if d <= thresh:
                point_candidates.append(
                    (
                        d,
                        0,
                        "site_anchor",
                        sid,
                        (px, py),
                        f"SITE: {sid}",
                        "diamond",
                        [],
                        [TentSnapCircle((px, py), 0.48, "shared_anchor")],
                    )
                )
        if res is not None:
            for ac in (getattr(res, "anchor_checks", None) or []):
                okey = str(getattr(ac, "override_key", "") or "")
                if not okey or okey == exclude_id or getattr(ac, "anchor_kind", "") == "ground_tie":
                    continue
                px, py = float(ac.ground_xyz_m[0]), float(ac.ground_xyz_m[1])
                aid = str(getattr(ac, "anchor_id", okey))
                d = math.hypot(px - ix, py - iy)
                is_locked = (
                    sticky is not None
                    and sticky.locked_kind == "shared_anchor"
                    and sticky.locked_target_id == aid
                )
                thresh = anc_cap * _HYSTERESIS_RELEASE_RATIO if is_locked else anc_cap
                if d <= thresh:
                    point_candidates.append(
                        (
                            d,
                            1,
                            "shared_anchor",
                            aid,
                            (px, py),
                            f"SHARED: {aid}",
                            "ring",
                            [],
                            [TentSnapCircle((px, py), 0.48, "shared_anchor")],
                        )
                    )

    if is_internal:
        # 1a. Tent Center Origin (0, 0)
        if cfg.snap_alignment:
            d0 = math.hypot(ix, iy)
            is_locked = sticky is not None and sticky.locked_kind == "origin"
            if d0 <= (pt_rel if is_locked else pt_cap):
                point_candidates.append(
                    (
                        d0,
                        0,
                        "origin",
                        "ORIGIN",
                        (0.0, 0.0),
                        "CENTER (0,0)",
                        "point",
                        [
                            TentSnapGuide((-w_half, 0.0), (w_half, 0.0), "centerline"),
                            TentSnapGuide((0.0, -l_half), (0.0, l_half), "centerline"),
                        ],
                        [],
                    )
                )

        # 1b. Midpoints & Equal-Bay-Spacing Continuations between peer internal poles
        if cfg.snap_symmetry and len(peers) >= 2:
            # Restrict pair search to 12 nearest peers for sub-millisecond performance on mega-tents
            near_peers = sorted(peers, key=lambda p: math.hypot(p[1] - ix, p[2] - iy))[:12]
            for i_p in range(len(near_peers)):
                id_a, ax, ay, _, _ = near_peers[i_p]
                for j_p in range(i_p + 1, len(near_peers)):
                    id_b, bx, by, _, _ = near_peers[j_p]
                    seg_d = math.hypot(bx - ax, by - ay)
                    if seg_d < 1.0 or seg_d > 16.0:
                        continue
                    # Midpoint (p_a + p_b) / 2
                    mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
                    dm = math.hypot(mx - ix, my - iy)
                    tid_m = f"MID:{id_a}-{id_b}"
                    is_lk = (
                        sticky is not None
                        and sticky.locked_kind == "midpoint"
                        and sticky.locked_target_id == tid_m
                    )
                    if dm <= (pt_rel if is_lk else pt_cap) and _inside_tent_interior(config, mx, my):
                        point_candidates.append(
                            (
                                dm,
                                1,
                                "midpoint",
                                tid_m,
                                (mx, my),
                                f"MID {id_a}-{id_b}",
                                "midpoint",
                                [TentSnapGuide((ax, ay), (bx, by), "midpoint", f"{0.5 * seg_d:.2f}m")],
                                [],
                            )
                        )
                    # Equal-Bay Continuation: p_b + (p_b - p_a) and p_a + (p_a - p_b)
                    for (src_id, sx, sy), (piv_id, px, py) in (
                        ((id_a, ax, ay), (id_b, bx, by)),
                        ((id_b, bx, by), (id_a, ax, ay)),
                    ):
                        ex, ey = 2.0 * px - sx, 2.0 * py - sy
                        if not _inside_tent_interior(config, ex, ey):
                            continue
                        de = math.hypot(ex - ix, ey - iy)
                        tid_e = f"EQ:{src_id}-{piv_id}"
                        is_lke = (
                            sticky is not None
                            and sticky.locked_kind == "equal_step"
                            and sticky.locked_target_id == tid_e
                        )
                        if de <= (pt_rel if is_lke else pt_cap * 0.92):
                            point_candidates.append(
                                (
                                    de,
                                    2,
                                    "equal_step",
                                    tid_e,
                                    (ex, ey),
                                    f"EQ {seg_d:.1f}m ({piv_id})",
                                    "diamond",
                                    [
                                        TentSnapGuide((sx, sy), (px, py), "equal_step", f"{seg_d:.1f}m"),
                                        TentSnapGuide((px, py), (ex, ey), "equal_step", f"{seg_d:.1f}m"),
                                    ],
                                    [],
                                )
                            )

        # 1c. Exact Mirror Symmetry across tent centerlines (-x, y), (x, -y), (-x, -y)
        if cfg.snap_symmetry and peers:
            for pid, px, py, _, _ in peers:
                mirror_opts = []
                if abs(px) > 0.4:
                    mirror_opts.append((f"MX:{pid}", (-px, py), f"MIRROR X ({pid})", (0.0, py)))
                if abs(py) > 0.4:
                    mirror_opts.append((f"MY:{pid}", (px, -py), f"MIRROR Y ({pid})", (px, 0.0)))
                if abs(px) > 0.4 and abs(py) > 0.4:
                    mirror_opts.append((f"MXY:{pid}", (-px, -py), f"MIRROR XY ({pid})", (0.0, 0.0)))
                for tid_s, (mx, my), lbl_s, cl_pt in mirror_opts:
                    # Skip if another peer pole already sits right on the mirror point
                    if any(math.hypot(op[1] - mx, op[2] - my) < 0.35 for op in peers):
                        continue
                    ds = math.hypot(mx - ix, my - iy)
                    is_lks = (
                        sticky is not None
                        and sticky.locked_kind == "symmetry"
                        and sticky.locked_target_id == tid_s
                    )
                    if ds <= (pt_rel if is_lks else pt_cap * 0.95) and _inside_tent_interior(config, mx, my):
                        guides_s = [TentSnapGuide((px, py), (mx, my), "symmetry")]
                        if tid_s.startswith("MX:"):
                            guides_s.append(TentSnapGuide((0.0, -l_half), (0.0, l_half), "centerline"))
                        elif tid_s.startswith("MY:"):
                            guides_s.append(TentSnapGuide((-w_half, 0.0), (w_half, 0.0), "centerline"))
                        else:
                            guides_s.append(TentSnapGuide(cl_pt, (mx, my), "centerline"))
                        point_candidates.append(
                            (
                                ds,
                                2,
                                "symmetry",
                                tid_s,
                                (mx, my),
                                lbl_s,
                                "symmetry",
                                guides_s,
                                [],
                            )
                        )

    if point_candidates:
        # Sort by distance + gentle priority tie-break (0.04 m per tier rank)
        point_candidates.sort(key=lambda c: c[0] + c[1] * 0.04)
        _, _, kind, tid, pos_t, badge, mstyle, guides, circles = point_candidates[0]
        if is_internal:
            pos_t = _clamp_internal_xy(config, pos_t[0], pos_t[1])
        if sticky is not None:
            sticky.reset()
            sticky.locked_kind = kind
            sticky.locked_target_id = tid
            sticky.locked_pos = pos_t
        return TentSnapResult(
            kind=kind,
            pos_xy=(round(pos_t[0], 3), round(pos_t[1], 3)),
            snapped_x=True,
            snapped_y=True,
            badge=badge,
            target_id=tid,
            marker_style=mstyle,
            guides=guides,
            circles=circles,
        )

    # ------------------------------------------------------------------
    # TIER 2: Dynamic H/V Inference Guidelines (+ Perpendicular Guy Ray)
    # ------------------------------------------------------------------
    best_x: Optional[Tuple[float, int, float, Tuple[float, float], str, str]] = None
    best_y: Optional[Tuple[float, int, float, Tuple[float, float], str, str]] = None

    if cfg.snap_alignment:
        x_cands: List[Tuple[int, float, Tuple[float, float], str, str]] = []
        y_cands: List[Tuple[int, float, Tuple[float, float], str, str]] = []

        # Centerlines (X=0, Y=0)
        x_cands.append((0, 0.0, (0.0, 0.0), "centerline", "CL-X"))
        y_cands.append((0, 0.0, (0.0, 0.0), "centerline", "CL-Y"))

        if is_internal:
            for pid, px, py, _, _ in peers:
                x_cands.append((1, px, (px, py), "align", f"ALIGN {pid}"))
                y_cands.append((1, py, (px, py), "align", f"ALIGN {pid}"))
                if cfg.snap_symmetry:
                    if abs(px) > 0.4:
                        x_cands.append((2, -px, (px, py), "symmetry", f"SYM-X {pid}"))
                    if abs(py) > 0.4:
                        y_cands.append((2, -py, (px, py), "symmetry", f"SYM-Y {pid}"))
            for st_id, ox, oy, _, _ in outers:
                x_cands.append((3, ox, (ox, oy), "align", f"OUTER {st_id}"))
                y_cands.append((3, oy, (ox, oy), "align", f"OUTER {st_id}"))
        elif is_anchor and res is not None:
            for ac in (getattr(res, "anchor_checks", None) or []):
                okey = str(getattr(ac, "override_key", "") or "")
                if not okey or okey == exclude_id or getattr(ac, "anchor_kind", "") == "ground_tie":
                    continue
                gx, gy = float(ac.ground_xyz_m[0]), float(ac.ground_xyz_m[1])
                aid = str(getattr(ac, "anchor_id", okey))
                x_cands.append((1, gx, (gx, gy), "align", f"PEG-X {aid}"))
                y_cands.append((1, gy, (gx, gy), "align", f"PEG-Y {aid}"))

        for prio, xval, anchor, gkind, lbl in x_cands:
            dx = abs(ix - xval)
            is_lkx = sticky is not None and sticky.locked_x and abs(sticky.x_val - xval) < 1.0e-4
            if dx <= (axis_rel if is_lkx else axis_cap):
                score = dx + prio * 0.025 - (0.03 if is_lkx else 0.0)
                if best_x is None or score < best_x[0]:
                    best_x = (score, prio, xval, anchor, gkind, lbl)

        for prio, yval, anchor, gkind, lbl in y_cands:
            dy = abs(iy - yval)
            is_lky = sticky is not None and sticky.locked_y and abs(sticky.y_val - yval) < 1.0e-4
            if dy <= (axis_rel if is_lky else axis_cap):
                score = dy + prio * 0.025 - (0.03 if is_lky else 0.0)
                if best_y is None or score < best_y[0]:
                    best_y = (score, prio, yval, anchor, gkind, lbl)

    sx = best_x[2] if best_x is not None else ix
    sy = best_y[2] if best_y is not None else iy
    snapped_x = best_x is not None
    snapped_y = best_y is not None

    guides: List[TentSnapGuide] = []
    circles: List[TentSnapCircle] = []
    badges: List[str] = []
    result_kind = "none"
    marker_style = "none"

    # Special Tier 2b for ground anchors: 90° Perpendicular Guy Ray from pole top along outward normal!
    if is_anchor and cfg.snap_anchors and res is not None:
        self_ac = next(
            (ac for ac in (getattr(res, "anchor_checks", None) or []) if str(getattr(ac, "override_key", "")) == exclude_id),
            None,
        )
        if self_ac is not None:
            top_x, top_y = float(self_ac.top_xyz_m[0]), float(self_ac.top_xyz_m[1])
            # Determine canonical outward ray direction from matching outer station or top->default anchor
            ray_u = None
            st_self = str(getattr(self_ac, "station_id", "") or "")
            for st_id, _ox, _oy, _oh, nrm in outers:
                if st_id == st_self and math.hypot(nrm[0], nrm[1]) > 1.0e-4:
                    nm = math.hypot(nrm[0], nrm[1])
                    ray_u = (nrm[0] / nm, nrm[1] / nm)
                    break
            if ray_u is None:
                rx, ry = float(self_ac.ground_xyz_m[0]) - top_x, float(self_ac.ground_xyz_m[1]) - top_y
                rm = math.hypot(rx, ry)
                if rm > 0.2:
                    ray_u = (rx / rm, ry / rm)
            if ray_u is not None:
                ux, uy = ray_u
                vx, vy = ix - top_x, iy - top_y
                t_proj = vx * ux + vy * uy
                perp_dist = abs(vx * (-uy) + vy * ux)
                if t_proj >= 0.6 and perp_dist <= axis_cap * 1.05:
                    # Intersect ray with locked X or Y line if one is nearly orthogonal, else project directly!
                    px_r = top_x + t_proj * ux
                    py_r = top_y + t_proj * uy
                    if snapped_x and abs(ux) > 0.25:
                        t_int = (sx - top_x) / ux
                        if t_int >= 0.6 and math.hypot(sx - ix, (top_y + t_int * uy) - iy) <= pt_cap * 1.4:
                            px_r, py_r = sx, top_y + t_int * uy
                    elif snapped_y and abs(uy) > 0.25:
                        t_int = (sy - top_y) / uy
                        if t_int >= 0.6 and math.hypot((top_x + t_int * ux) - ix, sy - iy) <= pt_cap * 1.4:
                            px_r, py_r = top_x + t_int * ux, sy
                    sx, sy = px_r, py_r
                    snapped_x = True
                    snapped_y = True
                    ray_len = math.hypot(sx - top_x, sy - top_y)
                    guides.append(TentSnapGuide((top_x, top_y), (sx, sy), "perp_guy", f"90° {ray_len:.2f}m"))
                    badges.append(f"PERP 90° ({ray_len:.1f}m)")
                    result_kind = "perp_guy"
                    marker_style = "diamond"

    # ------------------------------------------------------------------
    # TIER 3: 5.0 m Safe Pole-to-Pole Clearance Ring Snap (center poles)
    #         Supports exact Circle ∩ H/V Guide intersection!
    # ------------------------------------------------------------------
    if is_internal and drag_kind != "soldier_pole" and cfg.snap_clearance and peers and not (snapped_x and snapped_y):
        r_safe = max(2.0, float(cfg.safe_pole_spacing_m))
        best_ring = None
        for pid, px, py, _, _ in peers:
            d_c = math.hypot(ix - px, iy - py)
            if abs(d_c - r_safe) <= ring_cap and d_c > 0.5:
                cand_xy = None
                if snapped_x and not snapped_y:
                    # Exact intersection of vertical guide X=sx with 5.0m circle around (px, py)
                    rem = r_safe * r_safe - (sx - px) ** 2
                    if rem >= 0.0:
                        sq = math.sqrt(rem)
                        y1, y2 = py + sq, py - sq
                        cy = y1 if abs(y1 - iy) <= abs(y2 - iy) else y2
                        if abs(cy - iy) <= ring_cap * 1.4:
                            cand_xy = (sx, cy)
                elif snapped_y and not snapped_x:
                    # Exact intersection of horizontal guide Y=sy with 5.0m circle around (px, py)
                    rem = r_safe * r_safe - (sy - py) ** 2
                    if rem >= 0.0:
                        sq = math.sqrt(rem)
                        x1, x2 = px + sq, px - sq
                        cx = x1 if abs(x1 - ix) <= abs(x2 - ix) else x2
                        if abs(cx - ix) <= ring_cap * 1.4:
                            cand_xy = (cx, sy)
                if cand_xy is None:
                    ux_c, uy_c = (ix - px) / d_c, (iy - py) / d_c
                    cand_xy = (px + ux_c * r_safe, py + uy_c * r_safe)
                if _inside_tent_interior(config, cand_xy[0], cand_xy[1]):
                    err = math.hypot(cand_xy[0] - ix, cand_xy[1] - iy)
                    if best_ring is None or err < best_ring[0]:
                        best_ring = (err, pid, (px, py), cand_xy)

        if best_ring is not None:
            _, pid_r, ctr_r, (rx_s, ry_s) = best_ring
            sx, sy = rx_s, ry_s
            snapped_x = True
            snapped_y = True
            circles.append(TentSnapCircle(ctr_r, r_safe, "clearance_5m"))
            guides.append(TentSnapGuide(ctr_r, (sx, sy), "clearance", f"{r_safe:.1f}m SAFE"))
            badges.append(f"{r_safe:.1f}m SAFE ({pid_r})")
            result_kind = "clearance"
            marker_style = "clearance"

    # Append H/V alignment guides from Tier 2
    if best_x is not None:
        _, _, xval, anc_x, gkind_x, lbl_x = best_x
        if gkind_x == "centerline":
            guides.append(TentSnapGuide((0.0, -l_half), (0.0, l_half), "centerline"))
        elif gkind_x == "symmetry":
            guides.append(TentSnapGuide((0.0, -l_half), (0.0, l_half), "centerline"))
            guides.append(TentSnapGuide(anc_x, (xval, sy), "symmetry"))
        else:
            guides.append(TentSnapGuide(anc_x, (xval, sy), "align", f"{abs(sy - anc_x[1]):.1f}m" if abs(sy - anc_x[1]) > 0.8 else ""))
        badges.append(lbl_x)
        if result_kind == "none":
            result_kind = "alignment"
            marker_style = "diamond" if best_y is not None else "point"

    if best_y is not None:
        _, _, yval, anc_y, gkind_y, lbl_y = best_y
        if gkind_y == "centerline":
            guides.append(TentSnapGuide((-w_half, 0.0), (w_half, 0.0), "centerline"))
        elif gkind_y == "symmetry":
            guides.append(TentSnapGuide((-w_half, 0.0), (w_half, 0.0), "centerline"))
            guides.append(TentSnapGuide(anc_y, (sx, yval), "symmetry"))
        else:
            guides.append(TentSnapGuide(anc_y, (sx, yval), "align", f"{abs(sx - anc_y[0]):.1f}m" if abs(sx - anc_y[0]) > 0.8 else ""))
        badges.append(lbl_y)
        if result_kind == "none":
            result_kind = "alignment"
            marker_style = "point"

    # ------------------------------------------------------------------
    # TIER 4: Metric Grid Fallback on any remaining unlocked axis
    # ------------------------------------------------------------------
    step = float(cfg.grid_step_m)
    if cfg.snap_grid and step > 1.0e-3:
        grid_applied = False
        if not snapped_x:
            gx = round(sx / step) * step
            if abs(gx - sx) <= max(0.5 * step, axis_cap):
                sx = gx
                snapped_x = True
                grid_applied = True
        if not snapped_y:
            gy = round(sy / step) * step
            if abs(gy - sy) <= max(0.5 * step, axis_cap):
                sy = gy
                snapped_y = True
                grid_applied = True
        if grid_applied and result_kind == "none":
            result_kind = "grid"
            marker_style = "grid"
            badges.append(f"GRID {step:.2g}m")

    if is_internal:
        sx, sy = _clamp_internal_xy(config, sx, sy)

    # Update sticky state for H/V hysteresis on next frame
    if sticky is not None:
        sticky.locked_kind = "none"
        sticky.locked_target_id = ""
        if best_x is not None:
            sticky.locked_x = True
            sticky.x_val = best_x[2]
            sticky.x_anchor = best_x[3]
            sticky.x_kind = best_x[4]
            sticky.x_label = best_x[5]
        else:
            sticky.locked_x = False
        if best_y is not None:
            sticky.locked_y = True
            sticky.y_val = best_y[2]
            sticky.y_anchor = best_y[3]
            sticky.y_kind = best_y[4]
            sticky.y_label = best_y[5]
        else:
            sticky.locked_y = False

    return TentSnapResult(
        kind=result_kind,
        pos_xy=(round(sx, 3), round(sy, 3)),
        snapped_x=snapped_x,
        snapped_y=snapped_y,
        badge=" + ".join(badges[:2]),
        marker_style=marker_style,
        guides=guides,
        circles=circles,
    )


def compute_tent_patch_alignment_snap(
    station_id: str,
    patch_xy: Tuple[float, float],
    patch_label: str,
    config: Any,
    res: Any = None,
    *,
    snap_cfg: Optional[TentSnapConfig] = None,
) -> TentSnapResult:
    """Annotate a 500 mm perimeter patch snap with any aligned peer internal/outer poles or centerline."""
    px, py = float(patch_xy[0]), float(patch_xy[1])
    cfg = snap_cfg or TentSnapConfig()
    guides: List[TentSnapGuide] = []
    tags: List[str] = [patch_label or "500mm PATCH"]
    tol = 0.28

    if cfg.enabled and cfg.snap_alignment and config is not None:
        if abs(px) <= tol:
            guides.append(TentSnapGuide((0.0, 0.0), (px, py), "centerline"))
            tags.append("CL-X")
        elif abs(py) <= tol:
            guides.append(TentSnapGuide((0.0, 0.0), (px, py), "centerline"))
            tags.append("CL-Y")

        for pid, ux, uy, _, _ in _extract_peer_poles(config, exclude_id=""):
            if abs(ux - px) <= tol:
                guides.append(TentSnapGuide((ux, uy), (px, py), "align"))
                tags.append(f"ALIGN {pid}")
                break
            if abs(uy - py) <= tol:
                guides.append(TentSnapGuide((ux, uy), (px, py), "align"))
                tags.append(f"ALIGN {pid}")
                break

        for st_id, ox, oy, _, _ in _extract_outer_stations(res, exclude_id=station_id):
            if math.hypot(ox - px, oy - py) < 2.0:
                continue
            if abs(ox - px) <= tol or abs(oy - py) <= tol:
                guides.append(TentSnapGuide((ox, oy), (px, py), "symmetry"))
                tags.append(f"OPP {st_id}")
                break

    return TentSnapResult(
        kind="patch",
        pos_xy=(round(px, 3), round(py, 3)),
        snapped_x=True,
        snapped_y=True,
        badge=" | ".join(tags[:2]),
        target_id=patch_label,
        marker_style="diamond" if len(tags) > 1 else "point",
        guides=guides,
    )


def compute_tent_height_snap(
    raw_height_m: float,
    drag_kind: str,
    target_id: str,
    pole_top_xy: Tuple[float, float],
    pole_base_z_m: float,
    config: Any,
    res: Any = None,
    *,
    snap_cfg: Optional[TentSnapConfig] = None,
    sticky: Optional[TentStickySnapState] = None,
    bypass: bool = False,
) -> TentSnapResult:
    """Smart vertical height snapping: peer pole elevation match, eave height, touchdown, & 0.25 m modular steps."""
    h_raw = float(raw_height_m)
    cfg = snap_cfg or TentSnapConfig()
    if bypass or (not cfg.enabled) or (not cfg.snap_height) or config is None:
        if sticky is not None:
            sticky.locked_h = False
        return TentSnapResult(kind="none", pos_xy=pole_top_xy, height_m=round(h_raw, 2))

    match_cap = 0.12
    match_rel = match_cap * _HYSTERESIS_RELEASE_RATIO
    mod_step = 0.25
    mod_cap = 0.075

    # Tier 1: Match Peer Pole Height (same role first, then any pole)
    cands: List[Tuple[float, int, float, str, str, Optional[Tuple[float, float, float]]]] = []

    is_outer = "outer" in drag_kind
    eave_h = float(getattr(config, "eave_height_m", 2.4))
    if is_outer:
        # Eave height match
        d_e = abs(h_raw - eave_h)
        is_lke = sticky is not None and sticky.locked_h and sticky.h_kind == "height_eave"
        if d_e <= (match_rel if is_lke else match_cap):
            cands.append((d_e, 0, eave_h, "height_eave", f"EAVE ({eave_h:.2f}m)", None))
        # Ground touchdown
        d_td = abs(h_raw - 0.20)
        if d_td <= match_cap:
            cands.append((d_td, 1, 0.20, "height_touchdown", "TOUCHDOWN (0.20m)", None))

    # Peer internal poles
    for pid, px, py, ph, _role in _extract_peer_poles(config, exclude_id=target_id):
        dh = abs(h_raw - ph)
        is_lk = (
            sticky is not None
            and sticky.locked_h
            and sticky.h_kind == "height_match"
            and sticky.h_label == f"MATCH {pid} ({ph:.2f}m)"
        )
        if dh <= (match_rel if is_lk else match_cap):
            prio = 1 if is_outer else 0
            cands.append((dh, prio, ph, "height_match", f"MATCH {pid} ({ph:.2f}m)", (px, py, pole_base_z_m + ph)))

    # Peer outer poles (when dragging an outer pole)
    if is_outer:
        for st_id, ox, oy, oh, _nrm in _extract_outer_stations(res, exclude_id=target_id):
            dh = abs(h_raw - oh)
            is_lk = (
                sticky is not None
                and sticky.locked_h
                and sticky.h_kind == "height_match"
                and sticky.h_label == f"MATCH {st_id} ({oh:.2f}m)"
            )
            if dh <= (match_rel if is_lk else match_cap):
                cands.append((dh, 0, oh, "height_match", f"MATCH {st_id} ({oh:.2f}m)", (ox, oy, pole_base_z_m + oh)))

    if cands:
        cands.sort(key=lambda c: c[0] + c[1] * 0.02)
        _, _, h_val, h_kind, h_lbl, peer_top = cands[0]
        guides_3d = []
        guides_2d = []
        if peer_top is not None:
            cur_top = (float(pole_top_xy[0]), float(pole_top_xy[1]), float(pole_base_z_m + h_val))
            guides_3d.append((peer_top, cur_top, "height_match", h_lbl))
            guides_2d.append(TentSnapGuide((peer_top[0], peer_top[1]), pole_top_xy, "align", h_lbl))
        if sticky is not None:
            sticky.locked_h = True
            sticky.h_val = h_val
            sticky.h_kind = h_kind
            sticky.h_label = h_lbl
            sticky.h_peer_top_3d = peer_top
        return TentSnapResult(
            kind=h_kind,
            pos_xy=pole_top_xy,
            height_m=round(h_val, 2),
            badge=h_lbl,
            marker_style="point",
            guides=guides_2d,
            guides_3d=guides_3d,
        )

    # Tier 2: Standard Freeform 6005-T6 Modular 0.25 m Pole Steps
    h_mod = round(h_raw / mod_step) * mod_step
    if abs(h_raw - h_mod) <= mod_cap:
        if sticky is not None:
            sticky.locked_h = True
            sticky.h_val = h_mod
            sticky.h_kind = "height_modular"
            sticky.h_label = f"MOD {h_mod:.2f}m"
            sticky.h_peer_top_3d = None
        return TentSnapResult(
            kind="height_modular",
            pos_xy=pole_top_xy,
            height_m=round(h_mod, 2),
            badge=f"MOD {h_mod:.2f}m",
            marker_style="grid",
        )

    if sticky is not None:
        sticky.locked_h = False
    return TentSnapResult(kind="none", pos_xy=pole_top_xy, height_m=round(h_raw, 2))


def compute_tent_rake_snap(
    raw_tilt_deg: float,
    *,
    snap_cfg: Optional[TentSnapConfig] = None,
    bypass: bool = False,
) -> TentSnapResult:
    """Snap outer pole outward rake angle to standard Freeform rigging angles (0°, 10°, 12° STD, 15°, 20°)."""
    cfg = snap_cfg or TentSnapConfig()
    if bypass or (not cfg.enabled) or (not cfg.snap_anchors):
        return TentSnapResult(kind="none", rake_deg=round(float(raw_tilt_deg), 1))

    best_ang = None
    best_d = 1.6
    for ang in _STANDARD_RAKE_ANGLES_DEG:
        d = abs(float(raw_tilt_deg) - ang)
        if d <= best_d:
            best_d = d
            best_ang = ang

    if best_ang is not None:
        tag = f"RAKE {best_ang:.0f}° (STD)" if abs(best_ang - 12.0) < 0.1 else f"RAKE {best_ang:.0f}°"
        return TentSnapResult(kind="rake", rake_deg=best_ang, badge=tag, marker_style="point")
    return TentSnapResult(kind="none", rake_deg=round(float(raw_tilt_deg), 1))
