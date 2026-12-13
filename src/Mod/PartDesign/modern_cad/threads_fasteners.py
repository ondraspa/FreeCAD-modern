# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.4 — Cosmetic & Physical 3D-Print Threads + Built-In ISO/DIN/ANSI Fastener & Bearing Library."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import FreeCAD
import Part


# Standard Metric ISO Coarse + Unified Coarse dimensions (all in mm)
# (major_d, pitch, tap_drill, shcs_head_d, shcs_head_h, hex_af, hex_head_h, nut_h, washer_od, washer_t)
THREAD_SPECS: Dict[str, Dict[str, float]] = {
    "M3": {"major": 3.0, "pitch": 0.5, "tap_drill": 2.5, "shcs_d": 5.5, "shcs_h": 3.0, "hex_af": 5.5, "hex_h": 2.0, "nut_h": 2.4, "washer_od": 7.0, "washer_t": 0.5},
    "M4": {"major": 4.0, "pitch": 0.7, "tap_drill": 3.3, "shcs_d": 7.0, "shcs_h": 4.0, "hex_af": 7.0, "hex_h": 2.8, "nut_h": 3.2, "washer_od": 9.0, "washer_t": 0.8},
    "M5": {"major": 5.0, "pitch": 0.8, "tap_drill": 4.2, "shcs_d": 8.5, "shcs_h": 5.0, "hex_af": 8.0, "hex_h": 3.5, "nut_h": 4.7, "washer_od": 10.0, "washer_t": 1.0},
    "M6": {"major": 6.0, "pitch": 1.0, "tap_drill": 5.0, "shcs_d": 10.0, "shcs_h": 6.0, "hex_af": 10.0, "hex_h": 4.0, "nut_h": 5.2, "washer_od": 12.0, "washer_t": 1.6},
    "M8": {"major": 8.0, "pitch": 1.25, "tap_drill": 6.8, "shcs_d": 13.0, "shcs_h": 8.0, "hex_af": 13.0, "hex_h": 5.3, "nut_h": 6.8, "washer_od": 16.0, "washer_t": 1.6},
    "M10": {"major": 10.0, "pitch": 1.5, "tap_drill": 8.5, "shcs_d": 16.0, "shcs_h": 10.0, "hex_af": 16.0, "hex_h": 6.4, "nut_h": 8.4, "washer_od": 20.0, "washer_t": 2.0},
    "M12": {"major": 12.0, "pitch": 1.75, "tap_drill": 10.2, "shcs_d": 18.0, "shcs_h": 12.0, "hex_af": 18.0, "hex_h": 7.5, "nut_h": 10.8, "washer_od": 24.0, "washer_t": 2.5},
    "M16": {"major": 16.0, "pitch": 2.0, "tap_drill": 14.0, "shcs_d": 24.0, "shcs_h": 16.0, "hex_af": 24.0, "hex_h": 10.0, "nut_h": 14.8, "washer_od": 30.0, "washer_t": 3.0},
    "M20": {"major": 20.0, "pitch": 2.5, "tap_drill": 17.5, "shcs_d": 30.0, "shcs_h": 20.0, "hex_af": 30.0, "hex_h": 12.5, "nut_h": 18.0, "washer_od": 37.0, "washer_t": 3.0},
    "M24": {"major": 24.0, "pitch": 3.0, "tap_drill": 21.0, "shcs_d": 36.0, "shcs_h": 24.0, "hex_af": 36.0, "hex_h": 15.0, "nut_h": 21.5, "washer_od": 44.0, "washer_t": 4.0},
    "1/4-20 UNC": {"major": 6.35, "pitch": 1.27, "tap_drill": 5.1, "shcs_d": 9.52, "shcs_h": 6.35, "hex_af": 11.1, "hex_h": 4.1, "nut_h": 5.5, "washer_od": 14.3, "washer_t": 1.6},
    "3/8-16 UNC": {"major": 9.525, "pitch": 1.5875, "tap_drill": 7.94, "shcs_d": 14.28, "shcs_h": 9.52, "hex_af": 14.3, "hex_h": 6.1, "nut_h": 8.3, "washer_od": 20.6, "washer_t": 2.0},
}

BEARING_SPECS: Dict[str, Tuple[float, float, float]] = {
    "608": (8.0, 22.0, 7.0),
    "6000": (10.0, 26.0, 8.0),
    "6001": (12.0, 28.0, 8.0),
    "6202": (15.0, 35.0, 11.0),
    "6204": (20.0, 47.0, 14.0),
}


def detect_spec_from_diameter(diameter_mm: float, internal: Optional[bool] = None) -> str:
    """Auto-match a hole (tap drill) or shaft (major Ø) diameter in mm to the closest ISO metric thread spec."""
    d = float(diameter_mm)
    best_spec = "M6"
    best_err = 1e9
    for spec, data in THREAD_SPECS.items():
        if not spec.startswith("M"):
            continue
        if internal is True:
            err = abs(d - data["tap_drill"])
        elif internal is False:
            err = abs(d - data["major"])
        else:
            err = min(abs(d - data["tap_drill"]), abs(d - data["major"]) + 1e-6)
        if err < best_err:
            best_err = err
            best_spec = spec
    return best_spec


def _ensure_prop(obj, prop_type: str, name: str, group: str, val):
    if not hasattr(obj, name):
        obj.addProperty(prop_type, name, group, "")
    setattr(obj, name, val)


def _build_physical_helix_cutter(
    axis_pt: FreeCAD.Vector,
    axis_dir: FreeCAD.Vector,
    major_d: float,
    pitch: float,
    length: float,
    internal: bool,
    clearance_mm: float = 0.15,
) -> Part.Shape:
    """Generate a genuine 60-degree ISO V-thread helical solid for 3D printing."""
    h_tri = 0.8660254 * pitch
    r_major = 0.5 * major_d + (clearance_mm if internal else -clearance_mm)
    r_minor = max(0.3, r_major - 0.62 * h_tri)

    helix = Part.makeHelix(pitch, max(pitch * 1.2, length), r_minor, 0.0, False)
    if internal:
        p0 = FreeCAD.Vector(r_minor - 0.15, 0.0, -0.44 * pitch)
        p1 = FreeCAD.Vector(r_major, 0.0, 0.0)
        p2 = FreeCAD.Vector(r_minor - 0.15, 0.0, 0.44 * pitch)
    else:
        p0 = FreeCAD.Vector(r_major + 0.2, 0.0, -0.44 * pitch)
        p1 = FreeCAD.Vector(r_minor, 0.0, 0.0)
        p2 = FreeCAD.Vector(r_major + 0.2, 0.0, 0.44 * pitch)

    profile = Part.makePolygon([p0, p1, p2, p0])
    thread_groove = Part.Wire([helix]).makePipeShell([profile], True, True)

    z_vec = FreeCAD.Vector(0, 0, 1)
    ad = FreeCAD.Vector(axis_dir)
    ad.normalize()
    rot = FreeCAD.Rotation(z_vec, ad)
    pl = FreeCAD.Placement(axis_pt, rot)
    thread_groove.Placement = pl
    return thread_groove


def apply_cosmetic_thread(
    doc,
    target_obj,
    face_name: str,
    thread_spec: str = "auto",
    thread_class: str = "6H",
    depth_mm: float = 0.0,
    physical_3d_print: bool = False,
) -> Dict[str, Any]:
    """Apply a lightweight Cosmetic Thread (driving Drawing Hole Callouts) or 1-click Physical Helical Thread.

    Sets `Threaded`, `ThreadSize`, `ThreadClass`, `Diameter`, `DepthType`, `Depth`, and `CosmeticThreadCallout`
    on `target_obj` so Phase 10 Drawing `Hole / Thread Callout` reads it automatically!
    """
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a solid with a cylindrical hole or shaft face.")
    if not face_name.startswith("Face"):
        raise ValueError("Select a cylindrical Face (e.g. 'Face5').")
    face = target_obj.Shape.Faces[int(face_name[4:]) - 1]
    surf = face.Surface
    if type(surf).__name__ != "Cylinder":
        raise ValueError("Selected face must be cylindrical.")

    r_cyl = float(surf.Radius)
    axis_pt = surf.Center
    axis_dir = surf.Axis
    axis_dir.normalize()

    u0, u1, v0, v1 = face.ParameterRange
    p_mid = face.valueAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))
    radial = p_mid - (axis_pt + axis_dir * ((p_mid - axis_pt).dot(axis_dir)))
    if radial.Length > 1e-8:
        radial.normalize()
    eps = min(0.05, max(0.005, 0.05 * r_cyl))
    is_internal = bool(target_obj.Shape.isInside(p_mid + radial * eps, 1e-5, False))

    v_projs = [(v.Point - axis_pt).dot(axis_dir) for v in face.Vertexes]
    t_min, t_max = min(v_projs), max(v_projs)
    face_len = max(1.0, t_max - t_min)

    spec_key = detect_spec_from_diameter(2.0 * r_cyl, internal=is_internal) if thread_spec == "auto" else thread_spec
    if spec_key not in THREAD_SPECS:
        spec_key = "M6"
    spec = THREAD_SPECS[spec_key]
    eff_depth = float(depth_mm) if float(depth_mm) > 0.1 else face_len
    is_thru = float(depth_mm) <= 0.1 or eff_depth >= face_len - 0.1

    pitch_str = f"x{spec['pitch']:g}" if spec_key.startswith("M") else ""
    t_size = f"{spec_key}{pitch_str}"
    callout = f"{t_size} {thread_class} {'THRU' if is_thru else f'DEPTH {eff_depth:.1f} mm'}"

    # Persist Drawing Hole Callout compatible properties right onto the part!
    _ensure_prop(target_obj, "App::PropertyBool", "Threaded", "Thread", True)
    _ensure_prop(target_obj, "App::PropertyString", "ThreadSize", "Thread", t_size)
    _ensure_prop(target_obj, "App::PropertyString", "ThreadClass", "Thread", str(thread_class))
    _ensure_prop(target_obj, "App::PropertyFloat", "Diameter", "Thread", float(spec["major"]))
    _ensure_prop(target_obj, "App::PropertyString", "DepthType", "Thread", "ThroughAll" if is_thru else "Dimension")
    _ensure_prop(target_obj, "App::PropertyFloat", "Depth", "Thread", eff_depth)
    _ensure_prop(target_obj, "App::PropertyString", "CosmeticThreadFace", "Thread", face_name)
    _ensure_prop(target_obj, "App::PropertyString", "CosmeticThreadCallout", "Thread", callout)

    created_obj = None
    if physical_3d_print:
        start_pt = axis_pt + axis_dir * t_min
        groove = _build_physical_helix_cutter(
            start_pt,
            axis_dir,
            spec["major"],
            spec["pitch"],
            min(eff_depth, face_len),
            internal=is_internal,
        )
        threaded_shape = target_obj.Shape.cut(groove)
        out_obj = doc.addObject("Part::Feature", f"{target_obj.Name}_Threaded")
        out_obj.Label = f"{target_obj.Label} ({t_size} Physical Thread)"
        out_obj.Shape = threaded_shape
        _ensure_prop(out_obj, "App::PropertyString", "CosmeticThreadCallout", "Thread", callout)
        if getattr(target_obj, "ViewObject", None) is not None:
            target_obj.ViewObject.Visibility = False
        created_obj = out_obj
    else:
        # Lightweight cosmetic thread rings (dashed major/minor diameter visual indicator — zero boolean cost!)
        r_ring = 0.5 * spec["major"] if is_internal else 0.5 * spec["tap_drill"]
        n_rings = max(3, min(14, int(round(eff_depth / max(spec["pitch"], 0.5)))))
        rings = []
        for k in range(n_rings):
            t_pos = t_min + (k + 0.5) * (eff_depth / n_rings)
            rings.append(Part.makeCircle(r_ring, axis_pt + axis_dir * t_pos, axis_dir))
        overlay = doc.addObject("Part::Feature", f"CosmeticThread_{spec_key}")
        overlay.Label = f"Cosmetic Thread ({callout})"
        overlay.Shape = Part.makeCompound(rings)
        if getattr(overlay, "ViewObject", None) is not None:
            try:
                overlay.ViewObject.LineColor = (0.15, 0.80, 0.95)
                overlay.ViewObject.LineWidth = 1.5
            except Exception:
                pass
        created_obj = overlay

    doc.recompute()
    return {
        "spec": spec_key,
        "callout": callout,
        "internal": is_internal,
        "physical": bool(physical_3d_print),
        "created_object": created_obj,
    }


def _make_hex_prism(af_mm: float, height_mm: float, z0: float = 0.0) -> Part.Shape:
    r_circum = (0.5 * af_mm) / math.cos(math.pi / 6.0)
    pts = [
        FreeCAD.Vector(r_circum * math.cos(k * math.pi / 3.0), r_circum * math.sin(k * math.pi / 3.0), z0)
        for k in range(6)
    ]
    pts.append(pts[0])
    return Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(0, 0, height_mm))


def create_standard_fastener(
    doc,
    kind: str = "iso4762_shcs",
    spec: str = "M6",
    length_mm: float = 20.0,
    placement: Optional[FreeCAD.Placement] = None,
) -> Dict[str, Any]:
    """Generate a parametric ISO/DIN/ANSI standard fastener or deep-groove ball bearing."""
    if doc is None:
        raise ValueError("No active document.")
    k = kind.lower().strip()

    if k.startswith("bearing_"):
        b_code = k.split("_", 1)[1]
        bore, od, width = BEARING_SPECS.get(b_code, BEARING_SPECS["608"])
        outer_ring = Part.makeCylinder(0.5 * od, width).cut(Part.makeCylinder(0.5 * od - 0.18 * (od - bore), width + 2, FreeCAD.Vector(0, 0, -1)))
        inner_ring = Part.makeCylinder(0.5 * bore + 0.18 * (od - bore), width).cut(Part.makeCylinder(0.5 * bore, width + 2, FreeCAD.Vector(0, 0, -1)))
        shield = Part.makeCylinder(0.5 * od - 0.16 * (od - bore), width - 1.2, FreeCAD.Vector(0, 0, 0.6)).cut(
            Part.makeCylinder(0.5 * bore + 0.16 * (od - bore), width, FreeCAD.Vector(0, 0, 0))
        )
        shape = outer_ring.fuse(inner_ring).fuse(shield)
        label = f"Bearing {b_code} ({bore:g}x{od:g}x{width:g} mm)"
        name = f"Bearing_{b_code}"
    else:
        s = THREAD_SPECS.get(spec, THREAD_SPECS["M6"])
        d = s["major"]
        L = max(4.0, float(length_mm))

        if k == "iso4762_shcs":
            head = Part.makeCylinder(0.5 * s["shcs_d"], s["shcs_h"])
            socket = _make_hex_prism(max(1.5, 0.82 * d), 0.55 * s["shcs_h"], z0=0.46 * s["shcs_h"])
            head = head.cut(socket)
            shank = Part.makeCylinder(0.5 * d, L, FreeCAD.Vector(0, 0, -L))
            shape = head.fuse(shank)
            label = f"ISO 4762 SHCS {spec} x {L:g}"
            name = f"ISO4762_{spec.replace('/', '_')}"
        elif k == "iso4017_hex_bolt":
            head = _make_hex_prism(s["hex_af"], s["hex_h"], z0=0.0)
            shank = Part.makeCylinder(0.5 * d, L, FreeCAD.Vector(0, 0, -L))
            shape = head.fuse(shank)
            label = f"ISO 4017 Hex Bolt {spec} x {L:g}"
            name = f"ISO4017_{spec.replace('/', '_')}"
        elif k == "iso4032_hex_nut":
            nut = _make_hex_prism(s["hex_af"], s["nut_h"], z0=0.0)
            bore = Part.makeCylinder(0.5 * s["tap_drill"], s["nut_h"] + 2.0, FreeCAD.Vector(0, 0, -1.0))
            shape = nut.cut(bore)
            label = f"ISO 4032 Hex Nut {spec}"
            name = f"ISO4032_{spec.replace('/', '_')}"
        elif k == "iso7089_washer":
            outer = Part.makeCylinder(0.5 * s["washer_od"], s["washer_t"])
            inner = Part.makeCylinder(0.5 * (d + 0.4), s["washer_t"] + 2.0, FreeCAD.Vector(0, 0, -1.0))
            shape = outer.cut(inner)
            label = f"ISO 7089 Washer {spec}"
            name = f"ISO7089_{spec.replace('/', '_')}"
        elif k == "iso2338_dowel":
            pin = Part.makeCylinder(0.5 * d, L)
            try:
                pin = pin.makeChamfer(min(0.6, 0.12 * d), pin.Edges)
            except Exception:
                pass
            shape = pin
            label = f"ISO 2338 Dowel Pin Ø{d:g} x {L:g}"
            name = f"ISO2338_D{int(round(d))}"
        else:
            raise ValueError(f"Unknown fastener kind: {kind}")

    obj = doc.addObject("Part::Feature", name.replace(" ", "_").replace("-", "_"))
    obj.Label = label
    obj.Shape = shape
    if placement is not None:
        obj.Placement = placement
    _ensure_prop(obj, "App::PropertyString", "ModernMaterialName", "Appearance", "Stainless Steel 304")
    _ensure_prop(obj, "App::PropertyFloat", "ModernDensityKgM3", "Appearance", 7900.0)
    if getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.ShapeColor = (0.72, 0.75, 0.78)
    doc.recompute()
    return {"object": obj, "kind": k, "spec": spec, "volume_mm3": round(abs(shape.Volume), 2)}
