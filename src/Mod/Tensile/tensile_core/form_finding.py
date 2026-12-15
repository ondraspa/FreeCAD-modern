# SPDX-License-Identifier: LGPL-2.1-or-later

"""Hybrid Force Density Method (FDM) + Nonlinear Dynamic Relaxation (DR) form-finding engine."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

from .materials import get_membrane_material, get_pole_material
from .mesh_model import TensileMesh


@dataclass
class PoleBendCheck:
    """Elastic bending verification for a flexible bending-active tent pole."""

    pole_name: str
    pole_material_id: str
    min_radius_mm: float
    allowable_radius_mm: float
    peak_bending_stress_mpa: float
    yield_mpa: float
    ok: bool


@dataclass
class FormFindingResult:
    """Outputs and real-time geometric diagnostics from tensile form-finding."""

    mesh: TensileMesh
    converged: bool
    fdm_used: bool
    dr_iterations: int
    residual_ratio: float
    surface_area_m2: float
    cable_lengths_m: Dict[str, float] = field(default_factory=dict)
    cable_sags_pct: Dict[str, float] = field(default_factory=dict)
    gaussian_curvature: np.ndarray = field(default_factory=lambda: np.zeros(0))
    mean_curvature: np.ndarray = field(default_factory=lambda: np.zeros(0))
    anticlastic_fraction: float = 0.0
    ponding_node_indices: List[int] = field(default_factory=list)
    ponding_warning: bool = False
    pole_checks: List[PoleBendCheck] = field(default_factory=list)
    diagnostics: str = ""

    def summary_dict(self) -> Dict[str, object]:
        return {
            "converged": self.converged,
            "fdm_used": self.fdm_used,
            "dr_iterations": self.dr_iterations,
            "residual_ratio": round(self.residual_ratio, 6),
            "surface_area_m2": round(self.surface_area_m2, 3),
            "cable_lengths_m": {k: round(v, 3) for k, v in self.cable_lengths_m.items()},
            "cable_sags_pct": {k: round(v, 2) for k, v in self.cable_sags_pct.items()},
            "anticlastic_fraction": round(self.anticlastic_fraction, 3),
            "ponding_warning": self.ponding_warning,
            "ponding_node_count": len(self.ponding_node_indices),
            "pole_checks": [
                {
                    "pole_name": c.pole_name,
                    "min_radius_mm": round(c.min_radius_mm, 1),
                    "allowable_radius_mm": round(c.allowable_radius_mm, 1),
                    "peak_bending_stress_mpa": round(c.peak_bending_stress_mpa, 1),
                    "ok": c.ok,
                }
                for c in self.pole_checks
            ],
            "diagnostics": self.diagnostics,
        }


def _measure_cable_geometry(mesh: TensileMesh) -> Tuple[Dict[str, float], Dict[str, float]]:
    """Measure exact 3D arc length (m) and midpoint scallop sag (%) of every cable chain."""
    lengths: Dict[str, float] = {}
    sags: Dict[str, float] = {}
    for c in mesh.edge_cables:
        idx = c.node_indices
        if len(idx) < 2:
            lengths[c.name] = 0.0
            sags[c.name] = 0.0
            continue
        pts = mesh.nodes[idx]
        seg_lens = np.linalg.norm(pts[1:] - pts[:-1], axis=1)
        lengths[c.name] = float(np.sum(seg_lens))

        # Maximum perpendicular offset from straight chord between endpoints
        p_start = pts[0]
        p_end = pts[-1]
        chord = p_end - p_start
        chord_len = float(np.linalg.norm(chord))
        if chord_len < 1.0e-6 or len(idx) < 3:
            sags[c.name] = 0.0
        else:
            u = chord / chord_len
            rel = pts[1:-1] - p_start
            proj = np.outer(np.sum(rel * u, axis=1), u)
            perp = np.linalg.norm(rel - proj, axis=1)
            sags[c.name] = float(100.0 * np.max(perp) / chord_len)
    return lengths, sags


def solve_fdm(mesh: TensileMesh) -> TensileMesh:
    """Stage 1: Sparse linear Force Density Method (FDM) equilibrium solver.

    Solves (C_f^T Q C_f) X_f = P_f - (C_f^T Q C_p) X_p in milliseconds.
    """
    out = mesh.copy()
    n_nodes = len(out.nodes)
    fixed_set = set(out.fixed_nodes)
    free_indices = [i for i in range(n_nodes) if i not in fixed_set]
    if not free_indices:
        return out

    edges = out.unique_edges()
    # Map edge pair -> force density q [kN/m]
    q_mem = max(0.2, 0.5 * (out.prestress_warp_kn_m + out.prestress_weft_kn_m))
    edge_q: Dict[Tuple[int, int], float] = {}
    for a, b in edges:
        edge_q[(int(a), int(b))] = q_mem

    # Boost force density along tensioned cables proportional to cable tension / avg seg length
    for c in out.edge_cables:
        pts = out.nodes[c.node_indices]
        seg_lens = np.linalg.norm(pts[1:] - pts[:-1], axis=1)
        avg_seg = max(float(np.mean(seg_lens)) if len(seg_lens) else 0.5, 0.05)
        q_c = max(q_mem * 1.5, float(c.target_tension_kn) / avg_seg)
        for k in range(len(c.node_indices) - 1):
            a, b = int(c.node_indices[k]), int(c.node_indices[k + 1])
            key = (a, b) if a < b else (b, a)
            edge_q[key] = edge_q.get(key, 0.0) + q_c

    # Assemble sparse Laplacian L = C^T Q C
    rows: List[int] = []
    cols: List[int] = []
    vals: List[float] = []
    diag = np.zeros(n_nodes, dtype=np.float64)
    for (a, b), q in edge_q.items():
        rows.extend([a, b])
        cols.extend([b, a])
        vals.extend([-q, -q])
        diag[a] += q
        diag[b] += q
    for i in range(n_nodes):
        rows.append(i)
        cols.append(i)
        vals.append(diag[i] if diag[i] > 1.0e-12 else 1.0)

    L = sparse.csc_matrix((vals, (rows, cols)), shape=(n_nodes, n_nodes))

    # Optional pneumatic nodal pressure load (kN)
    P = np.zeros((n_nodes, 3), dtype=np.float64)
    if abs(out.internal_pressure_pa) > 1.0e-6:
        p_kn_m2 = out.internal_pressure_pa * 1.0e-3
        areas, normals = out.triangle_areas_and_normals()
        tri_f = (p_kn_m2 * areas / 3.0)[:, None] * normals
        for v_slot in range(3):
            np.add.at(P, out.triangles[:, v_slot], tri_f)

    free_arr = np.asarray(free_indices, dtype=np.int32)
    fixed_arr = np.asarray(out.fixed_nodes, dtype=np.int32)

    L_ff = L[free_arr][:, free_arr]
    rhs = P[free_arr]
    if len(fixed_arr) > 0:
        L_fp = L[free_arr][:, fixed_arr]
        rhs = rhs - L_fp.dot(out.nodes[fixed_arr])

    X_f = spsolve(L_ff, rhs)
    if X_f.ndim == 1:
        X_f = X_f.reshape(-1, 3)
    out.nodes[free_arr] = X_f
    return out


def _compute_warp_weft_frames(
    nodes: np.ndarray, triangles: np.ndarray, ref_warp: np.ndarray
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (areas, normals, warp_unit, weft_unit) updated on current deformed triangles."""
    p0 = nodes[triangles[:, 0]]
    p1 = nodes[triangles[:, 1]]
    p2 = nodes[triangles[:, 2]]
    cross = np.cross(p1 - p0, p2 - p0)
    mag = np.linalg.norm(cross, axis=1)
    areas = 0.5 * mag
    normals = cross / np.maximum(mag[:, None], 1.0e-12)

    # Project reference warp onto current triangle plane
    proj = ref_warp - np.sum(ref_warp * normals, axis=1, keepdims=True) * normals
    p_len = np.linalg.norm(proj, axis=1, keepdims=True)
    # Fallback to triangle edge 0->1 if degenerate
    fallback = p1 - p0
    fallback /= np.maximum(np.linalg.norm(fallback, axis=1, keepdims=True), 1.0e-12)
    w_unit = np.where(p_len > 1.0e-6, proj / np.maximum(p_len, 1.0e-12), fallback)
    f_unit = np.cross(normals, w_unit)
    f_unit /= np.maximum(np.linalg.norm(f_unit, axis=1, keepdims=True), 1.0e-12)
    return areas, normals, w_unit, f_unit


def _compute_curvatures_and_ponding(
    mesh: TensileMesh,
) -> Tuple[np.ndarray, np.ndarray, float, List[int]]:
    """Compute discrete Gaussian K & Mean H curvature and detect rainwater ponding risk."""
    n_nodes = len(mesh.nodes)
    tris = mesh.triangles
    nodes = mesh.nodes

    p0 = nodes[tris[:, 0]]
    p1 = nodes[tris[:, 1]]
    p2 = nodes[tris[:, 2]]
    areas, normals = mesh.triangle_areas_and_normals()

    # Interior vertex angles for Gauss-Bonnet angle defect
    def _angle(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        un = u / np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1.0e-12)
        vn = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1.0e-12)
        return np.arccos(np.clip(np.sum(un * vn, axis=1), -1.0, 1.0))

    a0 = _angle(p1 - p0, p2 - p0)
    a1 = _angle(p2 - p1, p0 - p1)
    a2 = _angle(p0 - p2, p1 - p2)

    angle_sum = np.zeros(n_nodes, dtype=np.float64)
    node_area = np.zeros(n_nodes, dtype=np.float64)
    node_normal = np.zeros((n_nodes, 3), dtype=np.float64)

    for v_slot, ang in ((0, a0), (1, a1), (2, a2)):
        np.add.at(angle_sum, tris[:, v_slot], ang)
        np.add.at(node_area, tris[:, v_slot], areas / 3.0)
        np.add.at(node_normal, tris[:, v_slot], normals * (areas / 3.0)[:, None])

    node_normal /= np.maximum(np.linalg.norm(node_normal, axis=1, keepdims=True), 1.0e-12)

    # Identify boundary nodes
    b_edges = mesh.boundary_edges()
    boundary_set = set(int(i) for i in b_edges.ravel()) if len(b_edges) else set()
    fixed_set = set(mesh.fixed_nodes)

    gauss_k = np.zeros(n_nodes, dtype=np.float64)
    for i in range(n_nodes):
        if i not in boundary_set and node_area[i] > 1.0e-8:
            gauss_k[i] = (2.0 * math.pi - angle_sum[i]) / node_area[i]

    # Discrete mean curvature vector via uniform/area-weighted Laplacian
    adj: List[set] = [set() for _ in range(n_nodes)]
    for t in tris:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        adj[a].update((b, c))
        adj[b].update((a, c))
        adj[c].update((a, b))

    mean_h = np.zeros(n_nodes, dtype=np.float64)
    ponding_nodes: List[int] = []
    interior_count = 0
    anticlastic_count = 0

    for i in range(n_nodes):
        if i in boundary_set or not adj[i]:
            continue
        nbrs = list(adj[i])
        lap = np.mean(nodes[nbrs], axis=0) - nodes[i]
        # Signed mean curvature approx along outward normal
        mean_h[i] = -float(np.dot(lap, node_normal[i])) / max(math.sqrt(node_area[i]), 1.0e-4)
        interior_count += 1
        if gauss_k[i] < 1.0e-3:
            anticlastic_count += 1

        # Ponding risk check (only on upper roof surfaces, skipping lower foil of double-layer cushions)
        if i not in fixed_set and node_normal[i, 2] > 0.25:
            z_self = nodes[i, 2]
            z_nbrs = nodes[nbrs, 2]
            # Local Z pocket (lower than every neighbor by >= 8 mm) -> rainwater trapped!
            if np.all(z_nbrs > z_self + 0.008):
                ponding_nodes.append(i)

    anti_frac = (anticlastic_count / float(interior_count)) if interior_count > 0 else 1.0
    return gauss_k, mean_h, anti_frac, ponding_nodes


def _check_bending_poles(mesh: TensileMesh) -> List[PoleBendCheck]:
    """Compute minimum bend radius & peak bending stress along every bending-active pole."""
    checks: List[PoleBendCheck] = []
    for pole in mesh.poles:
        if not pole.is_bending_active or len(pole.node_indices) < 3:
            continue
        pmat = get_pole_material(pole.pole_id)
        pts = mesh.nodes[pole.node_indices]
        max_kappa = 0.0
        for m in range(1, len(pts) - 1):
            e1 = pts[m] - pts[m - 1]
            e2 = pts[m + 1] - pts[m]
            l1 = max(float(np.linalg.norm(e1)), 1.0e-6)
            l2 = max(float(np.linalg.norm(e2)), 1.0e-6)
            t1 = e1 / l1
            t2 = e2 / l2
            l_avg = 0.5 * (l1 + l2)
            kappa = float(np.linalg.norm(t2 - t1)) / max(l_avg, 1.0e-6)
            if kappa > max_kappa:
                max_kappa = kappa

        min_r_mm = (1000.0 / max_kappa) if max_kappa > 1.0e-6 else 1.0e6
        # sigma = E * c * kappa; E [GPa -> MPa = *1e3], c [mm -> m = *1e-3] => E_gpa * c_mm * kappa
        c_mm = 0.5 * pmat.outer_diam_mm
        peak_sigma_mpa = pmat.e_gpa * c_mm * max_kappa
        ok = (min_r_mm >= pmat.min_bend_radius_mm) and (peak_sigma_mpa <= 0.85 * pmat.yield_mpa)
        checks.append(
            PoleBendCheck(
                pole_name=pole.name,
                pole_material_id=pmat.id,
                min_radius_mm=min_r_mm,
                allowable_radius_mm=pmat.min_bend_radius_mm,
                peak_bending_stress_mpa=peak_sigma_mpa,
                yield_mpa=pmat.yield_mpa,
                ok=ok,
            )
        )
    return checks


def solve_form_finding(
    mesh: TensileMesh,
    max_dr_iterations: int = 900,
    tol: float = 2.0e-4,
    use_fdm_init: bool = True,
    match_target_sag: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> FormFindingResult:
    """Run hybrid Sparse FDM -> Nonlinear Dynamic Relaxation with kinetic damping.

    Handles orthotropic warp/weft membrane prestress, scalloped edge/ridge/valley cables,
    pneumatic internal pressure (with elastic foil stabilization), and 3-node Euler-Bernoulli
    elastic bending-active tent poles!
    """
    has_bending_poles = any(p.is_bending_active and len(p.node_indices) >= 3 for p in mesh.poles)
    run_fdm = bool(use_fdm_init and not has_bending_poles)
    if progress_cb is not None:
        progress_cb(
            5,
            f"Initializing FDM+DR Form-Finding ({mesh.preset_type}): {len(mesh.nodes)} nodes, "
            f"{len(mesh.triangles)} tris, warp/weft={mesh.prestress_warp_kn_m:.2f}/{mesh.prestress_weft_kn_m:.2f} kN/m",
        )
        if run_fdm:
            progress_cb(12, "Stage 1/3: Solving sparse linear Force Density Method (FDM) initial equilibrium...")

    work = solve_fdm(mesh) if run_fdm else mesh.copy()
    mat = get_membrane_material(work.material_id)
    if progress_cb is not None:
        progress_cb(
            20,
            f"Stage 2/3: Launching Nonlinear Dynamic Relaxation ({mat.name}, max {max(max_dr_iterations, 2400) if has_bending_poles else max_dr_iterations} iters)...",
        )

    n_nodes = len(work.nodes)
    tris = work.triangles
    n_tri = len(tris)
    fixed_mask = np.zeros(n_nodes, dtype=bool)
    if work.fixed_nodes:
        fixed_mask[work.fixed_nodes] = True

    # Reference initial areas (used for elastic stabilization of pneumatic cushions)
    ref_areas, _ = work.triangle_areas_and_normals()
    ref_areas = np.maximum(ref_areas, 1.0e-8)

    # Prestress in N/m
    nw_0 = max(10.0, float(work.prestress_warp_kn_m) * 1000.0)
    nf_0 = max(10.0, float(work.prestress_weft_kn_m) * 1000.0)
    e_mem_n_m = 0.5 * (mat.e_warp_kn_m + mat.e_weft_kn_m) * 1000.0
    p_int = float(work.internal_pressure_pa)
    ref_warp = (
        work.warp_dirs.copy()
        if work.warp_dirs is not None and len(work.warp_dirs) == n_tri
        else work.compute_default_warp_dirs()
    )

    # Unique interior edges for gentle tangential URS mesh regularization (prevents sliver collapse
    # without disturbing normal equilibrium shape!)
    all_edges = work.unique_edges()
    edge_a = all_edges[:, 0]
    edge_b = all_edges[:, 1]
    k_urs_tan = 0.08 * 0.5 * (nw_0 + nf_0)

    # Pre-extract cable segment arrays and live cable tensions (N)
    cable_tensions_n = [max(25.0, float(c.target_tension_kn) * 1000.0) for c in work.edge_cables]
    cable_segs: List[Tuple[np.ndarray, np.ndarray]] = []
    for c in work.edge_cables:
        idx = np.asarray(c.node_indices, dtype=np.int32)
        if len(idx) >= 2:
            cable_segs.append((idx[:-1], idx[1:]))
        else:
            cable_segs.append((np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32)))

    # Pre-extract bending-active pole properties (keep exact initial segment rest lengths!)
    bending_poles = []
    for pole in work.poles:
        if pole.is_bending_active and len(pole.node_indices) >= 3:
            pmat = get_pole_material(pole.pole_id)
            p_idx = np.asarray(pole.node_indices, dtype=np.int32)
            init_seg_lens = np.linalg.norm(work.nodes[p_idx[1:]] - work.nodes[p_idx[:-1]], axis=1)
            init_total = float(np.sum(init_seg_lens))
            scale = (pole.rest_length_m / init_total) if (pole.rest_length_m > 1.0e-6 and init_total > 1.0e-6) else 1.0
            seg_rest_arr = np.maximum(init_seg_lens * scale, 0.05)
            avg_sr = float(np.mean(seg_rest_arr))
            ei = max(1.0, pmat.ei_n_m2)
            # Well-conditioned axial stiffness preserves pole length within <1% while converging fast in DR
            k_axial = min(pmat.ea_n / max(avg_sr, 0.05), 14.0 * ei / max(avg_sr**3, 1.0e-4))
            bending_poles.append((p_idx, seg_rest_arr, ei, k_axial))

    # Pre-extract active guy-ropes connected to free nodes (e.g., tunnel tent hoops)
    active_guys = []
    for g in work.guy_cables:
        tn = int(g.top_node)
        if 0 <= tn < n_nodes and not fixed_mask[tn]:
            anchor = np.asarray(g.anchor_xyz_m, dtype=np.float64)
            l0 = max(float(np.linalg.norm(work.nodes[tn] - anchor)), 0.1)
            t0 = max(20.0, float(g.prestress_kn) * 1000.0)
            k_guy = max(400.0, 25.0 * t0 / l0)
            active_guys.append((tn, anchor, l0, t0, k_guy))

    eff_max_iters = max(max_dr_iterations, 2400) if has_bending_poles else max_dr_iterations

    def _compute_inv_mass(cur_x: np.ndarray) -> np.ndarray:
        stiff = np.zeros(n_nodes, dtype=np.float64)
        cur_areas, _ = _compute_warp_weft_frames(cur_x, tris, ref_warp)[:2]
        h_tri = np.maximum(np.sqrt(np.maximum(cur_areas, 1.0e-6)), 0.05)
        k_mem = (max(nw_0, nf_0) + (0.35 * e_mem_n_m if abs(p_int) > 1.0e-3 else 0.0)) / h_tri
        for v_slot in range(3):
            np.add.at(stiff, tris[:, v_slot], 1.8 * k_mem)
        np.add.at(stiff, edge_a, 2.0 * k_urs_tan)
        np.add.at(stiff, edge_b, 2.0 * k_urs_tan)

        for c_idx, (sa, sb) in enumerate(cable_segs):
            if len(sa) == 0:
                continue
            seg_l = np.maximum(np.linalg.norm(cur_x[sb] - cur_x[sa], axis=1), 0.05)
            k_c = 2.2 * cable_tensions_n[c_idx] / seg_l
            np.add.at(stiff, sa, k_c)
            np.add.at(stiff, sb, k_c)

        for p_idx, seg_rest_arr, ei, k_axial in bending_poles:
            min_sr = max(float(np.min(seg_rest_arr)), 0.05)
            k_b = 18.0 * ei / (min_sr**3)
            np.add.at(stiff, p_idx, 4.2 * k_axial + k_b)

        for tn, _anchor, _l0, _t0, k_guy in active_guys:
            stiff[tn] += 2.0 * k_guy

        stiff = np.maximum(stiff, 50.0)
        im = 1.0 / (1.25 * stiff)
        im[fixed_mask] = 0.0
        return im

    X = work.nodes.copy()
    inv_mass = _compute_inv_mass(X)
    V = np.zeros_like(X)
    prev_ke = 0.0
    converged = False
    residual_ratio = 1.0
    iters_done = 0

    avg_edge = float(np.mean(np.maximum(np.sqrt(ref_areas), 0.05))) if len(ref_areas) else 0.5
    f_scale = max(max(nw_0, nf_0) * avg_edge, 50.0)
    if bending_poles:
        f_scale = max(
            f_scale,
            max(ei / max(float(np.mean(sr)) ** 2, 0.01) for _, sr, ei, _ in bending_poles) * 0.4,
        )

    for it in range(1, eff_max_iters + 1):
        iters_done = it
        R = np.zeros_like(X)

        # 1. Orthotropic membrane CST prestress forces
        areas, normals, w_unit, f_unit = _compute_warp_weft_frames(X, tris, ref_warp)
        areas_safe = np.maximum(areas, 1.0e-10)

        if abs(p_int) > 1.0e-3:
            stretch = np.maximum(0.0, np.sqrt(areas_safe / ref_areas) - 1.0)
            nw = nw_0 + e_mem_n_m * stretch
            nf = nf_0 + e_mem_n_m * stretch
        else:
            nw = nw_0
            nf = nf_0

        x0 = X[tris[:, 0]]
        x1 = X[tris[:, 1]]
        x2 = X[tris[:, 2]]
        e_opp = (x2 - x1, x0 - x2, x1 - x0)
        for v_slot in range(3):
            grad = np.cross(normals, e_opp[v_slot]) / (2.0 * areas_safe[:, None])
            gw = np.sum(w_unit * grad, axis=1)
            gf = np.sum(f_unit * grad, axis=1)
            f_vec = -areas_safe[:, None] * (
                (nw * gw)[:, None] * w_unit + (nf * gf)[:, None] * f_unit
            )
            np.add.at(R, tris[:, v_slot], f_vec)

        # 1b. Tangential-only URS mesh regularization (keeps triangles well-shaped without altering normal equilibrium)
        node_n = np.zeros_like(X)
        for v_slot in range(3):
            np.add.at(node_n, tris[:, v_slot], normals * areas_safe[:, None])
        node_n /= np.maximum(np.linalg.norm(node_n, axis=1, keepdims=True), 1.0e-12)
        d_edge = X[edge_b] - X[edge_a]
        f_reg = k_urs_tan * d_edge
        f_reg_a = f_reg - np.sum(f_reg * node_n[edge_a], axis=1, keepdims=True) * node_n[edge_a]
        f_reg_b = -f_reg + np.sum(f_reg * node_n[edge_b], axis=1, keepdims=True) * node_n[edge_b]
        np.add.at(R, edge_a, f_reg_a)
        np.add.at(R, edge_b, f_reg_b)

        # 2. Pneumatic follower internal pressure forces
        if abs(p_int) > 1.0e-3:
            f_press = (p_int * areas_safe / 3.0)[:, None] * normals
            for v_slot in range(3):
                np.add.at(R, tris[:, v_slot], f_press)

        # 3. Structural cable forces (constant target tension along sliding cable)
        for c_idx, (sa, sb) in enumerate(cable_segs):
            if len(sa) == 0:
                continue
            d = X[sb] - X[sa]
            dist = np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1.0e-8)
            f_c = cable_tensions_n[c_idx] * (d / dist)
            np.add.at(R, sa, f_c)
            np.add.at(R, sb, -f_c)

        # 3b. Active tension-only guy-ropes from flexible pole nodes to ground stakes
        for tn, anchor, l0, t0, k_guy in active_guys:
            d = anchor - X[tn]
            dist = max(float(np.linalg.norm(d)), 1.0e-8)
            tension = max(0.0, t0 + k_guy * (dist - l0))
            if tension > 0.0:
                R[tn] += tension * (d / dist)

        # 4. Bending-active flexible pole forces (axial + 3-node Euler-Bernoulli bending)
        for p_idx, seg_rest_arr, ei, k_axial in bending_poles:
            pts = X[p_idx]
            seg = pts[1:] - pts[:-1]
            seg_len = np.maximum(np.linalg.norm(seg, axis=1), 1.0e-8)
            tang = seg / seg_len[:, None]

            f_ax = (k_axial * (seg_len - seg_rest_arr))[:, None] * tang
            np.add.at(R, p_idx[:-1], f_ax)
            np.add.at(R, p_idx[1:], -f_ax)

            t1 = tang[:-1]
            t2 = tang[1:]
            l1 = seg_len[:-1]
            l2 = seg_len[1:]
            l_bar = 0.5 * (l1 + l2)
            m_b = (ei / l_bar)[:, None] * (t2 - t1)

            g1 = (m_b - np.sum(m_b * t1, axis=1, keepdims=True) * t1) / l1[:, None]
            g2 = (m_b - np.sum(m_b * t2, axis=1, keepdims=True) * t2) / l2[:, None]

            np.add.at(R, p_idx[:-2], -g1)
            np.add.at(R, p_idx[1:-1], g1 + g2)
            np.add.at(R, p_idx[2:], -g2)

        R[fixed_mask] = 0.0

        # Convergence check
        max_r = float(np.max(np.linalg.norm(R, axis=1))) if n_nodes else 0.0
        residual_ratio = max_r / f_scale
        if progress_cb is not None and (it == 1 or it % 80 == 0):
            pct = 20 + int(65.0 * min(1.0, float(it) / float(max(eff_max_iters, 1))))
            progress_cb(pct, f"DR iteration {it}/{eff_max_iters}: residual={residual_ratio:.2e} (tol={tol:.1e})")
        if it > 25 and residual_ratio < tol:
            converged = True
            if progress_cb is not None:
                progress_cb(86, f"DR converged at iteration {it}: residual={residual_ratio:.2e}")
            break

        # Periodic light sag-ratio tuning for scalloped edge cables + mass refresh
        if match_target_sag and not has_bending_poles and it in (70, 160, 260):
            work.nodes = X
            _, cur_sags = _measure_cable_geometry(work)
            changed = False
            for c_idx, c in enumerate(work.edge_cables):
                if c.role == "edge" and c.target_sag_pct > 1.0:
                    measured = cur_sags.get(c.name, c.target_sag_pct)
                    if measured > 0.5:
                        ratio = np.clip(measured / c.target_sag_pct, 0.72, 1.38)
                        cable_tensions_n[c_idx] *= float(ratio**0.65)
                        c.target_tension_kn = cable_tensions_n[c_idx] * 1.0e-3
                        changed = True
            if changed:
                inv_mass = _compute_inv_mass(X)
                V.fill(0.0)
                prev_ke = 0.0

        # Velocity Verlet step with kinetic damping
        V_next = V + R * inv_mass[:, None]
        ke = float(
            0.5
            * np.sum(
                (1.0 / np.maximum(inv_mass, 1.0e-12)) * np.sum(V_next * V_next, axis=1) * (~fixed_mask)
            )
        )

        if ke < prev_ke and it > 4:
            X = X - 0.5 * V
            V.fill(0.0)
            prev_ke = 0.0
        else:
            X = X + V_next
            V = V_next * 0.995
            prev_ke = ke

        if has_bending_poles:
            below = (~fixed_mask) & (X[:, 2] < 0.0)
            if np.any(below):
                X[below, 2] = 0.0
                V[below, 2] = 0.0

    # Refresh warp directions onto final equilibrium tangent planes
    work.nodes = X
    _, _, w_final, _ = _compute_warp_weft_frames(work.nodes, tris, ref_warp)
    work.warp_dirs = w_final

    # Update mast/guy top coordinates if any mast connects to fixed nodes (already fixed)
    if progress_cb is not None:
        progress_cb(92, "Stage 3/3: Evaluating Gaussian curvature, drainage/ponding & cable sags...")
    cable_lengths, cable_sags = _measure_cable_geometry(work)
    gauss_k, mean_h, anti_frac, ponding_nodes = _compute_curvatures_and_ponding(work)
    pole_checks = _check_bending_poles(work)
    total_area = work.total_area_m2()

    diag_parts = [
        f"Area={total_area:.2f} m2",
        f"DR={iters_done} iters (res={residual_ratio:.2e})",
        f"Anticlastic={anti_frac * 100.0:.0f}%",
    ]
    if ponding_nodes:
        diag_parts.append(f"WARNING: {len(ponding_nodes)} potential ponding pocket node(s)")
    for pc in pole_checks:
        status = "OK" if pc.ok else "OVER-BENT"
        diag_parts.append(f"{pc.pole_name}: Rmin={pc.min_radius_mm:.0f}mm ({status})")
    if progress_cb is not None:
        progress_cb(100, "Form-Finding summary: " + " | ".join(diag_parts))

    return FormFindingResult(
        mesh=work,
        converged=converged or (residual_ratio < tol * 5.0),
        fdm_used=run_fdm,
        dr_iterations=iters_done,
        residual_ratio=residual_ratio,
        surface_area_m2=total_area,
        cable_lengths_m=cable_lengths,
        cable_sags_pct=cable_sags,
        gaussian_curvature=gauss_k,
        mean_curvature=mean_h,
        anticlastic_fraction=anti_frac,
        ponding_node_indices=ponding_nodes,
        ponding_warning=len(ponding_nodes) > 0,
        pole_checks=pole_checks,
        diagnostics=" | ".join(diag_parts),
    )
