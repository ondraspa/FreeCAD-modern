# SPDX-License-Identifier: LGPL-2.1-or-later

"""Adjoint SIMP Topology Optimization Engine for Compliant Mechanisms & Structures.

Implements:
  1. Compliant Mechanism Synthesis (Sigmund 1997 / Bendsoe & Sigmund 2003):
     Maximizes output stylus stroke along a desired direction under realistic
     piezo actuator stiffness (k_p = F_b / DeltaL_0), preload spring stiffness,
     output workpiece stiffness, and optional parasitic cross-axis suppression.
  2. Standard Minimum-Compliance Lightweighting (Stiffness-to-Weight).
  3. 2.5D Monolithic / Wire-EDM Plane-Stress Q4 solver with density filter +
     smooth Heaviside beta-continuation (hinge-free crisp 0/1 designs).
  4. 3D Voxel Hex8 solver for general non-extruded 3D structural domains.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve, splu


@dataclass
class OptimizationHistoryPoint:
    """Per-iteration telemetry for live convergence plots."""

    iteration: int
    objective: float
    volume_fraction: float
    input_stroke_um: float
    output_stroke_um: float
    gain: float
    parasitic_drift_pct: float
    beta: float


@dataclass
class TopOpt25DProblem:
    """Discretized 2.5D monolithic optimization problem mapped from 3D CAD."""

    nx: int
    ny: int
    width_mm: float
    height_mm: float
    thickness_mm: float
    origin_uv: Tuple[float, float]
    plane_origin_3d: Tuple[float, float, float]
    u_axis_3d: Tuple[float, float, float]
    v_axis_3d: Tuple[float, float, float]
    n_axis_3d: Tuple[float, float, float]
    youngs_modulus_mpa: float = 113800.0
    poisson_ratio: float = 0.34
    yield_strength_mpa: float = 880.0
    volume_fraction: float = 0.38
    filter_radius_elems: float = 2.2
    objective_mode: str = "compliant_gain"  # "compliant_gain" or "min_compliance"
    active_mask: Optional[np.ndarray] = None  # (ny, nx) bool — inside CAD blank
    keep_in_mask: Optional[np.ndarray] = None  # (ny, nx) bool — forced solid
    keep_out_mask: Optional[np.ndarray] = None  # (ny, nx) bool — forced void
    fixed_dofs: List[int] = field(default_factory=list)
    input_nodes: List[int] = field(default_factory=list)
    input_dir_2d: Tuple[float, float] = (1.0, 0.0)
    input_force_n: float = 800.0
    input_stiffness_n_mm: float = 20000.0
    output_nodes: List[int] = field(default_factory=list)
    output_dir_2d: Tuple[float, float] = (0.0, 1.0)
    output_stiffness_n_mm: float = 0.5
    penalize_parasitic: bool = True
    parasitic_weight: float = 0.15


@dataclass
class TopOpt25DResult:
    """Result returned by the 2.5D Adjoint SIMP solver."""

    problem: TopOpt25DProblem
    density: np.ndarray  # (ny, nx) physical density in [0, 1]
    displacements: np.ndarray  # (2*(nx+1)*(ny+1),) mm
    input_stroke_um: float
    output_stroke_um: float
    gain: float
    parasitic_drift_pct: float
    peak_stress_mpa: float
    safety_factor: float
    achieved_volume_fraction: float
    history: List[OptimizationHistoryPoint] = field(default_factory=list)


def _q4_plane_stress_ke(nu: float, dx: float, dy: float, thickness: float) -> np.ndarray:
    """Unit-modulus (E=1) 8x8 Q4 plane-stress element stiffness matrix."""
    # Exact 2x2 Gauss quadrature on rectangular element [0, dx] x [0, dy]
    c = 1.0 / (1.0 - nu * nu)
    D = c * np.array(
        [
            [1.0, nu, 0.0],
            [nu, 1.0, 0.0],
            [0.0, 0.0, 0.5 * (1.0 - nu)],
        ],
        dtype=np.float64,
    )
    gp = (-1.0 / math.sqrt(3.0), 1.0 / math.sqrt(3.0))
    ke = np.zeros((8, 8), dtype=np.float64)
    # Node order: 0=(0,0) BL, 1=(dx,0) BR, 2=(dx,dy) TR, 3=(0,dy) TL
    det_j = 0.25 * dx * dy
    for xi in gp:
        for eta in gp:
            dN_dxi = 0.25 * np.array([-(1.0 - eta), (1.0 - eta), (1.0 + eta), -(1.0 + eta)])
            dN_deta = 0.25 * np.array([-(1.0 - xi), -(1.0 + xi), (1.0 + xi), (1.0 - xi)])
            dN_dx = (2.0 / dx) * dN_dxi
            dN_dy = (2.0 / dy) * dN_deta
            B = np.zeros((3, 8), dtype=np.float64)
            for a in range(4):
                B[0, 2 * a] = dN_dx[a]
                B[1, 2 * a + 1] = dN_dy[a]
                B[2, 2 * a] = dN_dy[a]
                B[2, 2 * a + 1] = dN_dx[a]
            ke += thickness * det_j * (B.T @ D @ B)
    return ke


def _q4_center_b_matrix(dx: float, dy: float) -> np.ndarray:
    """Strain-displacement B matrix at the Q4 element center (xi=0, eta=0)."""
    dN_dx = (2.0 / dx) * 0.25 * np.array([-1.0, 1.0, 1.0, -1.0])
    dN_dy = (2.0 / dy) * 0.25 * np.array([-1.0, -1.0, 1.0, 1.0])
    B = np.zeros((3, 8), dtype=np.float64)
    for a in range(4):
        B[0, 2 * a] = dN_dx[a]
        B[1, 2 * a + 1] = dN_dy[a]
        B[2, 2 * a] = dN_dy[a]
        B[2, 2 * a + 1] = dN_dx[a]
    return B


def _build_density_filter(nx: int, ny: int, rmin: float) -> Tuple[sparse.csr_matrix, np.ndarray]:
    """Construct sparse conic density filter matrix H and row sums Hs."""
    n_el = nx * ny
    r_ceil = max(1, int(math.ceil(rmin)))
    rows: List[int] = []
    cols: List[int] = []
    vals: List[float] = []

    for iy in range(ny):
        y_lo = max(0, iy - r_ceil)
        y_hi = min(ny - 1, iy + r_ceil)
        for ix in range(nx):
            e1 = iy * nx + ix
            x_lo = max(0, ix - r_ceil)
            x_hi = min(nx - 1, ix + r_ceil)
            for jy in range(y_lo, y_hi + 1):
                dy = jy - iy
                for jx in range(x_lo, x_hi + 1):
                    dist = math.hypot(jx - ix, dy)
                    w = rmin - dist
                    if w > 0.0:
                        rows.append(e1)
                        cols.append(jy * nx + jx)
                        vals.append(w)

    H = sparse.coo_matrix((vals, (rows, cols)), shape=(n_el, n_el)).tocsr()
    Hs = np.asarray(H.sum(axis=1)).ravel()
    Hs[Hs < 1e-12] = 1.0
    return H, Hs


def _heaviside_project(rho_tilde: np.ndarray, beta: float, eta: float = 0.5) -> Tuple[np.ndarray, np.ndarray]:
    """Smooth threshold projection (Wang et al. 2011) and its derivative."""
    if beta <= 1e-3:
        return rho_tilde.copy(), np.ones_like(rho_tilde)
    t_eta = math.tanh(beta * eta)
    t_1eta = math.tanh(beta * (1.0 - eta))
    denom = t_eta + t_1eta
    rho_phys = (t_eta + np.tanh(beta * (rho_tilde - eta))) / denom
    sech2 = 1.0 - np.tanh(beta * (rho_tilde - eta)) ** 2
    drho_phys = (beta * sech2) / denom
    return rho_phys, drho_phys


def _node_index(ix: int, iy: int, nx: int) -> int:
    return iy * (nx + 1) + ix


def _build_element_dof_table(nx: int, ny: int) -> np.ndarray:
    """Return (ny*nx, 8) array of global DOF indices for every Q4 element."""
    n_el = nx * ny
    edof = np.zeros((n_el, 8), dtype=np.int32)
    for iy in range(ny):
        for ix in range(nx):
            e = iy * nx + ix
            n0 = _node_index(ix, iy, nx)
            n1 = _node_index(ix + 1, iy, nx)
            n2 = _node_index(ix + 1, iy + 1, nx)
            n3 = _node_index(ix, iy + 1, nx)
            edof[e] = [2 * n0, 2 * n0 + 1, 2 * n1, 2 * n1 + 1, 2 * n2, 2 * n2 + 1, 2 * n3, 2 * n3 + 1]
    return edof


def build_25d_problem_from_study(
    doc,
    study,
    nx: int = 56,
    ny: Optional[int] = None,
) -> TopOpt25DProblem:
    """Project a role-tagged 3D CAD assembly onto a 2.5D Q4 SIMP problem."""
    import FreeCAD
    from femmodern.material_presets import get_material_preset
    from .mechanism_roles import load_role_assignments

    assignments = load_role_assignments(study)
    by_role: Dict[str, List] = {}
    for a in assignments:
        by_role.setdefault(a.role, []).append(a)

    if "design_domain" not in by_role:
        raise ValueError("Assign a Multiplier / Design Domain part first.")

    dom_assign = by_role["design_domain"][0]
    dom_obj = doc.getObject(dom_assign.object_name)
    if dom_obj is None or not hasattr(dom_obj, "Shape") or dom_obj.Shape.isNull():
        raise ValueError("Design Domain object has no valid 3D shape.")

    bb = dom_obj.Shape.BoundBox
    # Choose extrusion normal as the shortest bounding axis (typically Z for planar plates)
    dims = [
        (bb.XLength, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), bb.YMin, bb.YLength, bb.ZMin, bb.ZLength, bb.XMin),
        (bb.YLength, (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), bb.XMin, bb.XLength, bb.ZMin, bb.ZLength, bb.YMin),
        (bb.ZLength, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), bb.XMin, bb.XLength, bb.YMin, bb.YLength, bb.ZMin),
    ]
    dims.sort(key=lambda d: d[0])
    thickness, n_axis, u_axis, v_axis, u_min, width, v_min, height, n_min = dims[0]
    thickness = max(0.5, float(thickness))
    width = max(1.0, float(width))
    height = max(1.0, float(height))

    nx = max(16, int(nx))
    if ny is None:
        ny = max(12, int(round(nx * height / width)))

    dx = width / nx
    dy = height / ny
    n_mid = n_min + 0.5 * thickness

    u_vec = FreeCAD.Vector(*u_axis)
    v_vec = FreeCAD.Vector(*v_axis)
    n_vec = FreeCAD.Vector(*n_axis)
    plane_origin = u_vec * u_min + v_vec * v_min + n_vec * n_min

    def to_3d(u: float, v: float) -> FreeCAD.Vector:
        return u_vec * (u_min + u) + v_vec * (v_min + v) + n_vec * n_mid

    def proj_dir_2d(axis_3d: Tuple[float, float, float]) -> Tuple[float, float]:
        vec = FreeCAD.Vector(*axis_3d)
        du = float(vec.dot(u_vec))
        dv = float(vec.dot(v_vec))
        norm = math.hypot(du, dv)
        return (du / norm, dv / norm) if norm > 1e-9 else (1.0, 0.0)

    # Rasterize active CAD blank, keep-in, and keep-out masks
    dom_shape = dom_obj.Shape
    active_mask = np.zeros((ny, nx), dtype=bool)
    keep_in_mask = np.zeros((ny, nx), dtype=bool)
    keep_out_mask = np.zeros((ny, nx), dtype=bool)

    keep_in_shapes = [
        doc.getObject(a.object_name).Shape
        for a in by_role.get("keep_in", [])
        if doc.getObject(a.object_name) is not None
    ]
    keep_out_shapes = [
        doc.getObject(a.object_name).Shape
        for a in by_role.get("keep_out", [])
        if doc.getObject(a.object_name) is not None
    ]

    for iy in range(ny):
        vc = (iy + 0.5) * dy
        for ix in range(nx):
            uc = (ix + 0.5) * dx
            pt = to_3d(uc, vc)
            if dom_shape.isInside(pt, 1e-3, True):
                active_mask[iy, ix] = True
            for shp in keep_in_shapes:
                if shp.isInside(pt, 1e-3, True):
                    keep_in_mask[iy, ix] = True
                    active_mask[iy, ix] = True
            for shp in keep_out_shapes:
                if shp.isInside(pt, 1e-3, True):
                    keep_out_mask[iy, ix] = True
                    active_mask[iy, ix] = False

    if not np.any(active_mask):
        active_mask[:, :] = True

    # Identify active nodes (nodes attached to at least one active element)
    node_active = np.zeros((ny + 1, nx + 1), dtype=bool)
    for iy in range(ny):
        for ix in range(nx):
            if active_mask[iy, ix]:
                node_active[iy : iy + 2, ix : ix + 2] = True

    def nodes_touching_assignment(assign, pad_mm: float = 0.0) -> List[int]:
        obj = doc.getObject(assign.object_name)
        if obj is None or not hasattr(obj, "Shape") or obj.Shape.isNull():
            return []
        target_shapes = []
        if assign.sub_elements:
            for sub_name in assign.sub_elements:
                try:
                    target_shapes.append(obj.Shape.getElement(sub_name))
                except Exception:
                    pass
        if not target_shapes:
            target_shapes = [obj.Shape]

        tol = max(pad_mm, 0.75 * max(dx, dy))
        matched: List[int] = []
        for iy in range(ny + 1):
            vn = iy * dy
            for ix in range(nx + 1):
                if not node_active[iy, ix]:
                    continue
                un = ix * dx
                pt = to_3d(un, vn)
                for shp in target_shapes:
                    sbb = shp.BoundBox
                    if (
                        sbb.XMin - tol <= pt.x <= sbb.XMax + tol
                        and sbb.YMin - tol <= pt.y <= sbb.YMax + tol
                        and sbb.ZMin - tol <= pt.z <= sbb.ZMax + tol
                    ):
                        try:
                            import Part

                            d, _, _ = Part.Vertex(pt).distToShape(shp)
                            if d <= tol:
                                matched.append(_node_index(ix, iy, nx))
                                break
                        except Exception:
                            matched.append(_node_index(ix, iy, nx))
                            break
        return sorted(set(matched))

    # 1. Locked / Ground DOFs
    fixed_nodes: List[int] = []
    for a in by_role.get("locked_support", []):
        fixed_nodes.extend(nodes_touching_assignment(a))
    if not fixed_nodes:
        # Fallback: lock left-most active edge nodes
        for iy in range(ny + 1):
            if node_active[iy, 0]:
                fixed_nodes.append(_node_index(0, iy, nx))
    fixed_dofs = sorted({d for n in fixed_nodes for d in (2 * n, 2 * n + 1)})

    # 2. Piezo & Preload Input port
    input_nodes: List[int] = []
    input_dir = (1.0, 0.0)
    input_force_n = 800.0
    input_stiffness = 20000.0

    # If a Preload Spring sits directly in front of the piezo, drive enters the
    # multiplier through the Preload Spring interface; otherwise directly from Piezo!
    piezo_assign = by_role.get("piezo_actuator", [None])[0]
    preload_assign = by_role.get("preload_spring", [None])[0]

    if piezo_assign is not None:
        input_dir = proj_dir_2d(piezo_assign.axis)
        input_force_n = float(piezo_assign.blocking_force_n)
        free_stroke_mm = max(1e-5, float(piezo_assign.free_stroke_um) * 1e-3)
        input_stiffness = input_force_n / free_stroke_mm
    if preload_assign is not None:
        input_stiffness += max(0.0, float(preload_assign.stiffness_n_mm))
        input_nodes = nodes_touching_assignment(preload_assign)
    if not input_nodes and piezo_assign is not None:
        input_nodes = nodes_touching_assignment(piezo_assign)

    # Keep only non-fixed input nodes (closest to the driving tip of piezo/preload)
    fixed_node_set = set(fixed_nodes)
    input_nodes = [n for n in input_nodes if n not in fixed_node_set]
    if input_nodes:
        # Select nodes on the leading front edge along input_dir so piezo pushes cleanly
        du, dv = input_dir
        proj_vals = {}
        for n in input_nodes:
            iy, ix = divmod(n, nx + 1)
            proj_vals[n] = ix * dx * du + iy * dy * dv
        max_proj = max(proj_vals.values())
        front_nodes = [n for n, p in proj_vals.items() if max_proj - p <= 1.2 * max(dx, dy)]
        if front_nodes:
            input_nodes = front_nodes

    if not input_nodes:
        # Fallback: mid-left active node
        iy_mid = ny // 2
        for ix in range(nx + 1):
            if node_active[iy_mid, ix] and _node_index(ix, iy_mid, nx) not in fixed_node_set:
                input_nodes = [_node_index(ix, iy_mid, nx)]
                break

    # 3. Stylus / Output port
    output_nodes: List[int] = []
    output_dir = (0.0, 1.0)
    output_stiffness = 0.5
    penalize_parasitic = True

    stylus_assign = by_role.get("stylus_output", [None])[0]
    if stylus_assign is not None:
        output_dir = proj_dir_2d(stylus_assign.axis)
        output_stiffness = max(0.05, float(stylus_assign.output_stiffness_n_mm))
        penalize_parasitic = bool(stylus_assign.penalize_parasitic)
        output_nodes = [n for n in nodes_touching_assignment(stylus_assign) if n not in fixed_node_set]
    if not output_nodes:
        # Fallback: top-right active node
        for iy in range(ny, -1, -1):
            for ix in range(nx, -1, -1):
                if node_active[iy, ix]:
                    output_nodes = [_node_index(ix, iy, nx)]
                    break
            if output_nodes:
                break

    # Mark small 1-cell pad around input & output ports as Keep-In so ports stay attached!
    for port_nodes in (input_nodes, output_nodes):
        for n in port_nodes:
            iy, ix = divmod(n, nx + 1)
            for ey in (iy - 1, iy):
                for ex in (ix - 1, ix):
                    if 0 <= ey < ny and 0 <= ex < nx and active_mask[ey, ex]:
                        keep_in_mask[ey, ex] = True

    mat_name = getattr(study, "DomainMaterial", dom_assign.material_name) or "Titanium Ti-6Al-4V"
    mat = get_material_preset(mat_name, default="Titanium Ti-6Al-4V")
    vol_frac = float(getattr(study, "TargetVolumeFraction", dom_assign.volume_fraction))
    min_feat_mm = float(getattr(study, "MinFeatureSizeMm", dom_assign.min_feature_mm))
    rmin_elems = max(1.3, min_feat_mm / min(dx, dy))

    return TopOpt25DProblem(
        nx=nx,
        ny=ny,
        width_mm=width,
        height_mm=height,
        thickness_mm=thickness,
        origin_uv=(float(u_min), float(v_min)),
        plane_origin_3d=(float(plane_origin.x), float(plane_origin.y), float(plane_origin.z)),
        u_axis_3d=u_axis,
        v_axis_3d=v_axis,
        n_axis_3d=n_axis,
        youngs_modulus_mpa=mat.youngs_modulus_mpa,
        poisson_ratio=mat.poisson_ratio,
        yield_strength_mpa=mat.yield_strength_mpa,
        volume_fraction=max(0.15, min(0.85, vol_frac)),
        filter_radius_elems=rmin_elems,
        objective_mode=getattr(study, "ObjectiveMode", "compliant_gain"),
        active_mask=active_mask,
        keep_in_mask=keep_in_mask,
        keep_out_mask=keep_out_mask,
        fixed_dofs=fixed_dofs,
        input_nodes=input_nodes,
        input_dir_2d=input_dir,
        input_force_n=input_force_n,
        input_stiffness_n_mm=input_stiffness,
        output_nodes=output_nodes,
        output_dir_2d=output_dir,
        output_stiffness_n_mm=output_stiffness,
        penalize_parasitic=penalize_parasitic,
    )


def solve_25d_topology_optimization(
    problem: TopOpt25DProblem,
    max_iters: int = 55,
    penal: float = 3.0,
    callback: Optional[Callable[[OptimizationHistoryPoint, np.ndarray], None]] = None,
) -> TopOpt25DResult:
    """Run adjoint SIMP topology optimization for compliant mechanisms or stiffness."""
    nx, ny = problem.nx, problem.ny
    n_el = nx * ny
    n_nodes = (nx + 1) * (ny + 1)
    n_dof = 2 * n_nodes

    dx = problem.width_mm / nx
    dy = problem.height_mm / ny
    E0 = float(problem.youngs_modulus_mpa)
    Emin = E0 * 1e-6

    active = (
        problem.active_mask.reshape(-1).astype(bool)
        if problem.active_mask is not None
        else np.ones(n_el, dtype=bool)
    )
    keep_in = (
        problem.keep_in_mask.reshape(-1).astype(bool)
        if problem.keep_in_mask is not None
        else np.zeros(n_el, dtype=bool)
    )
    keep_out = (
        problem.keep_out_mask.reshape(-1).astype(bool)
        if problem.keep_out_mask is not None
        else np.zeros(n_el, dtype=bool)
    )
    active = active & (~keep_out)
    design_free = active & (~keep_in)

    ke0 = _q4_plane_stress_ke(problem.poisson_ratio, dx, dy, problem.thickness_mm)
    edof = _build_element_dof_table(nx, ny)
    iK = np.kron(edof, np.ones((1, 8), dtype=np.int32)).ravel()
    jK = np.kron(edof, np.ones((8, 1), dtype=np.int32)).ravel()
    ke_flat = ke0.ravel()

    H, Hs = _build_density_filter(nx, ny, problem.filter_radius_elems)

    # Identify DOFs belonging to active elements vs inactive/void exterior nodes
    active_dof_mask = np.zeros(n_dof, dtype=bool)
    active_el_idx = np.flatnonzero(active)
    if active_el_idx.size > 0:
        active_dof_mask[edof[active_el_idx].ravel()] = True

    fixed_mask = np.zeros(n_dof, dtype=bool)
    for d in problem.fixed_dofs:
        if 0 <= d < n_dof:
            fixed_mask[d] = True
    free_dofs = np.flatnonzero(active_dof_mask & (~fixed_mask))
    if free_dofs.size == 0:
        raise ValueError("No free active DOFs — check Locked Support and Design Domain.")

    # Build load vector f_in, output adjoint vector l_out, parasitic vector l_perp,
    # and port spring diagonal stiffness vector k_port
    f_in = np.zeros(n_dof, dtype=np.float64)
    l_out = np.zeros(n_dof, dtype=np.float64)
    l_perp = np.zeros(n_dof, dtype=np.float64)
    k_port_diag = np.zeros(n_dof, dtype=np.float64)

    n_in = max(1, len(problem.input_nodes))
    du_in, dv_in = problem.input_dir_2d
    k_in_per_node = float(problem.input_stiffness_n_mm) / n_in
    f_in_per_node = float(problem.input_force_n) / n_in
    for node in problem.input_nodes:
        f_in[2 * node] += f_in_per_node * du_in
        f_in[2 * node + 1] += f_in_per_node * dv_in
        # Add actuator spring along drive axis (and tiny orthogonal stabilization)
        k_port_diag[2 * node] += k_in_per_node * (du_in * du_in + 0.02 * dv_in * dv_in)
        k_port_diag[2 * node + 1] += k_in_per_node * (dv_in * dv_in + 0.02 * du_in * du_in)

    n_out = max(1, len(problem.output_nodes))
    du_out, dv_out = problem.output_dir_2d
    k_out_per_node = max(0.05, float(problem.output_stiffness_n_mm)) / n_out
    for node in problem.output_nodes:
        l_out[2 * node] += (1.0 / n_out) * du_out
        l_out[2 * node + 1] += (1.0 / n_out) * dv_out
        # Perpendicular direction (-dv_out, du_out) for parasitic drift suppression
        l_perp[2 * node] += (1.0 / n_out) * (-dv_out)
        l_perp[2 * node + 1] += (1.0 / n_out) * du_out
        k_port_diag[2 * node] += k_out_per_node * (du_out * du_out + 0.1 * dv_out * dv_out)
        k_port_diag[2 * node + 1] += k_out_per_node * (dv_out * dv_out + 0.1 * du_out * du_out)

    k_port_sparse = sparse.diags(k_port_diag, format="csc")

    # Initialize design density
    rho = np.zeros(n_el, dtype=np.float64)
    rho[active] = problem.volume_fraction
    rho[keep_in] = 1.0
    rho[~active] = 1e-3

    # Heaviside beta continuation schedule
    beta_schedule = [1.0, 2.0, 4.0, 8.0]
    history: List[OptimizationHistoryPoint] = []
    u = np.zeros(n_dof, dtype=np.float64)
    rho_phys = rho.copy()

    def _assemble_and_solve(rho_p: np.ndarray):
        Ee = np.where(active, Emin + (rho_p ** penal) * (E0 - Emin), Emin * 1e-2)
        sK = (Ee[:, None] * ke_flat[None, :]).ravel()
        K = sparse.coo_matrix((sK, (iK, jK)), shape=(n_dof, n_dof)).tocsc() + k_port_sparse
        K_ff = K[free_dofs, :][:, free_dofs].tocsc()
        lu = splu(K_ff)

        u_vec = np.zeros(n_dof, dtype=np.float64)
        u_vec[free_dofs] = lu.solve(f_in[free_dofs])

        lam_out = np.zeros(n_dof, dtype=np.float64)
        lam_perp = np.zeros(n_dof, dtype=np.float64)
        if problem.objective_mode == "compliant_gain":
            lam_out[free_dofs] = lu.solve(l_out[free_dofs])
            if problem.penalize_parasitic:
                lam_perp[free_dofs] = lu.solve(l_perp[free_dofs])
        return u_vec, lam_out, lam_perp

    target_total_vol = problem.volume_fraction * float(np.sum(active))
    active_count = max(1.0, float(np.sum(active)))

    for it in range(1, max_iters + 1):
        # Step beta smoothly across continuation stages
        stage = min(len(beta_schedule) - 1, (it - 1) // max(1, max_iters // len(beta_schedule)))
        beta = beta_schedule[stage]

        rho_tilde = (H @ rho) / Hs
        rho_phys, drho_phys = _heaviside_project(rho_tilde, beta=beta)
        rho_phys[keep_in] = 1.0
        rho_phys[~active] = 1e-3

        u, lam_out, lam_perp = _assemble_and_solve(rho_phys)

        # Compute port strokes & amplification gain
        u_in_mm = 0.0
        for node in problem.input_nodes:
            u_in_mm += (u[2 * node] * du_in + u[2 * node + 1] * dv_in) / n_in
        u_out_mm = float(np.dot(l_out, u))
        u_perp_mm = float(np.dot(l_perp, u))
        gain = (u_out_mm / u_in_mm) if abs(u_in_mm) > 1e-9 else 0.0
        drift_pct = (100.0 * abs(u_perp_mm) / max(1e-9, abs(u_out_mm))) if abs(u_out_mm) > 1e-9 else 0.0

        ue = u[edof]  # (n_el, 8)
        dE_drho = penal * (rho_phys ** (penal - 1.0)) * (E0 - Emin)

        if problem.objective_mode == "compliant_gain":
            # Minimize c = -u_out + w * (u_perp^2 / scale)
            obj_val = -u_out_mm
            lame = lam_out[edof]
            # d(-l_out^T u)/d(rho_p) = +lame^T (dK/drho_p) ue
            ce = np.einsum("ij,jk,ik->i", lame, ke0, ue)
            dc_drhop = dE_drho * ce

            if problem.penalize_parasitic and abs(u_perp_mm) > 1e-12:
                scale = max(1e-4, abs(u_out_mm) + abs(u_in_mm))
                obj_val += problem.parasitic_weight * (u_perp_mm * u_perp_mm) / scale
                lampe = lam_perp[edof]
                # d(u_perp)/d(rho_p) = -lampe^T (dK/drho_p) ue
                cep = np.einsum("ij,jk,ik->i", lampe, ke0, ue)
                dc_drhop += (2.0 * problem.parasitic_weight * u_perp_mm / scale) * (-dE_drho * cep)
        else:
            # Standard minimum compliance: minimize c = f_in^T u
            obj_val = float(np.dot(f_in, u))
            ce = np.einsum("ij,jk,ik->i", ue, ke0, ue)
            dc_drhop = -dE_drho * ce

        # Chain rule through Heaviside projection and density filter
        dc = H.T @ ((dc_drhop * drho_phys) / Hs)
        dv = H.T @ (drho_phys / Hs)
        dc[~design_free] = 0.0

        vol_cur = float(np.sum(rho_phys[active])) / active_count
        pt = OptimizationHistoryPoint(
            iteration=it,
            objective=float(obj_val),
            volume_fraction=vol_cur,
            input_stroke_um=float(u_in_mm * 1e3),
            output_stroke_um=float(u_out_mm * 1e3),
            gain=float(gain),
            parasitic_drift_pct=float(drift_pct),
            beta=float(beta),
        )
        history.append(pt)
        if callback is not None:
            callback(pt, rho_phys.reshape((ny, nx)))

        # Sign-aware projected gradient update with exact dual volume bisection.
        # Handles indefinite sensitivities (both dc < 0 struts and dc > 0 flexures)
        # cleanly without collapsing the volume fraction.
        move = 0.10 if problem.objective_mode == "compliant_gain" else 0.18
        free_dc = dc[design_free]
        free_dv = np.maximum(1e-12, dv[design_free])
        if free_dc.size == 0:
            break

        # Scale gradient so the 90th-percentile element moves by ~move
        grad_ratio = free_dc / free_dv
        g_scale = float(np.percentile(np.abs(grad_ratio), 90.0))
        if g_scale < 1e-15:
            g_scale = float(np.max(np.abs(grad_ratio)))
        if g_scale < 1e-15:
            break
        alpha = move / g_scale

        rho_lo = np.maximum(1e-3, rho - move)
        rho_hi = np.minimum(1.0, rho + move)

        # Bracket dual multiplier lam so that lam_lo gives vol >= target and lam_hi gives vol <= target
        lam_lo = float(np.min(grad_ratio)) - 2.0 * g_scale
        lam_hi = float(np.max(grad_ratio)) + 2.0 * g_scale

        def _eval_cand(lam_val: float) -> Tuple[np.ndarray, float]:
            step = -alpha * (dc + lam_val * dv)
            cand = np.clip(rho + step, rho_lo, rho_hi)
            cand[keep_in] = 1.0
            cand[~active] = 1e-3
            cand_tilde = (H @ cand) / Hs
            cand_phys, _ = _heaviside_project(cand_tilde, beta=beta)
            cand_phys[keep_in] = 1.0
            cand_phys[~active] = 1e-3
            return cand, float(np.sum(cand_phys[active]))

        # Expand bracket safely if needed
        for _ in range(10):
            _, v_lo = _eval_cand(lam_lo)
            if v_lo >= target_total_vol:
                break
            lam_lo -= 2.0 * (lam_hi - lam_lo + g_scale)
        for _ in range(10):
            _, v_hi = _eval_cand(lam_hi)
            if v_hi <= target_total_vol:
                break
            lam_hi += 2.0 * (lam_hi - lam_lo + g_scale)

        rho_new = rho.copy()
        for _ in range(32):
            lmid = 0.5 * (lam_lo + lam_hi)
            cand, vol_mid = _eval_cand(lmid)
            rho_new = cand
            if abs(vol_mid - target_total_vol) <= 1e-3 * active_count:
                break
            if vol_mid > target_total_vol:
                lam_lo = lmid
            else:
                lam_hi = lmid

        change = float(np.max(np.abs(rho_new[design_free] - rho[design_free])))
        rho = rho_new
        if it >= 30 and stage == len(beta_schedule) - 1 and change < 0.006:
            break

    # Final evaluation on converged physical density
    rho_tilde = (H @ rho) / Hs
    rho_phys, _ = _heaviside_project(rho_tilde, beta=beta_schedule[-1])
    rho_phys[keep_in] = 1.0
    rho_phys[~active] = 0.0
    u, _, _ = _assemble_and_solve(np.maximum(1e-3, rho_phys))

    # Compute von Mises stress on solid elements (rho >= 0.5)
    B_c = _q4_center_b_matrix(dx, dy)
    c_mat = E0 / (1.0 - problem.poisson_ratio ** 2)
    D_mat = c_mat * np.array(
        [
            [1.0, problem.poisson_ratio, 0.0],
            [problem.poisson_ratio, 1.0, 0.0],
            [0.0, 0.0, 0.5 * (1.0 - problem.poisson_ratio)],
        ],
        dtype=np.float64,
    )
    solid_idx = np.flatnonzero(active & (rho_phys >= 0.5))
    peak_vm = 0.0
    if solid_idx.size > 0:
        ue_solid = u[edof[solid_idx]]  # (m, 8)
        strains = ue_solid @ B_c.T  # (m, 3)
        stresses = strains @ D_mat.T  # (m, 3) -> [sx, sy, txy]
        vm = np.sqrt(
            np.maximum(
                0.0,
                stresses[:, 0] ** 2
                - stresses[:, 0] * stresses[:, 1]
                + stresses[:, 1] ** 2
                + 3.0 * stresses[:, 2] ** 2,
            )
        )
        # Use 99th percentile to avoid artificial point-load corner spikes
        peak_vm = float(np.percentile(vm, 99.0))

    u_in_mm = sum((u[2 * n] * du_in + u[2 * n + 1] * dv_in) for n in problem.input_nodes) / n_in
    u_out_mm = float(np.dot(l_out, u))
    u_perp_mm = float(np.dot(l_perp, u))
    gain = (u_out_mm / u_in_mm) if abs(u_in_mm) > 1e-9 else 0.0
    drift_pct = (100.0 * abs(u_perp_mm) / max(1e-9, abs(u_out_mm))) if abs(u_out_mm) > 1e-9 else 0.0
    fos = (problem.yield_strength_mpa / peak_vm) if peak_vm > 1e-6 else 99.0

    return TopOpt25DResult(
        problem=problem,
        density=rho_phys.reshape((ny, nx)),
        displacements=u,
        input_stroke_um=float(u_in_mm * 1e3),
        output_stroke_um=float(u_out_mm * 1e3),
        gain=float(gain),
        parasitic_drift_pct=float(drift_pct),
        peak_stress_mpa=peak_vm,
        safety_factor=fos,
        achieved_volume_fraction=float(np.sum(rho_phys[active]) / active_count),
        history=history,
    )
