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

"""Unified Smart Mate PropertyManager, Width/Center Mate, and Quick Mate floating popup."""

import math

import FreeCAD as App
import Part

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui, QtWidgets
    from pivy import coin

import JointObject
import UtilsAssembly

translate = App.Qt.translate

SMART_MATE_MODES = [
    "Coincident",
    "Concentric",
    "Fastened",
    "Parallel",
    "Perpendicular",
    "Tangent",
    "Distance",
    "Angle",
]

MATE_MODE_ICONS = {
    "Coincident": "Assembly_CreateJointPlanar",
    "Concentric": "Assembly_CreateJointCylindrical",
    "Fastened": "Assembly_CreateJointFixed",
    "Parallel": "Assembly_CreateJointParallel",
    "Perpendicular": "Assembly_CreateJointPerpendicular",
    "Tangent": "Assembly_CreateJointTangent",
    "Distance": "Assembly_CreateJointDistance",
    "Angle": "Assembly_CreateJointAngle",
}

_active_smart_mate_task = None
_quick_mate_observer = None


def classify_shape_element(shape):
    """Classify a Part TopoShape subelement (Face, Edge, Vertex) for Smart Mate inference."""
    if shape is None or shape.isNull():
        return "unknown"

    stype = shape.ShapeType
    if stype == "Face":
        surf = getattr(shape, "Surface", None)
        if surf is None:
            return "unknown"
        if isinstance(surf, Part.Plane):
            return "plane"
        if isinstance(surf, (Part.Cylinder, Part.Cone)):
            return "cylinder"
        if isinstance(surf, (Part.Sphere, Part.Toroid)):
            return "sphere"
        return "unknown"

    if stype == "Edge":
        curve = getattr(shape, "Curve", None)
        if curve is None:
            return "unknown"
        if isinstance(curve, Part.Circle):
            return "cylinder"
        if isinstance(curve, Part.Line):
            return "line"
        return "unknown"

    if stype == "Vertex":
        return "point"

    return "unknown"


def classify_mate_entity(ref):
    """Classify an Assembly joint reference ([moving_part, [sub, sub]]) into a mate entity kind."""
    if not ref or len(ref) < 2 or ref[0] is None:
        return "unknown"

    sel_obj = UtilsAssembly.getObject(ref)
    if sel_obj is None:
        return "unknown"

    if sel_obj.isDerivedFrom("App::Plane") or sel_obj.isDerivedFrom("Part::Plane"):
        return "plane"
    if sel_obj.isDerivedFrom("App::Line") or sel_obj.isDerivedFrom("Part::Line"):
        return "line"
    if sel_obj.isDerivedFrom("App::Point") or sel_obj.isDerivedFrom("Part::Point"):
        return "point"

    sub_list = ref[1]
    if not sub_list:
        return "unknown"
    elt_name = UtilsAssembly.getElementName(sub_list[0])
    if not elt_name:
        return "unknown"

    try:
        owner_shape = UtilsAssembly.getReferenceOwnerShape(ref)
        if owner_shape is not None and not owner_shape.isNull():
            sub_shape = UtilsAssembly.get_element(owner_shape, elt_name)
            return classify_shape_element(sub_shape)
    except Exception:
        pass

    return "unknown"


def infer_mate_modes(kind1, kind2):
    """Return (default_mode, compatible_modes) for a pair of entity kinds."""
    pair = tuple(sorted((kind1 or "unknown", kind2 or "unknown")))

    if pair == ("plane", "plane"):
        return (
            "Coincident",
            ["Coincident", "Fastened", "Parallel", "Perpendicular", "Distance", "Angle"],
        )

    if pair == ("cylinder", "cylinder"):
        return (
            "Concentric",
            [
                "Concentric",
                "Fastened",
                "Tangent",
                "Parallel",
                "Perpendicular",
                "Distance",
                "Angle",
            ],
        )

    if pair == ("cylinder", "plane"):
        return (
            "Tangent",
            ["Tangent", "Fastened", "Parallel", "Perpendicular", "Distance", "Angle"],
        )

    if pair in {("cylinder", "line"), ("line", "line")}:
        return (
            "Concentric",
            ["Concentric", "Fastened", "Parallel", "Perpendicular", "Distance", "Angle"],
        )

    if pair == ("line", "plane"):
        return (
            "Coincident",
            ["Coincident", "Fastened", "Parallel", "Perpendicular", "Distance", "Angle"],
        )

    if pair == ("point", "point"):
        return ("Coincident", ["Coincident", "Fastened", "Distance"])

    if "point" in pair:
        return ("Coincident", ["Coincident", "Fastened", "Distance"])

    if "sphere" in pair:
        return ("Tangent", ["Tangent", "Concentric", "Fastened", "Distance"])

    return (
        "Coincident",
        ["Coincident", "Fastened", "Parallel", "Perpendicular", "Distance", "Angle"],
    )


def mate_mode_to_joint_spec(mode, lock_rotation=False, distance=0.0, angle=0.0):
    """Translate a Smart Mate mode into native Assembly JointType and properties."""
    if mode == "Fastened":
        return ("Fixed", {})
    if mode == "Coincident":
        return ("Distance", {"Distance": 0.0})
    if mode == "Tangent":
        return ("Distance", {"Distance": 0.0})
    if mode == "Concentric":
        return ("Slider" if lock_rotation else "Cylindrical", {})
    if mode == "Parallel":
        return ("Parallel", {})
    if mode == "Perpendicular":
        return ("Perpendicular", {})
    if mode == "Distance":
        return ("Distance", {"Distance": float(distance)})
    if mode == "Angle":
        return ("Angle", {"Angle": float(angle)})
    return ("Distance", {"Distance": 0.0})


def compute_mate_connector_world_placement(assembly, ref):
    """Compute the world-space App.Placement for a Mate Connector triad at ``ref``.

    Works headlessly for planar faces, circular edges, cylindrical faces, linear
    edges, vertices, and component origins.
    """
    if not ref or len(ref) < 2 or ref[0] is None:
        return None
    subs = list(ref[1]) if ref[1] else []
    if not subs:
        return None
    norm_ref = [ref[0], [subs[0], subs[1] if len(subs) >= 2 else subs[0]]]
    try:
        local_plc = UtilsAssembly.findPlacement(norm_ref, ignoreVertex=False)
        world_plc = UtilsAssembly.getJcsGlobalPlc(local_plc, norm_ref)
        return world_plc
    except Exception:
        return None


def _is_assembly_object(obj):
    return obj is not None and obj.isDerivedFrom("Assembly::AssemblyObject")


def flip_mate_z(joint, assembly=None):
    """Flip the Z-axis alignment of a mate joint and re-solve the assembly."""
    if joint is None or not hasattr(joint, "Proxy") or joint.Proxy is None:
        return False

    asm = assembly if assembly is not None else joint.Proxy.getAssembly(joint)
    joint.Proxy.flipOnePart(joint)
    if _is_assembly_object(asm):
        asm.solve()
    if hasattr(joint.Proxy, "redrawJointPlacements"):
        joint.Proxy.redrawJointPlacements(joint)
    return True


def rotate_mate_90(joint, assembly=None, degrees=90.0):
    """Rotate a mate around its connector Z-axis by ``degrees`` (default +90°) and solve."""
    if joint is None or not hasattr(joint, "Proxy") or joint.Proxy is None:
        return False

    asm = assembly if assembly is not None else joint.Proxy.getAssembly(joint)
    step = float(degrees)

    if hasattr(joint, "Offset2"):
        off2 = App.Placement(joint.Offset2)
        UtilsAssembly.applyRotationToPlacement(off2, step)
        joint.Offset2 = off2

    # For joint types outside JointUsingPreSolve (e.g., Distance/Parallel where
    # Z-rotation is free), also rotate the movable component around the global
    # mate Z-axis so the user gets immediate visual + geometric 90° feedback.
    if getattr(joint, "JointType", "") not in JointObject.JointUsingPreSolve:
        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)
        is_asm = _is_assembly_object(asm)
        moving_part = None
        if is_asm and part1 and part2:
            joint.Suppressed = True
            p1_conn = asm.isPartConnected(part1)
            p2_conn = asm.isPartConnected(part2)
            joint.Suppressed = False
            if not p2_conn:
                moving_part = part2
            elif not p1_conn:
                moving_part = part1
        elif part2:
            moving_part = part2

        if moving_part is not None and hasattr(moving_part, "Placement"):
            jcs1_world = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
            origin = jcs1_world.Base
            z_axis = jcs1_world.Rotation.multVec(App.Vector(0, 0, 1))
            if z_axis.Length > 1e-9:
                t_to_origin = App.Placement(-origin, App.Rotation())
                t_rot = App.Placement(App.Vector(), App.Rotation(z_axis, step))
                t_back = App.Placement(origin, App.Rotation())
                delta = t_back * t_rot * t_to_origin
                parts_to_move = [moving_part]
                if is_asm:
                    parts_to_move = parts_to_move + asm.getDownstreamParts(moving_part, joint)
                for part in parts_to_move:
                    if hasattr(part, "Placement"):
                        part.Placement = delta * part.Placement

    if _is_assembly_object(asm):
        asm.solve()
    if hasattr(joint.Proxy, "redrawJointPlacements"):
        joint.Proxy.redrawJointPlacements(joint)
    return True


def _friendly_ref_label(ref):
    part = UtilsAssembly.getMovingPart(ref)
    part_label = part.Label if part else "?"
    elt = UtilsAssembly.getElementName(ref[1][0]) if ref and len(ref) > 1 and ref[1] else ""
    kind = classify_mate_entity(ref)
    kind_str = f" ({kind.capitalize()})" if kind != "unknown" else ""
    return f"{part_label} : {elt or 'Origin'}{kind_str}"


def create_smart_mate(
    assembly,
    ref1,
    ref2,
    mode=None,
    lock_rotation=False,
    distance=0.0,
    angle=0.0,
    flip=False,
    solve=True,
):
    """Create a native FreeCAD Assembly Joint from a Smart Mate specification.

    Callable headlessly without GUI for scripting and unit tests.
    """
    if assembly is None or not ref1 or not ref2:
        return None

    kind1 = classify_mate_entity(ref1)
    kind2 = classify_mate_entity(ref2)
    default_mode, compatible = infer_mate_modes(kind1, kind2)
    chosen_mode = mode if mode in compatible else default_mode

    joint_type, props = mate_mode_to_joint_spec(
        chosen_mode, lock_rotation=lock_rotation, distance=distance, angle=angle
    )
    type_index = JointObject.JointTypes.index(joint_type)

    joint_group = UtilsAssembly.getJointGroup(assembly)
    joint = joint_group.newObject("App::FeaturePython", chosen_mode)
    joint.Label = chosen_mode
    JointObject.Joint(joint, type_index)
    if App.GuiUp and joint.ViewObject:
        JointObject.ViewProviderJoint(joint.ViewObject)
        joint.Visibility = False

    for prop_name, prop_val in props.items():
        if hasattr(joint, prop_name):
            setattr(joint, prop_name, prop_val)

    # Bind connectors through native JointObject path (runs preSolve & updates JCS placements)
    joint.Proxy.setJointConnectors(joint, [ref1, ref2])

    if flip:
        joint.Proxy.flipOnePart(joint)

    if solve and _is_assembly_object(assembly):
        assembly.solve()

    return joint


def _ref_world_point_and_normal(assembly, ref):
    """Return (world_point, unit_z_normal) for an assembly joint reference."""
    plc = compute_mate_connector_world_placement(assembly, ref)
    if plc is None:
        return None, None
    pt = App.Vector(plc.Base)
    n = plc.Rotation.multVec(App.Vector(0, 0, 1))
    if n.Length < 1e-9:
        return pt, None
    n.normalize()
    return pt, n


def compute_width_mate_geometry(assembly, wall_ref1, wall_ref2, tab_ref1, tab_ref2=None):
    """Compute outer channel width, inner tab width, and exact centering gap.

    Returns a dict with ``outer_width``, ``tab_width``, ``gap``, ``wall_mid``,
    ``axis``, and ``wall_p1`` or raises ValueError if references are non-parallel.
    """
    p_w1, n_w1 = _ref_world_point_and_normal(assembly, wall_ref1)
    p_w2, n_w2 = _ref_world_point_and_normal(assembly, wall_ref2)
    if p_w1 is None or p_w2 is None or n_w1 is None:
        raise ValueError("Width mate requires two valid outer planar faces.")

    axis = App.Vector(n_w1)
    if (p_w2 - p_w1).dot(axis) < 0.0:
        axis = -axis
    outer_width = abs((p_w2 - p_w1).dot(axis))
    if outer_width < 1e-6:
        raise ValueError("Outer faces must be offset along their normal.")

    if n_w2 is not None and abs(abs(n_w1.dot(n_w2)) - 1.0) > 1e-2:
        raise ValueError("Outer width faces must be parallel.")

    wall_mid = (p_w1 + p_w2) * 0.5

    p_t1, n_t1 = _ref_world_point_and_normal(assembly, tab_ref1)
    if p_t1 is None:
        raise ValueError("Width mate requires at least one valid tab face or reference.")

    tab_width = 0.0
    if tab_ref2 is not None:
        p_t2, n_t2 = _ref_world_point_and_normal(assembly, tab_ref2)
        if p_t2 is None or n_t1 is None:
            raise ValueError("Second tab reference is invalid.")
        if n_t2 is not None and abs(abs(n_t1.dot(n_t2)) - 1.0) > 1e-2:
            raise ValueError("Tab faces must be parallel.")
        tab_width = abs((p_t2 - p_t1).dot(n_t1))

    gap = (outer_width - tab_width) * 0.5
    return {
        "outer_width": outer_width,
        "tab_width": tab_width,
        "gap": gap,
        "wall_mid": wall_mid,
        "axis": axis,
        "wall_p1": p_w1,
    }


def create_width_mate(
    assembly,
    wall_ref1,
    wall_ref2,
    tab_ref1,
    tab_ref2=None,
    solve=True,
):
    """Center a component symmetrically between two parallel outer faces.

    Creates a native FreeCAD Assembly Distance joint (100% .FCStd-compatible)
    whose offset equals ``(outer_width - tab_width) / 2`` and automatically
    selects the orientation and sign so the tab midpoint aligns with the outer
    midpoint along the channel axis.
    """
    if assembly is None or not wall_ref1 or not wall_ref2 or not tab_ref1:
        return None

    geom = compute_width_mate_geometry(assembly, wall_ref1, wall_ref2, tab_ref1, tab_ref2)
    gap = geom["gap"]

    joint = create_smart_mate(
        assembly,
        wall_ref1,
        tab_ref1,
        mode="Distance",
        distance=gap,
        solve=False,
    )
    if joint is None:
        return None

    joint.Label = "WidthCenter"
    if not hasattr(joint, "WidthOuterMm"):
        joint.addProperty(
            "App::PropertyFloat",
            "WidthOuterMm",
            "Width Mate",
            "Outer width between reference faces (mm)",
        )
    if not hasattr(joint, "WidthTabMm"):
        joint.addProperty(
            "App::PropertyFloat",
            "WidthTabMm",
            "Width Mate",
            "Inner tab width (mm)",
        )
    joint.WidthOuterMm = float(geom["outer_width"])
    joint.WidthTabMm = float(geom["tab_width"])

    def _center_error():
        p_w1, n_w1 = _ref_world_point_and_normal(assembly, wall_ref1)
        p_w2, _ = _ref_world_point_and_normal(assembly, wall_ref2)
        if p_w1 is None or p_w2 is None or n_w1 is None:
            return 1e9
        axis = App.Vector(n_w1)
        if (p_w2 - p_w1).dot(axis) < 0.0:
            axis = -axis
        wall_mid = (p_w1 + p_w2) * 0.5
        p_t1, _ = _ref_world_point_and_normal(assembly, tab_ref1)
        if p_t1 is None:
            return 1e9
        if tab_ref2 is not None:
            p_t2, _ = _ref_world_point_and_normal(assembly, tab_ref2)
            if p_t2 is None:
                return 1e9
            tab_mid = (p_t1 + p_t2) * 0.5
        else:
            tab_mid = p_t1
        return abs((tab_mid - wall_mid).dot(axis))

    if solve and _is_assembly_object(assembly):
        # Probe (sign, flipped) combinations so inward/outward face normals always center cleanly
        best_err = 1e9
        best_cfg = (gap, False)
        base_off1 = App.Placement(joint.Offset1)
        base_off2 = App.Placement(joint.Offset2)
        saved_plcs = UtilsAssembly.saveAssemblyPartsPlacements(assembly)

        for flipped in (False, True):
            for dist_val in (gap, -gap):
                UtilsAssembly.restoreAssemblyPartsPlacements(assembly, saved_plcs)
                joint.Offset1 = App.Placement(base_off1)
                joint.Offset2 = App.Placement(base_off2)
                if flipped:
                    joint.Proxy.flipOnePart(joint)
                joint.Distance = dist_val
                assembly.solve()
                err = _center_error()
                if err < best_err:
                    best_err = err
                    best_cfg = (dist_val, flipped)
                if best_err < 1e-3:
                    break
            if best_err < 1e-3:
                break

        UtilsAssembly.restoreAssemblyPartsPlacements(assembly, saved_plcs)
        joint.Offset1 = App.Placement(base_off1)
        joint.Offset2 = App.Placement(base_off2)
        if best_cfg[1]:
            joint.Proxy.flipOnePart(joint)
        joint.Distance = best_cfg[0]
        assembly.solve()

    return joint


def _extract_two_component_refs(assembly, selection):
    """Extract exactly 2 distinct-component refs from a Gui selection list, or None."""
    refs = []
    seen_parts = []
    for sel in selection:
        if not sel.SubElementNames:
            continue
        for sub_name in sel.SubElementNames:
            moving_part, new_sub = UtilsAssembly.getComponentReference(
                assembly, sel.Object, sub_name
            )
            if moving_part is None:
                return None
            if moving_part in seen_parts:
                return None
            seen_parts.append(moving_part)
            refs.append([moving_part, [new_sub, new_sub]])
            if len(refs) > 2:
                return None
    if len(refs) != 2:
        return None
    return refs


if App.GuiUp:

    class _MateConnectorTriadOverlay:
        """Unpickable Coin3D RGB Mate Connector triad following hovered geometry."""

        def __init__(self, view):
            self._view = view
            self._scene_graph = None
            self._switch = None
            self._transform = None
            self._disk_material = None
            self._ring_color = None
            self._visible = False
            self._locked = False
            self._last_placement = None
            self._attach()

        def _make_axis(self, start, end, rgb, line_width=3.5, cone_tip=False):
            sep = coin.SoSeparator()

            style = coin.SoDrawStyle()
            style.style = coin.SoDrawStyle.LINES
            style.lineWidth = line_width
            sep.addChild(style)

            color = coin.SoBaseColor()
            color.rgb.setValue(rgb[0], rgb[1], rgb[2])
            sep.addChild(color)

            coords = coin.SoCoordinate3()
            coords.point.setValues(0, [start, end])
            sep.addChild(coords)

            line = coin.SoLineSet()
            line.numVertices.setValue(2)
            sep.addChild(line)

            if cone_tip:
                tip_sep = coin.SoSeparator()
                tip_style = coin.SoDrawStyle()
                tip_style.style = coin.SoDrawStyle.FILLED
                tip_sep.addChild(tip_style)

                tip_mat = coin.SoMaterial()
                tip_mat.diffuseColor.setValue(rgb[0], rgb[1], rgb[2])
                tip_mat.emissiveColor.setValue(rgb[0] * 0.45, rgb[1] * 0.45, rgb[2] * 0.45)
                tip_sep.addChild(tip_mat)

                tip_xf = coin.SoTransform()
                tip_xf.translation.setValue(end[0], end[1], end[2])
                # SoCone points along +Y by default -> rotate +90° around +X to point along +Z
                tip_xf.rotation.setValue(coin.SbVec3f(1.0, 0.0, 0.0), math.pi * 0.5)
                tip_sep.addChild(tip_xf)

                cone = coin.SoCone()
                cone.bottomRadius.setValue(0.11)
                cone.height.setValue(0.28)
                tip_sep.addChild(cone)
                sep.addChild(tip_sep)

            return sep

        def _make_base_disk(self, radius=0.42, segments=28):
            disk_sep = coin.SoSeparator()

            pts = []
            for idx in range(segments):
                ang = (float(idx) / segments) * 2.0 * math.pi
                pts.append((math.cos(ang) * radius, math.sin(ang) * radius, 0.0))

            # Translucent fill disc
            fill_sep = coin.SoSeparator()
            fill_style = coin.SoDrawStyle()
            fill_style.style = coin.SoDrawStyle.FILLED
            fill_sep.addChild(fill_style)

            self._disk_material = coin.SoMaterial()
            self._disk_material.diffuseColor.setValue(0.22, 0.74, 0.97)
            self._disk_material.emissiveColor.setValue(0.10, 0.38, 0.55)
            self._disk_material.transparency.setValue(0.45)
            fill_sep.addChild(self._disk_material)

            fill_coords = coin.SoCoordinate3()
            fill_coords.point.setValues(0, pts)
            fill_sep.addChild(fill_coords)

            face = coin.SoFaceSet()
            face.numVertices.setValue(segments)
            fill_sep.addChild(face)
            disk_sep.addChild(fill_sep)

            # Crisp circular perimeter ring
            ring_sep = coin.SoSeparator()
            ring_style = coin.SoDrawStyle()
            ring_style.style = coin.SoDrawStyle.LINES
            ring_style.lineWidth = 2.0
            ring_sep.addChild(ring_style)

            self._ring_color = coin.SoBaseColor()
            self._ring_color.rgb.setValue(0.22, 0.74, 0.97)
            ring_sep.addChild(self._ring_color)

            ring_coords = coin.SoCoordinate3()
            ring_coords.point.setValues(0, pts + [pts[0]])
            ring_sep.addChild(ring_coords)

            ring_line = coin.SoLineSet()
            ring_line.numVertices.setValue(segments + 1)
            ring_sep.addChild(ring_line)
            disk_sep.addChild(ring_sep)

            return disk_sep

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
            self._switch = coin.SoSwitch()
            self._switch.whichChild = coin.SO_SWITCH_NONE

            anno = coin.SoAnnotation()
            pick = coin.SoPickStyle()
            pick.style.setValue(coin.SoPickStyle.UNPICKABLE)
            anno.addChild(pick)

            self._transform = coin.SoTransform()
            anno.addChild(self._transform)

            shape_sep = coin.SoSeparator()
            shape_sep.addChild(self._make_base_disk())
            # X = red, Y = green, Z = blue (with directional cone tip)
            shape_sep.addChild(self._make_axis((0.0, 0.0, 0.0), (0.95, 0.0, 0.0), (0.94, 0.27, 0.27)))
            shape_sep.addChild(self._make_axis((0.0, 0.0, 0.0), (0.0, 0.95, 0.0), (0.13, 0.77, 0.37)))
            shape_sep.addChild(
                self._make_axis(
                    (0.0, 0.0, 0.0), (0.0, 0.0, 1.25), (0.23, 0.51, 0.96), line_width=4.0, cone_tip=True
                )
            )

            scale = coin.SoType.fromName("SoShapeScale").createInstance()
            scale.setPart("shape", shape_sep)
            scale.scaleFactor = 46.0
            anno.addChild(scale)

            self._switch.addChild(anno)
            sg.addChild(self._switch)

        def show(self, placement, locked=False):
            if self._switch is None or placement is None:
                return
            t = placement.Base
            q = placement.Rotation.Q
            self._transform.translation.setValue(t.x, t.y, t.z)
            self._transform.rotation.setValue(q[0], q[1], q[2], q[3])
            if locked:
                self._disk_material.diffuseColor.setValue(0.96, 0.62, 0.04)
                self._disk_material.emissiveColor.setValue(0.45, 0.28, 0.02)
                self._ring_color.rgb.setValue(0.98, 0.75, 0.14)
            else:
                self._disk_material.diffuseColor.setValue(0.22, 0.74, 0.97)
                self._disk_material.emissiveColor.setValue(0.10, 0.38, 0.55)
                self._ring_color.rgb.setValue(0.22, 0.74, 0.97)
            self._switch.whichChild = coin.SO_SWITCH_ALL
            self._visible = True
            self._locked = bool(locked)
            self._last_placement = App.Placement(placement)

        def hide(self):
            if self._switch is not None:
                self._switch.whichChild = coin.SO_SWITCH_NONE
            self._visible = False
            self._locked = False

        @property
        def visible(self):
            return self._visible

        @property
        def locked(self):
            return self._locked

        @property
        def last_placement(self):
            return self._last_placement

        def detach(self):
            if self._scene_graph is not None and self._switch is not None:
                try:
                    self._scene_graph.removeChild(self._switch)
                except Exception:
                    pass
            self._scene_graph = None
            self._switch = None
            self._visible = False
            self._locked = False

    class TaskAssemblySmartMate(QtCore.QObject):
        """Continuous Smart Mate task panel with live Hover Mate Connector triad."""

        def __init__(self, initial_refs=None, initial_mode=None):
            super().__init__()

            global _active_smart_mate_task
            _active_smart_mate_task = self

            self.assembly = UtilsAssembly.activeAssembly()
            if not self.assembly:
                self.assembly = UtilsAssembly.activePart()
                self.activeType = "Part"
            else:
                self.activeType = "Assembly"
                self.assembly.ensureIdentityPlacements()

            if not self.assembly:
                return

            self.doc = self.assembly.Document
            self.gui_doc = Gui.getDocument(self.doc)
            self.view = self.gui_doc.activeView() if self.gui_doc else None

            if self.activeType == "Assembly":
                self.assembly.ViewObject.MoveOnlyPreselected = True
                self.assembly.ViewObject.MoveInCommand = False

            self.refs = []
            self.current_mode = None
            self.compatible_modes = list(SMART_MATE_MODES)
            self.joint = None
            self.transaction_open = False
            self._updating_ui = False

            # Live Hover Mate Connector Triad + Shift-to-Lock state
            self._presel_ref = None
            self._snapped_presel_ref = None
            self._locked_face_ref = None
            self._locked_plane_origin = None
            self._locked_plane_normal = None
            self._triad_overlay = _MateConnectorTriadOverlay(self.view)
            self._cb_move = None
            self._cb_key = None

            self._build_ui()

            UtilsAssembly.setJointsPickableState(self.doc, False)
            Gui.Selection.addSelectionGate(
                JointObject.MakeJointSelGate(self, self.assembly),
                Gui.Selection.ResolveMode.NoResolve,
            )
            Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)
            Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.GreedySelection)

            if self.view is not None:
                try:
                    self._cb_move = self.view.addEventCallback("SoLocation2Event", self._on_mouse_move)
                    self._cb_key = self.view.addEventCallback("SoKeyboardEvent", self._on_key_event)
                except Exception:
                    self._cb_move = None
                    self._cb_key = None

            if initial_refs and len(initial_refs) == 2:
                self.refs = list(initial_refs)
                self._sync_from_refs(preferred_mode=initial_mode)
            else:
                self._load_initial_selection(preferred_mode=initial_mode)

        def _build_ui(self):
            self.form = QtWidgets.QWidget()
            self.form.setObjectName("AssemblySmartMateForm")
            self.form.setWindowTitle(translate("Assembly", "Mate"))
            root = QtWidgets.QVBoxLayout(self.form)
            root.setContentsMargins(6, 6, 6, 6)
            root.setSpacing(8)

            # 1. Mate Selections group
            sel_group = QtWidgets.QGroupBox(translate("Assembly", "Mate Selections"), self.form)
            sel_layout = QtWidgets.QVBoxLayout(sel_group)
            sel_layout.setSpacing(4)

            self.hint_label = QtWidgets.QLabel(
                translate(
                    "Assembly",
                    "Hover geometry for Mate Connector triad. Hold Shift to lock onto a face.",
                ),
                sel_group,
            )
            self.hint_label.setWordWrap(True)
            sel_layout.addWidget(self.hint_label)

            self.ref_list = QtWidgets.QListWidget(sel_group)
            self.ref_list.setMaximumHeight(68)
            sel_layout.addWidget(self.ref_list)

            sel_btn_row = QtWidgets.QHBoxLayout()
            self.clear_btn = QtWidgets.QPushButton(translate("Assembly", "Clear"), sel_group)
            self.clear_btn.clicked.connect(self.onClearSelection)
            sel_btn_row.addStretch(1)
            sel_btn_row.addWidget(self.clear_btn)
            sel_layout.addLayout(sel_btn_row)
            root.addWidget(sel_group)

            # 2. Standard Mates grid (4x2 including 1-click Fastened)
            mates_group = QtWidgets.QGroupBox(translate("Assembly", "Standard Mates"), self.form)
            mates_grid = QtWidgets.QGridLayout(mates_group)
            mates_grid.setSpacing(4)

            self.mode_buttons = {}
            self.mode_button_group = QtWidgets.QButtonGroup(self.form)
            self.mode_button_group.setExclusive(True)

            for idx, mode in enumerate(SMART_MATE_MODES):
                btn = QtWidgets.QToolButton(mates_group)
                btn.setObjectName(f"SmartMateMode_{mode}")
                btn.setCheckable(True)
                btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                btn.setSizePolicy(
                    QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred
                )
                btn.setText(translate("Assembly", mode))
                if mode == "Fastened":
                    btn.setToolTip(translate("Assembly", "Fastened (Lock All 6 DoFs)"))
                else:
                    btn.setToolTip(translate("Assembly", "%1 Mate").replace("%1", mode))
                icon_name = MATE_MODE_ICONS.get(mode, "Assembly_SmartMate")
                btn.setIcon(Gui.getIcon(icon_name))
                btn.setIconSize(QtCore.QSize(20, 20))
                btn.clicked.connect(lambda checked, m=mode: self.onModeClicked(m))
                self.mode_buttons[mode] = btn
                self.mode_button_group.addButton(btn)
                mates_grid.addWidget(btn, idx // 2, idx % 2)

            root.addWidget(mates_group)

            # 3. Options (Distance / Angle / Lock Rotation / Flip Z / Rotate 90°)
            opts_group = QtWidgets.QGroupBox(translate("Assembly", "Mate Options"), self.form)
            opts_form = QtWidgets.QFormLayout(opts_group)
            opts_form.setSpacing(6)

            self.distance_spin = QtWidgets.QDoubleSpinBox(opts_group)
            self.distance_spin.setRange(-1e6, 1e6)
            self.distance_spin.setDecimals(2)
            self.distance_spin.setSingleStep(1.0)
            self.distance_spin.setSuffix(" mm")
            self.distance_spin.valueChanged.connect(self.onDistanceChanged)
            self.distance_label = QtWidgets.QLabel(translate("Assembly", "Distance:"), opts_group)
            opts_form.addRow(self.distance_label, self.distance_spin)

            self.angle_spin = QtWidgets.QDoubleSpinBox(opts_group)
            self.angle_spin.setRange(-360.0, 360.0)
            self.angle_spin.setDecimals(2)
            self.angle_spin.setSingleStep(5.0)
            self.angle_spin.setSuffix(" °")
            self.angle_spin.valueChanged.connect(self.onAngleChanged)
            self.angle_label = QtWidgets.QLabel(translate("Assembly", "Angle:"), opts_group)
            opts_form.addRow(self.angle_label, self.angle_spin)

            self.lock_rot_check = QtWidgets.QCheckBox(
                translate("Assembly", "Lock rotation"), opts_group
            )
            self.lock_rot_check.toggled.connect(self.onLockRotationToggled)
            opts_form.addRow(self.lock_rot_check)

            orient_row = QtWidgets.QHBoxLayout()
            orient_row.setSpacing(6)
            self.flip_btn = QtWidgets.QPushButton(translate("Assembly", "Flip Z"), opts_group)
            self.flip_btn.setObjectName("SmartMateFlipZButton")
            self.flip_btn.setToolTip(translate("Assembly", "Flip Mate Z-Axis Alignment"))
            self.flip_btn.clicked.connect(self.onFlipClicked)
            orient_row.addWidget(self.flip_btn)

            self.rotate90_btn = QtWidgets.QPushButton(
                translate("Assembly", "Rotate 90°"), opts_group
            )
            self.rotate90_btn.setObjectName("SmartMateRotate90Button")
            self.rotate90_btn.setToolTip(
                translate("Assembly", "Rotate mate +90° around the connector Z-axis")
            )
            self.rotate90_btn.clicked.connect(self.onRotate90Clicked)
            orient_row.addWidget(self.rotate90_btn)
            opts_form.addRow(orient_row)

            root.addWidget(opts_group)

            # 4. Continuous Add & Continue button
            self.add_next_btn = QtWidgets.QPushButton(
                translate("Assembly", "Add Mate && Continue"), self.form
            )
            self.add_next_btn.setEnabled(False)
            self.add_next_btn.clicked.connect(self.onAddAndContinue)
            root.addWidget(self.add_next_btn)

            self.status_label = QtWidgets.QLabel("", self.form)
            self.status_label.setWordWrap(True)
            root.addWidget(self.status_label)
            root.addStretch(1)

            self._refresh_option_visibility()

        def _load_initial_selection(self, preferred_mode=None):
            sel = Gui.Selection.getSelectionEx("*", 0)
            if not sel:
                return
            refs = _extract_two_component_refs(self.assembly, sel)
            if refs:
                self.refs = refs
                self._sync_from_refs(preferred_mode=preferred_mode)

        def _is_shift_held(self):
            return bool(QtWidgets.QApplication.keyboardModifiers() & QtCore.Qt.ShiftModifier)

        def _lock_current_planar_face(self):
            if self._presel_ref is None:
                return False
            if classify_mate_entity(self._presel_ref) != "plane":
                return False
            world_plc = compute_mate_connector_world_placement(self.assembly, self._presel_ref)
            if world_plc is None:
                return False
            self._locked_face_ref = [
                self._presel_ref[0],
                [self._presel_ref[1][0], self._presel_ref[1][0]],
            ]
            self._locked_plane_origin = App.Vector(world_plc.Base)
            self._locked_plane_normal = world_plc.Rotation.multVec(App.Vector(0, 0, 1))
            if self._locked_plane_normal.Length > 1e-9:
                self._locked_plane_normal.normalize()
            self.hint_label.setText(
                translate("Assembly", "Face locked (Shift) — snapping connector to points on face.")
            )
            return True

        def _unlock_face(self):
            if self._locked_face_ref is not None:
                self._locked_face_ref = None
                self._locked_plane_origin = None
                self._locked_plane_normal = None
                self.hint_label.setText(
                    translate(
                        "Assembly",
                        "Hover geometry for Mate Connector triad. Hold Shift to lock onto a face.",
                    )
                )

        def _project_cursor_to_locked_plane(self, cursor_pos):
            if (
                self.view is None
                or self._locked_plane_origin is None
                or self._locked_plane_normal is None
            ):
                return None
            try:
                p_focal = self.view.getPoint(*cursor_pos)
                cam = self.view.getCameraNode()
                if cam is not None and cam.getTypeId().getName() == "PerspectiveCamera":
                    cam_v = cam.position.getValue()
                    cam_pos = App.Vector(cam_v[0], cam_v[1], cam_v[2])
                    ray_dir = p_focal - cam_pos
                else:
                    ray_dir = self.view.getViewDirection()
                denom = ray_dir.dot(self._locked_plane_normal)
                if abs(denom) < 1e-7:
                    return None
                t = (self._locked_plane_origin - p_focal).dot(self._locked_plane_normal) / denom
                return p_focal + ray_dir * t
            except Exception:
                return None

        def _update_hover_triad(self, world_pt=None):
            if self._triad_overlay is None:
                return

            active_ref = self._locked_face_ref or self._presel_ref
            if active_ref is None:
                self._snapped_presel_ref = None
                self._triad_overlay.hide()
                return

            # Hide triad when hovering the same component as the first already-picked entity
            if len(self.refs) == 1 and UtilsAssembly.getMovingPart(
                active_ref
            ) == UtilsAssembly.getMovingPart(self.refs[0]):
                self._snapped_presel_ref = None
                self._triad_overlay.hide()
                return

            snapped_ref = [active_ref[0], [active_ref[1][0], active_ref[1][0]]]
            if world_pt is not None:
                try:
                    vtx_name = UtilsAssembly.findElementClosestVertex(snapped_ref, world_pt)
                    if vtx_name:
                        snapped_ref = UtilsAssembly.addVertexToReference(
                            [active_ref[0], [active_ref[1][0]]], vtx_name
                        )
                except Exception:
                    pass

            world_plc = compute_mate_connector_world_placement(self.assembly, snapped_ref)
            if world_plc is None:
                self._snapped_presel_ref = None
                self._triad_overlay.hide()
                return

            self._snapped_presel_ref = snapped_ref
            self._triad_overlay.show(world_plc, locked=self._locked_face_ref is not None)

        def setPreselection(self, doc_name, obj_name, sub_name):
            if doc_name != self.doc.Name or not sub_name:
                if not self._locked_face_ref:
                    self._presel_ref = None
                    self._update_hover_triad()
                return

            if self._locked_face_ref is not None and self._is_shift_held():
                return

            obj = self.doc.getObject(obj_name)
            if obj is None:
                return
            moving_part, new_sub = UtilsAssembly.getComponentReference(
                self.assembly, obj, sub_name
            )
            if moving_part is None:
                if not self._locked_face_ref:
                    self._presel_ref = None
                    self._update_hover_triad()
                return

            self._presel_ref = [moving_part, [new_sub, new_sub]]
            self._update_hover_triad()

        def removePreselection(self, doc_name, obj_name, sub_name):
            if self._locked_face_ref is not None and self._is_shift_held():
                return
            self._presel_ref = None
            self._update_hover_triad()

        def _on_key_event(self, info):
            key = info.get("Key", "")
            state = info.get("State", "")
            if key in ("SHIFT", "LEFT_SHIFT", "RIGHT_SHIFT"):
                if state == "DOWN":
                    if self._locked_face_ref is None and self._presel_ref is not None:
                        if self._lock_current_planar_face():
                            self._update_hover_triad()
                elif state == "UP":
                    self._unlock_face()
                    self._update_hover_triad()

        def _on_mouse_move(self, info):
            if self.view is None:
                return
            shift_down = self._is_shift_held()
            if shift_down:
                if self._locked_face_ref is None and self._presel_ref is not None:
                    self._lock_current_planar_face()
            else:
                if self._locked_face_ref is not None:
                    self._unlock_face()

            if self._locked_face_ref is not None:
                cursor_pos = self.view.getCursorPos()
                world_pt = self._project_cursor_to_locked_plane(cursor_pos)
                self._update_hover_triad(world_pt)
                return

            if self._presel_ref is None:
                if self._triad_overlay is not None:
                    self._triad_overlay.hide()
                return

            cursor_pos = self.view.getCursorPos()
            cursor_info = self.view.getObjectInfo(cursor_pos)
            world_pt = None
            if cursor_info and "x" in cursor_info:
                world_pt = App.Vector(cursor_info["x"], cursor_info["y"], cursor_info["z"])
            self._update_hover_triad(world_pt)

        def addSelection(self, doc_name, obj_name, sub_name, pnt):
            if not sub_name or doc_name != self.doc.Name:
                return

            if self._locked_face_ref is not None and self._snapped_presel_ref is not None:
                ref = [
                    self._snapped_presel_ref[0],
                    list(self._snapped_presel_ref[1]),
                ]
                moving_part = UtilsAssembly.getMovingPart(ref)
            else:
                obj = self.doc.getObject(obj_name)
                if obj is None:
                    return
                moving_part, new_sub = UtilsAssembly.getComponentReference(
                    self.assembly, obj, sub_name
                )
                if moving_part is None:
                    return
                ref = [moving_part, [new_sub, new_sub]]
                if (
                    self._snapped_presel_ref is not None
                    and self._snapped_presel_ref[0] == moving_part
                    and self._snapped_presel_ref[1]
                    and self._snapped_presel_ref[1][0] == new_sub
                ):
                    ref = [
                        self._snapped_presel_ref[0],
                        list(self._snapped_presel_ref[1]),
                    ]
                elif pnt and (abs(pnt[0]) > 1e-9 or abs(pnt[1]) > 1e-9 or abs(pnt[2]) > 1e-9):
                    try:
                        vtx_name = UtilsAssembly.findElementClosestVertex(
                            ref, App.Vector(pnt[0], pnt[1], pnt[2])
                        )
                        if vtx_name:
                            ref = UtilsAssembly.addVertexToReference(
                                [moving_part, [new_sub]], vtx_name
                            )
                    except Exception:
                        pass

            if len(self.refs) >= 2:
                # Replace second selection if user keeps picking
                if moving_part == UtilsAssembly.getMovingPart(self.refs[0]):
                    return
                self.refs[1] = ref
            elif len(self.refs) == 1:
                if moving_part == UtilsAssembly.getMovingPart(self.refs[0]):
                    self.status_label.setText(
                        translate("Assembly", "Pick a second entity on a different component.")
                    )
                    return
                self.refs.append(ref)
            else:
                self.refs.append(ref)

            self._unlock_face()
            if len(self.refs) >= 2 and self._triad_overlay is not None:
                self._triad_overlay.hide()
            self._sync_from_refs()

        def _refresh_ref_list(self):
            self.ref_list.clear()
            for ref in self.refs:
                self.ref_list.addItem(_friendly_ref_label(ref))

        def _refresh_option_visibility(self):
            is_dist = self.current_mode == "Distance"
            is_angle = self.current_mode == "Angle"
            is_conc = self.current_mode == "Concentric"
            has_pair = len(self.refs) == 2
            has_joint = has_pair and self.joint is not None

            self.distance_label.setVisible(is_dist)
            self.distance_spin.setVisible(is_dist)
            self.angle_label.setVisible(is_angle)
            self.angle_spin.setVisible(is_angle)
            self.lock_rot_check.setVisible(is_conc)
            self.flip_btn.setEnabled(has_joint)
            self.rotate90_btn.setEnabled(has_joint)
            self.add_next_btn.setEnabled(has_joint)

            for mode, btn in self.mode_buttons.items():
                btn.setEnabled(not has_pair or mode in self.compatible_modes)

        def _gui_doc(self):
            try:
                return Gui.getDocument(self.doc.Name) if self.doc else None
            except Exception:
                return None

        def _abort_pending_joint(self):
            if self.transaction_open:
                gdoc = self._gui_doc()
                if gdoc is not None:
                    gdoc.abortCommand()
                self.transaction_open = False
                self.joint = None
                if self.activeType == "Assembly":
                    try:
                        self.assembly.recompute(True)
                    except Exception:
                        pass

        def _sync_from_refs(self, preferred_mode=None):
            self._refresh_ref_list()
            if len(self.refs) < 2:
                self._abort_pending_joint()
                self.compatible_modes = list(SMART_MATE_MODES)
                self.status_label.setText(
                    translate("Assembly", "Select one more entity on another component.")
                    if len(self.refs) == 1
                    else ""
                )
                self._refresh_option_visibility()
                return

            kind1 = classify_mate_entity(self.refs[0])
            kind2 = classify_mate_entity(self.refs[1])
            default_mode, compatible = infer_mate_modes(kind1, kind2)
            self.compatible_modes = compatible
            if preferred_mode and preferred_mode in compatible:
                chosen = preferred_mode
            elif self.current_mode in compatible:
                chosen = self.current_mode
            else:
                chosen = default_mode

            self.current_mode = chosen
            self._updating_ui = True
            self.mode_buttons[chosen].setChecked(True)
            self._updating_ui = False

            self._create_or_update_preview_joint()
            self._refresh_option_visibility()

        def _create_or_update_preview_joint(self):
            if len(self.refs) != 2 or not self.current_mode:
                return

            self._abort_pending_joint()

            gdoc = self._gui_doc()
            if gdoc is None:
                return
            gdoc.openCommand(f"Smart Mate ({self.current_mode})")
            self.transaction_open = True

            self.joint = create_smart_mate(
                self.assembly,
                self.refs[0],
                self.refs[1],
                mode=self.current_mode,
                lock_rotation=self.lock_rot_check.isChecked(),
                distance=self.distance_spin.value(),
                angle=self.angle_spin.value(),
                flip=False,
                solve=True,
            )
            if self.joint is not None:
                self.joint.Visibility = True
                if self.current_mode == "Distance":
                    self._updating_ui = True
                    try:
                        cur_d = abs(UtilsAssembly.getJointDistance(self.joint))
                        self.distance_spin.setValue(round(cur_d, 2))
                        self.joint.Distance = self.distance_spin.value()
                    except Exception:
                        pass
                    self._updating_ui = False
                self.status_label.setText(
                    translate("Assembly", "Previewing %1 mate.").replace("%1", self.current_mode)
                )

        def onModeClicked(self, mode):
            if self._updating_ui or mode == self.current_mode:
                return
            self.current_mode = mode
            if len(self.refs) == 2:
                self._create_or_update_preview_joint()
            self._refresh_option_visibility()

        def onDistanceChanged(self, val):
            if self._updating_ui or self.joint is None or self.current_mode != "Distance":
                return
            self.joint.Distance = float(val)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onAngleChanged(self, val):
            if self._updating_ui or self.joint is None or self.current_mode != "Angle":
                return
            self.joint.Angle = float(val)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onLockRotationToggled(self, checked):
            if self._updating_ui or self.joint is None or self.current_mode != "Concentric":
                return
            target_type = "Slider" if checked else "Cylindrical"
            self.joint.Proxy.setJointType(self.joint, target_type)
            if self.activeType == "Assembly":
                self.assembly.solve()

        def onFlipClicked(self):
            if self.joint is None:
                return
            flip_mate_z(self.joint, self.assembly)

        def onRotate90Clicked(self):
            if self.joint is None:
                return
            rotate_mate_90(self.joint, self.assembly, degrees=90.0)

        def onClearSelection(self):
            self._abort_pending_joint()
            self._unlock_face()
            self.refs.clear()
            self.current_mode = None
            Gui.Selection.clearSelection()
            self._refresh_ref_list()
            self._refresh_option_visibility()

        def _commit_pending_joint(self):
            if not self.transaction_open or self.joint is None:
                return False
            self.joint.Visibility = False
            if self.activeType == "Assembly":
                self.doc.recompute()
                self.assembly.solve()
            else:
                self.doc.removeObject(self.joint.Name)
            gdoc = self._gui_doc()
            if gdoc is not None:
                gdoc.commitCommand()
            self.transaction_open = False
            self.joint = None
            return True

        def onAddAndContinue(self):
            mode_added = self.current_mode or "Mate"
            if self._commit_pending_joint():
                self.refs.clear()
                self.current_mode = None
                Gui.Selection.clearSelection()
                self._refresh_ref_list()
                self._refresh_option_visibility()
                self.status_label.setText(
                    translate("Assembly", "Added %1 mate. Pick next pair.").replace(
                        "%1", mode_added
                    )
                )

        def accept(self):
            if self.transaction_open and self.joint is not None:
                self._commit_pending_joint()
            self.deactivate()
            return True

        def reject(self):
            self._abort_pending_joint()
            self.deactivate()
            return True

        def deactivate(self):
            global _active_smart_mate_task
            _active_smart_mate_task = None
            self._unlock_face()
            if self._triad_overlay is not None:
                self._triad_overlay.detach()
                self._triad_overlay = None
            if self.view is not None:
                if self._cb_move is not None:
                    try:
                        self.view.removeEventCallback("SoLocation2Event", self._cb_move)
                    except Exception:
                        pass
                    self._cb_move = None
                if self._cb_key is not None:
                    try:
                        self.view.removeEventCallback("SoKeyboardEvent", self._cb_key)
                    except Exception:
                        pass
                    self._cb_key = None
            if self.activeType == "Assembly" and self.assembly:
                self.assembly.clearUndo()
                self.assembly.ViewObject.MoveOnlyPreselected = False
                self.assembly.ViewObject.MoveInCommand = True
            Gui.Selection.removeSelectionGate()
            Gui.Selection.removeObserver(self)
            Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
            Gui.Selection.clearSelection()
            UtilsAssembly.setJointsPickableState(self.doc, True)
            if Gui.Control.activeDialog():
                Gui.Control.closeDialog()

    class QuickMatePopup(QtWidgets.QFrame):
        """Floating Quick Mate pill toolbar shown when 2 component entities are selected."""

        def __init__(self, parent=None):
            super().__init__(
                parent,
                QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint | QtCore.Qt.WindowStaysOnTopHint,
            )
            self.setObjectName("AssemblyQuickMatePopup")
            self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
            self.setStyleSheet(
                "QFrame#AssemblyQuickMatePopup {"
                "  background-color: palette(window);"
                "  border: 1px solid palette(mid);"
                "  border-radius: 6px;"
                "}"
                "QToolButton[defaultMate='true'] {"
                "  border: 1px solid #3b82f6;"
                "  background-color: rgba(59, 130, 246, 0.22);"
                "  border-radius: 4px;"
                "}"
            )
            self._layout = QtWidgets.QHBoxLayout(self)
            self._layout.setContentsMargins(6, 4, 6, 4)
            self._layout.setSpacing(3)
            self._assembly = None
            self._refs = None
            self._last_joint = None
            self._adjust_mode = False
            self._suppress_clear_hide = False

        def _clear_widgets(self):
            while self._layout.count():
                item = self._layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setObjectName("")
                    w.setParent(None)
                    w.deleteLater()

        def show_for_pair(self, assembly, refs):
            self._assembly = assembly
            self._refs = refs
            self._last_joint = None
            self._adjust_mode = False
            self._suppress_clear_hide = False

            self._clear_widgets()

            kind1 = classify_mate_entity(refs[0])
            kind2 = classify_mate_entity(refs[1])
            default_mode, compatible = infer_mate_modes(kind1, kind2)

            title = QtWidgets.QLabel(translate("Assembly", "Mate:"), self)
            title.setStyleSheet("font-weight: 600; padding-right: 2px;")
            self._layout.addWidget(title)

            for mode in compatible:
                btn = QtWidgets.QToolButton(self)
                btn.setObjectName(f"QuickMateBtn_{mode}")
                btn.setAutoRaise(True)
                btn.setIcon(Gui.getIcon(MATE_MODE_ICONS.get(mode, "Assembly_SmartMate")))
                btn.setIconSize(QtCore.QSize(20, 20))
                if mode == "Fastened":
                    btn.setToolTip(translate("Assembly", "Fastened — Lock All 6 DoFs (click to apply)"))
                else:
                    btn.setToolTip(
                        translate("Assembly", "%1 Mate (click to apply)").replace("%1", mode)
                    )
                if mode == default_mode:
                    btn.setProperty("defaultMate", True)
                btn.clicked.connect(lambda _c=False, m=mode: self._apply_quick_mate(m))
                self._layout.addWidget(btn)

            more_btn = QtWidgets.QToolButton(self)
            more_btn.setAutoRaise(True)
            more_btn.setText("...")
            more_btn.setToolTip(translate("Assembly", "Open Smart Mate options panel"))
            more_btn.clicked.connect(self._open_full_panel)
            self._layout.addWidget(more_btn)

            self.adjustSize()
            cursor_pos = QtGui.QCursor.pos()
            self.move(cursor_pos.x() + 18, cursor_pos.y() - self.height() - 16)
            self.show()

        def _show_post_mate_adjust_bar(self, mode, joint):
            self._last_joint = joint
            self._adjust_mode = True
            self._clear_widgets()

            badge = QtWidgets.QLabel(f"✓ {translate('Assembly', mode)}", self)
            badge.setStyleSheet("font-weight: 600; padding: 0 4px;")
            self._layout.addWidget(badge)

            flip_btn = QtWidgets.QToolButton(self)
            flip_btn.setObjectName("QuickMateFlipZButton")
            flip_btn.setAutoRaise(True)
            flip_btn.setText(translate("Assembly", "Flip Z"))
            flip_btn.setToolTip(translate("Assembly", "Flip mate Z-axis alignment"))
            flip_btn.clicked.connect(self._on_quick_flip_z)
            self._layout.addWidget(flip_btn)

            rot_btn = QtWidgets.QToolButton(self)
            rot_btn.setObjectName("QuickMateRotate90Button")
            rot_btn.setAutoRaise(True)
            rot_btn.setText(translate("Assembly", "Rotate 90°"))
            rot_btn.setToolTip(translate("Assembly", "Rotate mate +90° around Z-axis"))
            rot_btn.clicked.connect(self._on_quick_rotate_90)
            self._layout.addWidget(rot_btn)

            done_btn = QtWidgets.QToolButton(self)
            done_btn.setObjectName("QuickMateDoneButton")
            done_btn.setAutoRaise(True)
            done_btn.setText("✓")
            done_btn.setToolTip(translate("Assembly", "Done"))
            done_btn.clicked.connect(self.dismiss_adjust_bar)
            self._layout.addWidget(done_btn)

            self.adjustSize()
            self.show()

        def dismiss_adjust_bar(self):
            self._adjust_mode = False
            self._last_joint = None
            self._suppress_clear_hide = False
            self.hide()

        def _on_quick_flip_z(self):
            if self._last_joint is None or self._assembly is None:
                return
            gdoc = Gui.getDocument(self._assembly.Document.Name)
            if gdoc is not None:
                gdoc.openCommand("Flip Mate Z")
            try:
                flip_mate_z(self._last_joint, self._assembly)
                self._assembly.recompute(True)
                if gdoc is not None:
                    gdoc.commitCommand()
            except Exception as exc:
                if gdoc is not None:
                    gdoc.abortCommand()
                App.Console.PrintError(f"Flip Mate Z failed: {exc}\n")

        def _on_quick_rotate_90(self):
            if self._last_joint is None or self._assembly is None:
                return
            gdoc = Gui.getDocument(self._assembly.Document.Name)
            if gdoc is not None:
                gdoc.openCommand("Rotate Mate 90°")
            try:
                rotate_mate_90(self._last_joint, self._assembly, degrees=90.0)
                self._assembly.recompute(True)
                if gdoc is not None:
                    gdoc.commitCommand()
            except Exception as exc:
                if gdoc is not None:
                    gdoc.abortCommand()
                App.Console.PrintError(f"Rotate Mate 90° failed: {exc}\n")

        def _apply_quick_mate(self, mode):
            assembly = self._assembly
            refs = self._refs
            if assembly is None or not refs:
                self.hide()
                return
            if mode in ("Distance", "Angle"):
                self.hide()
                panel = TaskAssemblySmartMate(initial_refs=refs, initial_mode=mode)
                Gui.Control.showDialog(panel)
                return
            gdoc = Gui.getDocument(assembly.Document.Name)
            if gdoc is None:
                self.hide()
                return
            gdoc.openCommand(f"Quick Mate ({mode})")
            created_joint = None
            try:
                created_joint = create_smart_mate(assembly, refs[0], refs[1], mode=mode, solve=True)
                if assembly.Document is not None:
                    assembly.Document.recompute()
                assembly.solve()
                gdoc.commitCommand()
            except Exception as exc:
                gdoc.abortCommand()
                App.Console.PrintError(f"Quick Mate failed: {exc}\n")
                self.hide()
                Gui.Selection.clearSelection()
                return

            self._suppress_clear_hide = True
            Gui.Selection.clearSelection()
            if created_joint is not None:
                self._show_post_mate_adjust_bar(mode, created_joint)
            else:
                self.hide()

        def _open_full_panel(self):
            refs = self._refs
            self.dismiss_adjust_bar()
            panel = TaskAssemblySmartMate(initial_refs=refs)
            Gui.Control.showDialog(panel)

    class QuickMateSelectionObserver:
        """Shows QuickMatePopup whenever 2 distinct assembly components' faces/edges are Ctrl-selected."""

        def __init__(self):
            self.popup = QuickMatePopup(Gui.getMainWindow())

        def _refresh(self):
            try:
                if self.popup is None:
                    return
                if _active_smart_mate_task is not None or JointObject.activeTask is not None:
                    self.popup.dismiss_adjust_bar()
                    return
                if Gui.Control.activeDialog():
                    self.popup.dismiss_adjust_bar()
                    return
                assembly = UtilsAssembly.activeAssembly()
                if assembly is None:
                    self.popup.dismiss_adjust_bar()
                    return
                sel = Gui.Selection.getSelectionEx("*", 0)
                refs = _extract_two_component_refs(assembly, sel) if sel else None
                if refs:
                    self.popup.show_for_pair(assembly, refs)
                elif self.popup._adjust_mode and not sel:
                    return
                else:
                    self.popup.dismiss_adjust_bar()
            except RuntimeError:
                self.popup = None

        def addSelection(self, doc, obj, sub, pnt):
            QtCore.QTimer.singleShot(0, self._refresh)

        def removeSelection(self, doc, obj, sub):
            QtCore.QTimer.singleShot(0, self._refresh)

        def setSelection(self, doc):
            QtCore.QTimer.singleShot(0, self._refresh)

        def clearSelection(self, doc):
            if self.popup is None:
                return
            if self.popup._suppress_clear_hide:
                self.popup._suppress_clear_hide = False
                return
            self.popup.dismiss_adjust_bar()

    def install_quick_mate_observer():
        global _quick_mate_observer
        if _quick_mate_observer is None:
            _quick_mate_observer = QuickMateSelectionObserver()
            Gui.Selection.addObserver(_quick_mate_observer, Gui.Selection.ResolveMode.NoResolve)

    def remove_quick_mate_observer():
        global _quick_mate_observer
        if _quick_mate_observer is not None:
            _quick_mate_observer.popup.dismiss_adjust_bar()
            Gui.Selection.removeObserver(_quick_mate_observer)
            _quick_mate_observer.popup.deleteLater()
            _quick_mate_observer = None

    class CommandSmartMate:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_SmartMate",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_SmartMate", "Mate"),
                "Accel": "M",
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_SmartMate",
                    "<p>Creates smart mates between two faces, edges, or vertices with a live "
                    "hover Mate Connector triad.</p>"
                    "<p>Automatically infers Coincident, Concentric, Fastened (Lock All), "
                    "Tangent, Parallel, Perpendicular, Distance, or Angle mates with Flip Z, "
                    "Rotate 90°, Shift-to-lock face snapping, and continuous chaining.</p>",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return UtilsAssembly.assembly_has_at_least_n_parts(1) and (
                UtilsAssembly.isAssemblyCommandActive() or _active_smart_mate_task is not None
            )

        def Activated(self):
            if _active_smart_mate_task is not None:
                _active_smart_mate_task.reject()
            if JointObject.activeTask is not None:
                JointObject.activeTask.reject()
            panel = TaskAssemblySmartMate()
            Gui.Control.showDialog(panel)

    Gui.addCommand("Assembly_SmartMate", CommandSmartMate())

    class TaskAssemblyWidthMate:
        """Compact task panel for Width / Center Mate (2 outer faces + 1 or 2 inner faces)."""

        def __init__(self, initial_walls=None, initial_tabs=None):
            self.assembly = UtilsAssembly.activeAssembly()
            self.wall_refs = list(initial_walls or [])
            self.tab_refs = list(initial_tabs or [])
            self._selecting_slot = "wall" if len(self.wall_refs) < 2 else "tab"
            self.created_joint = None

            self.form = QtWidgets.QWidget()
            self.form.setObjectName("TaskAssemblyWidthMateWidget")
            self.form.setWindowTitle(translate("Assembly_WidthMate", "Width / Center Mate"))
            lay = QtWidgets.QVBoxLayout(self.form)
            lay.setContentsMargins(6, 6, 6, 6)
            lay.setSpacing(6)

            hint = QtWidgets.QLabel(
                translate(
                    "Assembly_WidthMate",
                    "Pick 2 parallel outer faces, then 1 or 2 inner tab faces to center the component.",
                )
            )
            hint.setWordWrap(True)
            lay.addWidget(hint)

            self._wall_group_btn = QtWidgets.QPushButton(
                translate("Assembly_WidthMate", "Outer Width Faces (0 / 2)")
            )
            self._wall_group_btn.setCheckable(True)
            self._wall_group_btn.clicked.connect(lambda: self._set_slot("wall"))
            lay.addWidget(self._wall_group_btn)

            self._wall_list = QtWidgets.QListWidget()
            self._wall_list.setObjectName("widthMateWallList")
            self._wall_list.setMaximumHeight(64)
            lay.addWidget(self._wall_list)

            self._tab_group_btn = QtWidgets.QPushButton(
                translate("Assembly_WidthMate", "Inner Tab Faces (0 / 2)")
            )
            self._tab_group_btn.setCheckable(True)
            self._tab_group_btn.clicked.connect(lambda: self._set_slot("tab"))
            lay.addWidget(self._tab_group_btn)

            self._tab_list = QtWidgets.QListWidget()
            self._tab_list.setObjectName("widthMateTabList")
            self._tab_list.setMaximumHeight(64)
            lay.addWidget(self._tab_list)

            self._summary_lbl = QtWidgets.QLabel("")
            self._summary_lbl.setObjectName("widthMateSummaryLabel")
            self._summary_lbl.setWordWrap(True)
            lay.addWidget(self._summary_lbl)

            clear_btn = QtWidgets.QPushButton(translate("Assembly_WidthMate", "Clear Selections"))
            clear_btn.clicked.connect(self._clear_all)
            lay.addWidget(clear_btn)

            self._refresh_ui()
            Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)

        def _set_slot(self, slot):
            self._selecting_slot = slot
            self._refresh_ui()

        def _clear_all(self):
            self.wall_refs.clear()
            self.tab_refs.clear()
            self._selecting_slot = "wall"
            Gui.Selection.clearSelection()
            self._refresh_ui()

        def _refresh_ui(self):
            self._wall_group_btn.setChecked(self._selecting_slot == "wall")
            self._tab_group_btn.setChecked(self._selecting_slot == "tab")
            self._wall_group_btn.setText(
                translate("Assembly_WidthMate", "Outer Width Faces ({} / 2)").format(
                    len(self.wall_refs)
                )
            )
            self._tab_group_btn.setText(
                translate("Assembly_WidthMate", "Inner Tab Faces ({} / 2)").format(
                    len(self.tab_refs)
                )
            )
            self._wall_list.clear()
            for r in self.wall_refs:
                self._wall_list.addItem(_friendly_ref_label(r))
            self._tab_list.clear()
            for r in self.tab_refs:
                self._tab_list.addItem(_friendly_ref_label(r))

            if len(self.wall_refs) == 2 and len(self.tab_refs) >= 1:
                try:
                    geom = compute_width_mate_geometry(
                        self.assembly,
                        self.wall_refs[0],
                        self.wall_refs[1],
                        self.tab_refs[0],
                        self.tab_refs[1] if len(self.tab_refs) >= 2 else None,
                    )
                    self._summary_lbl.setText(
                        translate(
                            "Assembly_WidthMate",
                            "Outer: {:.2f} mm  ·  Tab: {:.2f} mm  ·  Centered gap: {:.2f} mm",
                        ).format(geom["outer_width"], geom["tab_width"], geom["gap"])
                    )
                except Exception as exc:
                    self._summary_lbl.setText(str(exc))
            else:
                self._summary_lbl.setText(
                    translate("Assembly_WidthMate", "Select 2 outer faces and 1–2 inner faces.")
                )

        def addSelection(self, doc, obj, sub, pnt):
            if self.assembly is None or not sub:
                return
            sel_obj = App.getDocument(doc).getObject(obj) if App.getDocument(doc) else None
            if sel_obj is None:
                return
            moving_part, new_sub = UtilsAssembly.getComponentReference(self.assembly, sel_obj, sub)
            if moving_part is None:
                return
            ref = [moving_part, [new_sub, new_sub]]
            if self._selecting_slot == "wall":
                if len(self.wall_refs) < 2:
                    self.wall_refs.append(ref)
                if len(self.wall_refs) == 2:
                    self._selecting_slot = "tab"
            else:
                if len(self.tab_refs) < 2:
                    self.tab_refs.append(ref)
            self._refresh_ui()

        def accept(self):
            Gui.Selection.removeObserver(self)
            if self.assembly is None or len(self.wall_refs) < 2 or len(self.tab_refs) < 1:
                return True
            gdoc = Gui.getDocument(self.assembly.Document.Name)
            if gdoc is not None:
                gdoc.openCommand("Width / Center Mate")
            try:
                self.created_joint = create_width_mate(
                    self.assembly,
                    self.wall_refs[0],
                    self.wall_refs[1],
                    self.tab_refs[0],
                    self.tab_refs[1] if len(self.tab_refs) >= 2 else None,
                    solve=True,
                )
                self.assembly.Document.recompute()
                if gdoc is not None:
                    gdoc.commitCommand()
            except Exception as exc:
                if gdoc is not None:
                    gdoc.abortCommand()
                App.Console.PrintError(f"Width / Center Mate failed: {exc}\n")
            Gui.Selection.clearSelection()
            return True

        def reject(self):
            Gui.Selection.removeObserver(self)
            Gui.Selection.clearSelection()
            return True

    class CommandWidthMate:
        def GetResources(self):
            return {
                "Pixmap": "Assembly_CreateJointDistance",
                "MenuText": QT_TRANSLATE_NOOP("Assembly_WidthMate", "Width / Center"),
                "ToolTip": QT_TRANSLATE_NOOP(
                    "Assembly_WidthMate",
                    "Center a component symmetrically between two parallel planar faces "
                    "(select 2 outer faces + 1 or 2 inner faces).",
                ),
                "CmdType": "ForEdit",
            }

        def IsActive(self):
            return UtilsAssembly.isAssemblyCommandActive() and (
                UtilsAssembly.assembly_has_at_least_n_parts(2)
            )

        def Activated(self):
            assembly = UtilsAssembly.activeAssembly()
            if assembly is None:
                return

            by_part = []
            part_map = {}
            for sel in Gui.Selection.getSelectionEx("*", 0):
                for sub_name in sel.SubElementNames:
                    moving_part, new_sub = UtilsAssembly.getComponentReference(
                        assembly, sel.Object, sub_name
                    )
                    if moving_part is None:
                        continue
                    ref = [moving_part, [new_sub, new_sub]]
                    if moving_part not in part_map:
                        part_map[moving_part] = []
                        by_part.append(moving_part)
                    part_map[moving_part].append(ref)

            if len(by_part) == 2:
                refs_a = part_map[by_part[0]]
                refs_b = part_map[by_part[1]]
                walls, tabs = None, None
                if len(refs_a) == 2 and len(refs_b) in (1, 2):
                    walls, tabs = refs_a, refs_b
                elif len(refs_b) == 2 and len(refs_a) in (1, 2):
                    walls, tabs = refs_b, refs_a
                if walls and tabs:
                    gdoc = Gui.getDocument(assembly.Document.Name)
                    if gdoc is not None:
                        gdoc.openCommand("Width / Center Mate")
                    try:
                        create_width_mate(
                            assembly,
                            walls[0],
                            walls[1],
                            tabs[0],
                            tabs[1] if len(tabs) >= 2 else None,
                            solve=True,
                        )
                        assembly.Document.recompute()
                        if gdoc is not None:
                            gdoc.commitCommand()
                        Gui.Selection.clearSelection()
                        return
                    except Exception as exc:
                        if gdoc is not None:
                            gdoc.abortCommand()
                        App.Console.PrintError(f"Width / Center Mate failed: {exc}\n")

            initial_walls = part_map[by_part[0]][:2] if len(by_part) >= 1 else []
            initial_tabs = part_map[by_part[1]][:2] if len(by_part) >= 2 else []
            panel = TaskAssemblyWidthMate(initial_walls=initial_walls, initial_tabs=initial_tabs)
            Gui.Control.showDialog(panel)

    Gui.addCommand("Assembly_WidthMate", CommandWidthMate())
