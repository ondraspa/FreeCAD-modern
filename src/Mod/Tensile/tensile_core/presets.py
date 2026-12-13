# SPDX-License-Identifier: LGPL-2.1-or-later

"""Parametric tent & tensile membrane generators covering all 5 structural families + custom 3D boundary."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .materials import get_membrane_material
from .mesh_model import CableChain, GuyCable, PoleChain, TensileMesh


PRESET_CATALOG: List[Tuple[str, str, str]] = [
    ("hypar", "4-Point Hypar Saddle", "Architectural Membrane"),
    ("star_sail", "Multi-Point Star Shade Sail", "Architectural Membrane"),
    ("conic", "Conic / Circus Pole Tent", "Pole / Circus Tent"),
    ("ridge_valley", "Ridge-and-Valley Wave Canopy", "Architectural Membrane"),
    ("arch_vault", "Barrel-Vault / Arch Frame Tent", "Frame / Arch Tent"),
    ("pneumatic_cushion", "Pneumatic Air Hall / ETFE Cushion", "Pneumatic / Inflatable"),
    ("bending_active_tent", "Bending-Active Dome / Tunnel Tent", "Bending-Active / Camping"),
]


def _grid_triangles(nx: int, ny: int, offset: int = 0, flip: bool = False) -> np.ndarray:
    """Generate alternating-diagonal triangles on an (nx+1) x (ny+1) grid for symmetry."""
    tris: List[Tuple[int, int, int]] = []
    cols = nx + 1
    for j in range(ny):
        for i in range(nx):
            n00 = offset + j * cols + i
            n10 = offset + j * cols + (i + 1)
            n01 = offset + (j + 1) * cols + i
            n11 = offset + (j + 1) * cols + (i + 1)
            if (i + j) % 2 == 0:
                pair = [(n00, n10, n11), (n00, n11, n01)]
            else:
                pair = [(n00, n10, n01), (n10, n11, n01)]
            if flip:
                pair = [(a, c, b) for (a, b, c) in pair]
            tris.extend(pair)
    return np.asarray(tris, dtype=np.int32)


def _polyline_length(pts: np.ndarray) -> float:
    if len(pts) < 2:
        return 0.0
    diffs = pts[1:] - pts[:-1]
    return float(np.sum(np.linalg.norm(diffs, axis=1)))


def generate_hypar_tent(
    span_x_m: float = 8.0,
    span_y_m: float = 8.0,
    high_z_m: float = 4.2,
    low_z_m: float = 2.0,
    cable_sag_pct: float = 8.0,
    nx: int = 14,
    ny: int = 14,
    material_id: str = "pvc_type3_1002",
    cable_id: str = "cable_ss_12",
    pole_id: str = "steel_chs_139",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate a 4-point hyperbolic paraboloid saddle with corner masts & guy cables."""
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m

    xs = np.linspace(-0.5 * span_x_m, 0.5 * span_x_m, nx + 1)
    ys = np.linspace(-0.5 * span_y_m, 0.5 * span_y_m, ny + 1)
    nodes = np.zeros(((nx + 1) * (ny + 1), 3), dtype=np.float64)
    z_mid = 0.5 * (high_z_m + low_z_m)
    z_amp = 0.5 * (high_z_m - low_z_m)

    idx = 0
    for j, y in enumerate(ys):
        v = 2.0 * j / ny - 1.0
        for i, x in enumerate(xs):
            u = 2.0 * i / nx - 1.0
            # Bilinear saddle: (-1,-1) high, (1,1) high, (1,-1) low, (-1,1) low
            z = z_mid + z_amp * (u * v)
            nodes[idx] = (x, y, z)
            idx += 1

    tris = _grid_triangles(nx, ny)
    cols = nx + 1
    c00 = 0
    c10 = nx
    c01 = ny * cols
    c11 = ny * cols + nx
    fixed = [c00, c10, c01, c11]

    # Four perimeter edge cables
    south = [i for i in range(nx + 1)]
    east = [j * cols + nx for j in range(ny + 1)]
    north = [ny * cols + i for i in range(nx, -1, -1)]
    west = [j * cols for j in range(ny, -1, -1)]

    # Approximate cable tension from span, prestress, and desired sag %
    sag = max(0.03, min(0.22, cable_sag_pct / 100.0))
    t_x = ps * span_x_m / (8.0 * sag)
    t_y = ps * span_y_m / (8.0 * sag)

    cables = [
        CableChain("Edge_South", south, "edge", cable_id, t_x, cable_sag_pct, True),
        CableChain("Edge_East", east, "edge", cable_id, t_y, cable_sag_pct, True),
        CableChain("Edge_North", north, "edge", cable_id, t_x, cable_sag_pct, True),
        CableChain("Edge_West", west, "edge", cable_id, t_y, cable_sag_pct, True),
    ]

    # Corner masts (slightly inclined outward for real tensile architecture) + guy cables
    poles: List[PoleChain] = []
    guys: List[GuyCable] = []
    labels: Dict[int, str] = {}
    for k, cid in enumerate(fixed):
        px, py, pz = nodes[cid]
        is_high = pz >= z_mid
        labels[cid] = f"Corner_{'High' if is_high else 'Low'}_{k + 1}"
        # Mast foot directly below or slightly inward
        base = (px * 0.94, py * 0.94, 0.0)
        poles.append(
            PoleChain(
                name=f"Mast_{k + 1}",
                extra_coords_m=[base, (px, py, pz)],
                role="mast",
                pole_id=pole_id,
                is_rigid_support=True,
            )
        )
        # External guy anchor radially outward
        r_vec = np.array([px, py], dtype=np.float64)
        r_norm = max(float(np.linalg.norm(r_vec)), 1.0e-6)
        out_dir = r_vec / r_norm
        anchor_xy = r_vec + out_dir * (0.45 * pz)
        guys.append(
            GuyCable(
                name=f"Guy_{k + 1}",
                top_node=cid,
                anchor_xyz_m=(float(anchor_xy[0]), float(anchor_xy[1]), 0.0),
                cable_id=cable_id,
                prestress_kn=max(8.0, 0.7 * max(t_x, t_y)),
            )
        )

    return TensileMesh(
        nodes=nodes,
        triangles=tris,
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        guy_cables=guys,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="hypar",
        params={
            "span_x_m": span_x_m,
            "span_y_m": span_y_m,
            "high_z_m": high_z_m,
            "low_z_m": low_z_m,
            "cable_sag_pct": cable_sag_pct,
            "nx": nx,
            "ny": ny,
            "surface_grid": {"kind": "rect", "rows": ny + 1, "cols": nx + 1},
        },
    )


def generate_star_shade_sail(
    n_points: int = 6,
    radius_m: float = 5.5,
    high_z_m: float = 3.8,
    low_z_m: float = 2.1,
    cable_sag_pct: float = 9.0,
    rings: int = 8,
    material_id: str = "hdpe_commercial_95",
    cable_id: str = "cable_ss_8",
    pole_id: str = "steel_chs_88",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate an N-point alternating high/low star shade sail (3..8 corners)."""
    n_pts = max(3, min(8, int(n_points)))
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m

    sub_per_edge = max(4, int(rings))
    n_ang = n_pts * sub_per_edge
    z_mid = 0.5 * (high_z_m + low_z_m)

    # Corner positions
    corner_xy: List[Tuple[float, float, float]] = []
    for k in range(n_pts):
        ang = 2.0 * math.pi * k / n_pts
        z = high_z_m if (k % 2 == 0) else low_z_m
        corner_xy.append((radius_m * math.cos(ang), radius_m * math.sin(ang), z))

    nodes: List[Tuple[float, float, float]] = [(0.0, 0.0, z_mid)]  # node 0 = center
    ring_start: List[int] = []
    for r_idx in range(1, rings + 1):
        frac = r_idx / float(rings)
        ring_start.append(len(nodes))
        for k in range(n_pts):
            c_a = corner_xy[k]
            c_b = corner_xy[(k + 1) % n_pts]
            for s in range(sub_per_edge):
                t = s / float(sub_per_edge)
                bx = (1.0 - t) * c_a[0] + t * c_b[0]
                by = (1.0 - t) * c_a[1] + t * c_b[1]
                bz = (1.0 - t) * c_a[2] + t * c_b[2]
                nodes.append((frac * bx, frac * by, (1.0 - frac) * z_mid + frac * bz))

    tris: List[Tuple[int, int, int]] = []
    # Center fan
    r0 = ring_start[0]
    for a in range(n_ang):
        a_next = (a + 1) % n_ang
        tris.append((0, r0 + a, r0 + a_next))
    # Annular rings
    for r_idx in range(rings - 1):
        ri = ring_start[r_idx]
        ro = ring_start[r_idx + 1]
        for a in range(n_ang):
            a_next = (a + 1) % n_ang
            tris.append((ri + a, ro + a, ro + a_next))
            tris.append((ri + a, ro + a_next, ri + a_next))

    outer_base = ring_start[-1]
    fixed = [outer_base + k * sub_per_edge for k in range(n_pts)]

    chord_len = 2.0 * radius_m * math.sin(math.pi / n_pts)
    sag = max(0.04, min(0.22, cable_sag_pct / 100.0))
    t_cable = ps * chord_len / (8.0 * sag)

    cables: List[CableChain] = []
    poles: List[PoleChain] = []
    labels: Dict[int, str] = {}
    for k in range(n_pts):
        chain = [outer_base + k * sub_per_edge + s for s in range(sub_per_edge)]
        chain.append(outer_base + ((k + 1) % n_pts) * sub_per_edge)
        cables.append(
            CableChain(f"Sail_Edge_{k + 1}", chain, "edge", cable_id, t_cable, cable_sag_pct, True)
        )
        cid = fixed[k]
        px, py, pz = nodes[cid]
        labels[cid] = f"Sail_Corner_{k + 1}"
        poles.append(
            PoleChain(
                name=f"Sail_Post_{k + 1}",
                extra_coords_m=[(px * 1.03, py * 1.03, 0.0), (px, py, pz)],
                role="mast",
                pole_id=pole_id,
                is_rigid_support=True,
            )
        )

    return TensileMesh(
        nodes=np.asarray(nodes, dtype=np.float64),
        triangles=np.asarray(tris, dtype=np.int32),
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="star_sail",
        params={
            "n_points": n_pts,
            "radius_m": radius_m,
            "high_z_m": high_z_m,
            "low_z_m": low_z_m,
            "cable_sag_pct": cable_sag_pct,
            "rings": rings,
            "surface_grid": {
                "kind": "polar_disc",
                "rings": rings,
                "sectors": n_ang,
                "center_idx": 0,
                "first_ring_idx": 1,
            },
        },
    )


def generate_conic_tent(
    radius_m: float = 6.5,
    peak_z_m: float = 6.2,
    eave_z_m: float = 2.6,
    bale_ring_radius_m: float = 0.65,
    n_perimeter_masts: int = 8,
    cable_sag_pct: float = 7.5,
    ring_segs: int = 10,
    sub_per_bay: int = 4,
    material_id: str = "pvc_type3_1002",
    cable_id: str = "cable_ss_12",
    pole_id: str = "steel_chs_193",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate a conic / circus pole tent with center mast, bale/head ring, radial ridge cables & perimeter masts."""
    n_masts = max(4, min(16, int(n_perimeter_masts)))
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m

    n_ang = n_masts * sub_per_bay
    r_inner = max(0.25, min(0.35 * radius_m, bale_ring_radius_m))
    nodes: List[Tuple[float, float, float]] = []

    for ri in range(ring_segs + 1):
        u = ri / float(ring_segs)
        # Concave conic profile preview before FDM+DR
        r = r_inner + (radius_m - r_inner) * u
        z = peak_z_m - (peak_z_m - eave_z_m) * (u**0.72)
        for a in range(n_ang):
            ang = 2.0 * math.pi * a / n_ang
            nodes.append((r * math.cos(ang), r * math.sin(ang), z))

    tris: List[Tuple[int, int, int]] = []
    for ri in range(ring_segs):
        row0 = ri * n_ang
        row1 = (ri + 1) * n_ang
        for a in range(n_ang):
            an = (a + 1) % n_ang
            tris.append((row0 + a, row1 + a, row1 + an))
            tris.append((row0 + a, row1 + an, row0 + an))

    # Fixed nodes: entire top bale/head ring + perimeter mast heads
    bale_ring_nodes = list(range(n_ang))
    outer_row = ring_segs * n_ang
    perim_masts = [outer_row + k * sub_per_bay for k in range(n_masts)]
    fixed = bale_ring_nodes + perim_masts

    # Edge cables between perimeter masts + radial ridge cables from bale ring to perimeter masts
    chord = 2.0 * radius_m * math.sin(math.pi / n_masts)
    sag = max(0.03, min(0.20, cable_sag_pct / 100.0))
    t_edge = ps * chord / (8.0 * sag)
    t_ridge = max(6.0, 0.45 * t_edge)

    cables: List[CableChain] = []
    for k in range(n_masts):
        edge_chain = [outer_row + k * sub_per_bay + s for s in range(sub_per_bay)]
        edge_chain.append(outer_row + ((k + 1) % n_masts) * sub_per_bay)
        cables.append(
            CableChain(f"Eave_Cable_{k + 1}", edge_chain, "edge", cable_id, t_edge, cable_sag_pct, True)
        )
        ridge_chain = [ri * n_ang + k * sub_per_bay for ri in range(ring_segs + 1)]
        cables.append(
            CableChain(f"Ridge_Cable_{k + 1}", ridge_chain, "ridge", cable_id, t_ridge, 0.0, False)
        )

    poles: List[PoleChain] = [
        PoleChain(
            name="Center_King_Mast",
            extra_coords_m=[(0.0, 0.0, 0.0), (0.0, 0.0, peak_z_m + 0.55)],
            role="mast",
            pole_id=pole_id,
            is_rigid_support=True,
        ),
        PoleChain(
            name="Head_Bale_Ring",
            node_indices=bale_ring_nodes,
            role="bale_ring",
            pole_id="steel_chs_88",
            is_rigid_support=True,
            closed=True,
        ),
    ]
    guys: List[GuyCable] = []
    labels: Dict[int, str] = {0: "Bale_Ring_Start"}

    for k, mid in enumerate(perim_masts):
        px, py, pz = nodes[mid]
        labels[mid] = f"Eave_Mast_{k + 1}"
        poles.append(
            PoleChain(
                name=f"Perimeter_Mast_{k + 1}",
                extra_coords_m=[(px * 0.98, py * 0.98, 0.0), (px, py, pz)],
                role="mast",
                pole_id="steel_chs_88",
                is_rigid_support=True,
            )
        )
        ang = 2.0 * math.pi * k / n_masts
        r_anchor = radius_m + 0.55 * eave_z_m
        guys.append(
            GuyCable(
                name=f"Eave_Guy_{k + 1}",
                top_node=mid,
                anchor_xyz_m=(r_anchor * math.cos(ang), r_anchor * math.sin(ang), 0.0),
                cable_id=cable_id,
                prestress_kn=max(8.0, 0.65 * t_edge),
            )
        )

    # Radial warp directions pointing from bale ring to eave
    nodes_arr = np.asarray(nodes, dtype=np.float64)
    tris_arr = np.asarray(tris, dtype=np.int32)
    centroids = nodes_arr[tris_arr].mean(axis=1)
    p0 = nodes_arr[tris_arr[:, 0]]
    p1 = nodes_arr[tris_arr[:, 1]]
    p2 = nodes_arr[tris_arr[:, 2]]
    normals = np.cross(p1 - p0, p2 - p0)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1.0e-12)
    rad = np.column_stack([centroids[:, 0], centroids[:, 1], np.zeros(len(centroids))])
    rad -= np.sum(rad * normals, axis=1, keepdims=True) * normals
    rad /= np.maximum(np.linalg.norm(rad, axis=1, keepdims=True), 1.0e-12)

    return TensileMesh(
        nodes=nodes_arr,
        triangles=tris_arr,
        fixed_nodes=fixed,
        warp_dirs=rad,
        edge_cables=cables,
        poles=poles,
        guy_cables=guys,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="conic",
        params={
            "radius_m": radius_m,
            "peak_z_m": peak_z_m,
            "eave_z_m": eave_z_m,
            "bale_ring_radius_m": r_inner,
            "n_perimeter_masts": n_masts,
            "cable_sag_pct": cable_sag_pct,
            "ring_segs": ring_segs,
            "sub_per_bay": sub_per_bay,
            "surface_grid": {"kind": "polar_annulus", "rings": ring_segs + 1, "sectors": n_ang},
        },
    )


def generate_ridge_valley_tent(
    n_bays: int = 3,
    bay_width_m: float = 4.0,
    span_y_m: float = 10.0,
    ridge_z_m: float = 4.8,
    valley_z_m: float = 2.8,
    eave_z_m: float = 2.4,
    cable_sag_pct: float = 8.0,
    sub_x_per_half_bay: int = 4,
    ny: int = 12,
    material_id: str = "pvc_type3_1002",
    cable_id: str = "cable_ss_12",
    pole_id: str = "steel_chs_139",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate a multi-bay ridge-and-valley wave canopy with alternating ridge & valley cables."""
    bays = max(1, min(6, int(n_bays)))
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m

    nx = bays * 2 * sub_x_per_half_bay
    total_x = bays * bay_width_m
    xs = np.linspace(-0.5 * total_x, 0.5 * total_x, nx + 1)
    ys = np.linspace(-0.5 * span_y_m, 0.5 * span_y_m, ny + 1)

    nodes = np.zeros(((nx + 1) * (ny + 1), 3), dtype=np.float64)
    cols = nx + 1
    for j, y in enumerate(ys):
        v = abs(2.0 * j / ny - 1.0)  # 0 at center, 1 at ends
        for i, x in enumerate(xs):
            # Alternating ridge (even multiples of sub_x) and valley (odd multiples)
            phase = (i / float(sub_x_per_half_bay)) * math.pi
            wave = 0.5 * (1.0 + math.cos(phase))  # 1 at ridges, 0 at valleys
            z_center = valley_z_m + (ridge_z_m - valley_z_m) * wave
            z_end = eave_z_m + (ridge_z_m - eave_z_m) * 0.45 * wave
            z = (1.0 - v * v) * z_center + (v * v) * z_end
            nodes[j * cols + i] = (x, y, z)

    tris = _grid_triangles(nx, ny)
    fixed: List[int] = []
    cables: List[CableChain] = []
    poles: List[PoleChain] = []
    labels: Dict[int, str] = {}

    sag = max(0.04, min(0.20, cable_sag_pct / 100.0))
    t_edge = ps * bay_width_m / (8.0 * sag)

    # Pin all ridge & valley anchor points along the two long ends (j=0 and j=ny)
    for k in range(2 * bays + 1):
        i_col = k * sub_x_per_half_bay
        is_ridge = (k % 2 == 0)
        n_south = i_col
        n_north = ny * cols + i_col
        fixed.extend([n_south, n_north])
        role = "ridge" if is_ridge else "valley"
        labels[n_south] = f"{role.title()}_South_{k + 1}"
        labels[n_north] = f"{role.title()}_North_{k + 1}"
        chain = [j * cols + i_col for j in range(ny + 1)]
        cables.append(
            CableChain(
                f"{role.title()}_Cable_{k + 1}",
                chain,
                role,
                cable_id,
                max(10.0, 1.15 * t_edge),
                0.0,
                True,
            )
        )
        for nid in (n_south, n_north):
            px, py, pz = nodes[nid]
            poles.append(
                PoleChain(
                    name=f"Support_{nid}",
                    extra_coords_m=[(px, py, 0.0), (px, py, pz)],
                    role="mast",
                    pole_id=pole_id if is_ridge else "steel_chs_88",
                    is_rigid_support=True,
                )
            )

    # Scalloped edge cables along south/north bays and outer west/east sides
    for k in range(2 * bays):
        i0 = k * sub_x_per_half_bay
        i1 = (k + 1) * sub_x_per_half_bay
        cables.append(
            CableChain(f"South_Edge_{k + 1}", list(range(i0, i1 + 1)), "edge", cable_id, t_edge, cable_sag_pct, True)
        )
        cables.append(
            CableChain(
                f"North_Edge_{k + 1}",
                [ny * cols + ii for ii in range(i0, i1 + 1)],
                "edge",
                cable_id,
                t_edge,
                cable_sag_pct,
                True,
            )
        )
    cables.append(
        CableChain("West_Edge", [j * cols for j in range(ny + 1)], "edge", cable_id, t_edge * 1.4, cable_sag_pct, True)
    )
    cables.append(
        CableChain(
            "East_Edge", [j * cols + nx for j in range(ny + 1)], "edge", cable_id, t_edge * 1.4, cable_sag_pct, True
        )
    )

    return TensileMesh(
        nodes=nodes,
        triangles=tris,
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="ridge_valley",
        params={
            "n_bays": bays,
            "bay_width_m": bay_width_m,
            "span_y_m": span_y_m,
            "ridge_z_m": ridge_z_m,
            "valley_z_m": valley_z_m,
            "eave_z_m": eave_z_m,
            "cable_sag_pct": cable_sag_pct,
            "nx": nx,
            "ny": ny,
            "surface_grid": {"kind": "rect", "rows": ny + 1, "cols": nx + 1},
        },
    )


def generate_arch_vault_tent(
    span_x_m: float = 10.0,
    length_y_m: float = 14.0,
    arch_height_m: float = 4.6,
    eave_z_m: float = 1.2,
    n_arches: int = 3,
    cable_sag_pct: float = 7.0,
    nx: int = 16,
    sub_y_per_bay: int = 6,
    material_id: str = "pvc_type3_1002",
    cable_id: str = "cable_ss_10",
    pole_id: str = "alu_arch_100",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate a steel/aluminum rigid-arch barrel-vault frame tent with tensioned bays."""
    arches = max(2, min(7, int(n_arches)))
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m

    ny = (arches - 1) * sub_y_per_bay
    cols = nx + 1
    xs = np.linspace(-0.5 * span_x_m, 0.5 * span_x_m, nx + 1)
    ys = np.linspace(-0.5 * length_y_m, 0.5 * length_y_m, ny + 1)

    nodes = np.zeros(((nx + 1) * (ny + 1), 3), dtype=np.float64)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            u = 2.0 * i / nx - 1.0  # -1..1 across arch
            z = eave_z_m + (arch_height_m - eave_z_m) * (1.0 - u * u)
            nodes[j * cols + i] = (x, y, z)

    tris = _grid_triangles(nx, ny)
    fixed: List[int] = []
    poles: List[PoleChain] = []
    cables: List[CableChain] = []
    labels: Dict[int, str] = {}

    # Each rigid structural arch pins all nodes along its curve
    for a_idx in range(arches):
        j_row = a_idx * sub_y_per_bay
        arch_nodes = [j_row * cols + i for i in range(nx + 1)]
        fixed.extend(arch_nodes)
        poles.append(
            PoleChain(
                name=f"Structural_Arch_{a_idx + 1}",
                node_indices=arch_nodes,
                role="arch",
                pole_id=pole_id,
                is_rigid_support=True,
            )
        )
        labels[arch_nodes[0]] = f"Arch_{a_idx + 1}_Left_Base"
        labels[arch_nodes[-1]] = f"Arch_{a_idx + 1}_Right_Base"

    # Scalloped eave edge cables between adjacent arch bases along left & right eaves
    bay_len = length_y_m / float(arches - 1)
    sag = max(0.03, min(0.18, cable_sag_pct / 100.0))
    t_eave = ps * bay_len / (8.0 * sag)

    for b in range(arches - 1):
        j0 = b * sub_y_per_bay
        j1 = (b + 1) * sub_y_per_bay
        cables.append(
            CableChain(
                f"Left_Eave_Bay_{b + 1}",
                [j * cols for j in range(j0, j1 + 1)],
                "edge",
                cable_id,
                t_eave,
                cable_sag_pct,
                True,
            )
        )
        cables.append(
            CableChain(
                f"Right_Eave_Bay_{b + 1}",
                [j * cols + nx for j in range(j0, j1 + 1)],
                "edge",
                cable_id,
                t_eave,
                cable_sag_pct,
                True,
            )
        )

    return TensileMesh(
        nodes=nodes,
        triangles=tris,
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        anchor_labels=labels,
        prestress_warp_kn_m=ps * 0.75,
        prestress_weft_kn_m=ps * 1.25,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="arch_vault",
        params={
            "span_x_m": span_x_m,
            "length_y_m": length_y_m,
            "arch_height_m": arch_height_m,
            "eave_z_m": eave_z_m,
            "n_arches": arches,
            "cable_sag_pct": cable_sag_pct,
            "nx": nx,
            "ny": ny,
            "surface_grid": {"kind": "rect", "rows": ny + 1, "cols": nx + 1},
        },
    )


def generate_pneumatic_tent(
    span_x_m: float = 8.0,
    span_y_m: float = 5.0,
    rise_m: float = 1.1,
    internal_pressure_pa: float = 350.0,
    double_layer: bool = True,
    nx: int = 14,
    ny: int = 10,
    material_id: str = "etfe_250um",
    pole_id: str = "alu_arch_100",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate an inflated pneumatic air-hall (single layer) or ETFE cushion (upper+lower layers)."""
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m
    p_int = max(50.0, float(internal_pressure_pa))

    cols = nx + 1
    xs = np.linspace(-0.5 * span_x_m, 0.5 * span_x_m, nx + 1)
    ys = np.linspace(-0.5 * span_y_m, 0.5 * span_y_m, ny + 1)

    n_top = (nx + 1) * (ny + 1)
    top_nodes = np.zeros((n_top, 3), dtype=np.float64)
    perim_indices: List[int] = []

    for j, y in enumerate(ys):
        v = 2.0 * j / ny - 1.0
        for i, x in enumerate(xs):
            u = 2.0 * i / nx - 1.0
            idx = j * cols + i
            dome = max(0.0, (1.0 - u * u) * (1.0 - v * v))
            top_nodes[idx] = (x, y, rise_m * dome)
            if i == 0 or i == nx or j == 0 or j == ny:
                perim_indices.append(idx)

    top_tris = _grid_triangles(nx, ny, offset=0, flip=False)

    if double_layer:
        # Lower cushion foil shares exact perimeter nodes and bulges downward (normals pointing -Z)
        interior_map: Dict[int, int] = {}
        extra_nodes: List[Tuple[float, float, float]] = []
        perim_set = set(perim_indices)
        for j, y in enumerate(ys):
            v = 2.0 * j / ny - 1.0
            for i, x in enumerate(xs):
                idx = j * cols + i
                if idx in perim_set:
                    interior_map[idx] = idx
                else:
                    new_idx = n_top + len(extra_nodes)
                    dome = max(0.0, (1.0 - (2.0 * i / nx - 1.0) ** 2) * (1.0 - v * v))
                    extra_nodes.append((x, y, -0.85 * rise_m * dome))
                    interior_map[idx] = new_idx

        nodes = np.vstack([top_nodes, np.asarray(extra_nodes, dtype=np.float64)]) if extra_nodes else top_nodes
        bot_tris_raw = _grid_triangles(nx, ny, offset=0, flip=True)
        bot_tris = np.vectorize(interior_map.get)(bot_tris_raw).astype(np.int32)
        tris = np.vstack([top_tris, bot_tris])
    else:
        nodes = top_nodes
        tris = top_tris

    # Perimeter aluminum clamp frame ring
    ring_ordered = (
        [i for i in range(nx + 1)]
        + [j * cols + nx for j in range(1, ny + 1)]
        + [ny * cols + i for i in range(nx - 1, -1, -1)]
        + [j * cols for j in range(ny - 1, 0, -1)]
    )
    poles = [
        PoleChain(
            name="Perimeter_Clamp_Frame",
            node_indices=ring_ordered,
            role="arch",
            pole_id=pole_id,
            is_rigid_support=True,
            closed=True,
        )
    ]

    if double_layer:
        lower_grid = [[int(interior_map[j * cols + i]) for i in range(cols)] for j in range(ny + 1)]
        pneu_surface_grid: Dict[str, Any] = {
            "kind": "double_rect",
            "rows": ny + 1,
            "cols": nx + 1,
            "lower_grid": lower_grid,
        }
    else:
        pneu_surface_grid = {"kind": "rect", "rows": ny + 1, "cols": nx + 1}

    return TensileMesh(
        nodes=nodes,
        triangles=tris,
        fixed_nodes=perim_indices,
        poles=poles,
        anchor_labels={perim_indices[0]: "Clamp_Frame_Anchor"},
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        internal_pressure_pa=p_int,
        double_layer=bool(double_layer),
        material_id=mat.id,
        pole_id=pole_id,
        preset_type="pneumatic_cushion",
        params={
            "span_x_m": span_x_m,
            "span_y_m": span_y_m,
            "rise_m": rise_m,
            "internal_pressure_pa": p_int,
            "double_layer": bool(double_layer),
            "nx": nx,
            "ny": ny,
            "surface_grid": pneu_surface_grid,
        },
    )


def generate_bending_active_tent(
    style: str = "dome",  # "dome" (crossed flexible diagonal poles) or "tunnel" (parallel flexible hoop poles)
    span_x_m: float = 3.2,
    span_y_m: float = 3.2,
    arch_height_m: float = 1.55,
    n_hoops: int = 3,
    nx: int = 12,
    ny: int = 12,
    material_id: str = "ripstop_40d_silnylon",
    cable_id: str = "cable_dyneema_4",
    pole_id: str = "gfrp_pole_12_7",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Generate a bending-active camping dome or tunnel tent with elastic fiberglass/aluminum poles."""
    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m
    is_tunnel = (style or "dome").lower() == "tunnel"

    if is_tunnel:
        hoops = max(2, min(5, int(n_hoops)))
        sub_y = max(4, ny // (hoops - 1))
        ny_eff = (hoops - 1) * sub_y
        nx_eff = max(8, nx)
    else:
        nx_eff = max(8, nx if nx % 2 == 0 else nx + 1)
        ny_eff = nx_eff  # Square grid so two diagonal poles cross cleanly at apex!

    cols = nx_eff + 1
    nodes = np.zeros(((nx_eff + 1) * (ny_eff + 1), 3), dtype=np.float64)
    for j in range(ny_eff + 1):
        v = 2.0 * j / ny_eff - 1.0
        for i in range(nx_eff + 1):
            u = 2.0 * i / nx_eff - 1.0
            if is_tunnel:
                # Uniform angular arch spacing (prevents corner segment stretching!)
                theta = math.pi * (i / float(nx_eff))
                x = -0.5 * span_x_m * math.cos(theta)
                y = 0.5 * span_y_m * v
                z = arch_height_m * math.sin(theta)
                if i == 0 or i == nx_eff:
                    z = 0.0
            else:
                # Smooth crossed-pole dome surface with gentle slope at corners
                x = 0.5 * span_x_m * u
                y = 0.5 * span_y_m * v
                r2 = min(1.0, 0.5 * (u * u + v * v))
                z = arch_height_m * (1.0 - r2)
                if (i in (0, nx_eff)) and (j in (0, ny_eff)):
                    z = 0.0
            nodes[j * cols + i] = (x, y, max(0.0, z))

    tris = _grid_triangles(nx_eff, ny_eff)
    poles: List[PoleChain] = []
    cables: List[CableChain] = []
    fixed: List[int] = []
    labels: Dict[int, str] = {}

    guys: List[GuyCable] = []

    if is_tunnel:
        for h in range(hoops):
            j_row = h * sub_y
            hoop_nodes = [j_row * cols + i for i in range(nx_eff + 1)]
            # Pin ONLY the two ground feet of each flexible hoop! Interior pole nodes bend freely in DR!
            fixed.extend([hoop_nodes[0], hoop_nodes[-1]])
            labels[hoop_nodes[0]] = f"Hoop_{h + 1}_Left_Foot"
            labels[hoop_nodes[-1]] = f"Hoop_{h + 1}_Right_Foot"
            rest_l = _polyline_length(nodes[hoop_nodes])
            poles.append(
                PoleChain(
                    name=f"Flexible_Hoop_{h + 1}",
                    node_indices=hoop_nodes,
                    role="bending_pole",
                    pole_id=pole_id,
                    is_bending_active=True,
                    rest_length_m=rest_l,
                )
            )
            # Outer hoops require longitudinal guy-ropes to ground stakes (otherwise tunnel hoops fold!)
            if h == 0 or h == hoops - 1:
                y_dir = -1.0 if h == 0 else 1.0
                for q_frac, side_tag in ((0.25, "Left"), (0.5, "Crown"), (0.75, "Right")):
                    q_node = hoop_nodes[int(round(q_frac * nx_eff))]
                    qx, qy, qz = nodes[q_node]
                    guys.append(
                        GuyCable(
                            name=f"Tunnel_Guy_H{h + 1}_{side_tag}",
                            top_node=q_node,
                            anchor_xyz_m=(float(qx), float(qy + y_dir * 0.9 * max(qz, 0.5)), 0.0),
                            cable_id=cable_id,
                            prestress_kn=max(0.06, ps * span_x_m * 0.5),
                        )
                    )
        # Perimeter hem tension lines
        hem_t = max(0.06, ps * span_y_m / (8.0 * 0.08))
        cables.append(
            CableChain("Hem_Left", [j * cols for j in range(ny_eff + 1)], "edge", cable_id, hem_t, 5.0, True)
        )
        cables.append(
            CableChain("Hem_Right", [j * cols + nx_eff for j in range(ny_eff + 1)], "edge", cable_id, hem_t, 5.0, True)
        )
    else:
        # Crossed diagonal bending-active dome poles (corner-to-corner through apex)
        diag1 = [k * cols + k for k in range(nx_eff + 1)]
        diag2 = [k * cols + (nx_eff - k) for k in range(nx_eff + 1)]
        corners = [0, nx_eff, ny_eff * cols, ny_eff * cols + nx_eff]
        fixed.extend(corners)
        for idx_c, cid in enumerate(corners):
            labels[cid] = f"Dome_Corner_Stake_{idx_c + 1}"

        for p_idx, diag in enumerate((diag1, diag2), start=1):
            rest_l = _polyline_length(nodes[diag])
            poles.append(
                PoleChain(
                    name=f"Flexible_Dome_Pole_{p_idx}",
                    node_indices=diag,
                    role="bending_pole",
                    pole_id=pole_id,
                    is_bending_active=True,
                    rest_length_m=rest_l,
                )
            )

        # Scalloped bottom flysheet hem cables along 4 sides
        hem_t = max(0.05, ps * span_x_m / (8.0 * 0.08))
        cables = [
            CableChain("Fly_Hem_South", list(range(nx_eff + 1)), "edge", cable_id, hem_t, 8.0, True),
            CableChain("Fly_Hem_East", [j * cols + nx_eff for j in range(ny_eff + 1)], "edge", cable_id, hem_t, 8.0, True),
            CableChain(
                "Fly_Hem_North",
                [ny_eff * cols + i for i in range(nx_eff, -1, -1)],
                "edge",
                cable_id,
                hem_t,
                8.0,
                True,
            ),
            CableChain("Fly_Hem_West", [j * cols for j in range(ny_eff, -1, -1)], "edge", cable_id, hem_t, 8.0, True),
        ]

    return TensileMesh(
        nodes=nodes,
        triangles=tris,
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        guy_cables=guys,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="bending_active_tent",
        params={
            "style": "tunnel" if is_tunnel else "dome",
            "span_x_m": span_x_m,
            "span_y_m": span_y_m,
            "arch_height_m": arch_height_m,
            "n_hoops": n_hoops,
            "nx": nx_eff,
            "ny": ny_eff,
            "surface_grid": {"kind": "rect", "rows": ny_eff + 1, "cols": nx_eff + 1},
        },
    )


def generate_from_custom_boundary(
    corner_points_m: Sequence[Tuple[float, float, float]],
    edge_roles: Optional[Sequence[str]] = None,
    cable_sag_pct: float = 8.0,
    rings: int = 7,
    material_id: str = "pvc_type3_1002",
    cable_id: str = "cable_ss_10",
    pole_id: str = "steel_chs_139",
    prestress_kn_m: Optional[float] = None,
) -> TensileMesh:
    """Create a tensile mesh spanning any closed 3D boundary polygon (e.g., from 3D Sketcher or CAD wires).

    Each edge `k -> (k+1)%N` can be tagged as `"edge_cable"`, `"rigid_beam"`, or `"bending_pole"`.
    """
    pts = [tuple(float(v) for v in p) for p in corner_points_m]
    n_pts = len(pts)
    if n_pts < 3:
        raise ValueError("Custom boundary requires at least 3 corner points.")

    mat = get_membrane_material(material_id)
    ps = float(prestress_kn_m) if prestress_kn_m is not None else mat.default_prestress_warp_kn_m
    roles = list(edge_roles) if edge_roles else ["edge_cable"] * n_pts
    while len(roles) < n_pts:
        roles.append("edge_cable")

    sub_per_edge = max(4, int(rings))
    n_ang = n_pts * sub_per_edge
    center = np.mean(np.asarray(pts, dtype=np.float64), axis=0)

    nodes: List[Tuple[float, float, float]] = [(float(center[0]), float(center[1]), float(center[2]))]
    ring_start: List[int] = []
    for r_idx in range(1, rings + 1):
        frac = r_idx / float(rings)
        ring_start.append(len(nodes))
        for k in range(n_pts):
            ca = pts[k]
            cb = pts[(k + 1) % n_pts]
            for s in range(sub_per_edge):
                t = s / float(sub_per_edge)
                bx = (1.0 - t) * ca[0] + t * cb[0]
                by = (1.0 - t) * ca[1] + t * cb[1]
                bz = (1.0 - t) * ca[2] + t * cb[2]
                nodes.append(
                    (
                        (1.0 - frac) * float(center[0]) + frac * bx,
                        (1.0 - frac) * float(center[1]) + frac * by,
                        (1.0 - frac) * float(center[2]) + frac * bz,
                    )
                )

    tris: List[Tuple[int, int, int]] = []
    r0 = ring_start[0]
    for a in range(n_ang):
        an = (a + 1) % n_ang
        tris.append((0, r0 + a, r0 + an))
    for r_idx in range(rings - 1):
        ri = ring_start[r_idx]
        ro = ring_start[r_idx + 1]
        for a in range(n_ang):
            an = (a + 1) % n_ang
            tris.append((ri + a, ro + a, ro + an))
            tris.append((ri + a, ro + an, ri + an))

    outer_base = ring_start[-1]
    fixed = [outer_base + k * sub_per_edge for k in range(n_pts)]
    cables: List[CableChain] = []
    poles: List[PoleChain] = []
    labels = {fixed[k]: f"Anchor_{k + 1}" for k in range(n_pts)}
    sag = max(0.03, min(0.22, cable_sag_pct / 100.0))

    nodes_arr = np.asarray(nodes, dtype=np.float64)
    for k in range(n_pts):
        chain = [outer_base + k * sub_per_edge + s for s in range(sub_per_edge)]
        chain.append(outer_base + ((k + 1) % n_pts) * sub_per_edge)
        role = roles[k]
        span = float(np.linalg.norm(nodes_arr[chain[-1]] - nodes_arr[chain[0]]))
        if role == "rigid_beam":
            fixed.extend(chain)
            poles.append(
                PoleChain(
                    name=f"Rigid_Edge_{k + 1}",
                    node_indices=chain,
                    role="arch",
                    pole_id=pole_id,
                    is_rigid_support=True,
                )
            )
        elif role == "bending_pole":
            poles.append(
                PoleChain(
                    name=f"Bending_Edge_{k + 1}",
                    node_indices=chain,
                    role="bending_pole",
                    pole_id="gfrp_pole_12_7",
                    is_bending_active=True,
                    rest_length_m=span * 1.03,
                )
            )
        else:
            t_c = ps * max(span, 0.5) / (8.0 * sag)
            cables.append(
                CableChain(f"Custom_Cable_{k + 1}", chain, "edge", cable_id, t_c, cable_sag_pct, True)
            )

    return TensileMesh(
        nodes=nodes_arr,
        triangles=np.asarray(tris, dtype=np.int32),
        fixed_nodes=fixed,
        edge_cables=cables,
        poles=poles,
        anchor_labels=labels,
        prestress_warp_kn_m=ps,
        prestress_weft_kn_m=ps,
        material_id=mat.id,
        cable_id=cable_id,
        pole_id=pole_id,
        preset_type="custom_boundary",
        params={
            "n_corners": n_pts,
            "cable_sag_pct": cable_sag_pct,
            "rings": rings,
            "corner_points_m": [[float(c) for c in pt] for pt in pts],
            "edge_roles": list(roles),
            "surface_grid": {
                "kind": "polar_disc",
                "rings": rings,
                "sectors": n_ang,
                "center_idx": 0,
                "first_ring_idx": 1,
            },
        },
    )


def generate_preset(preset_type: str, **kwargs: Any) -> TensileMesh:
    """Dispatch generator by preset key."""
    key = (preset_type or "hypar").lower()
    if key == "hypar":
        return generate_hypar_tent(**kwargs)
    if key == "star_sail":
        return generate_star_shade_sail(**kwargs)
    if key == "conic":
        return generate_conic_tent(**kwargs)
    if key == "ridge_valley":
        return generate_ridge_valley_tent(**kwargs)
    if key == "arch_vault":
        return generate_arch_vault_tent(**kwargs)
    if key == "pneumatic_cushion":
        return generate_pneumatic_tent(**kwargs)
    if key == "bending_active_tent":
        return generate_bending_active_tent(**kwargs)
    if key == "custom_boundary":
        return generate_from_custom_boundary(**kwargs)
    raise ValueError(f"Unknown tensile preset type: {preset_type}")
