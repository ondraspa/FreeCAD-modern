# SPDX-License-Identifier: LGPL-2.1-or-later

"""Smooth 2.5D monolithic CAD reconstruction (Sketch + Solid) and 3D mesh export."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from .compliant_simp import TopOpt25DProblem, TopOpt25DResult


@dataclass
class ReconstructedCadResult:
    """Native FreeCAD objects produced from a topology-optimized density field."""

    solid_object: object
    sketch_object: Optional[object]
    loop_count: int
    volume_mm3: float
    cutoff: float


def _marching_squares_segments(grid: np.ndarray, level: float) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Extract oriented iso-contour line segments on a padded 2D grid.

    Returns segments in grid index coordinates `(x, y)` where `x in [0, nx-1]`
    and `y in [0, ny-1]`.
    """
    ny, nx = grid.shape
    segs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []

    def interp(v0: float, v1: float) -> float:
        dv = v1 - v0
        if abs(dv) < 1e-12:
            return 0.5
        t = (level - v0) / dv
        return max(0.02, min(0.98, float(t)))

    # Standard 16-case lookup table on edges: 0=bottom, 1=right, 2=top, 3=left
    table = {
        0: [],
        1: [(3, 0)],
        2: [(0, 1)],
        3: [(3, 1)],
        4: [(1, 2)],
        5: [(3, 2), (0, 1)],
        6: [(0, 2)],
        7: [(3, 2)],
        8: [(2, 3)],
        9: [(2, 0)],
        10: [(2, 1), (0, 3)],
        11: [(2, 1)],
        12: [(1, 3)],
        13: [(1, 0)],
        14: [(0, 3)],
        15: [],
    }

    for j in range(ny - 1):
        for i in range(nx - 1):
            v0 = float(grid[j, i])          # BL
            v1 = float(grid[j, i + 1])      # BR
            v2 = float(grid[j + 1, i + 1])  # TR
            v3 = float(grid[j + 1, i])      # TL
            code = (
                (1 if v0 >= level else 0)
                | (2 if v1 >= level else 0)
                | (4 if v2 >= level else 0)
                | (8 if v3 >= level else 0)
            )
            edges = table[code]
            if not edges:
                continue

            pts = {
                0: (i + interp(v0, v1), float(j)),
                1: (float(i + 1), j + interp(v1, v2)),
                2: (i + interp(v3, v2), float(j + 1)),
                3: (float(i), j + interp(v0, v3)),
            }
            for e_a, e_b in edges:
                p_a = pts[e_a]
                p_b = pts[e_b]
                if math.hypot(p_b[0] - p_a[0], p_b[1] - p_a[1]) > 1e-6:
                    segs.append((p_a, p_b))
    return segs


def _chain_segments_into_loops(
    segments: List[Tuple[Tuple[float, float], Tuple[float, float]]],
    quant: int = 4,
) -> List[List[Tuple[float, float]]]:
    """Stitch unordered marching-squares segments into closed 2D polygon loops."""
    if not segments:
        return []

    def key(pt: Tuple[float, float]) -> Tuple[int, int]:
        return (int(round(pt[0] * (10 ** quant))), int(round(pt[1] * (10 ** quant))))

    adj: Dict[Tuple[int, int], List[int]] = {}
    for idx, (a, b) in enumerate(segments):
        adj.setdefault(key(a), []).append(idx)
        adj.setdefault(key(b), []).append(idx)

    used = [False] * len(segments)
    loops: List[List[Tuple[float, float]]] = []

    for start_idx in range(len(segments)):
        if used[start_idx]:
            continue
        used[start_idx] = True
        a, b = segments[start_idx]
        poly = [a, b]
        cur_k = key(b)
        start_k = key(a)

        while cur_k != start_k:
            nxt_idx = None
            for cand in adj.get(cur_k, ()):
                if not used[cand]:
                    nxt_idx = cand
                    break
            if nxt_idx is None:
                break
            used[nxt_idx] = True
            sa, sb = segments[nxt_idx]
            if key(sa) == cur_k:
                poly.append(sb)
                cur_k = key(sb)
            else:
                poly.append(sa)
                cur_k = key(sa)

        if len(poly) >= 4 and key(poly[0]) == key(poly[-1]):
            loops.append(poly[:-1])

    return loops


def _chaikin_smooth_closed(pts: List[Tuple[float, float]], iterations: int = 2) -> List[Tuple[float, float]]:
    """Apply Chaikin corner-cutting smoothing to a closed 2D polygon."""
    cur = list(pts)
    for _ in range(iterations):
        n = len(cur)
        if n < 3:
            break
        nxt: List[Tuple[float, float]] = []
        for i in range(n):
            p0 = cur[i]
            p1 = cur[(i + 1) % n]
            q = (0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1])
            r = (0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1])
            nxt.append(q)
            nxt.append(r)
        cur = nxt
    return cur


def _rdp_simplify_open(pts: List[Tuple[float, float]], eps: float) -> List[Tuple[float, float]]:
    """Ramer-Douglas-Peucker simplification on an open 2D polyline."""
    if len(pts) <= 2:
        return pts
    x1, y1 = pts[0]
    x2, y2 = pts[-1]
    dx = x2 - x1
    dy = y2 - y1
    denom = math.hypot(dx, dy)
    max_d = -1.0
    max_i = 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        if denom < 1e-12:
            d = math.hypot(px - x1, py - y1)
        else:
            d = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / denom
        if d > max_d:
            max_d = d
            max_i = i
    if max_d > eps:
        left = _rdp_simplify_open(pts[: max_i + 1], eps)
        right = _rdp_simplify_open(pts[max_i:], eps)
        return left[:-1] + right
    return [pts[0], pts[-1]]


def _simplify_closed_polygon(pts: List[Tuple[float, float]], tol: float = 0.25) -> List[Tuple[float, float]]:
    """Decimate redundant vertices on a closed loop so CAD faces stay smooth and lightweight."""
    if len(pts) < 6:
        return pts
    # First remove near-duplicate adjacent points
    dedup: List[Tuple[float, float]] = [pts[0]]
    min_seg = max(0.08, tol * 0.6)
    for pt in pts[1:]:
        if math.hypot(pt[0] - dedup[-1][0], pt[1] - dedup[-1][1]) >= min_seg:
            dedup.append(pt)
    if len(dedup) >= 4 and math.hypot(dedup[0][0] - dedup[-1][0], dedup[0][1] - dedup[-1][1]) < min_seg:
        dedup.pop()
    if len(dedup) < 6:
        return dedup if len(dedup) >= 3 else pts

    # Split at farthest point from index 0 and apply RDP to both halves
    far_i = max(range(1, len(dedup)), key=lambda i: math.hypot(dedup[i][0] - dedup[0][0], dedup[i][1] - dedup[0][1]))
    h1 = _rdp_simplify_open(dedup[: far_i + 1], tol)
    h2 = _rdp_simplify_open(dedup[far_i:] + [dedup[0]], tol)
    out = h1[:-1] + h2[:-1]
    return out if len(out) >= 3 else dedup


def _polygon_signed_area(pts: List[Tuple[float, float]]) -> float:
    area = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area += x0 * y1 - x1 * y0
    return 0.5 * area


def _point_in_polygon(pt: Tuple[float, float], poly: List[Tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) + 1e-15) + x1):
            inside = not inside
    return inside


def reconstruct_25d_cad_solid(
    doc,
    result: TopOpt25DResult,
    cutoff: float = 0.45,
    smooth_iterations: int = 1,
    create_sketch: bool = True,
    solid_name: str = "OptimizedFlexure",
    study=None,
) -> ReconstructedCadResult:
    """Reconstruct a smooth 2.5D Wire-EDM/CNC BREP solid (and optional Sketch) from SIMP density."""
    import FreeCAD
    import Part

    prob: TopOpt25DProblem = result.problem
    rho = np.asarray(result.density, dtype=np.float64)
    ny, nx = rho.shape
    dx = prob.width_mm / nx
    dy = prob.height_mm / ny

    # Pad density field with a zero border so outer loops always close cleanly
    padded = np.zeros((ny + 2, nx + 2), dtype=np.float64)
    padded[1:-1, 1:-1] = rho

    segs = _marching_squares_segments(padded, level=float(cutoff))
    raw_loops = _chain_segments_into_loops(segs)

    # Convert grid coordinates -> physical (u, v) in mm, smooth, and decimate cleanly
    min_area_mm2 = max(1.0, 2.0 * dx * dy)
    cell_size = min(dx, dy)
    uv_loops: List[List[Tuple[float, float]]] = []
    for loop in raw_loops:
        phys = [((gx - 0.5) * dx, (gy - 0.5) * dy) for (gx, gy) in loop]
        phys = [
            (max(0.0, min(prob.width_mm, u)), max(0.0, min(prob.height_mm, v)))
            for (u, v) in phys
        ]
        if abs(_polygon_signed_area(phys)) < min_area_mm2:
            continue
        smoothed = _chaikin_smooth_closed(phys, iterations=max(0, int(smooth_iterations)))
        smoothed = _simplify_closed_polygon(smoothed, tol=max(0.25, 0.35 * cell_size))
        if len(smoothed) >= 3 and abs(_polygon_signed_area(smoothed)) >= min_area_mm2:
            uv_loops.append(smoothed)

    if not uv_loops:
        raise RuntimeError(
            f"No closed solid contours found at density cutoff {cutoff:.2f}. Try lowering the cutoff."
        )

    origin = FreeCAD.Vector(*prob.plane_origin_3d)
    u_vec = FreeCAD.Vector(*prob.u_axis_3d)
    v_vec = FreeCAD.Vector(*prob.v_axis_3d)
    n_vec = FreeCAD.Vector(*prob.n_axis_3d)

    def uv_to_3d(u: float, v: float) -> FreeCAD.Vector:
        return origin + u_vec * u + v_vec * v

    def make_wire_from_loop(pts: List[Tuple[float, float]]) -> Part.Wire:
        pts3 = [uv_to_3d(u, v) for (u, v) in pts]
        n = len(pts3)
        if n < 3:
            raise ValueError("Contour loop has fewer than 3 points.")

        # Detect corner indices (turning angle > 35 deg) so flat mounting faces
        # (locked base, piezo drive pocket, stylus collar) stay distinct planar faces
        # while curved flexure bridges become smooth NURBS B-Spline edges!
        corners: List[int] = []
        for i in range(n):
            p_prev = pts3[(i - 1) % n]
            p_cur = pts3[i]
            p_next = pts3[(i + 1) % n]
            v1 = p_cur - p_prev
            v2 = p_next - p_cur
            if v1.Length < 1e-6 or v2.Length < 1e-6:
                continue
            v1.normalize()
            v2.normalize()
            cos_ang = max(-1.0, min(1.0, float(v1.dot(v2))))
            if cos_ang < 0.82:  # > ~35 deg bend
                corners.append(i)

        # Ensure at least 4 split anchors on large closed loops so Fixed and Piezo
        # constraints never collapse onto a single shared perimeter face
        if len(corners) < 4 and n >= 8:
            step = max(2, n // 4)
            corners = sorted(set(corners + [0, step, 2 * step, 3 * step]))
            corners = [c for c in corners if c < n]

        if len(corners) >= 2:
            edges = []
            m = len(corners)
            for k in range(m):
                i0 = corners[k]
                i1 = corners[(k + 1) % m]
                if i1 > i0:
                    seg_pts = pts3[i0 : i1 + 1]
                else:
                    seg_pts = pts3[i0:] + pts3[: i1 + 1]
                # Deduplicate close points inside segment
                clean_seg = [seg_pts[0]]
                for sp in seg_pts[1:]:
                    if (sp - clean_seg[-1]).Length > 1e-3:
                        clean_seg.append(sp)
                if len(clean_seg) < 2:
                    continue
                if len(clean_seg) == 2:
                    edges.append(Part.makeLine(clean_seg[0], clean_seg[1]))
                else:
                    try:
                        # Cubic B-spline with buildFromPoles stays inside the convex hull
                        # (guaranteed no Runge overshoot / self-intersection) and clamps ends!
                        bs = Part.BSplineCurve()
                        bs.buildFromPoles(clean_seg, False, min(3, len(clean_seg) - 1))
                        edges.append(bs.toShape())
                    except Exception:
                        for j in range(len(clean_seg) - 1):
                            edges.append(Part.makeLine(clean_seg[j], clean_seg[j + 1]))
            if edges:
                try:
                    w = Part.Wire(edges)
                    f = Part.Face(w)
                    if w.isClosed() and not f.isNull() and f.isValid() and f.Area > 1e-3:
                        return w
                except Exception:
                    pass

        pts3_closed = pts3 + [pts3[0]]
        try:
            poly = Part.makePolygon(pts3_closed)
            if poly.isClosed():
                return Part.Wire(poly.Edges)
        except Exception:
            pass
        edges = [Part.makeLine(pts3_closed[i], pts3_closed[i + 1]) for i in range(len(pts3_closed) - 1)]
        return Part.Wire(edges)

    # Classify loops into outer shells vs holes by containment nesting depth
    uv_loops.sort(key=lambda p: abs(_polygon_signed_area(p)), reverse=True)
    depths: List[int] = []
    for idx, loop in enumerate(uv_loops):
        probe = loop[0]
        d = 0
        for other_idx, other in enumerate(uv_loops):
            if other_idx == idx:
                continue
            if abs(_polygon_signed_area(other)) > abs(_polygon_signed_area(loop)):
                if _point_in_polygon(probe, other):
                    d += 1
        depths.append(d)

    # Build faces for every even-depth outer loop, subtracting immediate odd-depth holes
    faces: List[Part.Face] = []
    for i, outer in enumerate(uv_loops):
        if depths[i] % 2 != 0:
            continue
        outer_wire = make_wire_from_loop(outer)
        outer_face = Part.Face(outer_wire)
        if not outer_face.isValid():
            # Fallback to exact clean polygon wire if spline face failed validity
            pts3_fb = [uv_to_3d(u, v) for (u, v) in outer] + [uv_to_3d(outer[0][0], outer[0][1])]
            outer_face = Part.Face(Part.Wire(Part.makePolygon(pts3_fb).Edges))
        hole_faces = []
        for j, inner in enumerate(uv_loops):
            if depths[j] == depths[i] + 1 and _point_in_polygon(inner[0], outer):
                try:
                    hf = Part.Face(make_wire_from_loop(inner))
                    if hf.isValid() and hf.Area > 1e-3:
                        hole_faces.append(hf)
                except Exception:
                    pass
        if hole_faces:
            try:
                cur_face = outer_face
                for hf in hole_faces:
                    cut_res = cur_face.cut(hf)
                    if cut_res.Faces and cut_res.isValid():
                        cur_face = cut_res
                faces.extend(cur_face.Faces)
                continue
            except Exception:
                pass
        faces.append(outer_face)

    # Extrude all valid faces along plate normal (keep largest connected solid or clean compound)
    extrude_vec = n_vec * float(prob.thickness_mm)
    solids = []
    for face in faces:
        try:
            ext = face.extrude(extrude_vec)
            if ext and not ext.isNull() and ext.isValid() and ext.Volume > 1e-3:
                solids.append(ext)
        except Exception:
            pass

    if not solids:
        raise RuntimeError("Failed to extrude 2.5D topology contours into a valid CAD solid.")

    solids.sort(key=lambda s: float(s.Volume), reverse=True)
    combined = solids[0]
    for s in solids[1:]:
        # Only fuse islands of meaningful size (> 5% of main solid) to avoid tiny floaters
        if s.Volume < 0.05 * combined.Volume:
            continue
        try:
            fused = combined.fuse(s)
            if fused and fused.isValid():
                combined = fused
        except Exception:
            pass

    # Create or replace native Part::Feature solid
    old = doc.getObject(solid_name)
    if old is not None:
        doc.removeObject(old.Name)
    solid_obj = doc.addObject("Part::Feature", solid_name)
    solid_obj.Label = f"Optimized Flexure (cutoff {cutoff:.2f})"
    solid_obj.Shape = combined
    if study is not None:
        study.addObject(solid_obj)

    if FreeCAD.GuiUp:
        try:
            solid_obj.ViewObject.ShapeColor = (0.14, 0.75, 0.65)
            solid_obj.ViewObject.Transparency = 0
        except Exception:
            pass

    # Optional editable Sketcher::SketchObject for user tweaking
    sketch_obj = None
    if create_sketch:
        sk_name = f"{solid_name}_Sketch"
        old_sk = doc.getObject(sk_name)
        if old_sk is not None:
            doc.removeObject(old_sk.Name)
        try:
            sketch_obj = doc.addObject("Sketcher::SketchObject", sk_name)
            sketch_obj.Label = f"{solid_name} Profile Sketch"
            # Place sketch on the 2.5D plane
            rot = FreeCAD.Rotation(u_vec, v_vec, n_vec, "XYZ")
            sketch_obj.Placement = FreeCAD.Placement(origin, rot)
            for loop in uv_loops:
                # Subsample slightly so Sketcher stays ultra-responsive
                step = max(1, len(loop) // 48)
                pts_sk = loop[::step]
                n_pts = len(pts_sk)
                for k in range(n_pts):
                    p0 = pts_sk[k]
                    p1 = pts_sk[(k + 1) % n_pts]
                    if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-4:
                        sketch_obj.addGeometry(
                            Part.LineSegment(
                                FreeCAD.Vector(p0[0], p0[1], 0.0),
                                FreeCAD.Vector(p1[0], p1[1], 0.0),
                            ),
                            False,
                        )
            if study is not None:
                study.addObject(sketch_obj)
            if FreeCAD.GuiUp:
                sketch_obj.ViewObject.Visibility = False
        except Exception:
            sketch_obj = None

    doc.recompute()
    return ReconstructedCadResult(
        solid_object=solid_obj,
        sketch_object=sketch_obj,
        loop_count=len(uv_loops),
        volume_mm3=float(combined.Volume),
        cutoff=float(cutoff),
    )


def export_3d_density_mesh(
    doc,
    density_3d: np.ndarray,
    bbox_min: Tuple[float, float, float],
    spacing: Tuple[float, float, float],
    cutoff: float = 0.45,
    name: str = "Optimized3DMesh",
):
    """Extract a smoothed 3D surface mesh from a 3D voxel density array via VTK."""
    import Mesh
    import vtk

    nz, ny, nx = density_3d.shape
    padded = np.zeros((nz + 2, ny + 2, nx + 2), dtype=np.float32)
    padded[1:-1, 1:-1, 1:-1] = density_3d.astype(np.float32)

    img = vtk.vtkImageData()
    img.SetDimensions(nx + 2, ny + 2, nz + 2)
    img.SetOrigin(
        bbox_min[0] - spacing[0],
        bbox_min[1] - spacing[1],
        bbox_min[2] - spacing[2],
    )
    img.SetSpacing(*spacing)

    from vtk.util import numpy_support

    flat = numpy_support.numpy_to_vtk(padded.ravel(order="C"), deep=True)
    flat.SetName("density")
    img.GetPointData().SetScalars(flat)

    mc = vtk.vtkFlyingEdges3D()
    mc.SetInputData(img)
    mc.SetValue(0, float(cutoff))
    mc.Update()

    smooth = vtk.vtkWindowedSincPolyDataFilter()
    smooth.SetInputConnection(mc.GetOutputPort())
    smooth.SetNumberOfIterations(12)
    smooth.SetPassBand(0.1)
    smooth.Update()

    poly = smooth.GetOutput()
    facets = []
    pts = poly.GetPoints()
    cells = poly.GetPolys()
    cells.InitTraversal()
    id_list = vtk.vtkIdList()
    while cells.GetNextCell(id_list):
        if id_list.GetNumberOfIds() == 3:
            p0 = pts.GetPoint(id_list.GetId(0))
            p1 = pts.GetPoint(id_list.GetId(1))
            p2 = pts.GetPoint(id_list.GetId(2))
            facets.append([p0, p1, p2])

    mesh_obj = doc.addObject("Mesh::Feature", name)
    mesh_obj.Mesh = Mesh.Mesh(facets)
    doc.recompute()
    return mesh_obj
