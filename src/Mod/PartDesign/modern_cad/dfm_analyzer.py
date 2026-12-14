# SPDX-License-Identifier: LGPL-2.1-or-later

"""DFM Manufacturability Studio (Phase 23):
Exact OCCT Draft Angle, Undercut, Ray-Cast Wall Thickness, and 3D-Print Overhang Analyzer.

Works headlessly on any Part::Feature / PartDesign::Body solid with zero external dependencies
beyond NumPy and FreeCAD/OCCT, and applies non-destructive opaque per-face color overlays in GUI mode.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html as _html
import math
from typing import Dict, List, Optional, Sequence, Tuple

import FreeCAD
import numpy as np


# Cache original viewport appearance before DFM color overlay so Restore Colors is 100% lossless
_ORIGINAL_APPEARANCE_CACHE: Dict[str, dict] = {}


@dataclass
class DfmFaceResult:
    """Manufacturability metrics evaluated on a single topological face (1-based FaceN)."""

    face_index: int  # 1-based (matches FreeCAD "Face1", "Face2", ...)
    surface_type: str
    area_mm2: float
    draft_angle_deg: float  # Min signed draft angle (+ = positive draft, 0 = vertical, - = negative/undercut)
    draft_max_deg: float
    draft_zone: str  # "positive", "insufficient", "negative", "straddle", "parting_flat"
    min_thickness_mm: float  # NaN / -1.0 if unmeasured
    max_thickness_mm: float
    mean_thickness_mm: float
    thickness_zone: str  # "thin", "ok", "thick", "unmeasured"
    overhang_deg: float  # 0° = vertical/upward, 45° = 45° overhang, 90° = flat horizontal ceiling
    needs_support: bool
    undercut: bool


@dataclass
class DfmAnalysisReport:
    """Complete DFM manufacturability scorecard for a CAD solid."""

    object_name: str
    object_label: str
    pull_direction: Tuple[float, float, float]
    min_draft_req_deg: float
    min_wall_mm: float
    max_wall_mm: float
    max_overhang_deg: float
    faces: List[DfmFaceResult] = field(default_factory=list)
    positive_draft_count: int = 0
    insufficient_draft_count: int = 0
    straddle_face_count: int = 0
    undercut_face_count: int = 0
    parting_flat_count: int = 0
    thin_wall_face_count: int = 0
    ok_wall_face_count: int = 0
    thick_wall_face_count: int = 0
    support_face_count: int = 0
    global_min_wall_mm: float = 0.0
    global_max_wall_mm: float = 0.0
    bounding_box_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    volume_cm3: float = 0.0
    surface_area_cm2: float = 0.0
    molding_status: str = "PASS"  # "PASS", "WARN", "FAIL"
    cnc_status: str = "PASS"
    print3d_status: str = "PASS"
    overall_score_pct: int = 100
    recommendations: List[str] = field(default_factory=list)
    summary: str = ""


def _normalize(vec: Sequence[float]) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float64)
    n = float(np.linalg.norm(v))
    if n < 1.0e-12:
        return np.array([0.0, 0.0, 1.0], dtype=np.float64)
    return v / n


def _surface_type_label(face) -> str:
    try:
        tname = type(face.Surface).__name__
        for short in ("Plane", "Cylinder", "Cone", "Sphere", "Torus", "BSpline", "Bezier"):
            if short.lower() in tname.lower():
                return short
        return tname
    except Exception:
        return "Surface"


def _sample_face_points_and_normals(face, grid_n: int = 3) -> Tuple[np.ndarray, np.ndarray]:
    """Sample valid interior (point, outward_normal) pairs on an OCCT topological face."""
    pts: List[List[float]] = []
    nrms: List[List[float]] = []

    try:
        u0, u1, v0, v1 = face.ParameterRange
        # Guard against unbounded periodic parameter ranges
        if math.isfinite(u0) and math.isfinite(u1) and math.isfinite(v0) and math.isfinite(v1):
            du = u1 - u0
            dv = v1 - v0
            if du > 1.0e-9 and dv > 1.0e-9:
                fracs = np.linspace(0.18, 0.82, max(2, grid_n))
                for fu in fracs:
                    u = u0 + float(fu) * du
                    for fv in fracs:
                        v = v0 + float(fv) * dv
                        try:
                            if face.isPartOfDomain(u, v):
                                p = face.valueAt(u, v)
                                n = face.normalAt(u, v)
                                ln = n.Length
                                if ln > 1.0e-9:
                                    pts.append([p.x, p.y, p.z])
                                    nrms.append([n.x / ln, n.y / ln, n.z / ln])
                        except Exception:
                            continue
    except Exception:
        pass

    # Supplement heavily trimmed / annular faces (e.g., rings or cutout plates where the 3x3 UV grid
    # misses the centerline) with shared interior triangle-edge midpoints.
    if len(pts) < 7:
        try:
            verts, tris = face.tessellate(0.6)
            cand_pts: List[Tuple[float, float, float]] = []
            edge_counts: Dict[Tuple[int, int], int] = {}
            for a, b, c in tris:
                for u_i, v_i in ((a, b), (b, c), (c, a)):
                    ek = (u_i, v_i) if u_i < v_i else (v_i, u_i)
                    edge_counts[ek] = edge_counts.get(ek, 0) + 1
            shared_edges = [ek for ek, cnt in edge_counts.items() if cnt >= 2]
            if shared_edges:
                step_e = max(1, len(shared_edges) // 9)
                for ek in shared_edges[::step_e][:9]:
                    va, vb = verts[ek[0]], verts[ek[1]]
                    cand_pts.append(((va.x + vb.x) * 0.5, (va.y + vb.y) * 0.5, (va.z + vb.z) * 0.5))
            if not cand_pts and tris:
                step = max(1, len(tris) // 9)
                for idx in range(0, len(tris), step):
                    a, b, c = tris[idx]
                    va, vb, vc = verts[a], verts[b], verts[c]
                    cand_pts.append(((va.x + vb.x + vc.x) / 3.0, (va.y + vb.y + vc.y) / 3.0, (va.z + vb.z + vc.z) / 3.0))
            for cx, cy, cz in cand_pts:
                pt = FreeCAD.Vector(cx, cy, cz)
                try:
                    u, v = face.Surface.parameter(pt)
                    n = face.normalAt(u, v)
                    ln = n.Length
                    if ln > 1.0e-9:
                        pts.append([cx, cy, cz])
                        nrms.append([n.x / ln, n.y / ln, n.z / ln])
                except Exception:
                    continue
                if len(pts) >= 12:
                    break
        except Exception:
            pass

    if not pts:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.float64)
    return np.asarray(pts, dtype=np.float64), np.asarray(nrms, dtype=np.float64)


def _build_raycast_triangles(shape, deflection: float = 0.20) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Tessellate all faces of a solid into vectorized Möller-Trumbore triangle arrays with outward normals."""
    all_v0: List[List[float]] = []
    all_v1: List[List[float]] = []
    all_v2: List[List[float]] = []
    all_n: List[List[float]] = []

    for face in shape.Faces:
        try:
            verts, tris = face.tessellate(deflection)
        except Exception:
            continue
        if not verts or not tris:
            continue
        v_arr = np.array([[v.x, v.y, v.z] for v in verts], dtype=np.float64)
        t_arr = np.asarray(tris, dtype=np.int32)
        p0 = v_arr[t_arr[:, 0]]
        p1 = v_arr[t_arr[:, 1]]
        p2 = v_arr[t_arr[:, 2]]
        cr = np.cross(p1 - p0, p2 - p0)
        cl = np.linalg.norm(cr, axis=1)
        valid = cl > 1.0e-9
        if not np.any(valid):
            continue
        p0 = p0[valid]
        p1 = p1[valid]
        p2 = p2[valid]
        tn = cr[valid] / cl[valid, None]

        # Align tessellation winding with exact OCCT topological outward normal at one sample
        try:
            c_mid = (p0[0] + p1[0] + p2[0]) / 3.0
            u, v = face.Surface.parameter(FreeCAD.Vector(float(c_mid[0]), float(c_mid[1]), float(c_mid[2])))
            fn = face.normalAt(u, v)
            if fn.Length > 1.0e-9:
                fn_v = np.array([fn.x / fn.Length, fn.y / fn.Length, fn.z / fn.Length], dtype=np.float64)
                if float(np.dot(tn[0], fn_v)) < 0.0:
                    tn = -tn
        except Exception:
            if getattr(face, "Orientation", "Forward") == "Reversed":
                tn = -tn

        all_v0.append(p0)
        all_v1.append(p1)
        all_v2.append(p2)
        all_n.append(tn)

    if not all_v0:
        empty = np.zeros((0, 3), dtype=np.float64)
        return empty, empty, empty, empty

    v0 = np.vstack(all_v0)
    v1 = np.vstack(all_v1)
    v2 = np.vstack(all_v2)
    tn = np.vstack(all_n)
    return v0, v1 - v0, v2 - v0, tn


def _raycast_first_hit(
    origin: np.ndarray,
    direction: np.ndarray,
    v0: np.ndarray,
    e1: np.ndarray,
    e2: np.ndarray,
    tri_n: np.ndarray,
    require_same_hemi: bool = False,
    t_eps: float = 0.015,
) -> float:
    """Vectorized Möller-Trumbore ray intersection returning shortest hit distance t > t_eps, or -1.0."""
    if len(v0) == 0:
        return -1.0

    h = np.cross(direction[None, :], e2)
    a = np.einsum("ij,ij->i", e1, h)
    mask = np.abs(a) > 1.0e-9
    if require_same_hemi:
        # Exiting opposite wall has outward normal aligned with inward ray direction (n_exit · dir > 0.02)
        mask &= (tri_n @ direction) > 0.02
    if not np.any(mask):
        return -1.0

    idx = np.where(mask)[0]
    f = 1.0 / a[idx]
    s = origin[None, :] - v0[idx]
    u = f * np.einsum("ij,ij->i", s, h[idx])
    ok_u = (u >= -1.0e-6) & (u <= 1.0 + 1.0e-6)
    if not np.any(ok_u):
        return -1.0

    idx = idx[ok_u]
    f = f[ok_u]
    s = s[ok_u]
    u = u[ok_u]
    q = np.cross(s, e1[idx])
    v = f * (q @ direction)
    ok_v = (v >= -1.0e-6) & (u + v <= 1.0 + 1.0e-6)
    if not np.any(ok_v):
        return -1.0

    idx = idx[ok_v]
    f = f[ok_v]
    q = q[ok_v]
    t = f * np.einsum("ij,ij->i", e2[idx], q)
    valid_t = t[t > t_eps]
    if len(valid_t) == 0:
        return -1.0
    return float(np.min(valid_t))


def analyze_solid_dfm(
    obj,
    pull_direction: Sequence[float] = (0.0, 0.0, 1.0),
    min_draft_deg: float = 2.0,
    min_wall_mm: float = 1.2,
    max_wall_mm: float = 4.5,
    max_overhang_deg: float = 45.0,
    compute_thickness: bool = True,
) -> DfmAnalysisReport:
    """Run full Draft Angle, Undercut, Ray-Cast Wall Thickness, and 3D-Print Overhang analysis."""
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull() or not shape.Faces:
        raise ValueError("Selected object has no valid solid faces to analyze.")

    d_vec = _normalize(pull_direction)
    bb = shape.BoundBox
    diag = max(1.0, float(bb.DiagonalLength))
    deflection = max(0.04, min(0.22, diag / 280.0))

    # Project bounding-box corners onto pull axis to identify bottom-most parting / build-plate plane
    corners = np.array(
        [
            [x, y, z]
            for x in (bb.XMin, bb.XMax)
            for y in (bb.YMin, bb.YMax)
            for z in (bb.ZMin, bb.ZMax)
        ],
        dtype=np.float64,
    )
    proj_extents = corners @ d_vec
    p_min = float(np.min(proj_extents))
    p_max = float(np.max(proj_extents))

    v0, e1, e2, tri_n = _build_raycast_triangles(shape, deflection=deflection)
    # Precompute triangle barycentric Gram-matrix terms once for exact tangent rolling-ball thickness
    if len(v0) > 0:
        d00 = np.einsum("ij,ij->i", e1, e1)
        d01 = np.einsum("ij,ij->i", e1, e2)
        d11 = np.einsum("ij,ij->i", e2, e2)
        gram_det = d00 * d11 - d01 * d01
        valid_gram = np.abs(gram_det) > 1.0e-12
        inv_gram = np.where(valid_gram, 1.0 / np.where(valid_gram, gram_det, 1.0), 0.0)
    else:
        d00 = d01 = d11 = inv_gram = np.zeros((0,), dtype=np.float64)
        valid_gram = np.zeros((0,), dtype=bool)

    def _tangent_sphere_diameter(p_i: np.ndarray, r_dir: np.ndarray, include_perp: bool) -> float:
        """Exact diameter 2R of smallest inscribed sphere tangent at p_i (inward r_dir) and another triangle."""
        if len(v0) == 0:
            return -1.0
        dots = tri_n @ r_dir
        denom = 1.0 + dots
        mask = valid_gram & (denom > (0.25 if include_perp else 1.30))
        if not np.any(mask):
            return -1.0
        idx = np.where(mask)[0]
        s_dist = np.einsum("ij,ij->i", v0[idx] - p_i[None, :], tri_n[idx])
        pos = s_dist > 0.03
        if not np.any(pos):
            return -1.0
        idx = idx[pos]
        rad = s_dist[pos] / denom[idx]
        # Tangency point on candidate triangle plane: q = p_i + R*(r_dir + n_q)
        rel = (p_i[None, :] - v0[idx]) + rad[:, None] * (r_dir[None, :] + tri_n[idx])
        d20 = np.einsum("ij,ij->i", rel, e1[idx])
        d21 = np.einsum("ij,ij->i", rel, e2[idx])
        u_b = (d11[idx] * d20 - d01[idx] * d21) * inv_gram[idx]
        v_b = (d00[idx] * d21 - d01[idx] * d20) * inv_gram[idx]
        inside = (u_b >= -0.02) & (v_b >= -0.02) & (u_b + v_b <= 1.02)
        if not np.any(inside):
            return -1.0
        return float(2.0 * np.min(rad[inside]))

    face_results: List[DfmFaceResult] = []
    all_min_walls: List[float] = []
    all_max_walls: List[float] = []

    for f_idx, face in enumerate(shape.Faces, start=1):
        pts, nrms = _sample_face_points_and_normals(face, grid_n=3)
        stype = _surface_type_label(face)
        area_mm2 = float(getattr(face, "Area", 0.0))

        if len(pts) == 0:
            face_results.append(
                DfmFaceResult(
                    face_index=f_idx,
                    surface_type=stype,
                    area_mm2=round(area_mm2, 2),
                    draft_angle_deg=0.0,
                    draft_max_deg=0.0,
                    draft_zone="insufficient",
                    min_thickness_mm=-1.0,
                    max_thickness_mm=-1.0,
                    mean_thickness_mm=-1.0,
                    thickness_zone="unmeasured",
                    overhang_deg=0.0,
                    needs_support=False,
                    undercut=False,
                )
            )
            continue

        # 1. Exact Draft Angle & Undercut Evaluation
        dots = np.clip(nrms @ d_vec, -1.0, 1.0)
        angles_deg = np.degrees(np.arcsin(dots))
        min_ang = float(np.min(angles_deg))
        max_ang = float(np.max(angles_deg))
        proj_p = pts @ d_vec
        mean_proj = float(np.mean(proj_p))
        on_bottom_plane = (mean_proj <= p_min + 0.25)

        is_undercut = False
        if min_ang >= 85.0:
            # Upward-facing horizontal flat (parallel to parting plane)
            draft_zone = "parting_flat"
        elif max_ang <= -85.0:
            if on_bottom_plane:
                # Part sits on build plate / bottom parting plane — NOT an undercut!
                draft_zone = "parting_flat"
            else:
                # Elevated downward-facing ceiling / hook underside — true mold undercut!
                draft_zone = "negative"
                is_undercut = True
        elif min_ang < -0.5 and max_ang > 0.5:
            # Curved face crossing the parting silhouette (e.g., horizontal cylinder or sphere)
            draft_zone = "straddle"
            is_undercut = True
        elif max_ang < -0.5:
            # Tilted wall leaning against pull direction -> undercut!
            draft_zone = "negative"
            is_undercut = True
        elif min_ang >= float(min_draft_deg) - 0.05:
            draft_zone = "positive"
        else:
            draft_zone = "insufficient"

        # 2. Hybrid Ray-Cast + Exact Tangent Rolling-Ball Wall Thickness
        # Opposing walls are captured at every sample; perpendicular side walls (thin fin rims,
        # cup rims, boss tops) achieve true medial-axis width at the face centerline (max over samples).
        min_t = -1.0
        max_t = -1.0
        mean_t = -1.0
        t_zone = "unmeasured"
        if compute_thickness and len(v0) > 0:
            hits: List[float] = []
            perp_diams: List[float] = []
            for p_i, n_i in zip(pts, nrms):
                r_dir = -n_i
                r_orig = p_i + r_dir * 0.005
                t_hit = _raycast_first_hit(r_orig, r_dir, v0, e1, e2, tri_n, require_same_hemi=True, t_eps=0.01)
                d_local = (t_hit + 0.005) if t_hit > 0.0 else -1.0
                d_opp = _tangent_sphere_diameter(p_i, r_dir, include_perp=False)
                if d_opp > 0.0 and (d_local < 0.0 or d_opp < d_local):
                    d_local = d_opp
                if d_local > 0.0:
                    hits.append(d_local)
                d_perp = _tangent_sphere_diameter(p_i, r_dir, include_perp=True)
                if d_perp > 0.0:
                    perp_diams.append(d_perp)
            if perp_diams:
                # Centerline rolling-ball width of the face (exact for narrow rims/ribs/boss tops)
                d_centerline = float(max(perp_diams))
                if not hits:
                    hits.append(d_centerline)
                else:
                    hits = [min(h, d_centerline) for h in hits]
            if hits:
                min_t = float(min(hits))
                max_t = float(max(hits))
                mean_t = float(np.mean(hits))
                all_min_walls.append(min_t)
                all_max_walls.append(max_t)
                if min_t < float(min_wall_mm) - 1.0e-3:
                    t_zone = "thin"
                elif min_t > float(max_wall_mm) + 1.0e-3:
                    t_zone = "thick"
                else:
                    t_zone = "ok"

        # 3. 3D-Print Overhang Angle from Vertical (0°=vertical/up, 45°=45° overhang, 90°=flat ceiling)
        down_mask = dots < -1.0e-4
        if np.any(down_mask) and not on_bottom_plane:
            # Only elevated downward-facing points require support
            elev_down = down_mask & (proj_p > p_min + 0.25)
            if np.any(elev_down):
                ov_deg = float(np.max(np.degrees(np.arcsin(np.clip(-dots[elev_down], 0.0, 1.0)))))
            else:
                ov_deg = 0.0
        else:
            ov_deg = 0.0
        needs_sup = ov_deg > float(max_overhang_deg) + 0.2

        face_results.append(
            DfmFaceResult(
                face_index=f_idx,
                surface_type=stype,
                area_mm2=round(area_mm2, 2),
                draft_angle_deg=round(min_ang, 2),
                draft_max_deg=round(max_ang, 2),
                draft_zone=draft_zone,
                min_thickness_mm=round(min_t, 3) if min_t > 0 else -1.0,
                max_thickness_mm=round(max_t, 3) if max_t > 0 else -1.0,
                mean_thickness_mm=round(mean_t, 3) if mean_t > 0 else -1.0,
                thickness_zone=t_zone,
                overhang_deg=round(ov_deg, 1),
                needs_support=needs_sup,
                undercut=is_undercut,
            )
        )

    pos_c = sum(1 for f in face_results if f.draft_zone == "positive")
    ins_c = sum(1 for f in face_results if f.draft_zone == "insufficient")
    str_c = sum(1 for f in face_results if f.draft_zone == "straddle")
    und_c = sum(1 for f in face_results if f.undercut)
    flt_c = sum(1 for f in face_results if f.draft_zone == "parting_flat")
    thn_c = sum(1 for f in face_results if f.thickness_zone == "thin")
    okw_c = sum(1 for f in face_results if f.thickness_zone == "ok")
    thk_c = sum(1 for f in face_results if f.thickness_zone == "thick")
    sup_c = sum(1 for f in face_results if f.needs_support)

    g_min_w = round(float(min(all_min_walls)), 3) if all_min_walls else 0.0
    g_max_w = round(float(max(all_max_walls)), 3) if all_max_walls else 0.0

    # Process Readiness Traffic Lights
    if und_c > 0 or thn_c > 0:
        mold_st = "FAIL"
    elif ins_c > 0 or thk_c > 0:
        mold_st = "WARN"
    else:
        mold_st = "PASS"

    if und_c > 0:
        cnc_st = "WARN"  # Requires 5-axis, T-slot cutter, or multi-setup flip
    elif thn_c > 0:
        cnc_st = "WARN"
    else:
        cnc_st = "PASS"

    if thn_c > 0:
        p3d_st = "FAIL"
    elif sup_c > 0:
        p3d_st = "WARN"
    else:
        p3d_st = "PASS"

    # Weighted manufacturability score (0..100)
    score = 100
    score -= min(35, und_c * 10)
    score -= min(25, thn_c * 12)
    score -= min(18, ins_c * 4)
    score -= min(12, sup_c * 4)
    score -= min(10, thk_c * 2)
    score = max(10, score)

    recs: List[str] = []
    if und_c > 0:
        recs.append(f"Resolve {und_c} undercut face(s) relative to pull axis or plan side-action sliders / multi-setup CNC.")
    if ins_c > 0:
        recs.append(f"Add ≥ {min_draft_deg:.1f}° mold draft to {ins_c} vertical/low-draft wall face(s) for clean ejection.")
    if thn_c > 0:
        recs.append(f"Thicken {thn_c} thin wall face(s) (global min {g_min_w:.2f} mm < {min_wall_mm:.2f} mm limit).")
    if thk_c > 0:
        recs.append(f"Core out {thk_c} thick section(s) (> {max_wall_mm:.2f} mm) to reduce injection sink marks and cycle time.")
    if sup_c > 0:
        recs.append(f"{sup_c} overhang face(s) exceed {max_overhang_deg:.0f}° — enable 3D-print supports or chamfer undersides.")
    if not recs:
        recs.append("Part geometry passes all draft, wall-thickness, undercut, and 3D-print overhang checks!")

    summary = (
        f"DFM Score {score}/100 | Molding: {mold_st} | CNC: {cnc_st} | 3D Print: {p3d_st} | "
        f"Wall {g_min_w:.2f}–{g_max_w:.2f} mm | Undercuts: {und_c} | Thin: {thn_c} | Supports: {sup_c}"
    )

    return DfmAnalysisReport(
        object_name=str(obj.Name),
        object_label=str(getattr(obj, "Label", obj.Name)),
        pull_direction=(round(float(d_vec[0]), 3), round(float(d_vec[1]), 3), round(float(d_vec[2]), 3)),
        min_draft_req_deg=float(min_draft_deg),
        min_wall_mm=float(min_wall_mm),
        max_wall_mm=float(max_wall_mm),
        max_overhang_deg=float(max_overhang_deg),
        faces=face_results,
        positive_draft_count=pos_c,
        insufficient_draft_count=ins_c,
        straddle_face_count=str_c,
        undercut_face_count=und_c,
        parting_flat_count=flt_c,
        thin_wall_face_count=thn_c,
        ok_wall_face_count=okw_c,
        thick_wall_face_count=thk_c,
        support_face_count=sup_c,
        global_min_wall_mm=g_min_w,
        global_max_wall_mm=g_max_w,
        bounding_box_mm=(round(float(bb.XLength), 2), round(float(bb.YLength), 2), round(float(bb.ZLength), 2)),
        volume_cm3=round(float(getattr(shape, "Volume", 0.0)) / 1000.0, 2),
        surface_area_cm2=round(float(getattr(shape, "Area", 0.0)) / 100.0, 2),
        molding_status=mold_st,
        cnc_status=cnc_st,
        print3d_status=p3d_st,
        overall_score_pct=score,
        recommendations=recs,
        summary=summary,
    )


def apply_dfm_overlay(obj, report: DfmAnalysisReport, mode: str = "draft") -> None:
    """Apply vibrant opaque (alpha=1.0) per-face DFM heatmap colors to a FreeCAD solid non-destructively."""
    if not FreeCAD.GuiUp or obj is None or getattr(obj, "ViewObject", None) is None:
        return
    vo = obj.ViewObject
    doc_name = obj.Document.Name if getattr(obj, "Document", None) else ""
    key = f"{doc_name}:{obj.Name}"

    # Snapshot original colors once so Restore Colors is lossless
    if key not in _ORIGINAL_APPEARANCE_CACHE:
        try:
            orig_dc = list(vo.DiffuseColor) if hasattr(vo, "DiffuseColor") else None
        except Exception:
            orig_dc = None
        try:
            orig_sc = tuple(vo.ShapeColor) if hasattr(vo, "ShapeColor") else (0.80, 0.80, 0.80, 1.0)
        except Exception:
            orig_sc = (0.80, 0.80, 0.80, 1.0)
        try:
            orig_tr = int(vo.Transparency)
        except Exception:
            orig_tr = 0
        _ORIGINAL_APPEARANCE_CACHE[key] = {
            "DiffuseColor": orig_dc,
            "ShapeColor": orig_sc,
            "Transparency": orig_tr,
        }

    face_colors: List[Tuple[float, float, float, float]] = []
    for f in report.faces:
        if mode == "thickness":
            if f.thickness_zone == "thin":
                col = (0.93, 0.16, 0.22, 1.0)  # Crimson Red: thin wall failure
            elif f.thickness_zone == "thick":
                col = (0.96, 0.56, 0.10, 1.0)  # Deep Amber: thick sink-mark zone
            elif f.thickness_zone == "ok":
                col = (0.14, 0.78, 0.56, 1.0)  # Emerald Teal: nominal wall
            else:
                col = (0.58, 0.64, 0.72, 1.0)  # Neutral Slate
        elif mode == "overhang":
            if f.needs_support and f.overhang_deg >= 65.0:
                col = (0.93, 0.16, 0.22, 1.0)  # Crimson: horizontal bridge / severe overhang
            elif f.needs_support:
                col = (0.96, 0.58, 0.12, 1.0)  # Amber: moderate support overhang (45-65°)
            else:
                col = (0.18, 0.76, 0.48, 1.0)  # Green: self-supporting
        else:
            # Default "draft": Positive Draft (Green), Insufficient Draft (Yellow), Undercut (Red), Straddle (Magenta), Parting Flat (Blue-Grey)
            if f.draft_zone == "positive":
                col = (0.16, 0.78, 0.44, 1.0)
            elif f.draft_zone == "insufficient":
                col = (0.96, 0.80, 0.14, 1.0)
            elif f.draft_zone == "straddle":
                col = (0.84, 0.22, 0.86, 1.0)
            elif f.draft_zone == "negative":
                col = (0.93, 0.16, 0.22, 1.0)
            else:
                col = (0.48, 0.64, 0.84, 1.0)
        face_colors.append(col)

    if len(face_colors) == len(obj.Shape.Faces):
        vo.DiffuseColor = face_colors
        vo.Transparency = 0


def clear_dfm_overlay(obj) -> bool:
    """Restore original pre-DFM face colors on the target object."""
    if not FreeCAD.GuiUp or obj is None or getattr(obj, "ViewObject", None) is None:
        return False
    doc_name = obj.Document.Name if getattr(obj, "Document", None) else ""
    key = f"{doc_name}:{obj.Name}"
    saved = _ORIGINAL_APPEARANCE_CACHE.pop(key, None)
    if saved is None:
        return False
    vo = obj.ViewObject
    try:
        if saved["DiffuseColor"] is not None:
            vo.DiffuseColor = saved["DiffuseColor"]
        else:
            vo.ShapeColor = saved["ShapeColor"]
        vo.Transparency = saved["Transparency"]
        return True
    except Exception:
        return False


def export_dfm_report_html(report: DfmAnalysisReport, filepath: str) -> str:
    """Export a clean self-contained HTML DFM Manufacturability Report."""
    badge_bg = {"PASS": "#16a34a", "WARN": "#d97706", "FAIL": "#dc2626"}

    def _badge(lbl: str, st: str) -> str:
        bg = badge_bg.get(st, "#475569")
        return f"<span style='background:{bg};color:#fff;padding:3px 9px;border-radius:4px;font-weight:700'>{lbl}: {st}</span>"

    rows_html = []
    for f in report.faces:
        t_str = f"{f.min_thickness_mm:.2f} – {f.max_thickness_mm:.2f} mm" if f.min_thickness_mm > 0 else "—"
        rows_html.append(
            f"<tr><td>Face{f.face_index}</td><td>{_html.escape(f.surface_type)}</td>"
            f"<td>{f.area_mm2:.1f}</td><td>{f.draft_angle_deg:+.1f}° ({f.draft_zone})</td>"
            f"<td>{t_str} ({f.thickness_zone})</td><td>{f.overhang_deg:.1f}° {'⚠ Support' if f.needs_support else 'OK'}</td></tr>"
        )
    recs_html = "".join(f"<li>{_html.escape(r)}</li>" for r in report.recommendations)
    dx, dy, dz = report.bounding_box_mm
    doc_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>DFM Manufacturability Report — {_html.escape(report.object_label)}</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;margin:28px;line-height:1.45}}
.card{{background:#1e293b;border-radius:10px;padding:18px 22px;margin-bottom:18px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{padding:7px 10px;border-bottom:1px solid #334155;text-align:left}}
th{{background:#0f172a;color:#93c5fd}}
</style></head><body>
<div class="card">
  <h1 style="margin:0 0 8px 0">DFM Manufacturability Scorecard — {_html.escape(report.object_label)}</h1>
  <p style="margin:0 0 12px 0;color:#94a3b8">Overall Score: <strong style="color:#f8fafc">{report.overall_score_pct}/100</strong> &bull;
  Envelope: {dx:.1f} × {dy:.1f} × {dz:.1f} mm &bull; Volume: {report.volume_cm3:.2f} cm³ &bull;
  Pull Vector: {report.pull_direction}</p>
  <p>{_badge("Injection Molding", report.molding_status)} &nbsp; {_badge("CNC 3-Axis", report.cnc_status)} &nbsp; {_badge("3D Printing", report.print3d_status)}</p>
</div>
<div class="card">
  <h2 style="margin-top:0">Engineering Recommendations</h2>
  <ul>{recs_html}</ul>
</div>
<div class="card">
  <h2 style="margin-top:0">Per-Face Diagnostics ({len(report.faces)} Faces)</h2>
  <table><thead><tr><th>Face</th><th>Surface</th><th>Area (mm²)</th><th>Draft Angle</th><th>Wall Thickness</th><th>3D Overhang</th></tr></thead>
  <tbody>{"".join(rows_html)}</tbody></table>
</div></body></html>"""
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return filepath
