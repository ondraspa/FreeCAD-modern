# SPDX-License-Identifier: LGPL-2.1-or-later

"""Minimal-distortion LSCM + ARAP 2D membrane strip flattening and biaxial compensation."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import List, Optional, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu, spsolve


@dataclass
class FlattenedStrip:
    """Flattened 2D membrane panel in meters with nominal & compensated coordinates."""

    uv_nominal_m: np.ndarray  # (K, 2) 2D coords (warp aligned along +X, weft along +Y)
    uv_comp_m: np.ndarray  # (K, 2) shrunk by warp/weft compensation %
    local_triangles: np.ndarray  # (M_strip, 3) indices into uv arrays
    orig_vertex_indices: np.ndarray  # (K,) mapping back to source sliced mesh
    area_3d_m2: float
    area_2d_nominal_m2: float
    area_2d_comp_m2: float
    area_error_pct: float
    max_edge_strain_pct: float
    mean_edge_strain_pct: float
    comp_warp_pct: float
    comp_weft_pct: float
    length_m: float  # X span (warp / roll length direction)
    width_m: float  # Y span (weft / roll width direction)


def _local_isometric_triangles(
    pts3d: np.ndarray, tris: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute exact 2D isometric coordinates (x0=0, x1=(l01,0), x2=(u2,v2)) and areas per triangle."""
    n_tri = len(tris)
    iso = np.zeros((n_tri, 3, 2), dtype=np.float64)
    areas = np.zeros(n_tri, dtype=np.float64)

    p0 = pts3d[tris[:, 0]]
    p1 = pts3d[tris[:, 1]]
    p2 = pts3d[tris[:, 2]]
    e1 = p1 - p0
    e2 = p2 - p0

    l1 = np.maximum(np.linalg.norm(e1, axis=1), 1.0e-9)
    u_axis = e1 / l1[:, None]
    x2 = np.sum(e2 * u_axis, axis=1)
    perp = e2 - x2[:, None] * u_axis
    y2 = np.maximum(np.linalg.norm(perp, axis=1), 1.0e-9)

    iso[:, 1, 0] = l1
    iso[:, 2, 0] = x2
    iso[:, 2, 1] = y2
    areas = 0.5 * l1 * y2
    return iso, areas


def _lscm_initialize(
    pts3d: np.ndarray, tris: np.ndarray, iso: np.ndarray, areas: np.ndarray
) -> np.ndarray:
    """Compute Least Squares Conformal Map (LSCM) initial 2D parameterization (exact scale)."""
    n_v = len(pts3d)
    n_t = len(tris)
    if n_v < 3 or n_t == 0:
        return np.zeros((n_v, 2), dtype=np.float64)

    # Pick two maximally separated vertices as LSCM scale pins (preserves exact chord scale!)
    # Use PCA primary axis of strip for deterministic end-to-end pinning
    centered = pts3d - np.mean(pts3d, axis=0)
    _, _, vh = np.linalg.svd(centered, full_matrices=False)
    proj_axis = centered @ vh[0]
    pin_a = int(np.argmin(proj_axis))
    pin_b = int(np.argmax(proj_axis))
    if pin_a == pin_b:
        pin_b = (pin_a + 1) % n_v
    chord = max(float(np.linalg.norm(pts3d[pin_b] - pts3d[pin_a])), 1.0e-4)

    # Build LSCM sparse real system M * [u_0..u_{n-1}, v_0..v_{n-1}]^T = 0
    # For each triangle with local coords (x0,y0),(x1,y1),(x2,y2) and d = sqrt(2*Area):
    #   Re: sum_k (dx_k u_k - dy_k v_k) = 0   where dx_k = x_{k+2} - x_{k+1}, dy_k = y_{k+2} - y_{k+1}
    #   Im: sum_k (dy_k u_k + dx_k v_k) = 0
    rows: List[int] = []
    cols: List[int] = []
    vals: List[float] = []

    for t_idx in range(n_t):
        i0, i1, i2 = int(tris[t_idx, 0]), int(tris[t_idx, 1]), int(tris[t_idx, 2])
        x0, y0 = iso[t_idx, 0]
        x1, y1 = iso[t_idx, 1]
        x2, y2 = iso[t_idx, 2]
        denom = max(math.sqrt(2.0 * areas[t_idx]), 1.0e-7)

        # Standard LSCM coefficients W_k = (x_{k+2} - x_{k+1}) + i (y_{k+2} - y_{k+1})
        w_re = ((x2 - x1) / denom, (x0 - x2) / denom, (x1 - x0) / denom)
        w_im = ((y2 - y1) / denom, (y0 - y2) / denom, (y1 - y0) / denom)
        r_re = 2 * t_idx
        r_im = 2 * t_idx + 1

        for vid, wr, wi in ((i0, w_re[0], w_im[0]), (i1, w_re[1], w_im[1]), (i2, w_re[2], w_im[2])):
            # Row r_re: wr * u - wi * v
            rows.extend([r_re, r_re])
            cols.extend([vid, n_v + vid])
            vals.extend([wr, -wi])
            # Row r_im: wi * u + wr * v
            rows.extend([r_im, r_im])
            cols.extend([vid, n_v + vid])
            vals.extend([wi, wr])

    A_full = sparse.csc_matrix((vals, (rows, cols)), shape=(2 * n_t, 2 * n_v))

    # Pin u_a=0, v_a=0, u_b=chord, v_b=0
    pinned_cols = [pin_a, n_v + pin_a, pin_b, n_v + pin_b]
    pinned_vals = np.array([0.0, 0.0, chord, 0.0], dtype=np.float64)
    pinned_set = set(pinned_cols)
    free_cols = [c for c in range(2 * n_v) if c not in pinned_set]

    if not free_cols:
        uv = np.zeros((n_v, 2), dtype=np.float64)
        uv[pin_b, 0] = chord
        return uv

    A_f = A_full[:, free_cols]
    A_p = A_full[:, pinned_cols]
    rhs = -(A_f.T @ (A_p @ pinned_vals))
    H = (A_f.T @ A_f) + sparse.eye(len(free_cols), format="csc") * 1.0e-10
    sol_f = spsolve(H, rhs)

    sol = np.zeros(2 * n_v, dtype=np.float64)
    sol[free_cols] = sol_f
    sol[pinned_cols] = pinned_vals
    uv = np.column_stack([sol[:n_v], sol[n_v:]])

    # Ensure positive orientation (signed area > 0)
    u0, u1, u2 = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
    signed_a = 0.5 * np.sum((u1[:, 0] - u0[:, 0]) * (u2[:, 1] - u0[:, 1]) - (u1[:, 1] - u0[:, 1]) * (u2[:, 0] - u0[:, 0]))
    if signed_a < 0.0:
        uv[:, 1] *= -1.0
    return uv


def _arap_polish(
    uv_init: np.ndarray,
    tris: np.ndarray,
    iso: np.ndarray,
    areas: np.ndarray,
    iterations: int = 18,
) -> np.ndarray:
    """Local-Global As-Rigid-As-Possible (ARAP) isometric flattening polish."""
    n_v = len(uv_init)
    n_t = len(tris)
    if n_v < 3 or n_t == 0:
        return uv_init.copy()

    # Precompute cotangent weights per triangle half-edge (clamped positive for guaranteed SPD!)
    cot_w = np.zeros((n_t, 3), dtype=np.float64)
    # Edge indices in triangle: e0=(1,2), e1=(2,0), e2=(0,1); opposite vertex is 0, 1, 2
    edges_local = ((1, 2, 0), (2, 0, 1), (0, 1, 2))
    for k, (ia, ib, io) in enumerate(edges_local):
        va = iso[:, ia] - iso[:, io]
        vb = iso[:, ib] - iso[:, io]
        dot = np.sum(va * vb, axis=1)
        cross = np.abs(va[:, 0] * vb[:, 1] - va[:, 1] * vb[:, 0])
        cot = dot / np.maximum(cross, 1.0e-8)
        cot_w[:, k] = np.clip(cot, 0.05, 50.0)

    # Assemble fixed Laplacian matrix L (pinned vertex 0 to eliminate translation nullspace)
    rows: List[int] = []
    cols: List[int] = []
    vals: List[float] = []
    diag = np.zeros(n_v, dtype=np.float64)

    for t_idx in range(n_t):
        t = tris[t_idx]
        for k, (ia, ib, _) in enumerate(edges_local):
            u_id, v_id = int(t[ia]), int(t[ib])
            w = float(cot_w[t_idx, k])
            rows.extend([u_id, v_id])
            cols.extend([v_id, u_id])
            vals.extend([-w, -w])
            diag[u_id] += w
            diag[v_id] += w

    for i in range(n_v):
        rows.append(i)
        cols.append(i)
        vals.append(diag[i] if diag[i] > 1.0e-12 else 1.0)

    L = sparse.csc_matrix((vals, (rows, cols)), shape=(n_v, n_v))
    # Pin vertex 0 at (0, 0) via exact row/col slicing
    free = np.arange(1, n_v, dtype=np.int32)
    L_ff = L[free][:, free]
    lu = splu(L_ff)

    uv = uv_init.copy()
    uv -= uv[0]

    for _ in range(iterations):
        # Local step: optimal 2x2 SO(2) rotation per triangle aligning iso -> current uv
        rhs = np.zeros((n_v, 2), dtype=np.float64)
        for t_idx in range(n_t):
            t = tris[t_idx]
            S = np.zeros((2, 2), dtype=np.float64)
            for k, (ia, ib, _) in enumerate(edges_local):
                w = cot_w[t_idx, k]
                dx_3d = iso[t_idx, ib] - iso[t_idx, ia]
                dx_2d = uv[t[ib]] - uv[t[ia]]
                S += w * np.outer(dx_3d, dx_2d)

            U, _, Vt = np.linalg.svd(S)
            R = Vt.T @ U.T
            if np.linalg.det(R) < 0.0:
                Vt[-1, :] *= -1.0
                R = Vt.T @ U.T

            for k, (ia, ib, _) in enumerate(edges_local):
                w = cot_w[t_idx, k]
                rot_e = R @ (iso[t_idx, ib] - iso[t_idx, ia])
                rhs[t[ib]] += w * rot_e
                rhs[t[ia]] -= w * rot_e

        # Global step: solve L_ff * uv_free = rhs_free (uv[0] stays at (0, 0))
        uv[free, 0] = lu.solve(rhs[free, 0])
        uv[free, 1] = lu.solve(rhs[free, 1])

    return uv


def flatten_strip_lscm_arap(
    nodes_3d: np.ndarray,
    strip_tris: np.ndarray,
    strip_warp_dirs: Optional[np.ndarray] = None,
    comp_warp_pct: float = 1.0,
    comp_weft_pct: float = 1.6,
    arap_iterations: int = 18,
) -> FlattenedStrip:
    """Flatten a 3D membrane strip into minimal-strain 2D UV coordinates with warp/weft compensation."""
    uniq_verts, inv = np.unique(strip_tris.ravel(), return_inverse=True)
    local_tris = inv.reshape(-1, 3).astype(np.int32)
    pts3d = nodes_3d[uniq_verts]

    iso, areas_3d = _local_isometric_triangles(pts3d, local_tris)
    area_3d_total = float(np.sum(areas_3d))

    uv_lscm = _lscm_initialize(pts3d, local_tris, iso, areas_3d)
    uv_nom = _arap_polish(uv_lscm, local_tris, iso, areas_3d, iterations=arap_iterations)

    # Rotate 2D panel so area-weighted Warp axis aligns with +X (fabric roll length direction)
    # Fallback to PCA major axis so narrow strips always run cleanly along roll length!
    warp_2d_sum = np.zeros(2, dtype=np.float64)
    if strip_warp_dirs is not None and len(strip_warp_dirs) == len(local_tris):
        for t_idx in range(len(local_tris)):
            i0, i1, i2 = int(local_tris[t_idx, 0]), int(local_tris[t_idx, 1]), int(local_tris[t_idx, 2])
            p0, p1, p2 = pts3d[i0], pts3d[i1], pts3d[i2]
            e1, e2 = p1 - p0, p2 - p0
            # Express warp vector in triangle barycentric basis (e1, e2)
            G = np.array([[np.dot(e1, e1), np.dot(e1, e2)], [np.dot(e1, e2), np.dot(e2, e2)]])
            w3 = strip_warp_dirs[t_idx]
            if abs(np.linalg.det(G)) > 1.0e-12:
                ab = np.linalg.solve(G, np.array([np.dot(e1, w3), np.dot(e2, w3)]))
                u_e1 = uv_nom[i1] - uv_nom[i0]
                u_e2 = uv_nom[i2] - uv_nom[i0]
                w2 = ab[0] * u_e1 + ab[1] * u_e2
                wn = float(np.linalg.norm(w2))
                if wn > 1.0e-8:
                    warp_2d_sum += areas_3d[t_idx] * (w2 / wn)

    # Orient long dimension along +X (roll length) while respecting warp direction if well-defined
    uv_centered = uv_nom - np.mean(uv_nom, axis=0)
    _, _, vh2 = np.linalg.svd(uv_centered, full_matrices=False)
    pca_axis = vh2[0]
    if np.linalg.norm(warp_2d_sum) > 0.25 * area_3d_total:
        w_dir = warp_2d_sum / np.linalg.norm(warp_2d_sum)
        # If warp is nearly perpendicular to strip length, align strip length along +X so it fits inside roll width!
        axis_x = w_dir if abs(float(np.dot(w_dir, pca_axis))) > 0.55 else pca_axis
    else:
        axis_x = pca_axis

    angle = math.atan2(axis_x[1], axis_x[0])
    ca, sa = math.cos(-angle), math.sin(-angle)
    R_align = np.array([[ca, -sa], [sa, ca]], dtype=np.float64)
    uv_nom = (uv_nom @ R_align.T)
    # Shift bounding box min to (0, 0)
    uv_nom -= np.min(uv_nom, axis=0)

    # Compute nominal 2D area and exact edge-length strain diagnostics
    u0, u1, u2 = uv_nom[local_tris[:, 0]], uv_nom[local_tris[:, 1]], uv_nom[local_tris[:, 2]]
    areas_2d_nom = 0.5 * np.abs(
        (u1[:, 0] - u0[:, 0]) * (u2[:, 1] - u0[:, 1]) - (u1[:, 1] - u0[:, 1]) * (u2[:, 0] - u0[:, 0])
    )
    area_2d_nom = float(np.sum(areas_2d_nom))
    area_err_pct = 100.0 * abs(area_2d_nom - area_3d_total) / max(area_3d_total, 1.0e-8)

    edge_pairs = np.vstack([local_tris[:, [0, 1]], local_tris[:, [1, 2]], local_tris[:, [2, 0]]])
    edge_pairs = np.unique(np.sort(edge_pairs, axis=1), axis=0)
    l3d = np.maximum(np.linalg.norm(pts3d[edge_pairs[:, 1]] - pts3d[edge_pairs[:, 0]], axis=1), 1.0e-8)
    l2d = np.linalg.norm(uv_nom[edge_pairs[:, 1]] - uv_nom[edge_pairs[:, 0]], axis=1)
    edge_strains = 100.0 * np.abs(l2d - l3d) / l3d
    max_strain = float(np.max(edge_strains)) if len(edge_strains) else 0.0
    mean_strain = float(np.mean(edge_strains)) if len(edge_strains) else 0.0

    # Apply exact biaxial Warp (X) and Weft (Y) fabric compensation %
    sx = 1.0 - max(0.0, min(15.0, float(comp_warp_pct))) / 100.0
    sy = 1.0 - max(0.0, min(15.0, float(comp_weft_pct))) / 100.0
    uv_comp = uv_nom.copy()
    uv_comp[:, 0] *= sx
    uv_comp[:, 1] *= sy
    uv_comp -= np.min(uv_comp, axis=0)

    area_2d_comp = area_2d_nom * sx * sy
    spans = np.max(uv_comp, axis=0) - np.min(uv_comp, axis=0)

    return FlattenedStrip(
        uv_nominal_m=uv_nom,
        uv_comp_m=uv_comp,
        local_triangles=local_tris,
        orig_vertex_indices=uniq_verts,
        area_3d_m2=area_3d_total,
        area_2d_nominal_m2=area_2d_nom,
        area_2d_comp_m2=area_2d_comp,
        area_error_pct=area_err_pct,
        max_edge_strain_pct=max_strain,
        mean_edge_strain_pct=mean_strain,
        comp_warp_pct=float(comp_warp_pct),
        comp_weft_pct=float(comp_weft_pct),
        length_m=float(spans[0]),
        width_m=float(spans[1]),
    )
