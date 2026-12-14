# SPDX-License-Identifier: LGPL-2.1-or-later

"""Structural Weldments & Extruded Aluminum Frame Builder (Phase 24).

Generates real OCCT multi-member structural frames (SHS, RHS, IPE I-beams, UPN channels,
L-angles, CHS pipes, and modular 2020/3030/4040/4080 T-slot aluminum extrusions) from
parametric presets or user-selected 2D/3D sketches/wires, with automatic 45 deg bisector
miter & butt corner trimming, triangular corner gussets, bolted baseplates / end-caps,
and First-Fit Decreasing (FFD) 6000 mm / 3000 mm stock-bar nesting Saw Cut-Lists.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import html as _html
import json
import math
from typing import Dict, List, Optional, Sequence, Tuple

import FreeCAD
import Part


@dataclass(frozen=True)
class StructuralProfileSpec:
    """Catalog specification for a standard structural steel or T-slot aluminum profile."""

    profile_id: str
    label: str
    family: str  # "SHS", "RHS", "IPE", "UPN", "ANGLE", "CHS", "TSLOT"
    width_mm: float
    height_mm: float
    thickness_mm: float
    flange_mm: float = 0.0
    material: str = "S235JR Structural Steel"
    density_kg_m3: float = 7850.0
    stock_bar_mm: float = 6000.0
    default_rgb: Tuple[float, float, float] = (0.34, 0.44, 0.56)


STRUCTURAL_PROFILES: Dict[str, StructuralProfileSpec] = {
    "SHS_30x30x2.5": StructuralProfileSpec("SHS_30x30x2.5", "SHS 30×30×2.5 (Square Tube)", "SHS", 30.0, 30.0, 2.5),
    "SHS_40x40x3": StructuralProfileSpec("SHS_40x40x3", "SHS 40×40×3 (Square Tube)", "SHS", 40.0, 40.0, 3.0),
    "SHS_50x50x3": StructuralProfileSpec("SHS_50x50x3", "SHS 50×50×3 (Square Tube)", "SHS", 50.0, 50.0, 3.0),
    "SHS_60x60x4": StructuralProfileSpec("SHS_60x60x4", "SHS 60×60×4 (Square Tube)", "SHS", 60.0, 60.0, 4.0),
    "RHS_50x30x3": StructuralProfileSpec("RHS_50x30x3", "RHS 50×30×3 (Rect. Tube)", "RHS", 30.0, 50.0, 3.0),
    "RHS_60x40x3": StructuralProfileSpec("RHS_60x40x3", "RHS 60×40×3 (Rect. Tube)", "RHS", 40.0, 60.0, 3.0),
    "RHS_80x40x4": StructuralProfileSpec("RHS_80x40x4", "RHS 80×40×4 (Rect. Tube)", "RHS", 40.0, 80.0, 4.0),
    "IPE_80": StructuralProfileSpec("IPE_80", "IPE 80 (Euro I-Beam)", "IPE", 46.0, 80.0, 3.8, flange_mm=5.2, default_rgb=(0.30, 0.39, 0.50)),
    "IPE_100": StructuralProfileSpec("IPE_100", "IPE 100 (Euro I-Beam)", "IPE", 55.0, 100.0, 4.1, flange_mm=5.7, default_rgb=(0.30, 0.39, 0.50)),
    "IPE_120": StructuralProfileSpec("IPE_120", "IPE 120 (Euro I-Beam)", "IPE", 64.0, 120.0, 4.4, flange_mm=6.3, default_rgb=(0.30, 0.39, 0.50)),
    "UPN_80": StructuralProfileSpec("UPN_80", "UPN 80 (U-Channel)", "UPN", 45.0, 80.0, 6.0, flange_mm=8.0, default_rgb=(0.32, 0.42, 0.52)),
    "L_40x40x4": StructuralProfileSpec("L_40x40x4", "L 40×40×4 (Equal Angle)", "ANGLE", 40.0, 40.0, 4.0, default_rgb=(0.36, 0.46, 0.56)),
    "L_50x50x5": StructuralProfileSpec("L_50x50x5", "L 50×50×5 (Equal Angle)", "ANGLE", 50.0, 50.0, 5.0, default_rgb=(0.36, 0.46, 0.56)),
    "CHS_48.3x3.2": StructuralProfileSpec("CHS_48.3x3.2", "CHS Ø48.3×3.2 (Round Pipe)", "CHS", 48.3, 48.3, 3.2, default_rgb=(0.40, 0.48, 0.58)),
    "TSLOT_2020": StructuralProfileSpec(
        "TSLOT_2020", "T-Slot 2020 (Alu 6063-T6)", "TSLOT", 20.0, 20.0, 2.0,
        material="Aluminum 6063-T6 Anodized", density_kg_m3=2700.0, stock_bar_mm=3000.0,
        default_rgb=(0.76, 0.80, 0.85),
    ),
    "TSLOT_3030": StructuralProfileSpec(
        "TSLOT_3030", "T-Slot 3030 (Alu 6063-T6)", "TSLOT", 30.0, 30.0, 2.5,
        material="Aluminum 6063-T6 Anodized", density_kg_m3=2700.0, stock_bar_mm=3000.0,
        default_rgb=(0.76, 0.80, 0.85),
    ),
    "TSLOT_4040": StructuralProfileSpec(
        "TSLOT_4040", "T-Slot 4040 (Alu 6063-T6)", "TSLOT", 40.0, 40.0, 3.0,
        material="Aluminum 6063-T6 Anodized", density_kg_m3=2700.0, stock_bar_mm=3000.0,
        default_rgb=(0.76, 0.80, 0.85),
    ),
    "TSLOT_4080": StructuralProfileSpec(
        "TSLOT_4080", "T-Slot 4080 (Alu 6063-T6)", "TSLOT", 40.0, 80.0, 3.2,
        material="Aluminum 6063-T6 Anodized", density_kg_m3=2700.0, stock_bar_mm=3000.0,
        default_rgb=(0.76, 0.80, 0.85),
    ),
}


@dataclass
class WeldmentMemberItem:
    """Single structural cut-list member record."""

    member_id: str
    profile_id: str
    profile_label: str
    role: str  # "rail", "leg", "brace", "custom"
    nominal_length_mm: float
    cut_length_mm: float
    start_cut_deg: float  # 90.0 = square butt cut, 45.0 = 45 deg miter
    end_cut_deg: float
    mass_kg: float


@dataclass
class CutListGroupRow:
    """Grouped identical-member row for a fabrication Saw Cut-List."""

    item_no: int
    profile_id: str
    profile_label: str
    quantity: int
    cut_length_mm: float
    start_cut_deg: float
    end_cut_deg: float
    unit_mass_kg: float
    total_mass_kg: float


@dataclass
class StockBarPlan:
    """Single commercial stock bar packing layout from FFD nesting."""

    bar_index: int
    profile_id: str
    stock_length_mm: float
    cuts_mm: List[float]
    used_length_mm: float
    offcut_mm: float
    utilization_pct: float


@dataclass
class WeldmentCutListReport:
    """Complete structural frame BOM, Saw Cut-List, and stock-bar nesting report."""

    frame_name: str
    profile_id: str
    profile_label: str
    material: str
    trim_mode: str
    stock_bar_mm: float
    saw_kerf_mm: float
    member_count: int
    gusset_count: int
    endcap_count: int
    total_length_m: float
    total_steel_mass_kg: float
    bars_required: int
    overall_utilization_pct: float
    members: List[WeldmentMemberItem] = field(default_factory=list)
    grouped_rows: List[CutListGroupRow] = field(default_factory=list)
    stock_bars: List[StockBarPlan] = field(default_factory=list)
    summary: str = ""


def _vkey(p: FreeCAD.Vector, tol: float = 0.5) -> Tuple[int, int, int]:
    return (int(round(p.x / tol)), int(round(p.y / tol)), int(round(p.z / tol)))


def _make_poly_face(pts_2d: Sequence[Tuple[float, float]]) -> Part.Face:
    vecs = [FreeCAD.Vector(x, y, 0.0) for x, y in pts_2d]
    if vecs[0].distanceToPoint(vecs[-1]) > 1.0e-6:
        vecs.append(vecs[0])
    return Part.Face(Part.makePolygon(vecs))


def _build_profile_face(spec: StructuralProfileSpec) -> Part.Face:
    """Create exact 2D cross-section Part.Face centered on the XY origin (extrusion along +Z)."""
    w = spec.width_mm
    h = spec.height_mm
    t = spec.thickness_mm
    hw = w * 0.5
    hh = h * 0.5

    if spec.family in ("SHS", "RHS"):
        outer = _make_poly_face([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)])
        iw = max(1.0, hw - t)
        ih = max(1.0, hh - t)
        inner = _make_poly_face([(-iw, -ih), (iw, -ih), (iw, ih), (-iw, ih)])
        return outer.cut(inner).Faces[0]

    if spec.family == "CHS":
        r_out = hw
        r_in = max(1.0, r_out - t)
        c_out = Part.Face(Part.Wire(Part.makeCircle(r_out)))
        c_in = Part.Face(Part.Wire(Part.makeCircle(r_in)))
        return c_out.cut(c_in).Faces[0]

    if spec.family == "IPE":
        tw = t * 0.5
        tf = spec.flange_mm if spec.flange_mm > 0 else max(4.0, t * 1.4)
        pts = [
            (-hw, -hh), (hw, -hh), (hw, -hh + tf), (tw, -hh + tf),
            (tw, hh - tf), (hw, hh - tf), (hw, hh), (-hw, hh),
            (-hw, hh - tf), (-tw, hh - tf), (-tw, -hh + tf), (-hw, -hh + tf),
        ]
        return _make_poly_face(pts)

    if spec.family == "UPN":
        tf = spec.flange_mm if spec.flange_mm > 0 else max(5.0, t * 1.3)
        pts = [
            (-hw, -hh), (hw, -hh), (hw, -hh + tf), (-hw + t, -hh + tf),
            (-hw + t, hh - tf), (hw, hh - tf), (hw, hh), (-hw, hh),
        ]
        return _make_poly_face(pts)

    if spec.family == "ANGLE":
        pts = [
            (-hw, -hh), (hw, -hh), (hw, -hh + t), (-hw + t, -hh + t),
            (-hw + t, hh), (-hw, hh),
        ]
        return _make_poly_face(pts)

    if spec.family == "TSLOT":
        # Authentic modular extruded T-slot aluminum profile with recessed T-channels and central bore(s)
        base = _make_poly_face([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)])
        slot_pitch = 40.0 if (w >= 39.0 or h >= 39.0) else (30.0 if w >= 29.0 else 20.0)
        slot_mouth = slot_pitch * 0.22
        slot_inner_w = slot_pitch * 0.44
        slot_lip = slot_pitch * 0.08
        slot_depth = slot_pitch * 0.24
        bore_r = slot_pitch * 0.125

        nx = max(1, int(round(w / slot_pitch)))
        ny = max(1, int(round(h / slot_pitch)))

        def _cut_t_slot(face_obj: Part.Shape, cx: float, cy: float, angle_deg: float) -> Part.Shape:
            # T-slot notch pointing inward along -Y from top edge y=0
            sm = slot_mouth * 0.5
            si = slot_inner_w * 0.5
            notch_pts = [
                (-sm, 0.5), (sm, 0.5), (sm, -slot_lip),
                (si, -slot_lip - slot_lip * 0.6), (si, -slot_depth),
                (-si, -slot_depth), (-si, -slot_lip - slot_lip * 0.6), (-sm, -slot_lip),
            ]
            nf = _make_poly_face(notch_pts)
            nf.rotate(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(0, 0, 1), angle_deg)
            nf.translate(FreeCAD.Vector(cx, cy, 0.0))
            return face_obj.cut(nf)

        cur: Part.Shape = base
        # Top (+Y) & bottom (-Y) slots
        for ix in range(nx):
            cx = -hw + (ix + 0.5) * (w / nx)
            cur = _cut_t_slot(cur, cx, hh, 0.0)
            cur = _cut_t_slot(cur, cx, -hh, 180.0)
        # Right (+X) & left (-X) slots
        for iy in range(ny):
            cy = -hh + (iy + 0.5) * (h / ny)
            cur = _cut_t_slot(cur, hw, cy, -90.0)
            cur = _cut_t_slot(cur, -hw, cy, 90.0)
        # Central threaded-end bores
        for ix in range(nx):
            for iy in range(ny):
                cx = -hw + (ix + 0.5) * (w / nx)
                cy = -hh + (iy + 0.5) * (h / ny)
                bore = Part.Face(Part.Wire(Part.makeCircle(bore_r, FreeCAD.Vector(cx, cy, 0.0))))
                cur = cur.cut(bore)
        return cur.Faces[0]

    return _make_poly_face([(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)])


def _beam_basis(p0: FreeCAD.Vector, p1: FreeCAD.Vector) -> Tuple[FreeCAD.Vector, FreeCAD.Vector, FreeCAD.Vector]:
    """Compute right-handed orthonormal frame (u_x, u_y, axis_z) along segment p0 -> p1."""
    axis = p1.sub(p0)
    if axis.Length < 1.0e-6:
        return FreeCAD.Vector(1, 0, 0), FreeCAD.Vector(0, 1, 0), FreeCAD.Vector(0, 0, 1)
    z = FreeCAD.Vector(axis)
    z.normalize()
    ref_up = FreeCAD.Vector(0, 0, 1)
    if abs(z.dot(ref_up)) > 0.96:
        ref_up = FreeCAD.Vector(0, 1, 0)
    x = ref_up.cross(z)
    x.normalize()
    y = z.cross(x)
    y.normalize()
    return x, y, z


def _make_halfspace_cutter(plane_pt: FreeCAD.Vector, keep_outward_normal: FreeCAD.Vector, size: float = 2000.0) -> Part.Shape:
    """Create a large half-space solid covering the side of plane_pt pointed to by keep_outward_normal."""
    n = FreeCAD.Vector(keep_outward_normal)
    n.normalize()
    ref = FreeCAD.Vector(0, 0, 1) if abs(n.z) < 0.9 else FreeCAD.Vector(1, 0, 0)
    u = ref.cross(n)
    u.normalize()
    v = n.cross(u)
    v.normalize()
    hs = size * 0.5
    p1 = plane_pt.add(u * (-hs)).add(v * (-hs))
    p2 = plane_pt.add(u * hs).add(v * (-hs))
    p3 = plane_pt.add(u * hs).add(v * hs)
    p4 = plane_pt.add(u * (-hs)).add(v * hs)
    face = Part.Face(Part.makePolygon([p1, p2, p3, p4, p1]))
    return face.extrude(n * size)


def generate_frame_preset_segments(
    preset: str = "workbench",
    length_mm: float = 1400.0,
    width_mm: float = 750.0,
    height_mm: float = 820.0,
    add_mid_braces: bool = True,
) -> List[Tuple[FreeCAD.Vector, FreeCAD.Vector, str]]:
    """Generate clean 3D wireframe member segments [(p0, p1, role), ...] for standard frame archetypes."""
    L = max(120.0, float(length_mm))
    W = max(120.0, float(width_mm))
    H = max(120.0, float(height_mm))
    V = FreeCAD.Vector
    segs: List[Tuple[FreeCAD.Vector, FreeCAD.Vector, str]] = []

    if preset == "cube_printer":
        # Full 12-edge enclosed cube (ideal for 2020/3030/4040 T-Slot 3D printers & robotics frames)
        z0, z1 = 0.0, H
        # Top perimeter loop (mitered!)
        segs.extend([
            (V(0, 0, z1), V(L, 0, z1), "rail"),
            (V(L, 0, z1), V(L, W, z1), "rail"),
            (V(L, W, z1), V(0, W, z1), "rail"),
            (V(0, W, z1), V(0, 0, z1), "rail"),
        ])
        # Bottom perimeter loop (mitered!)
        segs.extend([
            (V(0, 0, z0), V(L, 0, z0), "rail"),
            (V(L, 0, z0), V(L, W, z0), "rail"),
            (V(L, W, z0), V(0, W, z0), "rail"),
            (V(0, W, z0), V(0, 0, z0), "rail"),
        ])
        # 4 corner vertical columns
        for x, y in ((0, 0), (L, 0), (L, W), (0, W)):
            segs.append((V(x, y, z0), V(x, y, z1), "leg"))
        if add_mid_braces:
            zm = H * 0.55
            segs.append((V(0, 0, zm), V(0, W, zm), "brace"))
            segs.append((V(L, 0, zm), V(L, W, zm), "brace"))
            segs.append((V(0, W, zm), V(L, W, zm), "brace"))
        return segs

    if preset == "cantilever_rack":
        # Heavy industrial skid + rear uprights + cantilevered support arms + diagonal knee braces
        segs.extend([
            # Base skid frame (mitered perimeter)
            (V(0, 0, 0), V(L, 0, 0), "rail"),
            (V(L, 0, 0), V(L, W, 0), "rail"),
            (V(L, W, 0), V(0, W, 0), "rail"),
            (V(0, W, 0), V(0, 0, 0), "rail"),
            # Rear vertical columns along Y = W
            (V(0, W, 0), V(0, W, H), "leg"),
            (V(L, W, 0), V(L, W, H), "leg"),
            # Top rear tie beam
            (V(0, W, H), V(L, W, H), "rail"),
            # Cantilevered forward arms at top
            (V(0, W, H), V(0, W * 0.15, H), "rail"),
            (V(L, W, H), V(L, W * 0.15, H), "rail"),
            (V(0, W * 0.15, H), V(L, W * 0.15, H), "rail"),
        ])
        if add_mid_braces:
            # Diagonal knee braces under cantilever arms + rear cross X-brace
            segs.append((V(0, W, H * 0.45), V(0, W * 0.35, H), "brace"))
            segs.append((V(L, W, H * 0.45), V(L, W * 0.35, H), "brace"))
            segs.append((V(0, W, 0), V(L, W, H), "brace"))
        return segs

    if preset == "equipment_skid":
        # Low-profile heavy equipment skid with longitudinal beams & cross-members
        segs.extend([
            (V(0, 0, 0), V(L, 0, 0), "rail"),
            (V(L, 0, 0), V(L, W, 0), "rail"),
            (V(L, W, 0), V(0, W, 0), "rail"),
            (V(0, W, 0), V(0, 0, 0), "rail"),
        ])
        n_cross = 3 if add_mid_braces else 1
        for i in range(1, n_cross + 1):
            xi = L * (i / (n_cross + 1))
            segs.append((V(xi, 0, 0), V(xi, W, 0), "brace"))
        return segs

    # Default: "workbench" — Heavy industrial workbench / table frame
    # Top mitered perimeter + 4 legs + lower shelf stretcher rails + optional center cross brace
    z_top = H
    z_low = max(120.0, H * 0.24)
    segs.extend([
        # Top perimeter rails (coplanar -> clean 45 deg miters!)
        (V(0, 0, z_top), V(L, 0, z_top), "rail"),
        (V(L, 0, z_top), V(L, W, z_top), "rail"),
        (V(L, W, z_top), V(0, W, z_top), "rail"),
        (V(0, W, z_top), V(0, 0, z_top), "rail"),
        # 4 corner legs (open bottoms at Z=0 -> receive bolted baseplates!)
        (V(0, 0, 0.0), V(0, 0, z_top), "leg"),
        (V(L, 0, 0.0), V(L, 0, z_top), "leg"),
        (V(L, W, 0.0), V(L, W, z_top), "leg"),
        (V(0, W, 0.0), V(0, W, z_top), "leg"),
        # Lower stretcher rails (left, right, rear)
        (V(0, 0, z_low), V(0, W, z_low), "brace"),
        (V(L, 0, z_low), V(L, W, z_low), "brace"),
        (V(0, W, z_low), V(L, W, z_low), "brace"),
    ])
    if add_mid_braces:
        segs.append((V(L * 0.5, 0, z_top), V(L * 0.5, W, z_top), "brace"))
        segs.append((V(0, 0, z_low), V(L, 0, z_low), "brace"))
    return segs


def extract_segments_from_objects(objects: Sequence[object]) -> List[Tuple[FreeCAD.Vector, FreeCAD.Vector, str]]:
    """Extract linear structural member segments from user-selected Sketches, Wires, or Edges."""
    segs: List[Tuple[FreeCAD.Vector, FreeCAD.Vector, str]] = []
    seen = set()
    for obj in objects:
        sh = getattr(obj, "Shape", None)
        if sh is None or sh.isNull():
            continue
        for edge in getattr(sh, "Edges", []):
            if edge.Length < 5.0:
                continue
            p0 = edge.Vertexes[0].Point
            p1 = edge.Vertexes[-1].Point
            if p0.distanceToPoint(p1) < 5.0:
                continue
            k0, k1 = _vkey(p0), _vkey(p1)
            ek = (k0, k1) if k0 <= k1 else (k1, k0)
            if ek in seen:
                continue
            seen.add(ek)
            # Classify vertical edges as legs, horizontal as rails
            dz = abs(p1.z - p0.z)
            dxy = math.hypot(p1.x - p0.x, p1.y - p0.y)
            role = "leg" if dz > dxy * 2.0 else "rail"
            segs.append((p0, p1, role))
    return segs


def _pack_stock_bars_ffd(
    profile_id: str,
    cut_lengths_mm: Sequence[float],
    stock_length_mm: float = 6000.0,
    saw_kerf_mm: float = 3.0,
) -> List[StockBarPlan]:
    """First-Fit Decreasing (FFD) 1D linear stock-bar nesting optimizer with saw kerf allowance."""
    sorted_cuts = sorted((float(c) for c in cut_lengths_mm if c > 0.0), reverse=True)
    bins: List[List[float]] = []
    used: List[float] = []

    for c_len in sorted_cuts:
        eff_stock = max(float(stock_length_mm), c_len)
        placed = False
        for i, u_len in enumerate(used):
            extra = c_len + (saw_kerf_mm if bins[i] else 0.0)
            if u_len + extra <= eff_stock + 1.0e-6:
                bins[i].append(c_len)
                used[i] = u_len + extra
                placed = True
                break
        if not placed:
            bins.append([c_len])
            used.append(c_len)

    plans: List[StockBarPlan] = []
    for idx, (cuts, u_len) in enumerate(zip(bins, used), start=1):
        bar_len = max(float(stock_length_mm), max(cuts))
        offcut = max(0.0, bar_len - u_len)
        util = min(100.0, (sum(cuts) / bar_len) * 100.0) if bar_len > 0 else 0.0
        plans.append(
            StockBarPlan(
                bar_index=idx,
                profile_id=profile_id,
                stock_length_mm=round(bar_len, 1),
                cuts_mm=[round(c, 1) for c in cuts],
                used_length_mm=round(u_len, 1),
                offcut_mm=round(offcut, 1),
                utilization_pct=round(util, 1),
            )
        )
    return plans


def build_weldment_frame(
    doc,
    segments: Optional[Sequence[Tuple[FreeCAD.Vector, FreeCAD.Vector, str]]] = None,
    profile_id: str = "SHS_40x40x3",
    trim_mode: str = "auto",  # "auto", "miter", "butt", "none"
    add_gussets: bool = True,
    gusset_leg_mm: float = 75.0,
    gusset_thick_mm: float = 5.0,
    add_end_caps: bool = True,
    baseplate_size_mm: float = 95.0,
    stock_bar_mm: Optional[float] = None,
    saw_kerf_mm: float = 3.0,
    frame_name: str = "WeldmentFrame",
    preset: str = "workbench",
    length_mm: float = 1400.0,
    width_mm: float = 750.0,
    height_mm: float = 820.0,
    add_mid_braces: bool = True,
) -> Tuple[object, WeldmentCutListReport]:
    """Build a complete OCCT multi-member structural frame with corner trims, gussets, baseplates, and cut-list."""
    if doc is None:
        raise ValueError("An active FreeCAD document is required to build a weldment frame.")
    spec = STRUCTURAL_PROFILES.get(profile_id, STRUCTURAL_PROFILES["SHS_40x40x3"])
    bar_len = float(stock_bar_mm) if stock_bar_mm and stock_bar_mm > 100.0 else spec.stock_bar_mm

    seg_list = list(segments) if segments else generate_frame_preset_segments(
        preset=preset,
        length_mm=length_mm,
        width_mm=width_mm,
        height_mm=height_mm,
        add_mid_braces=add_mid_braces,
    )
    if not seg_list:
        raise ValueError("No valid linear segments were found for the weldment skeleton.")

    # Build node adjacency map for corner detection, miter pairing, gusset placement, and open end-caps
    node_inc: Dict[Tuple[int, int, int], List[Tuple[int, int, FreeCAD.Vector, FreeCAD.Vector, str]]] = {}
    z_coords = [p.z for p0, p1, _ in seg_list for p in (p0, p1)]
    z_min_frame = min(z_coords)

    for idx, (p0, p1, role) in enumerate(seg_list):
        d01 = p1.sub(p0)
        if d01.Length < 1.0e-3:
            continue
        d01.normalize()
        d10 = FreeCAD.Vector(-d01.x, -d01.y, -d01.z)
        node_inc.setdefault(_vkey(p0), []).append((idx, 0, p0, d01, role))
        node_inc.setdefault(_vkey(p1), []).append((idx, 1, p1, d10, role))

    profile_face = _build_profile_face(spec)
    profile_area_mm2 = float(profile_face.Area)
    max_prof = max(spec.width_mm, spec.height_mm)
    half_prof_w = spec.width_mm * 0.5
    half_prof_h = spec.height_mm * 0.5

    grp = doc.addObject("App::DocumentObjectGroup", frame_name)
    grp.Label = f"{frame_name} ({spec.profile_id})"

    def _meets_interior_segment(pt: FreeCAD.Vector, exclude_idx: int, tol: float = 2.0) -> bool:
        for o_idx, (q0, q1, _) in enumerate(seg_list):
            if o_idx == exclude_idx:
                continue
            seg_v = q1.sub(q0)
            seg_l2 = seg_v.Length ** 2
            if seg_l2 < 1.0e-3:
                continue
            t_proj = pt.sub(q0).dot(seg_v) / seg_l2
            if 0.01 < t_proj < 0.99:
                closest = q0.add(seg_v * t_proj)
                if pt.distanceToPoint(closest) <= tol:
                    return True
        return False

    member_items: List[WeldmentMemberItem] = []
    member_objs = []
    total_mass_kg = 0.0

    # 1. Build & trim each structural member
    for idx, (p0, p1, role) in enumerate(seg_list):
        nom_len = float(p0.distanceToPoint(p1))
        if nom_len < 1.0:
            continue
        ux, uy, uz = _beam_basis(p0, p1)

        # Evaluate end conditions (start=0 at p0, end=1 at p1)
        start_cut_deg = 90.0
        end_cut_deg = 90.0
        start_ext = 0.0
        end_ext = 0.0
        start_miter_plane: Optional[Tuple[FreeCAD.Vector, FreeCAD.Vector]] = None
        end_miter_plane: Optional[Tuple[FreeCAD.Vector, FreeCAD.Vector]] = None

        for end_i, end_pt, outward_dir in ((0, p0, FreeCAD.Vector(-uz.x, -uz.y, -uz.z)), (1, p1, uz)):
            nk = _vkey(end_pt)
            neighbors = [n for n in node_inc.get(nk, []) if n[0] != idx]
            if not neighbors:
                if trim_mode in ("auto", "butt") and _meets_interior_segment(end_pt, idx):
                    if end_i == 0:
                        start_ext = -half_prof_w
                    else:
                        end_ext = -half_prof_w
                continue

            # Find best coplanar rail partner for miter trimming
            rail_partners = []
            for n_idx, _, _, n_dir, n_role in neighbors:
                # n_dir points AWAY from end_pt along neighbor; -outward_dir points AWAY from end_pt along self
                self_away = FreeCAD.Vector(-outward_dir.x, -outward_dir.y, -outward_dir.z)
                dot_ang = max(-1.0, min(1.0, float(self_away.dot(n_dir))))
                ang_deg = math.degrees(math.acos(dot_ang))
                if 25.0 <= ang_deg <= 155.0:
                    rail_partners.append((ang_deg, n_dir, n_role))

            want_miter = (
                trim_mode == "miter"
                or (trim_mode == "auto" and role == "rail")
            )
            # Filter miter partners to same role ("rail") in auto mode so legs butt cleanly under mitered top rails
            miter_cands = [rp for rp in rail_partners if (rp[2] == "rail" if trim_mode == "auto" else True)]
            if want_miter and miter_cands:
                # Choose partner closest to 90 deg (corner)
                ang_deg, partner_dir, _ = min(miter_cands, key=lambda item: abs(item[0] - 90.0))
                self_away = FreeCAD.Vector(-outward_dir.x, -outward_dir.y, -outward_dir.z)
                bisector = self_away.add(partner_dir)
                if bisector.Length > 1.0e-6:
                    bisector.normalize()
                    # Plane normal lies in (self_away, partner_dir) plane, perpendicular to bisector, pointing OUT past end_pt
                    plane_z = self_away.cross(partner_dir)
                    if plane_z.Length > 1.0e-6:
                        plane_z.normalize()
                        cut_n = bisector.cross(plane_z)
                        cut_n.normalize()
                        if cut_n.dot(outward_dir) < 0.0:
                            cut_n = FreeCAD.Vector(-cut_n.x, -cut_n.y, -cut_n.z)
                        cut_deg = round(ang_deg * 0.5, 1)
                        # Extend past vertex by full profile width so the 45 deg miter slice cuts cleanly through the outer heel!
                        ext_dist = max_prof * 1.15
                        if end_i == 0:
                            start_ext = ext_dist
                            start_cut_deg = cut_deg
                            start_miter_plane = (end_pt, cut_n)
                        else:
                            end_ext = ext_dist
                            end_cut_deg = cut_deg
                            end_miter_plane = (end_pt, cut_n)
                        continue

            # Otherwise butt-trim cleanly to outer face of meeting continuous member!
            if trim_mode in ("auto", "butt") and rail_partners:
                if role in ("leg", "brace"):
                    # Trim back by half-height/half-width of meeting rail so leg/brace seats flush without overlap!
                    trim_back = half_prof_h if role == "leg" else half_prof_w
                    if end_i == 0:
                        start_ext = -trim_back
                    else:
                        end_ext = -trim_back
                elif trim_mode == "butt":
                    # In pure butt mode, shorter/secondary rails trim back against longer continuous rails
                    if abs(uz.x) < abs(uz.y):
                        if end_i == 0:
                            start_ext = -half_prof_w
                        else:
                            end_ext = -half_prof_w
                    else:
                        if end_i == 0:
                            start_ext = half_prof_w
                        else:
                            end_ext = half_prof_w

        # Place cross-section at p0 - uz * start_ext and extrude to p1 + uz * end_ext
        ext_len = nom_len + start_ext + end_ext
        if ext_len <= 2.0:
            ext_len = nom_len
            start_ext = 0.0
            end_ext = 0.0

        start_origin = p0.sub(uz * start_ext)
        mat = FreeCAD.Matrix(
            ux.x, uy.x, uz.x, start_origin.x,
            ux.y, uy.y, uz.y, start_origin.y,
            ux.z, uy.z, uz.z, start_origin.z,
            0.0, 0.0, 0.0, 1.0,
        )
        placed_face = profile_face.copy()
        placed_face.transformShape(mat)
        solid = placed_face.extrude(uz * ext_len)

        # Apply exact bisector miter half-space slices
        if start_miter_plane is not None:
            cutter = _make_halfspace_cutter(start_miter_plane[0], start_miter_plane[1], size=max_prof * 12.0)
            solid = solid.cut(cutter)
        if end_miter_plane is not None:
            cutter = _make_halfspace_cutter(end_miter_plane[0], end_miter_plane[1], size=max_prof * 12.0)
            solid = solid.cut(cutter)

        # Compute exact bounding cut-length along beam axis uz (outer heel-to-heel saw cut length!)
        verts = solid.Vertexes
        if verts:
            projs = [v.Point.dot(uz) for v in verts]
            true_cut_len = max(projs) - min(projs)
        else:
            true_cut_len = ext_len

        vol_m3 = float(getattr(solid, "Volume", profile_area_mm2 * true_cut_len)) * 1.0e-9
        mass_kg = vol_m3 * spec.density_kg_m3
        total_mass_kg += mass_kg

        m_name = f"Member_{idx + 1:02d}_{role.title()}"
        m_obj = doc.addObject("Part::Feature", m_name)
        m_obj.Label = f"{spec.profile_id} #{idx + 1:02d} ({true_cut_len:.0f}mm)"
        m_obj.Shape = solid
        if FreeCAD.GuiUp and getattr(m_obj, "ViewObject", None) is not None:
            r, g, b = spec.default_rgb
            # Subtle tone separation between rails, legs, and braces for visual clarity
            if role == "leg":
                r, g, b = max(0.15, r * 0.88), max(0.15, g * 0.90), min(1.0, b * 0.96)
            elif role == "brace":
                r, g, b = min(1.0, r * 1.06), min(1.0, g * 1.05), min(1.0, b * 1.04)
            m_obj.ViewObject.ShapeColor = (r, g, b, 1.0)
            m_obj.ViewObject.Transparency = 0
        grp.addObject(m_obj)
        member_objs.append(m_obj)

        member_items.append(
            WeldmentMemberItem(
                member_id=f"M{idx + 1:02d}",
                profile_id=spec.profile_id,
                profile_label=spec.label,
                role=role,
                nominal_length_mm=round(nom_len, 1),
                cut_length_mm=round(true_cut_len, 1),
                start_cut_deg=start_cut_deg,
                end_cut_deg=end_cut_deg,
                mass_kg=round(mass_kg, 3),
            )
        )

    # 2. Automatic Triangular Corner Gussets at ~90 deg junctions
    gusset_count = 0
    if add_gussets and gusset_leg_mm > 10.0 and gusset_thick_mm > 1.0:
        g_leg = float(gusset_leg_mm)
        g_thk = float(gusset_thick_mm)
        g_cham = min(12.0, g_leg * 0.18)
        g_offset = max_prof * 0.50

        for nk, inc_list in node_inc.items():
            if len(inc_list) < 2:
                continue
            pt_node = inc_list[0][2]
            # Place up to 2 gussets per corner node (prefer leg-to-rail vertical braces or rail-to-rail corner gussets)
            pairs_added = 0
            for i_a in range(len(inc_list)):
                for i_b in range(i_a + 1, len(inc_list)):
                    if pairs_added >= 2:
                        break
                    _, _, _, d_a, r_a = inc_list[i_a]
                    _, _, _, d_b, r_b = inc_list[i_b]
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, float(d_a.dot(d_b))))))
                    if not (70.0 <= ang <= 110.0):
                        continue
                    # Prioritize leg-to-rail junctions when legs exist at this node
                    has_leg = any(x[4] == "leg" for x in inc_list)
                    if has_leg and ("leg" not in (r_a, r_b)):
                        continue
                    normal = d_a.cross(d_b)
                    if normal.Length < 1.0e-6:
                        continue
                    normal.normalize()
                    # Inside corner origin offset to outer skin of both meeting profiles
                    corner_p = pt_node.add(d_a * g_offset).add(d_b * g_offset)
                    # Chamfered triangular gusset plate (5-point polygon with corner weld relief notch)
                    p_a0 = corner_p.add(d_a * g_cham)
                    p_a1 = corner_p.add(d_a * g_leg)
                    p_b1 = corner_p.add(d_b * g_leg)
                    p_b0 = corner_p.add(d_b * g_cham)
                    g_face = Part.Face(Part.makePolygon([p_a0, p_a1, p_b1, p_b0, p_a0]))
                    g_face.translate(normal * (-g_thk * 0.5))
                    g_solid = g_face.extrude(normal * g_thk)

                    gusset_count += 1
                    pairs_added += 1
                    total_mass_kg += float(g_solid.Volume) * 1.0e-9 * spec.density_kg_m3

                    g_obj = doc.addObject("Part::Feature", f"Gusset_{gusset_count:02d}")
                    g_obj.Label = f"Corner Gusset #{gusset_count:02d} ({g_leg:.0f}×{g_thk:.0f}mm)"
                    g_obj.Shape = g_solid
                    if FreeCAD.GuiUp and getattr(g_obj, "ViewObject", None) is not None:
                        # Distinct metallic bronze/amber finish for welded/bolted gussets
                        g_obj.ViewObject.ShapeColor = (0.85, 0.58, 0.22, 1.0)
                        g_obj.ViewObject.Transparency = 0
                    grp.addObject(g_obj)

    # 3. Automatic End-Caps & Bolted Floor Baseplates on true open (degree-1, non-T-junction) beam ends
    endcap_count = 0
    if add_end_caps:
        for nk, inc_list in node_inc.items():
            if len(inc_list) != 1:
                continue
            m_idx, _, pt_end, dir_in, role = inc_list[0]
            if _meets_interior_segment(pt_end, m_idx):
                continue
            # Outward axis along the open end is -dir_in
            ax_out = FreeCAD.Vector(-dir_in.x, -dir_in.y, -dir_in.z)
            ax_out.normalize()
            ux, uy, _ = _beam_basis(pt_end, pt_end.add(ax_out))
            is_foot = (role == "leg" and pt_end.z <= z_min_frame + 1.0)

            if is_foot:
                bp_w = max(float(baseplate_size_mm), max_prof * 1.75)
                bp_t = max(6.0, spec.thickness_mm * 2.0)
                hw_b = bp_w * 0.5
                plate = _make_poly_face([(-hw_b, -hw_b), (hw_b, -hw_b), (hw_b, hw_b), (-hw_b, hw_b)])
                # 4 anchor bolt holes in baseplate corners
                hole_off = hw_b * 0.68
                hole_r = max(4.5, bp_w * 0.055)
                for sx in (-1.0, 1.0):
                    for sy in (-1.0, 1.0):
                        hf = Part.Face(Part.Wire(Part.makeCircle(hole_r, FreeCAD.Vector(sx * hole_off, sy * hole_off, 0.0))))
                        plate = plate.cut(hf)
                mat = FreeCAD.Matrix(
                    ux.x, uy.x, ax_out.x, pt_end.x,
                    ux.y, uy.y, ax_out.y, pt_end.y,
                    ux.z, uy.z, ax_out.z, pt_end.z,
                    0.0, 0.0, 0.0, 1.0,
                )
                plate.transformShape(mat)
                cap_solid = plate.extrude(ax_out * bp_t)
                cap_lbl = f"Baseplate #{endcap_count + 1:02d} ({bp_w:.0f}×{bp_w:.0f}×{bp_t:.0f}mm)"
                cap_col = (0.20, 0.25, 0.32, 1.0)
            else:
                cap_t = max(3.0, spec.thickness_mm)
                if spec.family == "CHS":
                    cf = Part.Face(Part.Wire(Part.makeCircle(spec.width_mm * 0.5)))
                else:
                    cf = _make_poly_face([
                        (-half_prof_w, -half_prof_h), (half_prof_w, -half_prof_h),
                        (half_prof_w, half_prof_h), (-half_prof_w, half_prof_h),
                    ])
                mat = FreeCAD.Matrix(
                    ux.x, uy.x, ax_out.x, pt_end.x,
                    ux.y, uy.y, ax_out.y, pt_end.y,
                    ux.z, uy.z, ax_out.z, pt_end.z,
                    0.0, 0.0, 0.0, 1.0,
                )
                cf.transformShape(mat)
                cap_solid = cf.extrude(ax_out * cap_t)
                cap_lbl = f"EndCap #{endcap_count + 1:02d} ({spec.width_mm:.0f}×{spec.height_mm:.0f}mm)"
                cap_col = (0.24, 0.30, 0.38, 1.0)

            endcap_count += 1
            total_mass_kg += float(cap_solid.Volume) * 1.0e-9 * spec.density_kg_m3
            c_obj = doc.addObject("Part::Feature", f"EndCap_{endcap_count:02d}")
            c_obj.Label = cap_lbl
            c_obj.Shape = cap_solid
            if FreeCAD.GuiUp and getattr(c_obj, "ViewObject", None) is not None:
                c_obj.ViewObject.ShapeColor = cap_col
                c_obj.ViewObject.Transparency = 0
            grp.addObject(c_obj)

    # 4. Aggregate Saw Cut-List & FFD Stock-Bar Nesting
    groups_map: Dict[Tuple[float, float, float], List[WeldmentMemberItem]] = {}
    for m in member_items:
        # Canonical angle order (min, max) so symmetric 45/90 and 90/45 cuts group cleanly
        a1, a2 = sorted((round(m.start_cut_deg, 1), round(m.end_cut_deg, 1)))
        key = (round(m.cut_length_mm, 1), a1, a2)
        groups_map.setdefault(key, []).append(m)

    grouped_rows: List[CutListGroupRow] = []
    for idx_g, ((clen, a1, a2), items) in enumerate(
        sorted(groups_map.items(), key=lambda kv: (-kv[0][0], -len(kv[1]))), start=1
    ):
        u_mass = sum(it.mass_kg for it in items) / len(items)
        grouped_rows.append(
            CutListGroupRow(
                item_no=idx_g,
                profile_id=spec.profile_id,
                profile_label=spec.label,
                quantity=len(items),
                cut_length_mm=clen,
                start_cut_deg=a1,
                end_cut_deg=a2,
                unit_mass_kg=round(u_mass, 3),
                total_mass_kg=round(u_mass * len(items), 3),
            )
        )

    all_cuts = [m.cut_length_mm for m in member_items]
    bars = _pack_stock_bars_ffd(spec.profile_id, all_cuts, stock_length_mm=bar_len, saw_kerf_mm=saw_kerf_mm)
    total_len_mm = sum(all_cuts)
    total_stock_mm = sum(b.stock_length_mm for b in bars)
    overall_util = (total_len_mm / total_stock_mm * 100.0) if total_stock_mm > 0 else 0.0

    summary = (
        f"{spec.profile_id} | {len(member_items)} Members ({total_len_mm / 1000.0:.2f} m) | "
        f"{len(bars)} × {bar_len / 1000.0:.1f} m Stock Bars ({overall_util:.1f}% yield) | "
        f"Gussets: {gusset_count} | Caps/Plates: {endcap_count} | Mass: {total_mass_kg:.1f} kg"
    )

    report = WeldmentCutListReport(
        frame_name=frame_name,
        profile_id=spec.profile_id,
        profile_label=spec.label,
        material=spec.material,
        trim_mode=trim_mode,
        stock_bar_mm=bar_len,
        saw_kerf_mm=saw_kerf_mm,
        member_count=len(member_items),
        gusset_count=gusset_count,
        endcap_count=endcap_count,
        total_length_m=round(total_len_mm / 1000.0, 3),
        total_steel_mass_kg=round(total_mass_kg, 2),
        bars_required=len(bars),
        overall_utilization_pct=round(overall_util, 1),
        members=member_items,
        grouped_rows=grouped_rows,
        stock_bars=bars,
        summary=summary,
    )

    # Persist lightweight BOM metadata on the group object so it saves cleanly inside .FCStd
    try:
        if not hasattr(grp, "WeldmentCutListJson"):
            grp.addProperty("App::PropertyString", "WeldmentCutListJson", "Weldment", "JSON Saw Cut-List & Nesting BOM")
        grp.WeldmentCutListJson = json.dumps({
            "profile_id": spec.profile_id,
            "material": spec.material,
            "trim_mode": trim_mode,
            "bars_required": report.bars_required,
            "utilization_pct": report.overall_utilization_pct,
            "total_mass_kg": report.total_steel_mass_kg,
            "grouped_rows": [
                {
                    "item_no": r.item_no, "qty": r.quantity, "cut_length_mm": r.cut_length_mm,
                    "start_cut_deg": r.start_cut_deg, "end_cut_deg": r.end_cut_deg,
                }
                for r in grouped_rows
            ],
        })
    except Exception:
        pass

    doc.recompute()
    return grp, report


def export_cutlist_csv(report: WeldmentCutListReport, filepath: str) -> str:
    """Export grouped Weldment Saw Cut-List BOM to CSV for shop fabrication."""
    with open(filepath, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Item", "Profile", "Material", "Qty", "Cut Length (mm)", "Cut Angle 1 (deg)", "Cut Angle 2 (deg)", "Unit Mass (kg)", "Total Mass (kg)"])
        for row in report.grouped_rows:
            writer.writerow([
                row.item_no, row.profile_label, report.material, row.quantity,
                f"{row.cut_length_mm:.1f}", f"{row.start_cut_deg:.1f}", f"{row.end_cut_deg:.1f}",
                f"{row.unit_mass_kg:.3f}", f"{row.total_mass_kg:.3f}",
            ])
        writer.writerow([])
        writer.writerow(["Stock Bar Nesting", f"Bar Length: {report.stock_bar_mm:.0f} mm", f"Kerf: {report.saw_kerf_mm:.1f} mm", f"Bars: {report.bars_required}", f"Yield: {report.overall_utilization_pct:.1f}%", "", "", "Total Mass:", f"{report.total_steel_mass_kg:.2f} kg"])
    return filepath


def export_cutlist_html(report: WeldmentCutListReport, filepath: str) -> str:
    """Export printable Shop Saw Cut-List & Visual SVG Stock-Bar Nesting Diagram as HTML."""
    rows_html = []
    for r in report.grouped_rows:
        ang_str = f"{r.start_cut_deg:.0f}° / {r.end_cut_deg:.0f}°"
        rows_html.append(
            f"<tr><td>#{r.item_no}</td><td>{_html.escape(r.profile_label)}</td>"
            f"<td><b>{r.quantity}×</b></td><td><b>{r.cut_length_mm:.1f} mm</b></td>"
            f"<td>{ang_str}</td><td>{r.unit_mass_kg:.2f} kg</td><td>{r.total_mass_kg:.2f} kg</td></tr>"
        )

    palette = ["#38bdf8", "#34d399", "#fbbf24", "#a78bfa", "#fb7185", "#2dd4bf"]
    bars_svg = []
    for b in report.stock_bars:
        x_cur = 0.0
        rects = []
        bar_w = 760.0
        scale = bar_w / max(1.0, b.stock_length_mm)
        for ci, c_len in enumerate(b.cuts_mm):
            w_px = max(4.0, c_len * scale)
            col = palette[ci % len(palette)]
            rects.append(
                f"<rect x='{x_cur:.1f}' y='4' width='{w_px:.1f}' height='26' rx='3' fill='{col}' stroke='#0f172a' stroke-width='1'/>"
                f"<text x='{x_cur + w_px * 0.5:.1f}' y='21' text-anchor='middle' font-size='10' font-weight='700' fill='#0f172a'>{c_len:.0f}</text>"
            )
            x_cur += w_px + report.saw_kerf_mm * scale
        off_w = max(0.0, bar_w - x_cur)
        if off_w > 2.0:
            rects.append(
                f"<rect x='{x_cur:.1f}' y='4' width='{off_w:.1f}' height='26' rx='2' fill='#334155' stroke='#475569' stroke-dasharray='3,2'/>"
                f"<text x='{x_cur + off_w * 0.5:.1f}' y='21' text-anchor='middle' font-size='9' fill='#94a3b8'>scrap {b.offcut_mm:.0f}</text>"
            )
        bars_svg.append(
            f"<div style='margin-bottom:10px'><div style='font-size:12px;margin-bottom:3px'>"
            f"<b>Bar #{b.bar_index}</b> ({b.stock_length_mm:.0f} mm) — Yield: <b>{b.utilization_pct:.1f}%</b> · Offcut: {b.offcut_mm:.0f} mm</div>"
            f"<svg width='760' height='34' style='background:#0f172a;border-radius:4px'>{''.join(rects)}</svg></div>"
        )

    doc_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Weldment Saw Cut-List — {_html.escape(report.frame_name)}</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;margin:28px;line-height:1.45}}
.card{{background:#1e293b;border-radius:10px;padding:18px 22px;margin-bottom:18px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{padding:7px 10px;border-bottom:1px solid #334155;text-align:left}}
th{{background:#0f172a;color:#93c5fd}}
</style></head><body>
<div class="card">
  <h1 style="margin:0 0 6px 0">Structural Weldment Saw Cut-List — {_html.escape(report.frame_name)}</h1>
  <p style="margin:0;color:#94a3b8">{_html.escape(report.profile_label)} &bull; {_html.escape(report.material)} &bull;
  Total Length: <strong style="color:#f8fafc">{report.total_length_m:.2f} m</strong> &bull;
  Stock Bars ({report.stock_bar_mm / 1000.0:.1f} m): <strong style="color:#34d399">{report.bars_required}</strong> ({report.overall_utilization_pct:.1f}% yield) &bull;
  Total Mass: <strong style="color:#f8fafc">{report.total_steel_mass_kg:.2f} kg</strong></p>
</div>
<div class="card">
  <h2 style="margin-top:0">Grouped Saw Cut-List ({report.member_count} Members · {report.gusset_count} Gussets · {report.endcap_count} Caps/Plates)</h2>
  <table><thead><tr><th>Item</th><th>Profile</th><th>Qty</th><th>Cut Length</th><th>Miter Angles</th><th>Unit Mass</th><th>Total Mass</th></tr></thead>
  <tbody>{''.join(rows_html)}</tbody></table>
</div>
<div class="card">
  <h2 style="margin-top:0">Linear Stock-Bar Nesting Plan (FFD · Kerf {report.saw_kerf_mm:.1f} mm)</h2>
  {''.join(bars_svg)}
</div></body></html>"""
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return filepath
