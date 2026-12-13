# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.3 — Parametric 3D Sketcher & Structural Tube / Pipe / Cable Sweep."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

import FreeCAD
import Part


def _fillet_3d_polyline_edges(
    pts: List[FreeCAD.Vector],
    corner_radius: float,
    closed: bool = False,
) -> List[Part.Edge]:
    """Build a tangent-continuous 3D wire with circular corner bend arcs of `corner_radius`."""
    n = len(pts)
    if n < 2:
        raise ValueError("3D sketch requires at least 2 points.")

    if corner_radius <= 1e-4 or n < 3:
        edges = []
        count = n if closed else n - 1
        for i in range(count):
            p0, p1 = pts[i], pts[(i + 1) % n]
            if p0.distanceToPoint(p1) > 1e-5:
                edges.append(Part.makeLine(p0, p1))
        return edges

    # Compute corner trim distances & tangent arc triplets
    corners: Dict[int, Tuple[FreeCAD.Vector, FreeCAD.Vector, FreeCAD.Vector]] = {}
    start_idx = 0 if closed else 1
    end_idx = n if closed else n - 1

    for i in range(start_idx, end_idx):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        v_in = p_prev - p_curr
        v_out = p_next - p_curr
        l_in, l_out = v_in.Length, v_out.Length
        if l_in < 1e-4 or l_out < 1e-4:
            continue
        u_in = v_in * (1.0 / l_in)
        u_out = v_out * (1.0 / l_out)
        cos_ang = max(-0.9999, min(0.9999, u_in.dot(u_out)))
        ang = math.acos(cos_ang)
        if ang < 0.05 or ang > math.pi - 0.05:
            continue
        tan_half = math.tan(0.5 * ang)
        t_dist = corner_radius / max(tan_half, 1e-5)
        max_t = 0.42 * min(l_in, l_out)
        if t_dist > max_t:
            t_dist = max_t
            eff_r = t_dist * tan_half
        else:
            eff_r = corner_radius

        t1 = p_curr + u_in * t_dist
        t2 = p_curr + u_out * t_dist
        bis = u_in + u_out
        if bis.Length < 1e-6:
            continue
        bis.normalize()
        # Distance from corner vertex to arc center is eff_r / sin(ang/2), arc midpoint is at (dist - eff_r)
        sin_half = math.sin(0.5 * ang)
        arc_mid = p_curr + bis * (eff_r / max(sin_half, 1e-5) - eff_r)
        corners[i] = (t1, arc_mid, t2)

    edges: List[Part.Edge] = []
    seg_count = n if closed else n - 1
    for i in range(seg_count):
        j = (i + 1) % n
        seg_start = corners[i][2] if i in corners else pts[i]
        seg_end = corners[j][0] if j in corners else pts[j]
        if seg_start.distanceToPoint(seg_end) > 1e-5:
            edges.append(Part.makeLine(seg_start, seg_end))
        if j in corners and (closed or j < n - 1):
            t1, mid, t2 = corners[j]
            try:
                arc = Part.Arc(t1, mid, t2).toShape()
                edges.append(arc)
            except Exception:
                edges.append(Part.makeLine(t1, t2))
    return edges


def create_3d_sketch_wire(
    doc,
    points_mm: Sequence[Sequence[float]],
    closed: bool = False,
    smooth_bspline: bool = False,
    corner_radius_mm: float = 0.0,
    name: str = "Sketch3D",
) -> Dict[str, Any]:
    """Create a parametric 3D Sketch wire (polyline w/ 3D bend arcs OR smooth 3D B-Spline)."""
    if doc is None:
        raise ValueError("No active document.")
    pts = [FreeCAD.Vector(float(p[0]), float(p[1]), float(p[2])) for p in points_mm]
    if len(pts) < 2:
        raise ValueError("3D sketch requires at least 2 3D points.")

    if smooth_bspline and len(pts) >= 3:
        bs = Part.BSplineCurve()
        bs.interpolate(pts, PeriodicFlag=bool(closed))
        wire = Part.Wire([bs.toShape()])
    else:
        edges = _fillet_3d_polyline_edges(pts, float(corner_radius_mm), closed=bool(closed))
        wire = Part.Wire(edges)

    obj = doc.addObject("Part::Feature", name)
    obj.Label = name
    obj.Shape = wire
    obj.addProperty("App::PropertyVectorList", "Points3D", "Sketch3D", "3D control points")
    obj.addProperty("App::PropertyBool", "ClosedLoop", "Sketch3D", "Close 3D loop")
    obj.addProperty("App::PropertyBool", "SmoothBSpline", "Sketch3D", "Interpolate smooth 3D B-Spline")
    obj.addProperty("App::PropertyFloat", "CornerRadiusMm", "Sketch3D", "3D corner bend radius")
    obj.Points3D = pts
    obj.ClosedLoop = bool(closed)
    obj.SmoothBSpline = bool(smooth_bspline)
    obj.CornerRadiusMm = float(corner_radius_mm)
    doc.recompute()
    return {
        "object": obj,
        "length_mm": round(float(wire.Length), 2),
        "edge_count": len(wire.Edges),
    }


def _make_section_wire(
    profile: str,
    origin: FreeCAD.Vector,
    tangent: FreeCAD.Vector,
    outer_mm: float,
    height_mm: float,
) -> Part.Wire:
    """Create a cross-section profile wire centered at `origin` perpendicular to `tangent`."""
    t = FreeCAD.Vector(tangent)
    t.normalize()
    ref = FreeCAD.Vector(0, 0, 1) if abs(t.z) < 0.9 else FreeCAD.Vector(1, 0, 0)
    u = ref.cross(t)
    u.normalize()
    v = t.cross(u)
    v.normalize()

    prof = profile.lower()
    if prof in ("round_tube", "round_bar", "circle", "pipe", "cable"):
        r = max(0.2, 0.5 * float(outer_mm))
        return Part.Wire([Part.makeCircle(r, origin, t)])

    hw = max(0.2, 0.5 * float(outer_mm))
    hh = max(0.2, 0.5 * float(height_mm if prof == "rect_tube" else outer_mm))
    p0 = origin - u * hw - v * hh
    p1 = origin + u * hw - v * hh
    p2 = origin + u * hw + v * hh
    p3 = origin - u * hw + v * hh
    return Part.makePolygon([p0, p1, p2, p3, p0])


def sweep_tube_frame(
    doc,
    wire_obj,
    profile: str = "round_tube",
    outer_mm: float = 25.0,
    height_mm: float = 25.0,
    wall_mm: float = 2.0,
    name: str = "TubeFrame",
) -> Dict[str, Any]:
    """Sweep a circular hollow tube, solid rod, square tube, or rectangular hollow frame along a 3D path."""
    if doc is None:
        raise ValueError("No active document.")
    if wire_obj is None or not hasattr(wire_obj, "Shape") or not wire_obj.Shape.Wires:
        raise ValueError("Select a 3D sketch wire or edge path to sweep.")

    spine = wire_obj.Shape.Wires[0]
    first_edge = spine.Edges[0]
    p0 = first_edge.valueAt(first_edge.FirstParameter)
    tan0 = first_edge.tangentAt(first_edge.FirstParameter)

    outer_wire = _make_section_wire(profile, p0, tan0, outer_mm, height_mm)
    # transition=1 (right corner) or 2 (round corner) handles sharp 3D vertices gracefully!
    solid_outer = spine.makePipeShell([outer_wire], True, False, 2)

    prof = profile.lower()
    is_hollow = prof in ("round_tube", "square_tube", "rect_tube", "pipe") and float(wall_mm) > 0.05
    if is_hollow:
        inner_w = float(outer_mm) - 2.0 * float(wall_mm)
        inner_h = (float(height_mm) if prof == "rect_tube" else float(outer_mm)) - 2.0 * float(wall_mm)
        if inner_w > 0.4 and inner_h > 0.4:
            inner_wire = _make_section_wire(profile, p0, tan0, inner_w, inner_h)
            try:
                solid_inner = spine.makePipeShell([inner_wire], True, False, 2)
                result_shape = solid_outer.cut(solid_inner)
            except Exception:
                result_shape = solid_outer
        else:
            result_shape = solid_outer
    else:
        result_shape = solid_outer

    obj = doc.addObject("Part::Feature", name)
    obj.Label = f"{name} ({profile} {outer_mm:g}mm)"
    obj.Shape = result_shape
    doc.recompute()
    return {
        "object": obj,
        "profile": profile,
        "path_length_mm": round(float(spine.Length), 2),
        "volume_mm3": round(abs(float(result_shape.Volume)), 2),
        "hollow": is_hollow,
    }
