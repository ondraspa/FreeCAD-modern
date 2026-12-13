# SPDX-License-Identifier: LGPL-2.1-or-later

"""Blender -> FreeCAD geometry reconstruction: Context Mesh & Catmull-Clark SubD Cage -> OCCT NURBS."""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Sequence, Tuple

import numpy as np

import FreeCAD
import Part


def _catmull_clark_step(
    verts: np.ndarray,
    faces: List[List[int]],
) -> Tuple[np.ndarray, List[List[int]]]:
    """Perform one exact Catmull-Clark subdivision step on an arbitrary polygon mesh.

    Returns `(new_verts, new_quad_faces)`. Every output face is a quad `[v_orig, v_edge_next, v_face, v_edge_prev]`
    ordered deterministically so tracking parent quads through multiple steps forms exact `(2^k+1)x(2^k+1)` grids.
    """
    n_v = len(verts)
    n_f = len(faces)
    if n_v == 0 or n_f == 0:
        return verts.copy(), []

    # 1. Face points = centroid of each face
    face_pts = np.zeros((n_f, 3), dtype=np.float64)
    for fi, f in enumerate(faces):
        face_pts[fi] = np.mean(verts[f], axis=0)

    # 2. Edge adjacency: canonical undirected edge (min, max) -> list of incident face indices
    edge_faces: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    vert_faces: Dict[int, List[int]] = defaultdict(list)
    vert_edges: Dict[int, set] = defaultdict(set)

    for fi, f in enumerate(faces):
        m = len(f)
        for i in range(m):
            a = int(f[i])
            b = int(f[(i + 1) % m])
            ek = (a, b) if a < b else (b, a)
            edge_faces[ek].append(fi)
            vert_faces[a].append(fi)
            vert_edges[a].add(ek)

    # 3. Edge points
    edge_keys = list(edge_faces.keys())
    edge_to_idx: Dict[Tuple[int, int], int] = {}
    edge_pts = np.zeros((len(edge_keys), 3), dtype=np.float64)
    edge_midpoints: Dict[Tuple[int, int], np.ndarray] = {}

    for ei, ek in enumerate(edge_keys):
        edge_to_idx[ek] = n_v + n_f + ei
        a, b = ek
        mid = 0.5 * (verts[a] + verts[b])
        edge_midpoints[ek] = mid
        adj_f = edge_faces[ek]
        if len(adj_f) == 2:
            edge_pts[ei] = 0.25 * (verts[a] + verts[b] + face_pts[adj_f[0]] + face_pts[adj_f[1]])
        else:
            # Boundary or non-manifold crease edge: keep midpoint
            edge_pts[ei] = mid

    # 4. Updated original vertices
    new_orig = np.zeros_like(verts, dtype=np.float64)
    for vi in range(n_v):
        inc_edges = list(vert_edges[vi])
        boundary_edges = [ek for ek in inc_edges if len(edge_faces[ek]) < 2]
        if boundary_edges:
            # Boundary Catmull-Clark crease rule
            if len(boundary_edges) == 2:
                other_pts = []
                for a, b in boundary_edges:
                    other = b if a == vi else a
                    other_pts.append(verts[other])
                new_orig[vi] = 0.75 * verts[vi] + 0.125 * (other_pts[0] + other_pts[1])
            else:
                # Corner / dart: pin vertex
                new_orig[vi] = verts[vi]
        else:
            inc_f = vert_faces[vi]
            n = len(inc_edges)
            if n < 3 or not inc_f:
                new_orig[vi] = verts[vi]
            else:
                F_avg = np.mean(face_pts[inc_f], axis=0)
                R_avg = np.mean([edge_midpoints[ek] for ek in inc_edges], axis=0)
                new_orig[vi] = (F_avg + 2.0 * R_avg + (n - 3.0) * verts[vi]) / float(n)

    all_verts = np.vstack([new_orig, face_pts, edge_pts])

    # 5. Build child quads for every face corner
    new_faces: List[List[int]] = []
    for fi, f in enumerate(faces):
        m = len(f)
        f_pt_idx = n_v + fi
        for i in range(m):
            v_curr = int(f[i])
            v_next = int(f[(i + 1) % m])
            v_prev = int(f[(i - 1) % m])
            ek_next = (v_curr, v_next) if v_curr < v_next else (v_next, v_curr)
            ek_prev = (v_prev, v_curr) if v_prev < v_curr else (v_curr, v_prev)
            new_faces.append([v_curr, edge_to_idx[ek_next], f_pt_idx, edge_to_idx[ek_prev]])

    return all_verts, new_faces


def _assemble_quad_grid(
    verts: np.ndarray,
    child_quads: List[List[int]],
    levels: int,
) -> List[List[FreeCAD.Vector]]:
    """Assemble the `(2^levels + 1) x (2^levels + 1)` point grid of a single original quad.

    In `_catmull_clark_step`, a quad `[v0, v1, v2, v3]` produces 4 child quads in corner order:
      c0 = (0,0) corner [v0, e01, fc, e30] -> oriented (+u, +v)
      c1 = (1,0) corner [v1, e12, fc, e01] -> rotated +90 deg
      c2 = (1,1) corner [v2, e23, fc, e12] -> rotated 180 deg
      c3 = (0,1) corner [v3, e30, fc, e23] -> rotated -90 deg
    We orient each child consistently into canonical `(u, v)` indices `[0..N]` recursively.
    """
    n_cells = 1 << levels
    grid_idx: List[List[int]] = [[-1] * (n_cells + 1) for _ in range(n_cells + 1)]

    def _fill(quad_slice: List[List[int]], level: int, u0: int, v0: int, du_u: int, du_v: int, dv_u: int, dv_v: int):
        if level == 0:
            q = quad_slice[0]
            # q = [p(0,0), p(1,0), p(1,1), p(0,1)] in local child axes
            grid_idx[v0][u0] = q[0]
            grid_idx[v0 + du_v][u0 + du_u] = q[1]
            grid_idx[v0 + du_v + dv_v][u0 + du_u + dv_u] = q[2]
            grid_idx[v0 + dv_v][u0 + dv_u] = q[3]
            return

        half = 1 << (level - 1)
        stride = len(quad_slice) // 4
        # Child 0 at local (0, 0), local u -> +u, local v -> +v
        _fill(quad_slice[0:stride], level - 1, u0, v0, du_u, du_v, dv_u, dv_v)
        # Child 1 at local (2*half, 0), local u -> +v, local v -> -u
        _fill(
            quad_slice[stride : 2 * stride],
            level - 1,
            u0 + 2 * half * du_u,
            v0 + 2 * half * du_v,
            dv_u,
            dv_v,
            -du_u,
            -du_v,
        )
        # Child 2 at local (2*half, 2*half), local u -> -u, local v -> -v
        _fill(
            quad_slice[2 * stride : 3 * stride],
            level - 1,
            u0 + 2 * half * (du_u + dv_u),
            v0 + 2 * half * (du_v + dv_v),
            -du_u,
            -du_v,
            -dv_u,
            -dv_v,
        )
        # Child 3 at local (0, 2*half), local u -> -v, local v -> +u
        _fill(
            quad_slice[3 * stride : 4 * stride],
            level - 1,
            u0 + 2 * half * dv_u,
            v0 + 2 * half * dv_v,
            -dv_u,
            -dv_v,
            du_u,
            du_v,
        )

    _fill(child_quads, levels, 0, 0, 1, 0, 0, 1)

    pts_grid: List[List[FreeCAD.Vector]] = []
    for r in range(n_cells + 1):
        row = []
        for c in range(n_cells + 1):
            vi = grid_idx[r][c]
            p = verts[vi]
            row.append(FreeCAD.Vector(float(p[0]), float(p[1]), float(p[2])))
        pts_grid.append(row)
    return pts_grid


def reconstruct_subd_to_nurbs_shape(
    vertices_m: Sequence[Sequence[float]],
    faces: Sequence[Sequence[int]],
    subd_levels: int = 2,
    scale_to_mm: float = 1000.0,
) -> Tuple[Part.Shape, Dict[str, object]]:
    """Convert a Blender SubD control cage into stitched OCCT smooth `BSplineSurface` NURBS faces.

    - If the input contains non-quad faces (triangles / n-gons), runs 1 Catmull-Clark pre-step
      so every base patch is a pure quad.
    - Subdivides `levels` times (default 2 -> 5x5 control points per quad) and interpolates a
      bicubic `Part.BSplineSurface` patch per base quad, then sews into a `Part.Shell` and
      upgrades closed shells to a watertight `Part.Solid`.
    """
    verts = np.asarray(vertices_m, dtype=np.float64) * float(scale_to_mm)
    face_list = [[int(i) for i in f] for f in faces if len(f) >= 3]
    if len(verts) == 0 or not face_list:
        raise ValueError("SubD control cage is empty.")

    # Ensure all base patches are quads
    has_non_quad = any(len(f) != 4 for f in face_list)
    if has_non_quad:
        verts, face_list = _catmull_clark_step(verts, face_list)

    n_base_quads = len(face_list)
    # Clamp subdivision depth for large cages to stay snappy (<1.5s)
    levels = max(1, min(int(subd_levels), 2 if n_base_quads <= 400 else 1))

    cur_verts = verts
    cur_faces = face_list
    for _ in range(levels):
        cur_verts, cur_faces = _catmull_clark_step(cur_verts, cur_faces)

    quads_per_patch = 4**levels
    n_pts = (1 << levels) + 1
    deg = 3 if n_pts >= 5 else 2
    if n_pts == 5:
        mults = [4, 1, 4]
        knots = [0.0, 0.5, 1.0]
    else:
        mults = [3, 3]
        knots = [0.0, 1.0]

    nurbs_faces: List[Part.Face] = []
    for p_idx in range(n_base_quads):
        sub_slice = cur_faces[p_idx * quads_per_patch : (p_idx + 1) * quads_per_patch]
        grid = _assemble_quad_grid(cur_verts, sub_slice, levels)
        try:
            surf = Part.BSplineSurface()
            surf.buildFromPolesMultsKnots(grid, mults, mults, knots, knots, False, False, deg, deg)
            nurbs_faces.append(surf.toShape())
        except Exception:
            try:
                surf = Part.BSplineSurface()
                surf.interpolate(grid)
                nurbs_faces.append(surf.toShape())
            except Exception:
                pass

    if not nurbs_faces:
        raise RuntimeError("Failed to reconstruct NURBS faces from SubD cage.")

    is_solid = False
    try:
        comp = Part.makeCompound(nurbs_faces)
        comp.sewShape(0.05)
        if comp.Shells:
            shell = comp.Shells[0]
            shape: Part.Shape = shell
            if shell.isClosed():
                try:
                    solid = Part.makeSolid(shell)
                    if solid.Volume < 0:
                        solid.reverse()
                    if solid.isValid() and abs(solid.Volume) > 1.0e-3:
                        shape = solid
                        is_solid = True
                except Exception:
                    pass
        else:
            shape = comp
    except Exception:
        shape = Part.makeCompound(nurbs_faces)

    return shape, {
        "base_patch_count": n_base_quads,
        "nurbs_face_count": len(nurbs_faces),
        "subd_levels": levels,
        "is_solid": is_solid,
        "volume_mm3": round(abs(float(getattr(shape, "Volume", 0.0))), 2) if is_solid else 0.0,
    }


def reconstruct_context_mesh_shape(
    vertices_m: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    scale_to_mm: float = 1000.0,
) -> Tuple[Part.Shape, Dict[str, object]]:
    """Build a snap-ready FreeCAD Part.Shape shell/compound from a Blender triangle mesh (m -> mm).

    Works cleanly even when `BUILD_MESH=OFF` (no dependency on the `Mesh` module).
    """
    verts = np.asarray(vertices_m, dtype=np.float64) * float(scale_to_mm)
    tris = np.asarray(triangles, dtype=np.int64)
    if len(verts) == 0 or len(tris) == 0:
        raise ValueError("Context mesh has no triangles.")

    fc_pts = [FreeCAD.Vector(float(v[0]), float(v[1]), float(v[2])) for v in verts]
    faces: List[Part.Face] = []
    for t in tris:
        i0, i1, i2 = int(t[0]), int(t[1]), int(t[2])
        if i0 == i1 or i1 == i2 or i2 == i0:
            continue
        p0, p1, p2 = fc_pts[i0], fc_pts[i1], fc_pts[i2]
        if (p1 - p0).cross(p2 - p0).Length < 1.0e-6:
            continue
        try:
            poly = Part.makePolygon([p0, p1, p2, p0])
            faces.append(Part.Face(poly))
        except Exception:
            continue

    if not faces:
        raise RuntimeError("No valid non-degenerate faces in pulled mesh.")

    is_solid = False
    try:
        shell = Part.Shell(faces)
        shell.sewShape(0.05)
        shape: Part.Shape = shell
        if shell.isClosed():
            try:
                solid = Part.makeSolid(shell)
                if solid.Volume < 0:
                    solid.reverse()
                if solid.isValid():
                    shape = solid
                    is_solid = True
            except Exception:
                pass
    except Exception:
        shape = Part.makeCompound(faces)

    return shape, {
        "vertex_count": int(len(verts)),
        "face_count": len(faces),
        "is_solid": is_solid,
    }
