# SPDX-License-Identifier: LGPL-2.1-or-later

################################################################################
#                                                                              #
#   Copyright (c) 2026 FreeCAD Contributors                                    #
#                                                                              #
#   This file is part of FreeCAD.                                              #
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation; either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see <https://www.gnu.org/licenses/>.   #
#                                                                              #
################################################################################

"""1-Click Assembly Replicate: replicate a mated fastener onto all matching circular holes."""

from dataclasses import dataclass, field
import math
import re

import FreeCAD as App
import Part

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets
    from pivy import coin

import CommandCreateSmartMate
import JointObject
import UtilsAssembly

translate = App.Qt.translate

_active_replicate_task = None

_PRIMARY_JOINT_PRIORITY = {
    "Fixed": 0,
    "Revolute": 1,
    "Slider": 2,
    "Cylindrical": 3,
    "Distance": 4,
}


@dataclass
class SeedFastenerContext:
    """Extracted mate topology and hole geometry for a mated seed fastener."""

    seed_part: object
    host_part: object
    primary_joint: object
    primary_seed_side: int
    primary_same_dir: bool
    seed_ref: list
    host_ref: list
    seed_ref_style: str  # "cylinder_face", "circle_edge", or "face_hole_center"
    seed_radius: float
    seed_center_world: App.Vector
    seed_axis_world: App.Vector
    companion_joints: list = field(default_factory=list)


@dataclass
class HoleCandidate:
    """Discovered matching circular hole candidate on a target face or component."""

    target_part: object
    host_ref: list
    sub_name: str
    center_world: App.Vector
    normal_world: App.Vector
    radius: float
    label: str = ""
    included: bool = True


def _sanitize_name(raw_name):
    cleaned = re.sub(r"[^0-9A-Za-z_]+", "_", raw_name or "Fastener").strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = "F_" + cleaned
    return cleaned


def _split_sub_prefix(sub_name):
    """Split 'Body.Face6' into ('Body.', 'Face6') or 'Face6' into ('', 'Face6')."""
    if not sub_name:
        return ("", "")
    dot = sub_name.rfind(".")
    if dot < 0:
        return ("", sub_name)
    return (sub_name[: dot + 1], sub_name[dot + 1 :])


def _shape_to_world_placement(ref, owner_obj):
    """Return world placement transforming Part.getShape(owner_obj) coordinates into world space."""
    global_plc = UtilsAssembly.getGlobalPlacement(ref)
    if owner_obj is not None and hasattr(owner_obj, "Placement"):
        return global_plc * owner_obj.Placement.inverse()
    return global_plc


def _get_owner_shape_and_transform(ref):
    """Return (owner_obj, shape, shape_to_world_plc) for an Assembly reference."""
    owner_obj = UtilsAssembly.getObject(ref)
    if owner_obj is None:
        return (None, None, App.Placement())

    shape = None
    if UtilsAssembly.isLinkArray(owner_obj):
        shape = UtilsAssembly.getReferenceOwnerShape(ref)
        if shape is not None and not shape.isNull():
            return (owner_obj, shape, App.Placement())

    try:
        shape = Part.getShape(owner_obj, noElementMap=True)
    except Exception:
        shape = None
    if shape is None or shape.isNull():
        return (owner_obj, None, App.Placement())

    return (owner_obj, shape, _shape_to_world_placement(ref, owner_obj))


def _circle_edge_span_rad(edge):
    """Compute angular span (radians) of a circular edge."""
    try:
        span = abs(float(edge.LastParameter) - float(edge.FirstParameter))
        return min(span, 2.0 * math.pi)
    except Exception:
        return 0.0


def _cylinder_face_span_rad(face):
    """Compute angular span (radians) of a cylindrical face."""
    try:
        u0, u1, _v0, _v1 = face.ParameterRange
        span = abs(float(u1) - float(u0))
        return min(span, 2.0 * math.pi)
    except Exception:
        return 0.0


def _cylinder_face_center(face, surf):
    """Compute axial midpoint on a cylinder's axis matching UtilsAssembly.findPlacement."""
    center_of_g = face.CenterOfGravity - surf.Center
    center_pt = surf.Center + center_of_g
    center_pt = center_pt + App.Vector().projectToLine(center_of_g, surf.Axis)
    return center_pt


def _inspect_ref_hole_geometry(ref):
    """Inspect an Assembly reference and return hole info dict or None if not hole-like."""
    if not UtilsAssembly.isRefValid(ref, 1):
        return None

    owner_obj, shape, to_world = _get_owner_shape_and_transform(ref)
    if shape is None or shape.isNull():
        return None

    elt_name = UtilsAssembly.getElementName(ref[1][0])
    vtx_name = UtilsAssembly.getElementName(ref[1][1]) if len(ref[1]) >= 2 else elt_name
    if not elt_name:
        return None

    elt_type, _ = UtilsAssembly.extract_type_and_number(elt_name)
    vtx_type, _ = UtilsAssembly.extract_type_and_number(vtx_name)

    try:
        element = shape.getElement(elt_name)
    except Exception:
        return None
    if element is None or element.isNull():
        return None

    # Case 1: Cylindrical face
    if elt_type == "Face" and isinstance(getattr(element, "Surface", None), Part.Cylinder):
        surf = element.Surface
        center_local = _cylinder_face_center(element, surf)
        axis_world = to_world.Rotation.multVec(App.Vector(surf.Axis))
        if axis_world.Length > 1e-9:
            axis_world.normalize()
        return {
            "style": "cylinder_face",
            "radius": float(surf.Radius),
            "center_world": to_world.multVec(center_local),
            "axis_world": axis_world,
        }

    # Case 2: Circular edge
    if elt_type == "Edge" and isinstance(getattr(element, "Curve", None), Part.Circle):
        circ = element.Curve
        axis_world = to_world.Rotation.multVec(App.Vector(circ.Axis))
        if axis_world.Length > 1e-9:
            axis_world.normalize()
        return {
            "style": "circle_edge",
            "radius": float(circ.Radius),
            "center_world": to_world.multVec(App.Vector(circ.Location)),
            "axis_world": axis_world,
        }

    # Case 3: Planar face with circular hole edge as vertex snap target
    if (
        elt_type == "Face"
        and isinstance(getattr(element, "Surface", None), Part.Plane)
        and vtx_type == "Edge"
    ):
        try:
            edge = element.getElement(vtx_name)
        except Exception:
            edge = None
        if edge is not None and isinstance(getattr(edge, "Curve", None), Part.Circle):
            circ = edge.Curve
            axis_world = to_world.Rotation.multVec(App.Vector(circ.Axis))
            if axis_world.Length > 1e-9:
                axis_world.normalize()
            return {
                "style": "face_hole_center",
                "radius": float(circ.Radius),
                "center_world": to_world.multVec(App.Vector(circ.Location)),
                "axis_world": axis_world,
            }

    return None


def _is_planar_ref(ref):
    return CommandCreateSmartMate.classify_mate_entity(ref) == "plane"


def _copy_ref(ref):
    if not ref or len(ref) < 2:
        return None
    return [ref[0], list(ref[1])]


def find_seed_fastener_context(assembly, seed_part):
    """Analyze joints on ``seed_part`` inside ``assembly`` to build a SeedFastenerContext."""
    if assembly is None or seed_part is None:
        return None

    joint_candidates = []
    planar_companions_by_host = {}

    for joint in getattr(assembly, "Joints", []):
        if getattr(joint, "Suppressed", False):
            continue
        if not hasattr(joint, "JointType"):
            continue
        ref1 = getattr(joint, "Reference1", None)
        ref2 = getattr(joint, "Reference2", None)
        if not UtilsAssembly.isRefValid(ref1, 1) or not UtilsAssembly.isRefValid(ref2, 1):
            continue

        p1 = UtilsAssembly.getMovingPart(ref1)
        p2 = UtilsAssembly.getMovingPart(ref2)
        if p1 == seed_part and p2 != seed_part:
            seed_side, seed_ref, host_ref, host_part = 1, ref1, ref2, p2
        elif p2 == seed_part and p1 != seed_part:
            seed_side, seed_ref, host_ref, host_part = 2, ref2, ref1, p1
        else:
            continue

        if host_part is None:
            continue

        same_dir = True
        try:
            same_dir = bool(joint.Proxy.areJcsSameDir(joint))
        except Exception:
            pass

        hole_info = _inspect_ref_hole_geometry(host_ref)
        if hole_info is not None:
            prio = _PRIMARY_JOINT_PRIORITY.get(joint.JointType, 99)
            joint_candidates.append(
                (prio, joint, seed_side, same_dir, seed_ref, host_ref, host_part, hole_info)
            )
        elif _is_planar_ref(host_ref):
            planar_companions_by_host.setdefault(host_part, []).append((joint, seed_side, same_dir))

    if not joint_candidates:
        return None

    joint_candidates.sort(key=lambda item: item[0])
    (
        _prio,
        primary_joint,
        seed_side,
        same_dir,
        seed_ref,
        host_ref,
        host_part,
        hole_info,
    ) = joint_candidates[0]

    companions = [
        item for item in planar_companions_by_host.get(host_part, []) if item[0] != primary_joint
    ]

    return SeedFastenerContext(
        seed_part=seed_part,
        host_part=host_part,
        primary_joint=primary_joint,
        primary_seed_side=seed_side,
        primary_same_dir=same_dir,
        seed_ref=_copy_ref(seed_ref),
        host_ref=_copy_ref(host_ref),
        seed_ref_style=hole_info["style"],
        seed_radius=hole_info["radius"],
        seed_center_world=hole_info["center_world"],
        seed_axis_world=hole_info["axis_world"],
        companion_joints=companions,
    )


def _point_line_distance(point, line_origin, line_dir):
    """Perpendicular distance from ``point`` to the infinite line (line_origin, line_dir)."""
    diff = point - line_origin
    proj = line_dir * diff.dot(line_dir)
    return (diff - proj).Length


def _collect_occupied_hole_centers(assembly, target_part, seed_radius, radius_tol):
    """Collect world centers & axes of holes on ``target_part`` already referenced by joints."""
    occupied = []
    if assembly is None or target_part is None:
        return occupied

    for joint in getattr(assembly, "Joints", []):
        if getattr(joint, "Suppressed", False) or not hasattr(joint, "JointType"):
            continue
        for ref_attr in ("Reference1", "Reference2"):
            ref = getattr(joint, ref_attr, None)
            if not UtilsAssembly.isRefValid(ref, 1):
                continue
            if UtilsAssembly.getMovingPart(ref) != target_part:
                continue
            info = _inspect_ref_hole_geometry(ref)
            if info is None:
                continue
            if abs(info["radius"] - seed_radius) <= max(radius_tol, 0.05):
                occupied.append((info["center_world"], info["axis_world"]))
    return occupied


def _is_hole_occupied(center_world, axis_world, occupied_list, seed_radius):
    """Check whether a candidate hole matches an already-mated hole axis/position."""
    radial_tol = max(seed_radius * 0.45, 0.25)
    for occ_center, occ_axis in occupied_list:
        if abs(axis_world.dot(occ_axis)) < 0.98:
            continue
        if _point_line_distance(center_world, occ_center, occ_axis) <= radial_tol:
            return True
    return False


def _find_matching_global_edge_index(shape, target_edge):
    """Find 1-based global Edge index in ``shape.Edges`` matching ``target_edge``."""
    for idx, edge in enumerate(shape.Edges, start=1):
        try:
            if edge.isSame(target_edge):
                return idx
        except Exception:
            pass

    target_circ = getattr(target_edge, "Curve", None)
    if not isinstance(target_circ, Part.Circle):
        return None
    for idx, edge in enumerate(shape.Edges, start=1):
        circ = getattr(edge, "Curve", None)
        if not isinstance(circ, Part.Circle):
            continue
        if (
            abs(circ.Radius - target_circ.Radius) < 1e-4
            and (circ.Location - target_circ.Location).Length < 1e-4
            and abs(edge.Length - target_edge.Length) < 1e-3
        ):
            return idx
    return None


def _find_adjacent_cylinder_face_index(shape, circle_center, circle_axis, radius, radius_tol):
    """Find 1-based Face index in ``shape.Faces`` for a cylindrical bore matching a circle."""
    axis_norm = App.Vector(circle_axis)
    if axis_norm.Length > 1e-9:
        axis_norm.normalize()

    best_idx = None
    best_dist = None
    for idx, face in enumerate(shape.Faces, start=1):
        surf = getattr(face, "Surface", None)
        if not isinstance(surf, Part.Cylinder):
            continue
        if abs(surf.Radius - radius) > radius_tol:
            continue
        f_axis = App.Vector(surf.Axis)
        if f_axis.Length < 1e-9:
            continue
        f_axis.normalize()
        if abs(f_axis.dot(axis_norm)) < 0.99:
            continue
        perp = _point_line_distance(circle_center, surf.Center, f_axis)
        if perp > max(radius_tol * 2.0, 0.1):
            continue
        # Verify the face actually borders or spans near circle_center along its axis
        # Check whether one of the cylinder's boundary edges lies at circle_center
        near_rim = False
        for edge in face.Edges:
            curve = getattr(edge, "Curve", None)
            if isinstance(curve, Part.Circle):
                if (curve.Location - circle_center).Length < max(radius_tol * 2.0, 0.15):
                    near_rim = True
                    break
        dist = 0.0 if near_rim else (face.CenterOfGravity - circle_center).Length
        if near_rim:
            return idx
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx


def _find_cylinder_rim_edge_index(shape, cyl_face, seed_center_world, seed_axis_world, to_world):
    """Find the 1-based global Edge index of the circular rim closest to the seed hole plane."""
    best_idx = None
    best_axial_offset = None
    for edge in cyl_face.Edges:
        curve = getattr(edge, "Curve", None)
        if not isinstance(curve, Part.Circle):
            continue
        if _circle_edge_span_rad(edge) < math.radians(170.0):
            continue
        rim_world = to_world.multVec(App.Vector(curve.Location))
        axial_offset = abs((rim_world - seed_center_world).dot(seed_axis_world))
        if best_axial_offset is None or axial_offset < best_axial_offset:
            g_idx = _find_matching_global_edge_index(shape, edge)
            if g_idx is not None:
                best_axial_offset = axial_offset
                best_idx = g_idx
    return best_idx


def _group_closed_circles_on_face(face, target_radius, radius_tol):
    """Group circular edges on a planar face into closed 360° hole circles.

    Returns list of dicts: {center, axis, radius, local_edge_idx, edge}.
    Handles both single full-circle edges and split-seam 2-arc circular holes.
    """
    clusters = []
    for local_idx, edge in enumerate(face.Edges, start=1):
        circ = getattr(edge, "Curve", None)
        if not isinstance(circ, Part.Circle):
            continue
        rad = float(circ.Radius)
        if abs(rad - target_radius) > radius_tol:
            continue
        span = _circle_edge_span_rad(edge)
        center = App.Vector(circ.Location)
        axis = App.Vector(circ.Axis)
        if axis.Length > 1e-9:
            axis.normalize()

        matched = None
        for cluster in clusters:
            if (
                (cluster["center"] - center).Length < max(radius_tol, 0.05)
                and abs(cluster["radius"] - rad) <= radius_tol
            ):
                matched = cluster
                break
        if matched is None:
            clusters.append(
                {
                    "center": center,
                    "axis": axis,
                    "radius": rad,
                    "total_span": span,
                    "local_edge_idx": local_idx,
                    "edge": edge,
                }
            )
        else:
            matched["total_span"] += span

    # Keep only closed (360°) circular holes — excludes 90° outer corner fillets of same radius
    return [c for c in clusters if c["total_span"] >= math.radians(350.0)]


def _group_cylindrical_holes_on_shape(shape, target_radius, radius_tol, seed_axis_world, normal_tol_deg, to_world):
    """Group cylindrical faces on a shape into full 360° holes matching radius & axis."""
    min_dot = math.cos(math.radians(float(normal_tol_deg)))
    clusters = []

    for face_idx, face in enumerate(shape.Faces, start=1):
        surf = getattr(face, "Surface", None)
        if not isinstance(surf, Part.Cylinder):
            continue
        rad = float(surf.Radius)
        if abs(rad - target_radius) > radius_tol:
            continue

        axis_world = to_world.Rotation.multVec(App.Vector(surf.Axis))
        if axis_world.Length < 1e-9:
            continue
        axis_world.normalize()
        if abs(axis_world.dot(seed_axis_world)) < min_dot:
            continue

        center_local = _cylinder_face_center(face, surf)
        center_world = to_world.multVec(center_local)
        span = _cylinder_face_span_rad(face)

        matched = None
        for cluster in clusters:
            if (
                abs(cluster["axis_world"].dot(axis_world)) >= min_dot
                and _point_line_distance(center_world, cluster["center_world"], cluster["axis_world"])
                <= max(radius_tol * 2.0, 0.15)
                and (center_world - cluster["center_world"]).Length <= max(rad * 2.0, 1.0)
            ):
                matched = cluster
                break

        if matched is None:
            clusters.append(
                {
                    "face_idx": face_idx,
                    "face": face,
                    "center_local": center_local,
                    "center_world": center_world,
                    "axis_world": axis_world,
                    "radius": rad,
                    "total_span": span,
                }
            )
        else:
            matched["total_span"] += span

    return [c for c in clusters if c["total_span"] >= math.radians(350.0)]


def discover_matching_holes(
    assembly,
    seed_part,
    target_part,
    target_sub="",
    radius_tol=0.05,
    normal_tol_deg=5.0,
    match_all_on_component=False,
    seed_ctx=None,
):
    """Discover all unoccupied matching circular holes on a target face or component.

    Automatically skips the seed fastener's own hole and any hole already occupied
    by another joint on ``target_part``.
    """
    ctx = seed_ctx if seed_ctx is not None else find_seed_fastener_context(assembly, seed_part)
    if ctx is None or target_part is None:
        return []

    prefix, elt_name = _split_sub_prefix(target_sub or "")
    probe_sub = target_sub if target_sub else ""
    probe_ref = [target_part, [probe_sub, probe_sub]]
    owner_obj, shape, to_world = _get_owner_shape_and_transform(probe_ref)
    if shape is None or shape.isNull():
        return []

    occupied = _collect_occupied_hole_centers(assembly, target_part, ctx.seed_radius, radius_tol)
    # Always include the seed hole center itself
    occupied.append((ctx.seed_center_world, ctx.seed_axis_world))

    target_face = None
    if elt_name and not match_all_on_component:
        elt_type, _ = UtilsAssembly.extract_type_and_number(elt_name)
        if elt_type == "Face":
            try:
                cand_face = shape.getElement(elt_name)
                if cand_face is not None and isinstance(
                    getattr(cand_face, "Surface", None), Part.Plane
                ):
                    target_face = cand_face
            except Exception:
                target_face = None

    candidates = []

    if target_face is not None:
        face_normal_world = to_world.Rotation.multVec(App.Vector(target_face.Surface.Axis))
        if face_normal_world.Length > 1e-9:
            face_normal_world.normalize()

        circles = _group_closed_circles_on_face(target_face, ctx.seed_radius, radius_tol)
        for c in circles:
            center_world = to_world.multVec(c["center"])
            axis_world = to_world.Rotation.multVec(c["axis"])
            if axis_world.Length > 1e-9:
                axis_world.normalize()
            else:
                axis_world = App.Vector(face_normal_world)

            if _is_hole_occupied(center_world, axis_world, occupied, ctx.seed_radius):
                continue

            host_ref = None
            sub_display = ""
            if ctx.seed_ref_style == "cylinder_face":
                cyl_idx = _find_adjacent_cylinder_face_index(
                    shape, c["center"], c["axis"], c["radius"], radius_tol
                )
                if cyl_idx is not None:
                    sub = f"{prefix}Face{cyl_idx}"
                    host_ref = [target_part, [sub, sub]]
                    sub_display = f"Face{cyl_idx}"
            elif ctx.seed_ref_style == "face_hole_center":
                face_sub = f"{prefix}{elt_name}"
                edge_sub = f"{prefix}Edge{c['local_edge_idx']}"
                host_ref = [target_part, [face_sub, edge_sub]]
                sub_display = f"{elt_name}:Edge{c['local_edge_idx']}"

            if host_ref is None:
                g_edge_idx = _find_matching_global_edge_index(shape, c["edge"])
                if g_edge_idx is None:
                    continue
                sub = f"{prefix}Edge{g_edge_idx}"
                host_ref = [target_part, [sub, sub]]
                sub_display = f"Edge{g_edge_idx}"

            candidates.append(
                HoleCandidate(
                    target_part=target_part,
                    host_ref=host_ref,
                    sub_name=sub_display,
                    center_world=center_world,
                    normal_world=axis_world,
                    radius=c["radius"],
                )
            )
    else:
        cyls = _group_cylindrical_holes_on_shape(
            shape,
            ctx.seed_radius,
            radius_tol,
            ctx.seed_axis_world,
            normal_tol_deg,
            to_world,
        )
        for c in cyls:
            if _is_hole_occupied(c["center_world"], c["axis_world"], occupied, ctx.seed_radius):
                continue

            host_ref = None
            sub_display = ""
            if ctx.seed_ref_style == "circle_edge":
                rim_idx = _find_cylinder_rim_edge_index(
                    shape, c["face"], ctx.seed_center_world, ctx.seed_axis_world, to_world
                )
                if rim_idx is not None:
                    sub = f"{prefix}Edge{rim_idx}"
                    host_ref = [target_part, [sub, sub]]
                    sub_display = f"Edge{rim_idx}"

            if host_ref is None:
                sub = f"{prefix}Face{c['face_idx']}"
                host_ref = [target_part, [sub, sub]]
                sub_display = f"Face{c['face_idx']}"

            candidates.append(
                HoleCandidate(
                    target_part=target_part,
                    host_ref=host_ref,
                    sub_name=sub_display,
                    center_world=c["center_world"],
                    normal_world=c["axis_world"],
                    radius=c["radius"],
                )
            )

    # Deterministic spatial ordering
    candidates.sort(
        key=lambda cand: (
            round(cand.center_world.x, 2),
            round(cand.center_world.y, 2),
            round(cand.center_world.z, 2),
        )
    )
    for idx, cand in enumerate(candidates, start=1):
        diam = cand.radius * 2.0
        pt = cand.center_world
        cand.label = f"Hole {idx} — Ø{diam:.2f} mm ({pt.x:.1f}, {pt.y:.1f}, {pt.z:.1f})"

    return candidates


def _clone_joint_for_replica(
    assembly,
    template_joint,
    seed_side,
    expected_same_dir,
    new_link,
    seed_ref_template,
    host_ref_target,
):
    """Create a native Assembly joint mirroring ``template_joint`` for a replicated fastener."""
    joint_type = template_joint.JointType
    type_index = JointObject.JointTypes.index(joint_type)
    joint_group = UtilsAssembly.getJointGroup(assembly)

    base_name = _sanitize_name(template_joint.Label or joint_type)
    new_joint = joint_group.newObject("App::FeaturePython", f"{base_name}_Rep")
    new_joint.Label = f"{template_joint.Label}_Rep"
    JointObject.Joint(new_joint, type_index)
    if App.GuiUp and new_joint.ViewObject:
        JointObject.ViewProviderJoint(new_joint.ViewObject)
        new_joint.Visibility = False

    # Copy scalar parameters and connector offsets BEFORE binding connectors
    for prop in ("Distance", "Distance2", "Angle"):
        if hasattr(template_joint, prop) and hasattr(new_joint, prop):
            try:
                setattr(new_joint, prop, getattr(template_joint, prop))
            except Exception:
                pass
    for prop in ("Offset1", "Offset2"):
        if hasattr(template_joint, prop) and hasattr(new_joint, prop):
            setattr(new_joint, prop, App.Placement(getattr(template_joint, prop)))

    new_seed_ref = [new_link, list(seed_ref_template[1])]
    new_host_ref = _copy_ref(host_ref_target)

    if seed_side == 1:
        refs = [new_seed_ref, new_host_ref]
    else:
        refs = [new_host_ref, new_seed_ref]

    # Bind connectors (updates JCS placements and pre-solves)
    new_joint.Proxy.setJointConnectors(new_joint, refs)

    # Preserve exact seed flip orientation (Z-axis direction)
    try:
        if bool(new_joint.Proxy.areJcsSameDir(new_joint)) != bool(expected_same_dir):
            new_joint.Proxy.flipOnePart(new_joint)
    except Exception:
        pass

    return new_joint


def replicate_fastener(
    assembly,
    seed_part,
    candidates,
    seed_ctx=None,
    target_planar_ref=None,
    solve=True,
):
    """Instantiate App::Link replicas of ``seed_part`` and replicate mates onto ``candidates``.

    Callable headlessly without GUI inside a single document transaction.
    Returns ``(created_links, created_joints)``.
    """
    ctx = seed_ctx if seed_ctx is not None else find_seed_fastener_context(assembly, seed_part)
    if assembly is None or ctx is None:
        return ([], [])

    included = [c for c in (candidates or []) if getattr(c, "included", True)]
    if not included:
        return ([], [])

    # Resolve underlying source object to avoid nested Link-to-Link chains
    if UtilsAssembly.isLink(seed_part):
        link_source = seed_part.getLinkedObject(False)
    else:
        link_source = seed_part

    created_links = []
    created_joints = []
    base_label = seed_part.Label or seed_part.Name
    base_name = _sanitize_name(base_label)

    for idx, cand in enumerate(included, start=1):
        link = assembly.newObject("App::Link", f"{base_name}_Rep")
        link.LinkedObject = link_source
        link.Label = f"{base_label}_Rep{idx}"

        # Pre-position the replica directly onto the target hole before mating
        # so the solver starts near zero residual and preserves seed orientation.
        delta = cand.center_world - ctx.seed_center_world
        if hasattr(seed_part, "Placement"):
            link.Placement = App.Placement(delta, App.Rotation()) * seed_part.Placement
        link.recompute()

        primary_joint = _clone_joint_for_replica(
            assembly=assembly,
            template_joint=ctx.primary_joint,
            seed_side=ctx.primary_seed_side,
            expected_same_dir=ctx.primary_same_dir,
            new_link=link,
            seed_ref_template=ctx.seed_ref,
            host_ref_target=cand.host_ref,
        )
        created_links.append(link)
        created_joints.append(primary_joint)

        # Also replicate any companion planar seating mate (e.g. Concentric + Coincident bolt)
        for comp_joint, comp_seed_side, comp_same_dir in ctx.companion_joints:
            comp_seed_ref = comp_joint.Reference1 if comp_seed_side == 1 else comp_joint.Reference2
            comp_host_ref = (
                target_planar_ref
                if target_planar_ref is not None
                else (comp_joint.Reference2 if comp_seed_side == 1 else comp_joint.Reference1)
            )
            if comp_host_ref is None:
                continue
            rep_comp_joint = _clone_joint_for_replica(
                assembly=assembly,
                template_joint=comp_joint,
                seed_side=comp_seed_side,
                expected_same_dir=comp_same_dir,
                new_link=link,
                seed_ref_template=comp_seed_ref,
                host_ref_target=comp_host_ref,
            )
            created_joints.append(rep_comp_joint)

    if solve and assembly.isDerivedFrom("Assembly::AssemblyObject"):
        if assembly.Document is not None:
            assembly.Document.recompute()
        assembly.solve()

    return (created_links, created_joints)


if App.GuiUp:

    class _ReplicateHolePreviewOverlay:
        """Unpickable Coin3D preview markers highlighting discovered matching holes."""

        def __init__(self, view):
            self._view = view
            self._scene_graph = None
            self._root = None
            self._attach()

        def _attach(self):
            if self._view is None:
                return
            try:
                sg = self._view.getSceneGraph()
            except Exception:
                return
            if sg is None:
                return
            self._scene_graph = sg
            self._root = coin.SoSeparator()
            sg.addChild(self._root)

        def _make_marker(self, center, normal, radius, included):
            anno = coin.SoAnnotation()
            pick = coin.SoPickStyle()
            pick.style.setValue(coin.SoPickStyle.UNPICKABLE)
            anno.addChild(pick)

            # Orient local +Z along hole normal
            rot = App.Rotation(App.Vector(0, 0, 1), normal)
            xf = coin.SoTransform()
            xf.translation.setValue(center.x, center.y, center.z)
            q = rot.Q
            xf.rotation.setValue(q[0], q[1], q[2], q[3])
            anno.addChild(xf)

            ring_r = max(float(radius) * 1.18, 1.5)
            segs = 32
            pts = []
            for i in range(segs + 1):
                a = (float(i) / segs) * 2.0 * math.pi
                pts.append((math.cos(a) * ring_r, math.sin(a) * ring_r, 0.0))

            # Translucent center target disc
            disc_sep = coin.SoSeparator()
            disc_style = coin.SoDrawStyle()
            disc_style.style = coin.SoDrawStyle.FILLED
            disc_sep.addChild(disc_style)

            disc_mat = coin.SoMaterial()
            if included:
                disc_mat.diffuseColor.setValue(0.13, 0.77, 0.37)
                disc_mat.emissiveColor.setValue(0.06, 0.42, 0.18)
                disc_mat.transparency.setValue(0.55)
            else:
                disc_mat.diffuseColor.setValue(0.58, 0.64, 0.72)
                disc_mat.emissiveColor.setValue(0.20, 0.22, 0.25)
                disc_mat.transparency.setValue(0.78)
            disc_sep.addChild(disc_mat)

            disc_coords = coin.SoCoordinate3()
            disc_coords.point.setValues(0, pts[:-1])
            disc_sep.addChild(disc_coords)
            disc_face = coin.SoFaceSet()
            disc_face.numVertices.setValue(segs)
            disc_sep.addChild(disc_face)
            anno.addChild(disc_sep)

            # Crisp ring outline
            ring_sep = coin.SoSeparator()
            ring_style = coin.SoDrawStyle()
            ring_style.style = coin.SoDrawStyle.LINES
            ring_style.lineWidth = 3.0 if included else 1.5
            ring_sep.addChild(ring_style)

            ring_col = coin.SoBaseColor()
            if included:
                ring_col.rgb.setValue(0.13, 0.85, 0.44)
            else:
                ring_col.rgb.setValue(0.58, 0.64, 0.72)
            ring_sep.addChild(ring_col)

            ring_coords = coin.SoCoordinate3()
            ring_coords.point.setValues(0, pts)
            ring_sep.addChild(ring_coords)
            ring_line = coin.SoLineSet()
            ring_line.numVertices.setValue(segs + 1)
            ring_sep.addChild(ring_line)
            anno.addChild(ring_sep)

            # Axis pin showing fastener insertion direction
            axis_sep = coin.SoSeparator()
            axis_style = coin.SoDrawStyle()
            axis_style.style = coin.SoDrawStyle.LINES
            axis_style.lineWidth = 2.5 if included else 1.2
            axis_sep.addChild(axis_style)
            axis_sep.addChild(ring_col)
            axis_coords = coin.SoCoordinate3()
            axis_len = max(ring_r * 1.4, 4.0)
            axis_coords.point.setValues(0, [(0.0, 0.0, 0.0), (0.0, 0.0, axis_len)])
            axis_sep.addChild(axis_coords)
            axis_line = coin.SoLineSet()
            axis_line.numVertices.setValue(2)
            axis_sep.addChild(axis_line)
            anno.addChild(axis_sep)

            return anno

        def update(self, candidates):
            if self._root is None:
                return
            self._root.removeAllChildren()
            for cand in candidates or []:
                self._root.addChild(
                    self._make_marker(
                        cand.center_world,
                        cand.normal_world,
                        cand.radius,
                        cand.included,
                    )
                )

        def clear(self):
            if self._root is not None:
                self._root.removeAllChildren()

        def detach(self):
            if self._scene_graph is not None and self._root is not None:
                try:
                    self._scene_graph.removeChild(self._root)
                except Exception:
                    pass
            self._scene_graph = None
            self._root = None

    class TaskAssemblyReplicate(QtCore.QObject):
        """Interactive 1-Click Replicate task panel for patterning mated fasteners onto holes."""

        def __init__(self, initial_seed=None, initial_target=None, initial_target_sub=""):
            super().__init__()

            global _active_replicate_task
            _active_replicate_task = self

            self.assembly = UtilsAssembly.activeAssembly()
            if not self.assembly:
                return

            self.doc = self.assembly.Document
            self.gui_doc = Gui.getDocument(self.doc)
            self.view = self.gui_doc.activeView() if self.gui_doc else None

            self.seed_part = None
            self.seed_ctx = None
            self.target_part = None
            self.target_sub = ""
            self.target_planar_ref = None
            self.candidates = []
            self._pick_mode = "seed"  # "seed" or "target"
            self._updating_list = False
            self._preview = _ReplicateHolePreviewOverlay(self.view)

            self._build_ui()

            UtilsAssembly.setJointsPickableState(self.doc, False)
            Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)

            if initial_seed is not None:
                self.set_seed_fastener(initial_seed)
                if initial_target is not None:
                    self.set_target_geometry(initial_target, initial_target_sub)
            else:
                self._load_initial_selection()

        def _build_ui(self):
            self.form = QtWidgets.QWidget()
            self.form.setObjectName("AssemblyReplicateForm")
            self.form.setWindowTitle(translate("Assembly", "Replicate Fastener"))

            root = QtWidgets.QVBoxLayout(self.form)
            root.setContentsMargins(6, 6, 6, 6)
            root.setSpacing(8)

            # 1. Seed & Target selection
            sel_group = QtWidgets.QGroupBox(translate("Assembly", "Seed && Target"), self.form)
            sel_form = QtWidgets.QFormLayout(sel_group)
            sel_form.setSpacing(6)

            seed_row = QtWidgets.QHBoxLayout()
            self.seed_edit = QtWidgets.QLineEdit(sel_group)
            self.seed_edit.setObjectName("ReplicateSeedEdit")
            self.seed_edit.setReadOnly(True)
            self.seed_edit.setPlaceholderText(translate("Assembly", "Click a mated fastener..."))
            seed_row.addWidget(self.seed_edit, 1)
            self.pick_seed_btn = QtWidgets.QPushButton(translate("Assembly", "Pick"), sel_group)
            self.pick_seed_btn.setCheckable(True)
            self.pick_seed_btn.setChecked(True)
            self.pick_seed_btn.clicked.connect(lambda: self._set_pick_mode("seed"))
            seed_row.addWidget(self.pick_seed_btn)
            sel_form.addRow(translate("Assembly", "Seed fastener:"), seed_row)

            target_row = QtWidgets.QHBoxLayout()
            self.target_edit = QtWidgets.QLineEdit(sel_group)
            self.target_edit.setObjectName("ReplicateTargetEdit")
            self.target_edit.setReadOnly(True)
            self.target_edit.setPlaceholderText(
                translate("Assembly", "Click a planar face or host component...")
            )
            target_row.addWidget(self.target_edit, 1)
            self.pick_target_btn = QtWidgets.QPushButton(translate("Assembly", "Pick"), sel_group)
            self.pick_target_btn.setCheckable(True)
            self.pick_target_btn.clicked.connect(lambda: self._set_pick_mode("target"))
            target_row.addWidget(self.pick_target_btn)
            sel_form.addRow(translate("Assembly", "Target face:"), target_row)

            self.match_all_check = QtWidgets.QCheckBox(
                translate("Assembly", "Match all holes on component (same axis)"), sel_group
            )
            self.match_all_check.setObjectName("ReplicateMatchAllCheck")
            self.match_all_check.toggled.connect(self._refresh_candidates)
            sel_form.addRow(self.match_all_check)

            self.tol_spin = QtWidgets.QDoubleSpinBox(sel_group)
            self.tol_spin.setRange(0.001, 5.0)
            self.tol_spin.setDecimals(3)
            self.tol_spin.setSingleStep(0.05)
            self.tol_spin.setValue(0.05)
            self.tol_spin.setSuffix(" mm")
            self.tol_spin.valueChanged.connect(self._refresh_candidates)
            sel_form.addRow(translate("Assembly", "Radius tolerance:"), self.tol_spin)

            root.addWidget(sel_group)

            # 2. Discovered Matching Holes checklist
            self.holes_group = QtWidgets.QGroupBox(
                translate("Assembly", "Matched Holes (0)"), self.form
            )
            self.holes_group.setObjectName("ReplicateMatchedHolesGroup")
            holes_layout = QtWidgets.QVBoxLayout(self.holes_group)
            holes_layout.setSpacing(4)

            self.hole_list = QtWidgets.QListWidget(self.holes_group)
            self.hole_list.setObjectName("ReplicateHoleList")
            self.hole_list.setMinimumHeight(110)
            self.hole_list.itemChanged.connect(self._on_hole_item_changed)
            holes_layout.addWidget(self.hole_list)

            toggle_row = QtWidgets.QHBoxLayout()
            self.select_all_btn = QtWidgets.QPushButton(
                translate("Assembly", "Select All"), self.holes_group
            )
            self.select_all_btn.clicked.connect(lambda: self._set_all_included(True))
            self.select_none_btn = QtWidgets.QPushButton(
                translate("Assembly", "Select None"), self.holes_group
            )
            self.select_none_btn.clicked.connect(lambda: self._set_all_included(False))
            toggle_row.addWidget(self.select_all_btn)
            toggle_row.addWidget(self.select_none_btn)
            holes_layout.addLayout(toggle_row)

            root.addWidget(self.holes_group)

            self.status_label = QtWidgets.QLabel(
                translate("Assembly", "Select a mated seed fastener, then click a face with matching holes."),
                self.form,
            )
            self.status_label.setWordWrap(True)
            root.addWidget(self.status_label)
            root.addStretch(1)

        def _set_pick_mode(self, mode):
            self._pick_mode = mode
            self.pick_seed_btn.setChecked(mode == "seed")
            self.pick_target_btn.setChecked(mode == "target")

        def _load_initial_selection(self):
            sel = Gui.Selection.getSelectionEx("*", 0)
            if not sel:
                return
            for item in sel:
                subs = item.SubElementNames or [""]
                for sub_name in subs:
                    comp, rel_sub = UtilsAssembly.getComponentReference(
                        self.assembly, item.Object, sub_name
                    )
                    if comp is None:
                        continue
                    if self.seed_part is None:
                        if find_seed_fastener_context(self.assembly, comp) is not None:
                            self.set_seed_fastener(comp)
                            continue
                    if self.seed_part is not None and comp != self.seed_part:
                        self.set_target_geometry(comp, rel_sub)
                        return

        def set_seed_fastener(self, comp):
            ctx = find_seed_fastener_context(self.assembly, comp)
            if ctx is None:
                self.status_label.setText(
                    translate(
                        "Assembly",
                        "%1 has no hole mate in this assembly. Mate the seed fastener into a hole first.",
                    ).replace("%1", comp.Label if comp else "?")
                )
                return False

            self.seed_part = comp
            self.seed_ctx = ctx
            self.seed_edit.setText(f"{comp.Label} (Ø{ctx.seed_radius * 2.0:.2f} mm)")
            self._set_pick_mode("target")

            # If seed was mated onto a planar face directly (face_hole_center), or host already known,
            # auto-populate target if not yet set!
            if self.target_part is None and ctx.seed_ref_style == "face_hole_center":
                self.set_target_geometry(ctx.host_part, ctx.host_ref[1][0])
            else:
                self.status_label.setText(
                    translate(
                        "Assembly",
                        "Seed set (%1, Ø%2 mm). Now click the target planar face or component.",
                    )
                    .replace("%1", comp.Label)
                    .replace("%2", f"{ctx.seed_radius * 2.0:.2f}")
                )
                self._refresh_candidates()
            return True

        def set_target_geometry(self, comp, rel_sub=""):
            if comp is None or comp == self.seed_part:
                return False
            self.target_part = comp
            self.target_sub = rel_sub or ""
            self.target_planar_ref = None
            if self.target_sub:
                cand_ref = [comp, [self.target_sub, self.target_sub]]
                if _is_planar_ref(cand_ref):
                    self.target_planar_ref = cand_ref
                self.target_edit.setText(f"{comp.Label} : {self.target_sub}")
            else:
                self.target_edit.setText(comp.Label)
            self._refresh_candidates()
            return True

        def addSelection(self, doc_name, obj_name, sub_name, pnt):
            if doc_name != self.doc.Name:
                return
            obj = self.doc.getObject(obj_name)
            if obj is None:
                return
            comp, rel_sub = UtilsAssembly.getComponentReference(
                self.assembly, obj, sub_name or ""
            )
            if comp is None:
                return

            if self._pick_mode == "seed":
                self.set_seed_fastener(comp)
            else:
                if comp == self.seed_part:
                    self.status_label.setText(
                        translate("Assembly", "Pick a face on the host component, not the seed fastener.")
                    )
                    return
                self.set_target_geometry(comp, rel_sub)

        def _refresh_candidates(self):
            self.candidates = []
            self._updating_list = True
            self.hole_list.clear()

            if self.seed_part is not None and self.target_part is not None:
                self.candidates = discover_matching_holes(
                    self.assembly,
                    self.seed_part,
                    self.target_part,
                    target_sub=self.target_sub,
                    radius_tol=self.tol_spin.value(),
                    match_all_on_component=self.match_all_check.isChecked(),
                    seed_ctx=self.seed_ctx,
                )
                for cand in self.candidates:
                    item = QtWidgets.QListWidgetItem(cand.label, self.hole_list)
                    item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
                    item.setCheckState(
                        QtCore.Qt.Checked if cand.included else QtCore.Qt.Unchecked
                    )
                    self.hole_list.addItem(item)

            self._updating_list = False
            self._update_summary_and_preview()

        def _on_hole_item_changed(self, item):
            if self._updating_list:
                return
            row = self.hole_list.row(item)
            if 0 <= row < len(self.candidates):
                self.candidates[row].included = item.checkState() == QtCore.Qt.Checked
                self._update_summary_and_preview()

        def _set_all_included(self, state):
            self._updating_list = True
            for row, cand in enumerate(self.candidates):
                cand.included = state
                item = self.hole_list.item(row)
                if item is not None:
                    item.setCheckState(QtCore.Qt.Checked if state else QtCore.Qt.Unchecked)
            self._updating_list = False
            self._update_summary_and_preview()

        def _update_summary_and_preview(self):
            included_count = sum(1 for c in self.candidates if c.included)
            total_count = len(self.candidates)
            self.holes_group.setTitle(
                translate("Assembly", "Matched Holes (%1 / %2)")
                .replace("%1", str(included_count))
                .replace("%2", str(total_count))
            )
            if self._preview is not None:
                self._preview.update(self.candidates)

            if self.seed_part is not None and self.target_part is not None:
                if total_count == 0:
                    self.status_label.setText(
                        translate(
                            "Assembly",
                            "No additional matching holes found. Try increasing tolerance or enabling 'Match all holes'.",
                        )
                    )
                else:
                    self.status_label.setText(
                        translate(
                            "Assembly",
                            "Ready to replicate %1 instance(s) of %2 with matching mates.",
                        )
                        .replace("%1", str(included_count))
                        .replace("%2", self.seed_part.Label)
                    )

        def accept(self):
            included = [c for c in self.candidates if c.included]
            if not self.seed_part or not included:
                self.deactivate()
                return True

            gdoc = Gui.getDocument(self.doc.Name)
            if gdoc is not None:
                gdoc.openCommand("Replicate Fastener")
            try:
                replicate_fastener(
                    self.assembly,
                    self.seed_part,
                    included,
                    seed_ctx=self.seed_ctx,
                    target_planar_ref=self.target_planar_ref,
                    solve=True,
                )
                if gdoc is not None:
                    gdoc.commitCommand()
            except Exception as exc:
                if gdoc is not None:
                    gdoc.abortCommand()
                App.Console.PrintError(f"Replicate Fastener failed: {exc}\n")

            self.deactivate()
            return True

        def reject(self):
            self.deactivate()
            return True

        def deactivate(self):
            global _active_replicate_task
            _active_replicate_task = None
            if self._preview is not None:
                self._preview.detach()
                self._preview = None
            Gui.Selection.removeObserver(self)
            Gui.Selection.clearSelection()
            UtilsAssembly.setJointsPickableState(self.doc, True)
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    class CommandReplicate:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_Replicate",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_Replicate", "Replicate"),
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_Replicate",
                    "<p>Replicates a mated fastener onto all matching circular holes on a target "
                    "face or component in one step.</p>"
                    "<p>Automatically creates linked instances and matching mates in a single "
                    "undoable transaction.</p>",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return UtilsAssembly.assembly_has_at_least_n_parts(2) and (
                UtilsAssembly.isAssemblyCommandActive() or _active_replicate_task is not None
            )

        def Activated(self):
            if _active_replicate_task is not None:
                _active_replicate_task.reject()
            if CommandCreateSmartMate._active_smart_mate_task is not None:
                CommandCreateSmartMate._active_smart_mate_task.reject()
            if JointObject.activeTask is not None:
                JointObject.activeTask.reject()
            panel = TaskAssemblyReplicate()
            Gui.Control.showDialog(panel)

    Gui.addCommand("Assembly_Replicate", CommandReplicate())
