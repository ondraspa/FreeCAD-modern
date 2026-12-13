# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.6 — Integrated Sheet Metal Quick Tools (Base Flange, Edge Flange, K-Factor Unfold & 1:1 Layered DXF)."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Tuple

import FreeCAD
import Part


SHEET_METAL_PRESETS: Dict[str, Dict[str, float]] = {
    "Aluminum 5052-H32": {"k_factor": 0.38, "default_radius_mult": 1.0, "density": 2680.0},
    "Mild Steel (A36 / CR1008)": {"k_factor": 0.42, "default_radius_mult": 1.0, "density": 7850.0},
    "Stainless Steel 304": {"k_factor": 0.45, "default_radius_mult": 1.25, "density": 7900.0},
    "Copper C110": {"k_factor": 0.35, "default_radius_mult": 0.8, "density": 8960.0},
}


def compute_bend_allowance(angle_deg: float, inner_radius_mm: float, thickness_mm: float, k_factor: float) -> float:
    """Exact neutral-axis bend allowance: BA = theta_rad * (R_inner + K * t)."""
    return math.radians(abs(float(angle_deg))) * (float(inner_radius_mm) + float(k_factor) * float(thickness_mm))


def _ensure_prop(obj, ptype: str, name: str, group: str, val):
    if not hasattr(obj, name):
        obj.addProperty(ptype, name, group, "")
    setattr(obj, name, val)


def create_base_flange(
    doc,
    width_mm: float = 120.0,
    length_mm: float = 80.0,
    thickness_mm: float = 1.5,
    material: str = "Aluminum 5052-H32",
    bend_radius_mm: Optional[float] = None,
    name: str = "SheetMetalPart",
) -> Dict[str, Any]:
    """Create a parametric Sheet Metal Base Flange storing thickness, K-factor, and bend table."""
    if doc is None:
        raise ValueError("No active document.")
    w = max(5.0, float(width_mm))
    l = max(5.0, float(length_mm))
    t = max(0.2, float(thickness_mm))
    preset = SHEET_METAL_PRESETS.get(material, SHEET_METAL_PRESETS["Aluminum 5052-H32"])
    k_val = float(preset["k_factor"])
    r_val = float(bend_radius_mm) if bend_radius_mm is not None else round(t * preset["default_radius_mult"], 3)

    plate = Part.makeBox(w, l, t)
    obj = doc.addObject("Part::Feature", name)
    obj.Label = f"{name} ({t:g} mm {material.split()[0]})"
    obj.Shape = plate

    _ensure_prop(obj, "App::PropertyFloat", "SMWidthMm", "SheetMetal", w)
    _ensure_prop(obj, "App::PropertyFloat", "SMLengthMm", "SheetMetal", l)
    _ensure_prop(obj, "App::PropertyFloat", "SMThicknessMm", "SheetMetal", t)
    _ensure_prop(obj, "App::PropertyFloat", "SMBendRadiusMm", "SheetMetal", r_val)
    _ensure_prop(obj, "App::PropertyFloat", "SMKFactor", "SheetMetal", k_val)
    _ensure_prop(obj, "App::PropertyString", "SMMaterial", "SheetMetal", material)
    _ensure_prop(obj, "App::PropertyString", "SMBendsJSON", "SheetMetal", "[]")
    _ensure_prop(obj, "App::PropertyString", "ModernMaterialName", "Appearance", material)
    _ensure_prop(obj, "App::PropertyFloat", "ModernDensityKgM3", "Appearance", float(preset["density"]))
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = (0.76, 0.80, 0.84)
    doc.recompute()
    return {"object": obj, "k_factor": k_val, "bend_radius_mm": r_val}


def _build_bent_flange_solid(
    base_w: float,
    base_l: float,
    t: float,
    side: str,
    flange_len: float,
    bend_angle_deg: float,
    r_inner: float,
    relief_mm: float,
) -> Part.Shape:
    """Build exact 3D cylindrical bend arc + upturned straight flange wall on one side of the base plate."""
    r_out = r_inner + t
    ang_deg = max(10.0, min(170.0, float(bend_angle_deg)))
    ang_rad = math.radians(ang_deg)

    # Local 2D cross-section in (s, z) where s=0 is base edge, base sits in s<=0, z in [0, t]
    # Bend center is at (s=0, z=t + r_inner) for upward bend (+Z).
    # Arc sweeps angle phi from -pi/2 (bottom tangent at s=0) to -pi/2 + ang_rad!
    cx, cz = 0.0, t + r_inner

    # Build thick circular arc profile in local XZ plane then extrude along edge span
    p_in_start = FreeCAD.Vector(0.0, 0.0, t)
    p_out_start = FreeCAD.Vector(0.0, 0.0, 0.0)
    phi_mid = -0.5 * math.pi + 0.5 * ang_rad
    phi_end = -0.5 * math.pi + ang_rad

    p_in_mid = FreeCAD.Vector(cx + r_inner * math.cos(phi_mid), 0.0, cz + r_inner * math.sin(phi_mid))
    p_in_end = FreeCAD.Vector(cx + r_inner * math.cos(phi_end), 0.0, cz + r_inner * math.sin(phi_end))
    p_out_mid = FreeCAD.Vector(cx + r_out * math.cos(phi_mid), 0.0, cz + r_out * math.sin(phi_mid))
    p_out_end = FreeCAD.Vector(cx + r_out * math.cos(phi_end), 0.0, cz + r_out * math.sin(phi_end))

    # Straight leg direction tangent to end of bend
    leg_dir = FreeCAD.Vector(math.cos(ang_rad), 0.0, math.sin(ang_rad))
    leg_len = max(1.0, float(flange_len) - r_out)
    p_in_tip = p_in_end + leg_dir * leg_len
    p_out_tip = p_out_end + leg_dir * leg_len

    arc_in = Part.Arc(p_in_start, p_in_mid, p_in_end).toShape()
    arc_out = Part.Arc(p_out_end, p_out_mid, p_out_start).toShape()
    e_leg_in = Part.makeLine(p_in_end, p_in_tip)
    e_tip = Part.makeLine(p_in_tip, p_out_tip)
    e_leg_out = Part.makeLine(p_out_tip, p_out_end)
    e_base = Part.makeLine(p_out_start, p_in_start)

    wire = Part.Wire([arc_in, e_leg_in, e_tip, e_leg_out, arc_out, e_base])
    prof_face = Part.Face(wire)

    # Extrude profile along Y over edge span (with corner relief inset)
    s_key = side.lower()
    inset = max(0.0, float(relief_mm))
    if s_key in ("+x", "right"):
        span = max(2.0, base_l - 2.0 * inset)
        solid = prof_face.extrude(FreeCAD.Vector(0.0, span, 0.0))
        solid.translate(FreeCAD.Vector(base_w, inset, 0.0))
    elif s_key in ("-x", "left"):
        span = max(2.0, base_l - 2.0 * inset)
        solid = prof_face.extrude(FreeCAD.Vector(0.0, span, 0.0))
        solid.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 180.0)
        solid.translate(FreeCAD.Vector(0.0, base_l - inset, 0.0))
    elif s_key in ("+y", "back", "top"):
        span = max(2.0, base_w - 2.0 * inset)
        solid = prof_face.extrude(FreeCAD.Vector(0.0, span, 0.0))
        solid.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), 90.0)
        solid.translate(FreeCAD.Vector(base_w - inset, base_l, 0.0))
    elif s_key in ("-y", "front", "bottom"):
        span = max(2.0, base_w - 2.0 * inset)
        solid = prof_face.extrude(FreeCAD.Vector(0.0, span, 0.0))
        solid.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), -90.0)
        solid.translate(FreeCAD.Vector(inset, 0.0, 0.0))
    else:
        raise ValueError(f"Unknown flange side '{side}'. Use '+X', '-X', '+Y', or '-Y'.")

    return solid


def add_edge_flange(
    doc,
    sm_obj,
    side: str = "+X",
    flange_len_mm: float = 25.0,
    bend_angle_deg: float = 90.0,
    bend_radius_mm: Optional[float] = None,
    relief_mm: float = 1.0,
) -> Dict[str, Any]:
    """Add a bent Edge Flange with bend relief to a Sheet Metal part and record it in the bend table."""
    if sm_obj is None or not hasattr(sm_obj, "SMThicknessMm"):
        raise ValueError("Select a Sheet Metal base part first.")

    w = float(sm_obj.SMWidthMm)
    l = float(sm_obj.SMLengthMm)
    t = float(sm_obj.SMThicknessMm)
    r_in = float(bend_radius_mm) if bend_radius_mm is not None else float(sm_obj.SMBendRadiusMm)
    k_val = float(sm_obj.SMKFactor)

    flange_solid = _build_bent_flange_solid(w, l, t, side, flange_len_mm, bend_angle_deg, r_in, relief_mm)
    fused = sm_obj.Shape.fuse(flange_solid)
    try:
        fused = fused.removeSplitter()
    except Exception:
        pass
    sm_obj.Shape = fused

    bends = json.loads(str(getattr(sm_obj, "SMBendsJSON", "[]") or "[]"))
    ba = compute_bend_allowance(bend_angle_deg, r_in, t, k_val)
    leg_straight = max(1.0, float(flange_len_mm) - (r_in + t))
    bends.append(
        {
            "side": side.upper(),
            "flange_len_mm": float(flange_len_mm),
            "leg_straight_mm": round(leg_straight, 3),
            "bend_angle_deg": float(bend_angle_deg),
            "bend_radius_mm": float(r_in),
            "bend_allowance_mm": round(ba, 4),
            "relief_mm": float(relief_mm),
            "direction": "UP",
        }
    )
    sm_obj.SMBendsJSON = json.dumps(bends)
    doc.recompute()
    return {
        "object": sm_obj,
        "bend_count": len(bends),
        "bend_allowance_mm": round(ba, 4),
        "flat_extension_mm": round(ba + leg_straight, 4),
    }


def unfold_sheet_metal(
    doc,
    sm_obj,
    export_dxf_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Unfold a Sheet Metal part into an exact K-factor 1:1 Flat Pattern + BEND_UP/BEND_DOWN layered DXF."""
    if sm_obj is None or not hasattr(sm_obj, "SMThicknessMm"):
        raise ValueError("Select a Sheet Metal part to unfold.")

    w = float(sm_obj.SMWidthMm)
    l = float(sm_obj.SMLengthMm)
    t = float(sm_obj.SMThicknessMm)
    bends: List[Dict[str, Any]] = json.loads(str(getattr(sm_obj, "SMBendsJSON", "[]") or "[]"))

    # Build 2D flat pattern face by unioning base rectangle + unfolded flange extensions (BA + straight leg)
    base_face = Part.Face(
        Part.makePolygon(
            [
                FreeCAD.Vector(0, 0, 0),
                FreeCAD.Vector(w, 0, 0),
                FreeCAD.Vector(w, l, 0),
                FreeCAD.Vector(0, l, 0),
                FreeCAD.Vector(0, 0, 0),
            ]
        )
    )
    flat_shape: Part.Shape = base_face
    bend_lines: List[Dict[str, Any]] = []

    for b in bends:
        side = str(b["side"]).upper()
        ext = float(b["bend_allowance_mm"]) + float(b["leg_straight_mm"])
        ba = float(b["bend_allowance_mm"])
        ins = float(b.get("relief_mm", 0.0))
        direction = str(b.get("direction", "UP")).upper()

        if side in ("+X", "RIGHT"):
            pts = [
                FreeCAD.Vector(w, ins, 0),
                FreeCAD.Vector(w + ext, ins, 0),
                FreeCAD.Vector(w + ext, l - ins, 0),
                FreeCAD.Vector(w, l - ins, 0),
                FreeCAD.Vector(w, ins, 0),
            ]
            bx = w + 0.5 * ba
            bend_lines.append({"p0": (bx, ins), "p1": (bx, l - ins), "direction": direction, "angle": b["bend_angle_deg"]})
        elif side in ("-X", "LEFT"):
            pts = [
                FreeCAD.Vector(-ext, ins, 0),
                FreeCAD.Vector(0, ins, 0),
                FreeCAD.Vector(0, l - ins, 0),
                FreeCAD.Vector(-ext, l - ins, 0),
                FreeCAD.Vector(-ext, ins, 0),
            ]
            bx = -0.5 * ba
            bend_lines.append({"p0": (bx, ins), "p1": (bx, l - ins), "direction": direction, "angle": b["bend_angle_deg"]})
        elif side in ("+Y", "BACK", "TOP"):
            pts = [
                FreeCAD.Vector(ins, l, 0),
                FreeCAD.Vector(w - ins, l, 0),
                FreeCAD.Vector(w - ins, l + ext, 0),
                FreeCAD.Vector(ins, l + ext, 0),
                FreeCAD.Vector(ins, l, 0),
            ]
            by = l + 0.5 * ba
            bend_lines.append({"p0": (ins, by), "p1": (w - ins, by), "direction": direction, "angle": b["bend_angle_deg"]})
        elif side in ("-Y", "FRONT", "BOTTOM"):
            pts = [
                FreeCAD.Vector(ins, -ext, 0),
                FreeCAD.Vector(w - ins, -ext, 0),
                FreeCAD.Vector(w - ins, 0, 0),
                FreeCAD.Vector(ins, 0, 0),
                FreeCAD.Vector(ins, -ext, 0),
            ]
            by = -0.5 * ba
            bend_lines.append({"p0": (ins, by), "p1": (w - ins, by), "direction": direction, "angle": b["bend_angle_deg"]})
        else:
            continue

        flat_shape = flat_shape.fuse(Part.Face(Part.makePolygon(pts)))

    try:
        flat_shape = flat_shape.removeSplitter()
    except Exception:
        pass

    # Shift flat pattern clearly to the right of the 3D bent part so both are visible side-by-side
    flat_obj = doc.addObject("Part::Feature", f"{sm_obj.Name}_FlatPattern")
    flat_obj.Label = f"{sm_obj.Label} (Flat Pattern)"
    flat_obj.Shape = flat_shape
    flat_obj.Placement = FreeCAD.Placement(FreeCAD.Vector(w + 80.0, 0.0, 0.0), FreeCAD.Rotation())

    # Add visible bend centerlines object
    if bend_lines:
        b_edges = [
            Part.makeLine(FreeCAD.Vector(bl["p0"][0], bl["p0"][1], 0.1), FreeCAD.Vector(bl["p1"][0], bl["p1"][1], 0.1))
            for bl in bend_lines
        ]
        b_obj = doc.addObject("Part::Feature", f"{sm_obj.Name}_BendLines")
        b_obj.Label = f"{sm_obj.Label} (Bend Lines)"
        b_obj.Shape = Part.makeCompound(b_edges)
        b_obj.Placement = flat_obj.Placement
        if getattr(b_obj, "ViewObject", None) is not None:
            try:
                b_obj.ViewObject.LineColor = (0.95, 0.45, 0.15)
                b_obj.ViewObject.LineWidth = 2.0
            except Exception:
                pass

    # Persist Phase 17 format_2d_fab compatible SheetMetalBendLinesJson directly on the flat pattern!
    dxf_bends = [
        {
            "p0": [round(float(bl["p0"][0]), 4), round(float(bl["p0"][1]), 4)],
            "p1": [round(float(bl["p1"][0]), 4), round(float(bl["p1"][1]), 4)],
            "direction": "up" if str(bl["direction"]).upper() == "UP" else "down",
            "angle_deg": float(bl["angle"]),
        }
        for bl in bend_lines
    ]
    _ensure_prop(flat_obj, "App::PropertyString", "SheetMetalBendLinesJson", "SheetMetal", json.dumps(dxf_bends))

    doc.recompute()

    dxf_info = None
    if export_dxf_path:
        from interop_modern.format_2d_fab import export_clean_2d_dxf

        dxf_info = export_clean_2d_dxf(flat_obj, export_dxf_path)

    bb = flat_shape.BoundBox
    return {
        "flat_object": flat_obj,
        "flat_width_mm": round(bb.XLength, 3),
        "flat_height_mm": round(bb.YLength, 3),
        "bend_count": len(bend_lines),
        "bend_lines": bend_lines,
        "dxf": dxf_info,
    }
