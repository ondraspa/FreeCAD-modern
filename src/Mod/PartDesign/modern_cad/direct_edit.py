# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.2 — Direct Editing for imported STEP & neutral solids (Delete Face & Heal, Offset Face, Split Body)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import FreeCAD
import Part


def _resolve_faces(shape: Part.Shape, face_names: Sequence[str]) -> List[Part.Face]:
    faces: List[Part.Face] = []
    for name in face_names:
        if name.startswith("Face"):
            idx = int(name[4:]) - 1
            if 0 <= idx < len(shape.Faces):
                faces.append(shape.Faces[idx])
    return faces


def direct_delete_face_heal(
    doc,
    target_obj,
    face_names: Sequence[str],
    in_place: bool = False,
) -> Dict[str, Any]:
    """Remove selected faces (holes, fillets, bosses, pockets) via OCCT `BRepAlgoAPI_Defeaturing` and heal adjacent surfaces."""
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a valid solid object.")
    src_shape = target_obj.Shape
    faces = _resolve_faces(src_shape, face_names)
    if not faces:
        raise ValueError("Select at least one face (e.g. hole wall, fillet, or boss) to delete and heal.")

    healed = src_shape.defeaturing(faces)
    if healed is None or healed.isNull():
        raise RuntimeError("OCCT defeaturing could not heal the selected face(s).")
    try:
        healed = healed.removeSplitter()
    except Exception:
        pass

    if in_place:
        target_obj.Shape = healed
        out_obj = target_obj
    else:
        out_obj = doc.addObject("Part::Feature", f"{target_obj.Name}_Healed")
        out_obj.Label = f"{target_obj.Label} (Delete Face)"
        out_obj.Shape = healed
        if getattr(target_obj, "ViewObject", None) is not None:
            target_obj.ViewObject.Visibility = False
    doc.recompute()
    return {
        "object": out_obj,
        "faces_before": len(src_shape.Faces),
        "faces_after": len(out_obj.Shape.Faces),
        "volume_before": abs(src_shape.Volume),
        "volume_after": abs(out_obj.Shape.Volume),
    }


def direct_offset_face(
    doc,
    target_obj,
    face_names: Sequence[str],
    delta_mm: float,
    in_place: bool = False,
) -> Dict[str, Any]:
    """Push/pull planar faces along outward normal OR resize cylindrical hole/boss radii directly on neutral CAD solids."""
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a valid solid object.")
    delta = float(delta_mm)
    if abs(delta) < 1e-5:
        raise ValueError("Offset delta must be non-zero.")

    cur_shape = target_obj.Shape.copy()
    faces = _resolve_faces(cur_shape, face_names)
    if not faces:
        raise ValueError("Select at least one planar or cylindrical face to offset.")

    modified_kinds: List[str] = []
    bb_diag = max(10.0, cur_shape.BoundBox.DiagonalLength)

    for face in faces:
        surf = face.Surface
        stype = type(surf).__name__

        if stype == "Cylinder":
            # Orientation-independent hole vs boss detection using solid.isInside()!
            axis_pt = surf.Center
            axis_dir = surf.Axis
            axis_dir.normalize()
            r_old = float(surf.Radius)
            u0, u1, v0, v1 = face.ParameterRange
            p_mid = face.valueAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
            radial_out = p_mid - (axis_pt + axis_dir * ((p_mid - axis_pt).dot(axis_dir)))
            if radial_out.Length > 1e-8:
                radial_out.normalize()
            eps = min(0.05, max(0.005, 0.05 * r_old))
            is_hole = bool(cur_shape.isInside(p_mid + radial_out * eps, 1e-5, False))

            # Compute axial span along cylinder axis from face vertices
            v_projs = [(v.Point - axis_pt).dot(axis_dir) for v in face.Vertexes]
            t_min, t_max = min(v_projs), max(v_projs)
            span = max(0.5, t_max - t_min)

            if is_hole:
                # Positive delta_mm enlarges hole radius (cuts more), negative shrinks hole radius (fills back)!
                r_new = r_old + delta
                if r_new <= 0.1:
                    raise ValueError(f"New hole radius {r_new:.2f} mm must be positive.")
                if delta > 0:
                    cyl = Part.makeCylinder(
                        r_new,
                        span + 2.0,
                        axis_pt + axis_dir * (t_min - 1.0),
                        axis_dir,
                    )
                    cur_shape = cur_shape.cut(cyl)
                else:
                    outer_r = r_old + 0.02
                    sleeve = Part.makeCylinder(outer_r, span, axis_pt + axis_dir * t_min, axis_dir).cut(
                        Part.makeCylinder(r_new, span + 2.0, axis_pt + axis_dir * (t_min - 1.0), axis_dir)
                    )
                    cur_shape = cur_shape.fuse(sleeve)
                modified_kinds.append(f"hole_cylinder(r:{r_old:.2f}->{r_new:.2f})")
            else:
                # External boss cylinder
                r_new = r_old + delta
                if r_new <= 0.1:
                    raise ValueError(f"New boss radius {r_new:.2f} mm must be positive.")
                if delta > 0:
                    cyl = Part.makeCylinder(r_new, span, axis_pt + axis_dir * t_min, axis_dir)
                    cur_shape = cur_shape.fuse(cyl)
                else:
                    ring = Part.makeCylinder(
                        r_old + 0.5, span + 0.2, axis_pt + axis_dir * (t_min - 0.1), axis_dir
                    ).cut(
                        Part.makeCylinder(
                            r_new, span + 1.0, axis_pt + axis_dir * (t_min - 0.5), axis_dir
                        )
                    )
                    cur_shape = cur_shape.cut(ring)
                modified_kinds.append(f"boss_cylinder(r:{r_old:.2f}->{r_new:.2f})")

        elif stype == "Plane":
            u0, u1, v0, v1 = face.ParameterRange
            p_mid = face.CenterOfMass
            normal = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
            normal.normalize()
            # Ensure `normal` points strictly OUTWARD from solid via isInside()!
            if cur_shape.isInside(p_mid + normal * 0.05, 1e-5, False):
                normal = normal * -1.0
            if delta > 0:
                slab = face.extrude(normal * delta)
                cur_shape = cur_shape.fuse(slab)
            else:
                cut_face = face.copy()
                cut_face.translate(normal * 0.05)
                slab = cut_face.extrude(normal * (delta - 0.05))
                cur_shape = cur_shape.cut(slab)
            modified_kinds.append(f"plane({delta:+.2f}mm)")
        else:
            # General surface offset fallback via thicken / extrude along average normal
            u0, u1, v0, v1 = face.ParameterRange
            normal = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
            if face.Orientation == "Reversed":
                normal = normal * -1.0
            normal.normalize()
            slab = face.extrude(normal * delta)
            cur_shape = cur_shape.fuse(slab) if delta > 0 else cur_shape.cut(slab)
            modified_kinds.append(f"{stype}({delta:+.2f}mm)")

    try:
        cur_shape = cur_shape.removeSplitter()
    except Exception:
        pass

    if in_place:
        target_obj.Shape = cur_shape
        out_obj = target_obj
    else:
        out_obj = doc.addObject("Part::Feature", f"{target_obj.Name}_Offset")
        out_obj.Label = f"{target_obj.Label} (Offset {delta:+.1f} mm)"
        out_obj.Shape = cur_shape
        if getattr(target_obj, "ViewObject", None) is not None:
            target_obj.ViewObject.Visibility = False
    doc.recompute()
    return {
        "object": out_obj,
        "modified": modified_kinds,
        "volume_before": abs(target_obj.Shape.Volume) if not in_place else 0.0,
        "volume_after": abs(out_obj.Shape.Volume),
    }


def direct_split_body(
    doc,
    target_obj,
    plane_origin: Tuple[float, float, float] | FreeCAD.Vector,
    plane_normal: Tuple[float, float, float] | FreeCAD.Vector,
    keep_both: bool = True,
) -> Dict[str, Any]:
    """Cleanly slice a solid into two independent Part::Feature bodies across a plane."""
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a solid body to split.")

    src = target_obj.Shape
    orig = FreeCAD.Vector(plane_origin[0], plane_origin[1], plane_origin[2])
    nrm = FreeCAD.Vector(plane_normal[0], plane_normal[1], plane_normal[2])
    if nrm.Length < 1e-8:
        raise ValueError("Split plane normal cannot be zero.")
    nrm.normalize()

    # Build a giant half-space box aligned to (orig, nrm) covering the solid bounding box
    bb = src.BoundBox
    sz = max(50.0, bb.DiagonalLength * 3.0)
    ref = FreeCAD.Vector(0, 0, 1) if abs(nrm.z) < 0.9 else FreeCAD.Vector(1, 0, 0)
    u_ax = ref.cross(nrm)
    u_ax.normalize()
    v_ax = nrm.cross(u_ax)
    v_ax.normalize()

    p0 = orig - u_ax * sz - v_ax * sz
    p1 = orig + u_ax * sz - v_ax * sz
    p2 = orig + u_ax * sz + v_ax * sz
    p3 = orig - u_ax * sz + v_ax * sz
    split_face = Part.Face(Part.makePolygon([p0, p1, p2, p3, p0]))
    half_pos = split_face.extrude(nrm * sz)

    side_pos = src.common(half_pos)
    side_neg = src.cut(half_pos)

    created = []
    if side_pos.Solids and abs(side_pos.Volume) > 1e-4:
        obj_a = doc.addObject("Part::Feature", f"{target_obj.Name}_SideA")
        obj_a.Label = f"{target_obj.Label} (Side +)"
        obj_a.Shape = side_pos
        created.append(obj_a)
    if keep_both and side_neg.Solids and abs(side_neg.Volume) > 1e-4:
        obj_b = doc.addObject("Part::Feature", f"{target_obj.Name}_SideB")
        obj_b.Label = f"{target_obj.Label} (Side -)"
        obj_b.Shape = side_neg
        created.append(obj_b)

    if not created:
        raise ValueError("Split plane did not intersect the target solid.")

    if getattr(target_obj, "ViewObject", None) is not None:
        target_obj.ViewObject.Visibility = False
    doc.recompute()
    return {
        "bodies": created,
        "count": len(created),
        "volumes_mm3": [round(abs(o.Shape.Volume), 2) for o in created],
    }
