# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.7 — Surface Decals: project PNG/SVG graphics onto planar or cylindrical CAD faces."""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

import FreeCAD
import Part


def _ensure_prop(obj, ptype: str, name: str, group: str, val):
    if not hasattr(obj, name):
        obj.addProperty(ptype, name, group, "")
    setattr(obj, name, val)


def _image_aspect_ratio(image_path: str) -> float:
    """Return image width/height aspect ratio (default 1.0 if unreadable)."""
    try:
        from PIL import Image

        with Image.open(image_path) as im:
            w, h = im.size
            if h > 0:
                return float(w) / float(h)
    except Exception:
        pass
    return 1.0


def _attach_coin3d_texture(decal_obj, image_path: str) -> bool:
    """Attach a Coin3D SoTexture2 node directly onto the decal patch in GUI mode."""
    if not getattr(FreeCAD, "GuiUp", False):
        return False
    vo = getattr(decal_obj, "ViewObject", None)
    if vo is None:
        return False
    try:
        from pivy import coin

        root = getattr(vo, "RootNode", None)
        if root is None:
            return False
        tex = coin.SoTexture2()
        tex.filename = os.path.abspath(image_path)
        tex.model = coin.SoTexture2.REPLACE
        root.insertChild(tex, 1)
        vo.ShapeColor = (1.0, 1.0, 1.0)
        vo.DisplayMode = "Shaded"
        return True
    except Exception:
        return False


def apply_surface_decal(
    doc,
    target_obj,
    face_name: str,
    image_path: str,
    width_mm: float = 0.0,
    height_mm: float = 0.0,
    offset_mm: float = 0.15,
) -> Dict[str, Any]:
    """Project a PNG/SVG decal patch onto a planar or cylindrical CAD face & persist `DecalImagePath`.

    - Persists `DecalImagePath`, `DecalFaceName`, `DecalWidthMm`, `DecalHeightMm` on `target_obj`
      so Phase 17 `GLB` & Phase 18 `Blender Bridge` export the decal texture automatically!
    - Creates a conformal decal patch (`<Target>_Decal`) offset by `offset_mm` above the face
      and attaches a Coin3D `SoTexture2` node in GUI mode for crisp viewport display!
    """
    if doc is None:
        raise ValueError("No active document.")
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a solid object with a planar or cylindrical face.")
    if not image_path or not os.path.isfile(image_path):
        raise FileNotFoundError(f"Decal image not found: {image_path}")
    if not face_name.startswith("Face"):
        raise ValueError("Select a Face (e.g. 'Face6') for decal placement.")

    face = target_obj.Shape.Faces[int(face_name[4:]) - 1]
    surf = face.Surface
    stype = type(surf).__name__
    aspect = _image_aspect_ratio(image_path)
    off = max(0.02, float(offset_mm))

    u0, u1, v0, v1 = face.ParameterRange
    u_mid, v_mid = 0.5 * (u0 + u1), 0.5 * (v0 + v1)

    if stype == "Plane":
        center = face.CenterOfMass
        normal = face.normalAt(u_mid, v_mid)
        if face.Orientation == "Reversed":
            normal = normal * -1.0
        normal.normalize()

        # Construct orthonormal tangent frame on the planar face
        ref = FreeCAD.Vector(1, 0, 0) if abs(normal.x) < 0.85 else FreeCAD.Vector(0, 1, 0)
        u_vec = ref - normal * ref.dot(normal)
        u_vec.normalize()
        v_vec = normal.cross(u_vec)
        v_vec.normalize()

        # Project face vertices to determine auto decal size (~60% of face span)
        us = [(v.Point - center).dot(u_vec) for v in face.Vertexes]
        vs = [(v.Point - center).dot(v_vec) for v in face.Vertexes]
        span_u = max(us) - min(us)
        span_v = max(vs) - min(vs)

        dw = float(width_mm) if float(width_mm) > 0.1 else 0.60 * min(span_u, span_v * aspect)
        dh = float(height_mm) if float(height_mm) > 0.1 else dw / max(aspect, 0.1)

        c_off = center + normal * off
        p0 = c_off - u_vec * (0.5 * dw) - v_vec * (0.5 * dh)
        p1 = c_off + u_vec * (0.5 * dw) - v_vec * (0.5 * dh)
        p2 = c_off + u_vec * (0.5 * dw) + v_vec * (0.5 * dh)
        p3 = c_off - u_vec * (0.5 * dw) + v_vec * (0.5 * dh)
        patch = Part.Face(Part.makePolygon([p0, p1, p2, p3, p0]))
        mapping = "planar"

    elif stype == "Cylinder":
        r = float(surf.Radius) + off
        axis_pt = surf.Center
        axis_dir = surf.Axis
        axis_dir.normalize()
        v_projs = [(v.Point - axis_pt).dot(axis_dir) for v in face.Vertexes]
        z_min, z_max = min(v_projs), max(v_projs)
        cyl_h = max(1.0, z_max - z_min)

        dw = float(width_mm) if float(width_mm) > 0.1 else min(0.5 * math.pi * r, 0.65 * cyl_h * aspect)
        dh = float(height_mm) if float(height_mm) > 0.1 else min(0.75 * cyl_h, dw / max(aspect, 0.1))

        # Wrap cylindrical patch smoothly over angle theta = dw / r
        theta_span = min(1.5 * math.pi, dw / max(r, 0.5))
        theta_mid = u_mid
        z_mid = 0.5 * (z_min + z_max)

        # Build cylindrical BSpline patch cleanly wrapped at radius (R + offset)
        ref = FreeCAD.Vector(1, 0, 0) if abs(axis_dir.x) < 0.85 else FreeCAD.Vector(0, 1, 0)
        ex = ref - axis_dir * ref.dot(axis_dir)
        ex.normalize()
        ey = axis_dir.cross(ex)
        ey.normalize()

        grid = []
        for iz in range(3):
            z_cur = (z_mid - 0.5 * dh) + iz * (0.5 * dh)
            row = []
            for it in range(5):
                ang = (theta_mid - 0.5 * theta_span) + it * (theta_span / 4.0)
                pt = axis_pt + axis_dir * z_cur + (ex * math.cos(ang) + ey * math.sin(ang)) * r
                row.append(pt)
            grid.append(row)
        bs = Part.BSplineSurface()
        bs.interpolate(grid)
        patch = bs.toShape()
        mapping = "cylindrical"
    else:
        raise ValueError(f"Surface Decal supports planar and cylindrical faces (got {stype}).")

    # Persist decal metadata on the target object (automatically exported by Phase 17 GLB & Phase 18 Blender Bridge!)
    abs_img = os.path.abspath(image_path)
    _ensure_prop(target_obj, "App::PropertyString", "DecalImagePath", "Appearance", abs_img)
    _ensure_prop(target_obj, "App::PropertyString", "DecalFaceName", "Appearance", face_name)
    _ensure_prop(target_obj, "App::PropertyFloat", "DecalWidthMm", "Appearance", round(dw, 2))
    _ensure_prop(target_obj, "App::PropertyFloat", "DecalHeightMm", "Appearance", round(dh, 2))

    decal_obj = doc.addObject("Part::Feature", f"{target_obj.Name}_Decal")
    decal_obj.Label = f"Decal ({os.path.basename(abs_img)})"
    decal_obj.Shape = patch
    _ensure_prop(decal_obj, "App::PropertyString", "DecalImagePath", "Appearance", abs_img)
    doc.recompute()

    textured_gui = _attach_coin3d_texture(decal_obj, abs_img)
    return {
        "decal_object": decal_obj,
        "mapping": mapping,
        "width_mm": round(dw, 2),
        "height_mm": round(dh, 2),
        "image_path": abs_img,
        "coin3d_textured": textured_gui,
    }
