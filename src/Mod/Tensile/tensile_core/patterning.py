# SPDX-License-Identifier: LGPL-2.1-or-later

"""Roll-width-aware Geodesic/Planar/Radial seam slicing, shop detailing & 2D fabric roll nesting."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from .cad_builder import load_mesh_from_study
from .flattening import FlattenedStrip, flatten_strip_lscm_arap
from .materials import get_membrane_material
from .mesh_model import TensileMesh


@dataclass
class SeamAllowanceConfig:
    """Shop fabrication edge allowances and compensation settings."""

    weld_overlap_mm: float = 40.0  # HF weld / stitch seam overlap
    cable_pocket_mm: float = 100.0  # Folded perimeter cable pocket hem
    keder_allowance_mm: float = 50.0  # Rigid arch / clamp-plate / bale-ring edge
    notch_spacing_mm: float = 500.0  # Alignment V-notch match mark spacing
    notch_depth_mm: float = 12.0
    panel_gap_mm: float = 25.0  # Cutting spacing between nested panels on roll
    corner_patch_radius_mm: float = 380.0
    comp_warp_pct: Optional[float] = None  # None -> use fabric datasheet default
    comp_weft_pct: Optional[float] = None


@dataclass
class PatternNotch:
    """Alignment V-notch on a panel boundary (millimeters, panel local or nested roll coords)."""

    p_left: Tuple[float, float]
    p_tip: Tuple[float, float]
    p_right: Tuple[float, float]
    label: str = ""


@dataclass
class CuttingPanel:
    """Single flattened, compensated, shop-detailed 2D membrane cutting panel (mm)."""

    panel_id: str  # e.g. "P01"
    strip_index: int
    flattened: FlattenedStrip
    seam_outline_mm: List[Tuple[float, float]]  # Closed polygon (nominal compensated seam line)
    cut_outline_mm: List[Tuple[float, float]]  # Closed polygon (with weld/pocket/keder allowances)
    edge_roles: List[str]  # Per boundary segment: "seam", "cable", "rigid"
    notches_mm: List[PatternNotch] = field(default_factory=list)
    seam_match_labels: List[str] = field(default_factory=list)
    roll_offset_mm: Tuple[float, float] = (0.0, 0.0)  # Placed (x, y) on fabric roll
    net_area_m2: float = 0.0
    cut_area_m2: float = 0.0
    cut_width_mm: float = 0.0
    cut_length_mm: float = 0.0


@dataclass
class ReinforcementPatch:
    """Corner doubling reinforcement patch (mm)."""

    patch_id: str
    anchor_label: str
    outline_mm: List[Tuple[float, float]]
    roll_offset_mm: Tuple[float, float] = (0.0, 0.0)
    area_m2: float = 0.0


@dataclass
class PatterningResult:
    """Complete shop-ready cutting pattern suite + fabric roll nesting & waste metrics."""

    seam_mode: str
    material_id: str
    roll_width_m: float
    comp_warp_pct: float
    comp_weft_pct: float
    panels: List[CuttingPanel] = field(default_factory=list)
    corner_patches: List[ReinforcementPatch] = field(default_factory=list)
    seam_polylines_3d_m: List[List[Tuple[float, float, float]]] = field(default_factory=list)
    total_net_area_m2: float = 0.0
    total_cut_area_m2: float = 0.0
    total_roll_length_m: float = 0.0
    total_roll_area_m2: float = 0.0
    waste_pct: float = 0.0
    max_area_error_pct: float = 0.0
    max_edge_strain_pct: float = 0.0
    all_fit_roll_width: bool = True
    diagnostics: str = ""

    def summary_dict(self) -> Dict[str, object]:
        return {
            "seam_mode": self.seam_mode,
            "material_id": self.material_id,
            "panel_count": len(self.panels),
            "corner_patch_count": len(self.corner_patches),
            "roll_width_m": round(self.roll_width_m, 3),
            "comp_warp_pct": round(self.comp_warp_pct, 2),
            "comp_weft_pct": round(self.comp_weft_pct, 2),
            "total_net_area_m2": round(self.total_net_area_m2, 3),
            "total_cut_area_m2": round(self.total_cut_area_m2, 3),
            "total_roll_length_m": round(self.total_roll_length_m, 3),
            "waste_pct": round(self.waste_pct, 2),
            "max_area_error_pct": round(self.max_area_error_pct, 3),
            "max_edge_strain_pct": round(self.max_edge_strain_pct, 3),
            "all_fit_roll_width": self.all_fit_roll_width,
            "diagnostics": self.diagnostics,
        }


def _compute_harmonic_geodesic_field(mesh: TensileMesh) -> np.ndarray:
    """Compute a smooth intrinsic harmonic/geodesic scalar field across the 3D membrane.

    Solves the intrinsic Laplace-Beltrami equation L*s = 0 with Dirichlet conditions
    s = 0 on one extreme side of the canopy and s = 1 on the opposite side, yielding
    smooth minimal-banana semi-geodesic seam iso-contours across curved saddles & sails!
    """
    n_v = len(mesh.nodes)
    pts = mesh.nodes
    tris = mesh.triangles

    # Determine dominant cross-warp slicing axis via mean weft direction
    w_mean = np.mean(mesh.warp_dirs, axis=0) if mesh.warp_dirs is not None and len(mesh.warp_dirs) else np.array([1.0, 0.0, 0.0])
    wn = float(np.linalg.norm(w_mean))
    w_unit = w_mean / wn if wn > 1.0e-6 else np.array([1.0, 0.0, 0.0])
    # Cross-warp axis in XY plane
    slice_dir = np.array([-w_unit[1], w_unit[0], 0.0], dtype=np.float64)
    sn = float(np.linalg.norm(slice_dir))
    slice_dir = slice_dir / sn if sn > 1.0e-6 else np.array([0.0, 1.0, 0.0])

    proj = pts @ slice_dir
    p_min, p_max = float(np.min(proj)), float(np.max(proj))
    span = max(p_max - p_min, 1.0e-6)
    s_linear = (proj - p_min) / span

    # Identify extreme boundary vertices (bottom 8% and top 8% along cross-warp axis)
    b_edges = mesh.boundary_edges()
    b_nodes = sorted({int(i) for i in b_edges.ravel()}) if len(b_edges) else list(range(n_v))
    low_pins = [i for i in b_nodes if s_linear[i] <= 0.08]
    high_pins = [i for i in b_nodes if s_linear[i] >= 0.92]
    if not low_pins or not high_pins:
        return s_linear

    # Assemble positive cotangent/edge-length Laplace-Beltrami operator on the 3D surface
    rows: List[int] = []
    cols: List[int] = []
    vals: List[float] = []
    diag = np.zeros(n_v, dtype=np.float64)
    for t in tris:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        for u, v, o in ((a, b, c), (b, c, a), (c, a, b)):
            e1 = pts[u] - pts[o]
            e2 = pts[v] - pts[o]
            cross = float(np.linalg.norm(np.cross(e1, e2)))
            cot = float(np.dot(e1, e2)) / max(cross, 1.0e-8)
            w = max(0.05, min(20.0, 0.5 * cot))
            rows.extend([u, v])
            cols.extend([v, u])
            vals.extend([-w, -w])
            diag[u] += w
            diag[v] += w

    for i in range(n_v):
        rows.append(i)
        cols.append(i)
        vals.append(diag[i] if diag[i] > 1.0e-12 else 1.0)

    L = sparse.csc_matrix((vals, (rows, cols)), shape=(n_v, n_v))
    pinned = set(low_pins) | set(high_pins)
    free = [i for i in range(n_v) if i not in pinned]
    if not free:
        return s_linear

    s_val = np.zeros(n_v, dtype=np.float64)
    for i in low_pins:
        s_val[i] = 0.0
    for i in high_pins:
        s_val[i] = 1.0

    free_arr = np.asarray(free, dtype=np.int32)
    pin_arr = np.asarray(sorted(pinned), dtype=np.int32)
    rhs = -L[free_arr][:, pin_arr].dot(s_val[pin_arr])
    try:
        s_val[free_arr] = spsolve(L[free_arr][:, free_arr], rhs)
        # Blend 80% intrinsic harmonic + 20% linear projection to ensure strict monotonicity
        s_val = np.clip(0.82 * s_val + 0.18 * s_linear, 0.0, 1.0)
    except Exception:
        s_val = s_linear
    return s_val


def _slice_mesh_by_scalar_iso(
    nodes: np.ndarray,
    tris: np.ndarray,
    warp_dirs: np.ndarray,
    scalar: np.ndarray,
    iso_levels: List[float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, List[List[Tuple[float, float, float]]]]:
    """Slice a triangle mesh cleanly along scalar iso-contours `s = level`.

    Returns:
      (new_nodes, new_tris, new_warp, strip_ids, is_seam_vertex, seam_polylines_3d)
    Every triangle straddling an iso-level is split cleanly into 3 sub-triangles at
    exact interpolated edge crossings — zero jagged stair-stepping!
    """
    pts_list: List[np.ndarray] = [p.copy() for p in nodes]
    s_list: List[float] = [float(v) for v in scalar]
    seam_v_flags: List[bool] = [False] * len(nodes)

    cur_tris = [(int(t[0]), int(t[1]), int(t[2])) for t in tris]
    cur_warps = [w.copy() for w in warp_dirs]
    seam_polylines: List[List[Tuple[float, float, float]]] = []

    for lvl in iso_levels:
        edge_split_cache: Dict[Tuple[int, int], int] = {}
        next_tris: List[Tuple[int, int, int]] = []
        next_warps: List[np.ndarray] = []
        lvl_segments: List[Tuple[int, int]] = []

        def _interp_vertex(u: int, v: int) -> int:
            key = (u, v) if u < v else (v, u)
            if key in edge_split_cache:
                return edge_split_cache[key]
            su, sv = s_list[u], s_list[v]
            denom = sv - su
            t_param = (lvl - su) / denom if abs(denom) > 1.0e-12 else 0.5
            t_param = max(1.0e-4, min(1.0 - 1.0e-4, t_param))
            p_new = (1.0 - t_param) * pts_list[u] + t_param * pts_list[v]
            vid = len(pts_list)
            pts_list.append(p_new)
            s_list.append(lvl)
            seam_v_flags.append(True)
            edge_split_cache[key] = vid
            return vid

        eps = 1.0e-7
        for (a, b, c), wvec in zip(cur_tris, cur_warps):
            vals = (s_list[a] - lvl, s_list[b] - lvl, s_list[c] - lvl)
            pos = [k for k, v in enumerate(vals) if v > eps]
            neg = [k for k, v in enumerate(vals) if v < -eps]
            if not pos or not neg:
                # Mark any vertex right on the iso-level
                for vid, val in zip((a, b, c), vals):
                    if abs(val) <= eps:
                        seam_v_flags[vid] = True
                next_tris.append((a, b, c))
                next_warps.append(wvec)
                continue

            tri_v = (a, b, c)
            # Case: 1 vertex on one side, 2 on the other (or 1 on, 1 above, 1 below)
            if len(pos) == 1 and len(neg) == 1:
                # One vertex is already on the iso-level -> split into 2 triangles!
                zero_k = [k for k in range(3) if k not in pos and k not in neg][0]
                v_z = tri_v[zero_k]
                v_n1 = tri_v[(zero_k + 1) % 3]
                v_n2 = tri_v[(zero_k + 2) % 3]
                seam_v_flags[v_z] = True
                v_m = _interp_vertex(v_n1, v_n2)
                next_tris.append((v_z, v_n1, v_m))
                next_warps.append(wvec)
                next_tris.append((v_z, v_m, v_n2))
                next_warps.append(wvec)
                lvl_segments.append((v_z, v_m))
            else:
                # Strict 1-vs-2 split -> 3 triangles preserving CCW winding!
                solo_k = pos[0] if len(pos) == 1 else neg[0]
                v0 = tri_v[solo_k]
                v1 = tri_v[(solo_k + 1) % 3]
                v2 = tri_v[(solo_k + 2) % 3]
                m01 = _interp_vertex(v0, v1)
                m02 = _interp_vertex(v0, v2)
                next_tris.append((v0, m01, m02))
                next_warps.append(wvec)
                next_tris.append((m01, v1, v2))
                next_warps.append(wvec)
                next_tris.append((m01, v2, m02))
                next_warps.append(wvec)
                lvl_segments.append((m01, m02))

        cur_tris = next_tris
        cur_warps = next_warps

        # Chain segments into clean 3D seam polylines
        if lvl_segments:
            adj: Dict[int, List[int]] = {}
            for u, v in lvl_segments:
                adj.setdefault(u, []).append(v)
                adj.setdefault(v, []).append(u)
            visited_edges = set()
            starts = [v for v, nbrs in adj.items() if len(nbrs) == 1] or list(adj.keys())
            for st in starts:
                for nxt in adj.get(st, []):
                    ek = (st, nxt) if st < nxt else (nxt, st)
                    if ek in visited_edges:
                        continue
                    chain = [st, nxt]
                    visited_edges.add(ek)
                    curr = nxt
                    while True:
                        found_next = None
                        for cand in adj.get(curr, []):
                            ek2 = (curr, cand) if curr < cand else (cand, curr)
                            if ek2 not in visited_edges:
                                visited_edges.add(ek2)
                                found_next = cand
                                break
                        if found_next is None:
                            break
                        chain.append(found_next)
                        curr = found_next
                    seam_polylines.append([tuple(float(x) for x in pts_list[i]) for i in chain])

    new_nodes = np.asarray(pts_list, dtype=np.float64)
    new_tris = np.asarray(cur_tris, dtype=np.int32)
    new_warps = np.asarray(cur_warps, dtype=np.float64)
    s_arr = np.asarray(s_list, dtype=np.float64)

    # Assign each triangle to its strip bin by centroid scalar value
    tri_s = np.mean(s_arr[new_tris], axis=1)
    strip_ids = np.digitize(tri_s, iso_levels).astype(np.int32)
    return new_nodes, new_tris, new_warps, strip_ids, np.asarray(seam_v_flags, dtype=bool), seam_polylines


def _extract_ordered_boundary_loop(
    uv_mm: np.ndarray, local_tris: np.ndarray
) -> List[int]:
    """Extract the largest ordered CCW closed boundary vertex index loop of a 2D strip mesh."""
    directed_counts: Dict[Tuple[int, int], int] = {}
    for a, b, c in local_tris:
        for u, v in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
            directed_counts[(u, v)] = directed_counts.get((u, v), 0) + 1

    # Boundary half-edges have no opposite directed edge (v, u)
    next_map: Dict[int, List[int]] = {}
    for (u, v) in directed_counts:
        if (v, u) not in directed_counts:
            next_map.setdefault(u, []).append(v)

    visited: set[Tuple[int, int]] = set()
    best_loop: List[int] = []
    for start_u, nbrs in next_map.items():
        for start_v in nbrs:
            if (start_u, start_v) in visited:
                continue
            loop = [start_u]
            curr_u, curr_v = start_u, start_v
            while True:
                visited.add((curr_u, curr_v))
                if curr_v == start_u:
                    break
                loop.append(curr_v)
                cands = [w for w in next_map.get(curr_v, []) if (curr_v, w) not in visited]
                if not cands:
                    break
                curr_u, curr_v = curr_v, cands[0]
            if len(loop) > len(best_loop):
                best_loop = loop

    # Guarantee CCW orientation in 2D (positive shoelace area)
    if len(best_loop) >= 3:
        pts = uv_mm[best_loop]
        area2 = float(np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1]))
        if area2 < 0.0:
            best_loop.reverse()
    return best_loop


def _polygon_area_mm2(poly: List[Tuple[float, float]]) -> float:
    if len(poly) < 3:
        return 0.0
    arr = np.asarray(poly, dtype=np.float64)
    return 0.5 * abs(float(np.sum(arr[:, 0] * np.roll(arr[:, 1], -1) - np.roll(arr[:, 0], -1) * arr[:, 1])))


def _offset_polygon_variable(
    poly_ccw: List[Tuple[float, float]], edge_offsets_mm: List[float]
) -> List[Tuple[float, float]]:
    """Compute clean outward variable-width offset polygon (miter-clamped) for CCW 2D polygon."""
    n = len(poly_ccw)
    if n < 3:
        return list(poly_ccw)

    pts = np.asarray(poly_ccw, dtype=np.float64)
    # Outward unit normal for each CCW edge i -> (i+1)%n is (dy, -dx) / len
    normals = np.zeros((n, 2), dtype=np.float64)
    for i in range(n):
        d = pts[(i + 1) % n] - pts[i]
        ln = max(float(np.linalg.norm(d)), 1.0e-6)
        normals[i] = (d[1] / ln, -d[0] / ln)

    out: List[Tuple[float, float]] = []
    for i in range(n):
        prev_e = (i - 1) % n
        n1 = normals[prev_e]
        n2 = normals[i]
        o1 = float(edge_offsets_mm[prev_e])
        o2 = float(edge_offsets_mm[i])
        # Intersect offset line (pts[i] + o1*n1) perp n1 and (pts[i] + o2*n2) perp n2
        det = n1[0] * n2[1] - n1[1] * n2[0]
        if abs(det) < 0.15:
            # Nearly collinear -> average outward normal
            avg_n = n1 + n2
            an = max(float(np.linalg.norm(avg_n)), 1.0e-6)
            shift = (0.5 * (o1 + o2)) * (avg_n / an)
        else:
            # Solve [n1; n2] * shift = [o1; o2]
            shift = np.array(
                [(o1 * n2[1] - o2 * n1[1]) / det, (n1[0] * o2 - n2[0] * o1) / det],
                dtype=np.float64,
            )
            max_miter = 2.4 * max(o1, o2, 1.0)
            sn = float(np.linalg.norm(shift))
            if sn > max_miter:
                shift *= max_miter / sn
        p_out = pts[i] + shift
        out.append((float(p_out[0]), float(p_out[1])))
    return out


def _generate_alignment_notches(
    seam_poly: List[Tuple[float, float]],
    cut_poly: List[Tuple[float, float]],
    edge_roles: List[str],
    spacing_mm: float = 500.0,
    depth_mm: float = 12.0,
) -> List[PatternNotch]:
    """Place V-notches along internal seam edges at uniform arc-length intervals."""
    notches: List[PatternNotch] = []
    n = len(seam_poly)
    if n < 3 or len(cut_poly) != n:
        return notches

    # Group contiguous seam edges into chains
    accum = 0.0
    next_mark = spacing_mm
    half_w = 0.65 * depth_mm
    for i in range(n):
        if edge_roles[i] != "seam":
            accum = 0.0
            next_mark = spacing_mm
            continue
        p0 = np.asarray(cut_poly[i], dtype=np.float64)
        p1 = np.asarray(cut_poly[(i + 1) % n], dtype=np.float64)
        seg = p1 - p0
        seg_len = float(np.linalg.norm(seg))
        if seg_len < 1.0:
            continue
        tang = seg / seg_len
        # Inward normal for CCW polygon is (-ty, tx)
        inward = np.array([-tang[1], tang[0]], dtype=np.float64)

        while accum + seg_len >= next_mark:
            dist_along = next_mark - accum
            center = p0 + tang * dist_along
            p_left = center - tang * half_w
            p_right = center + tang * half_w
            p_tip = center + inward * depth_mm
            notches.append(
                PatternNotch(
                    p_left=(float(p_left[0]), float(p_left[1])),
                    p_tip=(float(p_tip[0]), float(p_tip[1])),
                    p_right=(float(p_right[0]), float(p_right[1])),
                    label=f"M{len(notches) + 1}",
                )
            )
            next_mark += spacing_mm
        accum += seg_len
    return notches


def _make_corner_patches(mesh: TensileMesh, radius_mm: float = 380.0) -> List[ReinforcementPatch]:
    """Generate fan-shaped corner doubling reinforcement patches for high-stress anchors."""
    patches: List[ReinforcementPatch] = []
    # Pick corner anchor nodes (either labeled anchors or up to 8 corner fixed nodes)
    corner_ids = sorted(mesh.anchor_labels.keys()) if mesh.anchor_labels else mesh.fixed_nodes[:8]
    if len(corner_ids) > 12:
        corner_ids = corner_ids[:12]

    r = max(160.0, float(radius_mm))
    r_inner = 0.22 * r  # corner plate cutback radius
    fan_deg = 75.0
    n_arc = 10
    for idx, cid in enumerate(corner_ids, start=1):
        label = mesh.anchor_labels.get(cid, f"Corner_{idx}")
        pts: List[Tuple[float, float]] = []
        # Outer fan arc
        for k in range(n_arc + 1):
            ang = math.radians(-0.5 * fan_deg + fan_deg * k / n_arc)
            pts.append((r * math.cos(ang), r * math.sin(ang)))
        # Inner cutback arc returning to start
        for k in range(n_arc, -1, -1):
            ang = math.radians(-0.5 * fan_deg + fan_deg * k / n_arc)
            pts.append((r_inner * math.cos(ang), r_inner * math.sin(ang)))
        # Shift to positive quadrant (min x=0, min y=0)
        arr = np.asarray(pts, dtype=np.float64)
        arr -= np.min(arr, axis=0)
        shifted = [(float(x), float(y)) for x, y in arr]
        patches.append(
            ReinforcementPatch(
                patch_id=f"RP{idx:02d}",
                anchor_label=label,
                outline_mm=shifted,
                area_m2=_polygon_area_mm2(shifted) * 1.0e-6,
            )
        )
    return patches


def _nest_panels_on_fabric_roll(
    panels: List[CuttingPanel],
    patches: List[ReinforcementPatch],
    roll_width_mm: float,
    gap_mm: float = 25.0,
) -> Tuple[float, bool]:
    """Pack cutting panels + corner patches onto a fabric roll of width `roll_width_mm`.

    Respects warp grain alignment (panel X along roll length X) using a true 2D
    bottom-left free-space packer so narrower panels nest side-by-side above wider
    panels across the roll width — minimizing linear meters & fabric waste!
    """
    all_fit = True
    # Track placed AABBs (x0, y0, x1, y1) including gap margin
    placed_boxes: List[Tuple[float, float, float, float]] = []

    def _overlaps(x0: float, y0: float, x1: float, y1: float) -> bool:
        for bx0, by0, bx1, by1 in placed_boxes:
            if x0 < bx1 - 0.5 and x1 > bx0 + 0.5 and y0 < by1 - 0.5 and y1 > by0 + 0.5:
                return True
        return False

    def _place_rect(l_x: float, w_y: float) -> Tuple[float, float]:
        nonlocal all_fit
        if w_y > roll_width_mm + 1.0:
            all_fit = False
        # Candidate anchor coordinates: x from {gap, every bx1}, y from {gap*0.5, every by1}
        cand_x = sorted({gap_mm} | {b[2] for b in placed_boxes})
        cand_y = sorted({gap_mm * 0.5} | {b[3] for b in placed_boxes})
        for cx in cand_x:
            for cy in cand_y:
                if cy + w_y > roll_width_mm + 1.0 and cy > gap_mm:
                    continue
                if not _overlaps(cx, cy, cx + l_x + gap_mm, cy + w_y + gap_mm):
                    placed_boxes.append((cx, cy, cx + l_x + gap_mm, cy + w_y + gap_mm))
                    return (cx, cy)
        # Fallback at roll end
        end_x = max((b[2] for b in placed_boxes), default=gap_mm)
        placed_boxes.append((end_x, gap_mm * 0.5, end_x + l_x + gap_mm, gap_mm * 0.5 + w_y + gap_mm))
        return (end_x, gap_mm * 0.5)

    # Sort panels by area descending (packs large panels first, then fills upper lanes tightly!)
    order = sorted(range(len(panels)), key=lambda i: panels[i].cut_area_m2, reverse=True)
    for idx in order:
        p = panels[idx]
        p.roll_offset_mm = _place_rect(p.cut_length_mm, p.cut_width_mm)

    for rp in patches:
        arr = np.asarray(rp.outline_mm, dtype=np.float64)
        pl = float(np.max(arr[:, 0]) - np.min(arr[:, 0]))
        pw = float(np.max(arr[:, 1]) - np.min(arr[:, 1]))
        rp.roll_offset_mm = _place_rect(pl, pw)

    total_len_mm = max((b[2] for b in placed_boxes), default=0.0)
    return total_len_mm, all_fit


def generate_cutting_patterns(
    mesh: TensileMesh,
    seam_mode: str = "geodesic",
    num_strips: Optional[int] = None,
    allowance: Optional[SeamAllowanceConfig] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> PatterningResult:
    """Slice a form-found TensileMesh into roll-width-safe strips, flatten via LSCM+ARAP,
    apply warp/weft compensation, add shop allowances/notches/patches & nest onto fabric roll.
    """
    mat = get_membrane_material(mesh.material_id)
    cfg = allowance or SeamAllowanceConfig()
    comp_w = mat.comp_warp_pct if cfg.comp_warp_pct is None else float(cfg.comp_warp_pct)
    comp_f = mat.comp_weft_pct if cfg.comp_weft_pct is None else float(cfg.comp_weft_pct)
    roll_w_m = mat.roll_width_m
    roll_w_mm = roll_w_m * 1000.0
    usable_w_m = max(0.4, roll_w_m - 2.0 * max(cfg.weld_overlap_mm, cfg.cable_pocket_mm) * 1.0e-3 - 0.08)

    mode = (seam_mode or "geodesic").lower()
    if mode == "radial" or (mode == "auto" and mesh.preset_type in ("conic", "star_sail")):
        mode = "radial"
    elif mode not in ("geodesic", "planar", "radial"):
        mode = "geodesic"
    if progress_cb is not None:
        progress_cb(
            12,
            f"Slicing {len(mesh.triangles)} triangles ({mode} seams) for {mat.name} "
            f"(roll={roll_w_m:.2f} m, comp warp/weft={comp_w:.1f}%/{comp_f:.1f}%)...",
        )

    # Build lookup of original cable & rigid boundary edges for edge allowance classification
    cable_node_set = set()
    for c in mesh.edge_cables:
        if c.role == "edge":
            cable_node_set.update(int(i) for i in c.node_indices)
    rigid_node_set = set()
    for pole in mesh.poles:
        if pole.is_rigid_support and pole.node_indices:
            rigid_node_set.update(int(i) for i in pole.node_indices)

    warp_dirs = (
        mesh.warp_dirs
        if mesh.warp_dirs is not None and len(mesh.warp_dirs) == len(mesh.triangles)
        else mesh.compute_default_warp_dirs()
    )

    if mode == "radial":
        # Radial gore slicing around XY center (ideal for conic circus tents & star sails)
        center_xy = np.mean(mesh.nodes[:, :2], axis=0)
        angles = np.arctan2(mesh.nodes[:, 1] - center_xy[1], mesh.nodes[:, 0] - center_xy[0])
        angles = (angles + 2.0 * math.pi) % (2.0 * math.pi)
        max_r = max(float(np.max(np.linalg.norm(mesh.nodes[:, :2] - center_xy, axis=1))), 0.5)
        n_gores = int(num_strips) if num_strips else max(6, int(math.ceil(2.0 * math.pi * max_r / usable_w_m)))
        n_gores = max(3, min(32, n_gores))

        # Assign triangles cleanly by centroid azimuth angle (conic/star meshes align radially!)
        tri_c = np.mean(mesh.nodes[mesh.triangles][:, :, :2], axis=1) - center_xy
        tri_ang = (np.arctan2(tri_c[:, 1], tri_c[:, 0]) + 2.0 * math.pi) % (2.0 * math.pi)
        strip_ids = np.floor(tri_ang / (2.0 * math.pi) * n_gores).astype(np.int32)
        strip_ids = np.clip(strip_ids, 0, n_gores - 1)

        s_nodes = mesh.nodes.copy()
        s_tris = mesh.triangles.copy()
        s_warps = warp_dirs.copy()
        # Mark vertices shared between adjacent radial gores as seam vertices
        vert_strips: Dict[int, set] = {}
        for tidx, (a, b, c) in enumerate(s_tris):
            sid = int(strip_ids[tidx])
            vert_strips.setdefault(int(a), set()).add(sid)
            vert_strips.setdefault(int(b), set()).add(sid)
            vert_strips.setdefault(int(c), set()).add(sid)
        is_seam_v = np.array([len(vert_strips.get(i, set())) > 1 for i in range(len(s_nodes))], dtype=bool)
        # Build 3D radial seam polylines from shared seam edges
        seam_polylines: List[List[Tuple[float, float, float]]] = []
        for g in range(n_gores):
            ang_g = 2.0 * math.pi * g / n_gores
            # Pick seam vertices near ang_g sorted by radius
            cands = []
            for i in range(len(s_nodes)):
                if not is_seam_v[i]:
                    continue
                da = abs(((angles[i] - ang_g + math.pi) % (2.0 * math.pi)) - math.pi)
                if da < (math.pi / n_gores) * 0.35:
                    r_val = float(np.linalg.norm(s_nodes[i, :2] - center_xy))
                    cands.append((r_val, i))
            cands.sort()
            if len(cands) >= 2:
                seam_polylines.append([tuple(float(x) for x in s_nodes[i]) for _, i in cands])
    else:
        # Geodesic (harmonic Laplace-Beltrami) or Planar parallel slicing with auto strip count!
        if mode == "geodesic":
            scalar = _compute_harmonic_geodesic_field(mesh)
        else:
            # Planar parallel along cross-warp axis
            w_mean = np.mean(warp_dirs, axis=0)
            wn = float(np.linalg.norm(w_mean))
            w_unit = w_mean / wn if wn > 1.0e-6 else np.array([1.0, 0.0, 0.0])
            sdir = np.array([-w_unit[1], w_unit[0], 0.0], dtype=np.float64)
            sn = float(np.linalg.norm(sdir))
            sdir = sdir / sn if sn > 1.0e-6 else np.array([0.0, 1.0, 0.0])
            proj = mesh.nodes @ sdir
            scalar = (proj - float(np.min(proj))) / max(float(np.max(proj) - np.min(proj)), 1.0e-6)

        # Estimate cross-width of membrane to auto-select minimum strips fitting inside roll width
        bb_span = np.max(mesh.nodes, axis=0) - np.min(mesh.nodes, axis=0)
        cross_span = float(max(bb_span[0], bb_span[1])) * 1.15
        n_strips = int(num_strips) if num_strips else max(2, int(math.ceil(cross_span / usable_w_m)))
        n_strips = max(2, min(28, n_strips))

        # Auto-bump strip count up to +4 if any flattened panel still exceeds usable roll width!
        for _attempt in range(5):
            iso_levels = [k / float(n_strips) for k in range(1, n_strips)]
            s_nodes, s_tris, s_warps, strip_ids, is_seam_v, seam_polylines = _slice_mesh_by_scalar_iso(
                mesh.nodes, mesh.triangles, warp_dirs, scalar, iso_levels
            )
            if num_strips is not None:
                break
            # Quick check of max strip 3D cross-span before full detailing
            max_strip_w = 0.0
            for sid in range(n_strips):
                mask = strip_ids == sid
                if not np.any(mask):
                    continue
                sub_t = s_tris[mask]
                fl = flatten_strip_lscm_arap(
                    s_nodes, sub_t, s_warps[mask], comp_warp_pct=comp_w, comp_weft_pct=comp_f, arap_iterations=6
                )
                max_strip_w = max(max_strip_w, fl.width_m)
            if max_strip_w <= usable_w_m or n_strips >= 24:
                break
            n_strips += 1

    # Flatten every connected strip component with full ARAP polish, classify boundary edges & add shop detailing
    panels: List[CuttingPanel] = []
    unique_strip_ids = sorted({int(x) for x in strip_ids})
    orig_n_nodes = len(mesh.nodes)

    def _connected_tri_components(sub_t: np.ndarray) -> List[np.ndarray]:
        n_sub = len(sub_t)
        if n_sub == 0:
            return []
        v_to_t: Dict[int, List[int]] = {}
        for ti, (a, b, c) in enumerate(sub_t):
            v_to_t.setdefault(int(a), []).append(ti)
            v_to_t.setdefault(int(b), []).append(ti)
            v_to_t.setdefault(int(c), []).append(ti)
        seen = [False] * n_sub
        comps: List[np.ndarray] = []
        for start in range(n_sub):
            if seen[start]:
                continue
            stack = [start]
            seen[start] = True
            comp = []
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for v in sub_t[cur]:
                    for nb in v_to_t[int(v)]:
                        if not seen[nb]:
                            seen[nb] = True
                            stack.append(nb)
            comps.append(np.asarray(comp, dtype=np.int32))
        return comps

    if progress_cb is not None:
        progress_cb(
            36,
            f"Sliced into {len(unique_strip_ids)} candidate panel strip(s) ({len(seam_polylines)} seam curves); "
            f"running LSCM + ARAP flattening & compensation...",
        )
    p_counter = 0
    for sid in unique_strip_ids:
        mask = strip_ids == sid
        if not np.any(mask):
            continue
        strip_t_all = s_tris[mask]
        strip_w_all = s_warps[mask]
        for comp_idx in _connected_tri_components(strip_t_all):
            sub_tris = strip_t_all[comp_idx]
            sub_warps = strip_w_all[comp_idx]
            # Skip tiny isolated sliver triangles (< 0.02 m2)
            p0, p1, p2 = s_nodes[sub_tris[:, 0]], s_nodes[sub_tris[:, 1]], s_nodes[sub_tris[:, 2]]
            comp_area = 0.5 * float(np.sum(np.linalg.norm(np.cross(p1 - p0, p2 - p0), axis=1)))
            if comp_area < 0.02:
                continue

            p_counter += 1
            p_num = p_counter
            fl = flatten_strip_lscm_arap(
                s_nodes,
                sub_tris,
                sub_warps,
                comp_warp_pct=comp_w,
                comp_weft_pct=comp_f,
                arap_iterations=20,
            )

            uv_comp_mm = fl.uv_comp_m * 1000.0
            loop_local = _extract_ordered_boundary_loop(uv_comp_mm, fl.local_triangles)
            if len(loop_local) < 3:
                continue

            seam_poly_mm = [(float(uv_comp_mm[v, 0]), float(uv_comp_mm[v, 1])) for v in loop_local]
            edge_roles: List[str] = []
            edge_offsets: List[float] = []
            n_loop = len(loop_local)

            for k in range(n_loop):
                ov_a = int(fl.orig_vertex_indices[loop_local[k]])
                ov_b = int(fl.orig_vertex_indices[loop_local[(k + 1) % n_loop]])
                if is_seam_v[ov_a] and is_seam_v[ov_b]:
                    edge_roles.append("seam")
                    edge_offsets.append(0.5 * cfg.weld_overlap_mm)
                elif (ov_a < orig_n_nodes and ov_a in cable_node_set) or (ov_b < orig_n_nodes and ov_b in cable_node_set):
                    edge_roles.append("cable")
                    edge_offsets.append(cfg.cable_pocket_mm)
                elif (ov_a < orig_n_nodes and ov_a in rigid_node_set) or (ov_b < orig_n_nodes and ov_b in rigid_node_set):
                    edge_roles.append("rigid")
                    edge_offsets.append(cfg.keder_allowance_mm)
                else:
                    edge_roles.append("cable")
                    edge_offsets.append(cfg.cable_pocket_mm)

            cut_poly_mm = _offset_polygon_variable(seam_poly_mm, edge_offsets)
            cut_arr = np.asarray(cut_poly_mm, dtype=np.float64)
            min_xy = np.min(cut_arr, axis=0)
            seam_poly_mm = [(x - float(min_xy[0]), y - float(min_xy[1])) for x, y in seam_poly_mm]
            cut_poly_mm = [(x - float(min_xy[0]), y - float(min_xy[1])) for x, y in cut_poly_mm]

            notches = _generate_alignment_notches(
                seam_poly_mm,
                cut_poly_mm,
                edge_roles,
                spacing_mm=cfg.notch_spacing_mm,
                depth_mm=cfg.notch_depth_mm,
            )

            cut_arr_norm = np.asarray(cut_poly_mm, dtype=np.float64)
            c_len = float(np.max(cut_arr_norm[:, 0]) - np.min(cut_arr_norm[:, 0]))
            c_wid = float(np.max(cut_arr_norm[:, 1]) - np.min(cut_arr_norm[:, 1]))

            match_labels = []
            if p_num > 1:
                match_labels.append(f"SEAM P{p_num - 1:02d}-P{p_num:02d}")
            match_labels.append(f"SEAM P{p_num:02d}-P{p_num + 1:02d}")

            panels.append(
                CuttingPanel(
                    panel_id=f"P{p_num:02d}",
                    strip_index=sid,
                    flattened=fl,
                    seam_outline_mm=seam_poly_mm,
                    cut_outline_mm=cut_poly_mm,
                    edge_roles=edge_roles,
                    notches_mm=notches,
                    seam_match_labels=match_labels,
                    net_area_m2=_polygon_area_mm2(seam_poly_mm) * 1.0e-6,
                    cut_area_m2=_polygon_area_mm2(cut_poly_mm) * 1.0e-6,
                    cut_width_mm=c_wid,
                    cut_length_mm=c_len,
                )
            )
    if panels:
        panels[-1].seam_match_labels = [lbl for lbl in panels[-1].seam_match_labels if not lbl.endswith(f"-P{len(panels) + 1:02d}")]

    if progress_cb is not None:
        progress_cb(72, f"Flattened {len(panels)} panels; generating corner patches & nesting on {roll_w_m:.2f} m fabric roll...")
    patches = _make_corner_patches(mesh, radius_mm=cfg.corner_patch_radius_mm)
    roll_len_mm, all_fit = _nest_panels_on_fabric_roll(panels, patches, roll_w_mm, gap_mm=cfg.panel_gap_mm)

    total_net = sum(p.net_area_m2 for p in panels)
    total_cut = sum(p.cut_area_m2 for p in panels) + sum(rp.area_m2 for rp in patches)
    roll_len_m = roll_len_mm * 1.0e-3
    roll_area_m2 = max(roll_len_m * roll_w_m, 1.0e-6)
    waste_pct = max(0.0, 100.0 * (1.0 - total_cut / roll_area_m2))
    max_area_err = max((p.flattened.area_error_pct for p in panels), default=0.0)
    max_edge_str = max((p.flattened.max_edge_strain_pct for p in panels), default=0.0)

    diag = (
        f"{len(panels)} panels ({mode}) | Roll {roll_w_m:.2f}m x {roll_len_m:.2f}m "
        f"| Net={total_net:.2f} m2, Cut={total_cut:.2f} m2, Waste={waste_pct:.1f}% "
        f"| MaxAreaErr={max_area_err:.2f}%"
    )
    if progress_cb is not None:
        progress_cb(100, f"Pattern nesting complete: {diag}")

    return PatterningResult(
        seam_mode=mode,
        material_id=mat.id,
        roll_width_m=roll_w_m,
        comp_warp_pct=comp_w,
        comp_weft_pct=comp_f,
        panels=panels,
        corner_patches=patches,
        seam_polylines_3d_m=seam_polylines,
        total_net_area_m2=total_net,
        total_cut_area_m2=total_cut,
        total_roll_length_m=roll_len_m,
        total_roll_area_m2=roll_area_m2,
        waste_pct=waste_pct,
        max_area_error_pct=max_area_err,
        max_edge_strain_pct=max_edge_str,
        all_fit_roll_width=all_fit,
        diagnostics=diag,
    )


def generate_patterns_for_study(
    study,
    seam_mode: str = "geodesic",
    num_strips: Optional[int] = None,
    allowance: Optional[SeamAllowanceConfig] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> PatterningResult:
    """Run patterning on an active TensileStudy, persist summary JSON & draw 3D seam lines."""
    import FreeCAD
    import Part

    mesh = load_mesh_from_study(study)
    if mesh is None:
        raise ValueError("Active Tensile study has no serialized TensileMesh.")

    pat_cb = (lambda p, m: progress_cb(int(0.88 * max(0, min(100, p))), m)) if progress_cb is not None else None
    res = generate_cutting_patterns(
        mesh, seam_mode=seam_mode, num_strips=num_strips, allowance=allowance, progress_cb=pat_cb
    )

    if not hasattr(study, "PatternSummaryJson"):
        study.addProperty("App::PropertyString", "PatternSummaryJson", "Tensile", "Cutting pattern summary JSON")
    study.PatternSummaryJson = json.dumps(res.summary_dict())

    # Visualize 3D seam curves directly on the tent canopy in FreeCAD!
    if progress_cb is not None:
        progress_cb(95, f"Drawing {len(res.seam_polylines_3d_m)} 3D seam polylines in document...")
    doc = study.Document
    seam_wires = []
    for poly in res.seam_polylines_3d_m:
        if len(poly) < 2:
            continue
        vecs = [FreeCAD.Vector(p[0] * 1000.0, p[1] * 1000.0, p[2] * 1000.0 + 4.0) for p in poly]
        try:
            seam_wires.append(Part.makePolygon(vecs))
        except Exception:
            continue

    if seam_wires:
        seam_obj = doc.getObject(f"{study.Name}_SeamLines")
        if seam_obj is None:
            seam_obj = doc.addObject("Part::Feature", f"{study.Name}_SeamLines")
        seam_obj.Label = f"Seam Lines ({res.seam_mode.title()})"
        seam_obj.Shape = Part.makeCompound(seam_wires)
        if seam_obj not in study.Group:
            study.addObject(seam_obj)
        if FreeCAD.GuiUp and seam_obj.ViewObject:
            try:
                seam_obj.ViewObject.LineColor = (0.98, 0.75, 0.12)
                seam_obj.ViewObject.LineWidth = 3.0
            except Exception:
                pass
    doc.recompute()
    if progress_cb is not None:
        progress_cb(100, res.diagnostics)
    return res
