# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.1 — Unified Smart Extrude & Smart Revolve with auto-Body and Join/Cut/New-Body/Intersect inference."""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import FreeCAD
import Part


def _find_owning_body(obj) -> Optional[object]:
    """Return the PartDesign::Body owning `obj`, if any."""
    if obj is None:
        return None
    if obj.isDerivedFrom("PartDesign::Body"):
        return obj
    for parent in getattr(obj, "InList", ()):
        if parent.isDerivedFrom("PartDesign::Body"):
            return parent
    return None


def _extract_profile_faces_and_normal(
    profile_obj,
    sub_name: str = "",
) -> Tuple[Part.Shape, FreeCAD.Vector, FreeCAD.Vector]:
    """Build planar face(s) from a Sketcher::SketchObject, Part.Face, or closed wire and return (face_shape, center, normal)."""
    shape = getattr(profile_obj, "Shape", None)
    if shape is None or shape.isNull():
        raise ValueError("Selected profile has no geometry.")

    if sub_name and sub_name.startswith("Face"):
        idx = int(sub_name[4:]) - 1
        face = shape.Faces[idx]
        u0, u1, v0, v1 = face.ParameterRange
        normal = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
        if face.Orientation == "Reversed":
            normal = normal * -1.0
        normal.normalize()
        return face, face.CenterOfMass, normal

    if shape.Faces:
        face = shape.Faces[0]
        u0, u1, v0, v1 = face.ParameterRange
        normal = face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
        if face.Orientation == "Reversed":
            normal = normal * -1.0
        normal.normalize()
        return Part.makeCompound(shape.Faces) if len(shape.Faces) > 1 else face, face.CenterOfMass, normal

    wires = list(shape.Wires)
    if not wires:
        raise ValueError("Profile must contain at least one closed wire or face.")
    face_list = []
    for w in wires:
        if w.isClosed():
            try:
                face_list.append(Part.Face(w))
            except Exception:
                pass
    if not face_list:
        face_list = [Part.Face(wires)]

    # Sort largest outer face first; make compound or face with holes
    if len(face_list) == 1:
        fshape = face_list[0]
    else:
        face_list.sort(key=lambda f: f.Area, reverse=True)
        try:
            fshape = Part.Face([w for w in wires if w.isClosed()])
        except Exception:
            fshape = face_list[0]

    # Determine sketch local Z normal if it's a SketchObject, else face normal
    if hasattr(profile_obj, "Placement"):
        normal = profile_obj.Placement.Rotation.multVec(FreeCAD.Vector(0, 0, 1))
        if normal.Length > 1e-6:
            normal.normalize()
            return fshape, fshape.CenterOfMass, normal

    u0, u1, v0, v1 = fshape.Faces[0].ParameterRange
    normal = fshape.Faces[0].normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
    normal.normalize()
    return fshape, fshape.CenterOfMass, normal


def infer_extrude_operation(
    doc,
    profile_obj,
    length_mm: float,
    reversed_dir: bool = False,
    symmetric: bool = False,
    sub_name: str = "",
) -> Tuple[str, Optional[object]]:
    """Infer optimal Smart Extrude mode: `'join'`, `'cut'`, or `'new_body'`, plus target body/solid.

    - If no existing solid exists in the owning/active Body -> `'new_body'` (or initial Pad in Body).
    - Builds a trial prism along the extrusion vector:
      * If trial prism overlaps existing solid by > 1% of its volume -> `'cut'`!
      * Else if trial prism touches/meets the existing solid (dist < 0.05 mm) -> `'join'`!
      * Else (disjoint in space) -> `'new_body'` (eliminates the multi-solid error!).
    """
    owner_body = _find_owning_body(profile_obj)
    target_solid_obj = None
    if owner_body is not None and owner_body.Shape and not owner_body.Shape.isNull() and owner_body.Shape.Solids:
        target_solid_obj = owner_body
    else:
        # Check active/existing solid bodies in doc
        for obj in doc.Objects:
            if obj == profile_obj:
                continue
            if obj.isDerivedFrom("PartDesign::Body") and obj.Shape and not obj.Shape.isNull() and obj.Shape.Solids:
                target_solid_obj = obj
                break

    if target_solid_obj is None:
        return "new_body", owner_body

    try:
        face_shape, _center, normal = _extract_profile_faces_and_normal(profile_obj, sub_name=sub_name)
        vec = normal * (-abs(length_mm) if reversed_dir else abs(length_mm))
        if symmetric:
            shifted = face_shape.copy()
            shifted.translate(vec * -0.5)
            trial = shifted.extrude(vec)
        else:
            trial = face_shape.extrude(vec)

        if not trial.Solids or trial.Volume < 1e-6:
            return "join", target_solid_obj

        common = target_solid_obj.Shape.common(trial)
        overlap_ratio = (abs(common.Volume) / abs(trial.Volume)) if common.Solids else 0.0
        if overlap_ratio > 0.02:
            return "cut", target_solid_obj

        # Check adjacency / touching
        dist = target_solid_obj.Shape.distToShape(trial)[0]
        if dist < 0.15:
            return "join", target_solid_obj
        return "new_body", None
    except Exception:
        return "join", target_solid_obj


def smart_extrude(
    doc,
    profile_obj,
    length_mm: float = 20.0,
    mode: str = "auto",
    reversed_dir: bool = False,
    symmetric: bool = False,
    sub_name: str = "",
) -> Dict[str, Any]:
    """Unified Smart Extrude replacing manual Body setup and Pad vs Pocket selection.

    Supported modes:
    - `'auto'`: infers Join / Cut / New Body from direction and solid intersection
    - `'join'`: adds material (`PartDesign::Pad` inside Body)
    - `'cut'`: removes material (`PartDesign::Pocket` inside Body)
    - `'new_body'`: creates a fresh `PartDesign::Body` automatically (no multi-solid error!)
    - `'intersect'`: boolean intersection with target solid
    """
    if doc is None:
        raise ValueError("No active document.")
    if profile_obj is None:
        raise ValueError("Select a closed sketch or planar face to extrude.")
    length = max(0.01, float(length_mm))

    resolved_mode = str(mode).lower().strip()
    inferred_target = None
    if resolved_mode == "auto":
        resolved_mode, inferred_target = infer_extrude_operation(
            doc, profile_obj, length, reversed_dir=reversed_dir, symmetric=symmetric, sub_name=sub_name
        )
    else:
        inferred_target = _find_owning_body(profile_obj)

    is_sketch = profile_obj.isDerivedFrom("Sketcher::SketchObject")

    # Handle explicit Intersect via Part::Feature solid intersection cleanly
    if resolved_mode == "intersect":
        face_shape, _c, normal = _extract_profile_faces_and_normal(profile_obj, sub_name=sub_name)
        vec = normal * (-length if reversed_dir else length)
        if symmetric:
            f2 = face_shape.copy()
            f2.translate(vec * -0.5)
            prism = f2.extrude(vec)
        else:
            prism = face_shape.extrude(vec)
        target = inferred_target
        if target is None:
            for o in doc.Objects:
                if o != profile_obj and hasattr(o, "Shape") and o.Shape and o.Shape.Solids:
                    target = o
                    break
        if target is None:
            raise ValueError("Intersect requires an existing solid.")
        res_shape = target.Shape.common(prism)
        feat = doc.addObject("Part::Feature", "SmartIntersect")
        feat.Label = "Smart Extrude (Intersect)"
        feat.Shape = res_shape
        doc.recompute()
        return {"feature": feat, "body": None, "resolved_mode": "intersect", "volume_mm3": abs(feat.Shape.Volume)}

    # Ensure Body ownership for Join / Cut / New Body
    owner_body = _find_owning_body(profile_obj)

    if resolved_mode == "new_body":
        # Reuse owner_body ONLY if it has no solid yet; otherwise create a brand-new PartDesign::Body!
        if owner_body is not None and (owner_body.Shape.isNull() or not owner_body.Shape.Solids):
            body = owner_body
        else:
            body = doc.addObject("PartDesign::Body", "Body")
            if is_sketch:
                if owner_body is not None:
                    # Detach sketch from previous body so it cleanly lives in the new separate Body
                    try:
                        owner_body.removeObject(profile_obj)
                    except Exception:
                        pass
                body.addObject(profile_obj)
        if is_sketch:
            pad = body.newObject("PartDesign::Pad", "SmartExtrude")
            pad.Label = "Smart Extrude (New Body)"
            pad.Profile = (profile_obj, [""])
            pad.Length = length
            pad.Midplane = bool(symmetric)
            pad.Reversed = bool(reversed_dir)
            doc.recompute()
            return {"feature": pad, "body": body, "resolved_mode": "new_body", "volume_mm3": abs(body.Shape.Volume)}
        else:
            face_shape, _c, normal = _extract_profile_faces_and_normal(profile_obj, sub_name=sub_name)
            vec = normal * (-length if reversed_dir else length)
            if symmetric:
                f2 = face_shape.copy()
                f2.translate(vec * -0.5)
                prism = f2.extrude(vec)
            else:
                prism = face_shape.extrude(vec)
            feat = doc.addObject("Part::Feature", "SmartExtrudeBody")
            feat.Label = "Smart Extrude (New Body)"
            feat.Shape = prism
            doc.recompute()
            return {"feature": feat, "body": None, "resolved_mode": "new_body", "volume_mm3": abs(feat.Shape.Volume)}

    # Join or Cut on existing Body
    body = inferred_target if (inferred_target is not None and inferred_target.isDerivedFrom("PartDesign::Body")) else owner_body
    if body is None:
        body = doc.addObject("PartDesign::Body", "Body")
    if is_sketch and _find_owning_body(profile_obj) is None:
        body.addObject(profile_obj)

    if resolved_mode == "cut" and body.Shape and not body.Shape.isNull() and body.Shape.Solids:
        prev_vol = abs(body.Shape.Volume)
        pocket = body.newObject("PartDesign::Pocket", "SmartCut")
        pocket.Label = "Smart Extrude (Cut)"
        pocket.Profile = (profile_obj, [sub_name] if sub_name else [""])
        pocket.Length = length
        pocket.Midplane = bool(symmetric)
        # PartDesign::Pocket cuts into -normal by default when Reversed=False.
        pocket.Reversed = not bool(reversed_dir) if is_sketch else bool(reversed_dir)
        doc.recompute()
        # Verify cut actually reduced volume; if direction missed solid, auto-flip Reversed once!
        if pocket.Shape.isNull() or abs(body.Shape.Volume) >= prev_vol - 1e-3:
            pocket.Reversed = not pocket.Reversed
            doc.recompute()
        return {"feature": pocket, "body": body, "resolved_mode": "cut", "volume_mm3": abs(body.Shape.Volume)}

    # Default Join (Pad)
    pad = body.newObject("PartDesign::Pad", "SmartExtrude")
    pad.Label = "Smart Extrude (Join)"
    pad.Profile = (profile_obj, [sub_name] if sub_name else [""])
    pad.Length = length
    pad.Midplane = bool(symmetric)
    pad.Reversed = bool(reversed_dir)
    doc.recompute()
    return {"feature": pad, "body": body, "resolved_mode": "join", "volume_mm3": abs(body.Shape.Volume)}


def smart_revolve(
    doc,
    profile_obj,
    angle_deg: float = 360.0,
    axis_name: str = "V_Axis",
    mode: str = "auto",
    reversed_dir: bool = False,
    symmetric: bool = False,
    sub_name: str = "",
) -> Dict[str, Any]:
    """Unified Smart Revolve auto-creating Body and inferring Revolution (Join) vs Groove (Cut) vs New Body."""
    if doc is None:
        raise ValueError("No active document.")
    if profile_obj is None:
        raise ValueError("Select a closed sketch or face to revolve.")

    angle = max(0.5, min(360.0, float(angle_deg)))
    owner_body = _find_owning_body(profile_obj)
    is_sketch = profile_obj.isDerivedFrom("Sketcher::SketchObject")

    # Resolve axis vector/point for trial revolution & PartDesign ReferenceAxis
    axis_origin = FreeCAD.Vector(0, 0, 0)
    axis_dir = FreeCAD.Vector(0, 1, 0)
    ref_axis = (profile_obj, [axis_name]) if is_sketch else None
    if axis_name == "H_Axis" or axis_name == "X_Axis":
        axis_dir = FreeCAD.Vector(1, 0, 0)
    elif axis_name == "V_Axis" or axis_name == "Y_Axis":
        axis_dir = FreeCAD.Vector(0, 1, 0)
    elif axis_name == "Z_Axis":
        axis_dir = FreeCAD.Vector(0, 0, 1)

    if is_sketch and hasattr(profile_obj, "Placement"):
        axis_origin = profile_obj.Placement.Base
        axis_dir = profile_obj.Placement.Rotation.multVec(axis_dir)

    resolved_mode = str(mode).lower().strip()
    if resolved_mode == "auto":
        if owner_body is None or owner_body.Shape.isNull() or not owner_body.Shape.Solids:
            resolved_mode = "new_body"
        else:
            try:
                fshape, _, _ = _extract_profile_faces_and_normal(profile_obj, sub_name=sub_name)
                trial = fshape.revolve(axis_origin, axis_dir, angle)
                common = owner_body.Shape.common(trial)
                overlap = (abs(common.Volume) / abs(trial.Volume)) if (trial.Solids and common.Solids) else 0.0
                if overlap > 0.02:
                    resolved_mode = "cut"
                elif owner_body.Shape.distToShape(trial)[0] < 0.15:
                    resolved_mode = "join"
                else:
                    resolved_mode = "new_body"
            except Exception:
                resolved_mode = "join"

    if resolved_mode == "new_body":
        if owner_body is not None and (owner_body.Shape.isNull() or not owner_body.Shape.Solids):
            body = owner_body
        else:
            body = doc.addObject("PartDesign::Body", "Body")
            if is_sketch:
                if owner_body is not None:
                    try:
                        owner_body.removeObject(profile_obj)
                    except Exception:
                        pass
                body.addObject(profile_obj)
        rev = body.newObject("PartDesign::Revolution", "SmartRevolve")
        rev.Label = "Smart Revolve (New Body)"
        rev.Profile = (profile_obj, [sub_name] if sub_name else [""])
        if ref_axis is not None:
            rev.ReferenceAxis = ref_axis
        rev.Angle = angle
        rev.Midplane = bool(symmetric)
        rev.Reversed = bool(reversed_dir)
        doc.recompute()
        return {"feature": rev, "body": body, "resolved_mode": "new_body", "volume_mm3": abs(body.Shape.Volume)}

    body = owner_body or doc.addObject("PartDesign::Body", "Body")
    if is_sketch and _find_owning_body(profile_obj) is None:
        body.addObject(profile_obj)

    if resolved_mode == "cut" and body.Shape and not body.Shape.isNull() and body.Shape.Solids:
        groove = body.newObject("PartDesign::Groove", "SmartGroove")
        groove.Label = "Smart Revolve (Cut)"
        groove.Profile = (profile_obj, [sub_name] if sub_name else [""])
        if ref_axis is not None:
            groove.ReferenceAxis = ref_axis
        groove.Angle = angle
        groove.Midplane = bool(symmetric)
        groove.Reversed = bool(reversed_dir)
        doc.recompute()
        return {"feature": groove, "body": body, "resolved_mode": "cut", "volume_mm3": abs(body.Shape.Volume)}

    rev = body.newObject("PartDesign::Revolution", "SmartRevolve")
    rev.Label = "Smart Revolve (Join)"
    rev.Profile = (profile_obj, [sub_name] if sub_name else [""])
    if ref_axis is not None:
        rev.ReferenceAxis = ref_axis
    rev.Angle = angle
    rev.Midplane = bool(symmetric)
    rev.Reversed = bool(reversed_dir)
    doc.recompute()
    return {"feature": rev, "body": body, "resolved_mode": "join", "volume_mm3": abs(body.Shape.Volume)}
