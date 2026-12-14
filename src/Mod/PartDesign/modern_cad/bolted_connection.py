# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 27 — Smart Bolted Connection, Multi-Part Hole-Series Generator & VDI 2230 Joint Calculator."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import html as _html
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import FreeCAD
import Part

from .threads_fasteners import THREAD_SPECS, _ensure_prop, _make_hex_prism


# ISO 273 Clearance Holes + Counterbore / Countersink Recess Standards (mm)
HOLE_SERIES_SPECS: Dict[str, Dict[str, float]] = {
    "M3": {"close": 3.2, "medium": 3.4, "loose": 3.6, "cbore_d": 6.5, "cbore_h": 3.4, "csink_d": 6.72, "csink_h": 1.86},
    "M4": {"close": 4.3, "medium": 4.5, "loose": 4.8, "cbore_d": 8.0, "cbore_h": 4.4, "csink_d": 8.96, "csink_h": 2.48},
    "M5": {"close": 5.3, "medium": 5.5, "loose": 5.8, "cbore_d": 10.0, "cbore_h": 5.4, "csink_d": 11.2, "csink_h": 3.10},
    "M6": {"close": 6.4, "medium": 6.6, "loose": 7.0, "cbore_d": 11.0, "cbore_h": 6.5, "csink_d": 13.44, "csink_h": 3.72},
    "M8": {"close": 8.4, "medium": 9.0, "loose": 10.0, "cbore_d": 15.0, "cbore_h": 8.6, "csink_d": 17.92, "csink_h": 4.96},
    "M10": {"close": 10.5, "medium": 11.0, "loose": 12.0, "cbore_d": 18.0, "cbore_h": 10.8, "csink_d": 22.4, "csink_h": 6.20},
    "M12": {"close": 13.0, "medium": 13.5, "loose": 14.5, "cbore_d": 20.0, "cbore_h": 13.0, "csink_d": 26.88, "csink_h": 7.44},
    "M16": {"close": 17.0, "medium": 17.5, "loose": 18.5, "cbore_d": 26.0, "cbore_h": 17.5, "csink_d": 33.6, "csink_h": 8.80},
    "M20": {"close": 21.0, "medium": 22.0, "loose": 24.0, "cbore_d": 33.0, "cbore_h": 21.5, "csink_d": 40.32, "csink_h": 10.16},
    "M24": {"close": 25.0, "medium": 26.0, "loose": 28.0, "cbore_d": 40.0, "cbore_h": 25.5, "csink_d": 48.4, "csink_h": 12.20},
}

STANDARD_BOLT_LENGTHS_MM: List[float] = [
    6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 20.0, 22.0, 25.0, 30.0, 35.0, 40.0,
    45.0, 50.0, 55.0, 60.0, 65.0, 70.0, 75.0, 80.0, 90.0, 100.0, 110.0,
    120.0, 130.0, 140.0, 150.0, 160.0, 180.0, 200.0,
]


@dataclass(frozen=True)
class BoltGradeSpec:
    grade_id: str
    label: str
    yield_mpa: float
    uts_mpa: float


BOLT_PROPERTY_CLASSES: Dict[str, BoltGradeSpec] = {
    "8.8": BoltGradeSpec("8.8", "Class 8.8 Alloy Steel (Rp0.2 = 640 MPa)", 640.0, 800.0),
    "10.9": BoltGradeSpec("10.9", "Class 10.9 Alloy Steel (Rp0.2 = 940 MPa)", 940.0, 1040.0),
    "12.9": BoltGradeSpec("12.9", "Class 12.9 Alloy Steel (Rp0.2 = 1100 MPa)", 1100.0, 1220.0),
    "A2-70": BoltGradeSpec("A2-70", "A2-70 Stainless Steel (Rp0.2 = 450 MPa)", 450.0, 700.0),
}


@dataclass
class PlateLayerSpan:
    obj: Any
    label: str
    t_enter_mm: float
    t_exit_mm: float
    thickness_mm: float
    hole_callout: str = ""


@dataclass
class BoltedBomItem:
    item_no: int
    part_label: str
    standard: str
    quantity: int
    unit_mass_g: float
    total_mass_g: float


@dataclass
class Vdi2230JointCheck:
    spec: str
    grade: str
    bolt_count: int
    stress_area_mm2: float
    preload_per_bolt_kn: float
    total_clamp_kn: float
    tightening_torque_nm: float
    residual_clamp_kn: float
    axial_load_kn: float
    shear_load_kn: float
    sf_yield: float
    sf_clamp: float
    sf_slip: float
    thread_engagement_mm: float
    status: str  # "PASS", "WARN", "FAIL"
    advisory: str


@dataclass
class BoltedConnectionReport:
    connection_name: str
    spec: str
    head_type: str
    head_recess: str
    termination: str
    clearance_fit: str
    bolt_length_mm: float
    bolt_count: int
    total_grip_mm: float
    thread_engagement_mm: float
    layers: List[PlateLayerSpan] = field(default_factory=list)
    bom_items: List[BoltedBomItem] = field(default_factory=list)
    total_hardware_mass_g: float = 0.0
    vdi_check: Optional[Vdi2230JointCheck] = None


def select_standard_bolt_length(min_length_mm: float, max_length_mm: Optional[float] = None) -> float:
    """Pick the smallest commercial ISO bolt length >= min_length_mm (respecting max_length_mm when given)."""
    target = max(4.0, float(min_length_mm))
    chosen: Optional[float] = None
    for cand in STANDARD_BOLT_LENGTHS_MM:
        if cand + 1e-6 >= target:
            chosen = cand
            break
    if chosen is None:
        chosen = math.ceil(target / 5.0) * 5.0

    if max_length_mm is not None and chosen > float(max_length_mm) + 1e-6:
        max_lim = float(max_length_mm)
        bounded = [c for c in STANDARD_BOLT_LENGTHS_MM if c <= max_lim + 1e-6]
        if bounded and bounded[-1] >= target - 2.0:
            return bounded[-1]
        if bounded:
            return bounded[-1]
        return round(max_lim, 1)
    return float(chosen)


def evaluate_bolted_joint_vdi2230(
    spec: str = "M8",
    bolt_count: int = 8,
    grade: str = "8.8",
    head_type: str = "iso4762_shcs",
    thread_engagement_mm: float = 10.0,
    axial_load_kn: float = 15.0,
    shear_load_kn: float = 8.0,
    friction_thread: float = 0.14,
    friction_head: float = 0.14,
    friction_joint: float = 0.20,
    preload_utilization: float = 0.75,
) -> Vdi2230JointCheck:
    """Compute ISO 898-1 / VDI 2230 installation torque, preload, residual clamp, and safety factors."""
    spec_key = spec if spec in HOLE_SERIES_SPECS else "M8"
    grade_key = grade if grade in BOLT_PROPERTY_CLASSES else "8.8"
    n_bolts = max(1, int(bolt_count))
    s = THREAD_SPECS[spec_key]
    hs = HOLE_SERIES_SPECS[spec_key]
    g = BOLT_PROPERTY_CLASSES[grade_key]

    d = float(s["major"])
    p = float(s["pitch"])
    d2 = d - 0.649519 * p
    ds = d - 0.938194 * p
    a_s = 0.25 * math.pi * ds * ds

    mu_g = max(0.05, float(friction_thread))
    mu_k = max(0.05, float(friction_head))
    mu_j = max(0.05, float(friction_joint))
    nu = max(0.30, min(0.92, float(preload_utilization)))

    k_tau = 1.5 * (d2 / ds) * ((p / (math.pi * d2)) + 1.1547 * mu_g)
    f_m_nom = (nu * g.yield_mpa * a_s) / math.sqrt(1.0 + 3.0 * k_tau * k_tau)  # [N]

    if head_type == "iso4017_hex_bolt":
        d_h = float(s["hex_af"])
    elif head_type == "iso10642_fshcs":
        d_h = float(hs["csink_d"])
    else:
        d_h = float(s["shcs_d"])
    d_clear = float(hs["medium"])
    r_m = 0.25 * (d_h + d_clear)

    t_install_nm = f_m_nom * (0.15915 * p + 0.57735 * mu_g * d2 + mu_k * r_m) * 1e-3

    phi = 0.25  # Joint stiffness resilience factor (hard metallic clamped stack)
    f_m_min = 0.90 * f_m_nom
    fa_tot_kn = max(0.0, float(axial_load_kn))
    fq_tot_kn = max(0.0, float(shear_load_kn))
    fa_bolt_n = (1000.0 * fa_tot_kn) / n_bolts
    f_kr_bolt_n = f_m_min - (1.0 - phi) * fa_bolt_n
    f_kr_tot_kn = max(0.0, (n_bolts * f_kr_bolt_n) * 1e-3)

    f_b_max = f_m_nom + phi * fa_bolt_n
    tau_eq = 0.5 * k_tau * f_m_nom
    f_eq = math.sqrt(f_b_max * f_b_max + 3.0 * tau_eq * tau_eq)
    sf_yield = (g.yield_mpa * a_s) / max(1.0, f_eq)

    sf_clamp = 99.9 if fa_tot_kn <= 1e-6 else f_m_min / max(1e-6, (1.0 - phi) * fa_bolt_n)
    sf_slip = 99.9 if fq_tot_kn <= 1e-6 else (mu_j * f_kr_tot_kn * 1000.0) / max(1e-6, 1000.0 * fq_tot_kn)

    eng = max(0.0, float(thread_engagement_mm))
    min_eng = 0.85 * d
    notes: List[str] = []
    if f_kr_bolt_n <= 0.0 or sf_clamp < 1.0:
        notes.append(f"Joint separation under F_A={fa_tot_kn:.1f} kN")
    if sf_yield < 1.0:
        notes.append(f"Bolt yield exceeded (SF={sf_yield:.2f})")
    if sf_slip < 1.0:
        notes.append(f"Shear slip exceeded (SF={sf_slip:.2f})")
    if eng < min_eng:
        notes.append(f"Thread engagement {eng:.1f} mm < 0.85D ({min_eng:.1f} mm)")

    if sf_yield < 1.0 or sf_clamp < 1.0 or sf_slip < 1.0 or f_kr_bolt_n <= 0.0 or eng < min_eng:
        status = "FAIL"
    elif sf_yield < 1.15 or sf_clamp < 1.25 or sf_slip < 1.20 or eng < d:
        status = "WARN"
        if eng < d:
            notes.append(f"Engagement {eng:.1f} mm < 1.0D ({d:.1f} mm)")
        if not notes:
            notes.append("Marginal safety reserve")
    else:
        status = "PASS"
        notes.append("All VDI 2230 clamp, yield & slip checks satisfied")

    return Vdi2230JointCheck(
        spec=spec_key,
        grade=grade_key,
        bolt_count=n_bolts,
        stress_area_mm2=round(a_s, 2),
        preload_per_bolt_kn=round(f_m_nom * 1e-3, 2),
        total_clamp_kn=round((n_bolts * f_m_nom) * 1e-3, 2),
        tightening_torque_nm=round(t_install_nm, 2),
        residual_clamp_kn=round(f_kr_tot_kn, 2),
        axial_load_kn=round(fa_tot_kn, 2),
        shear_load_kn=round(fq_tot_kn, 2),
        sf_yield=round(min(99.9, sf_yield), 2),
        sf_clamp=round(min(99.9, sf_clamp), 2),
        sf_slip=round(min(99.9, sf_slip), 2),
        thread_engagement_mm=round(eng, 2),
        status=status,
        advisory="; ".join(notes),
    )


def _orthonormal_basis(clamp_dir: FreeCAD.Vector) -> Tuple[FreeCAD.Vector, FreeCAD.Vector, FreeCAD.Vector]:
    w = FreeCAD.Vector(clamp_dir)
    if w.Length < 1e-9:
        w = FreeCAD.Vector(0.0, 0.0, -1.0)
    w.normalize()
    z_up = -w
    ref = FreeCAD.Vector(0.0, 1.0, 0.0) if abs(z_up.x) < 0.85 else FreeCAD.Vector(1.0, 0.0, 0.0)
    u = ref.cross(z_up)
    u.normalize()
    v = z_up.cross(u)
    v.normalize()
    return u, v, w


def _ray_intervals_in_shape(
    shape: Part.Shape,
    ray_origin: FreeCAD.Vector,
    ray_dir: FreeCAD.Vector,
) -> List[Tuple[float, float]]:
    p0 = ray_origin - ray_dir * 50.0
    p1 = ray_origin + ray_dir * 1000.0
    line_edge = Part.makeLine(p0, p1)
    sec = shape.section(line_edge)
    ts: List[float] = []
    for vx in sec.Vertexes:
        t = (vx.Point - ray_origin).dot(ray_dir)
        if not any(abs(t - old) < 1e-3 for old in ts):
            ts.append(t)
    ts.sort()
    spans: List[Tuple[float, float]] = []
    for i in range(len(ts) - 1):
        t_a, t_b = ts[i], ts[i + 1]
        if t_b - t_a < 0.2:
            continue
        mid = ray_origin + ray_dir * (0.5 * (t_a + t_b))
        if shape.isInside(mid, 1e-4, True):
            spans.append((t_a, t_b))
    return spans


def discover_plate_stack(
    solids: Sequence[Any],
    origin: FreeCAD.Vector,
    clamp_dir: FreeCAD.Vector,
    probe_offset_mm: float = 8.0,
) -> List[PlateLayerSpan]:
    """Ray-cast along clamp_dir (with 4-offset fallback around pre-drilled bores) to order plate layers."""
    u_dir, v_dir, w_dir = _orthonormal_basis(clamp_dir)
    offsets = [
        FreeCAD.Vector(0.0, 0.0, 0.0),
        u_dir * probe_offset_mm,
        u_dir * (-probe_offset_mm),
        v_dir * probe_offset_mm,
        v_dir * (-probe_offset_mm),
    ]
    spans: List[PlateLayerSpan] = []
    for obj in solids:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull() or shape.Volume <= 1.0:
            continue
        found: List[Tuple[float, float]] = []
        for off in offsets:
            intervals = _ray_intervals_in_shape(shape, origin + off, w_dir)
            if intervals:
                found = intervals
                break
        if not found:
            # Fallback to bounding-box projection along clamp_dir
            bb = shape.BoundBox
            corners = [
                FreeCAD.Vector(x, y, z)
                for x in (bb.XMin, bb.XMax)
                for y in (bb.YMin, bb.YMax)
                for z in (bb.ZMin, bb.ZMax)
            ]
            proj = [(c - origin).dot(w_dir) for c in corners]
            t_min, t_max = min(proj), max(proj)
            if t_max - t_min > 0.5:
                found = [(t_min, t_max)]
        for t_a, t_b in found:
            spans.append(
                PlateLayerSpan(
                    obj=obj,
                    label=str(getattr(obj, "Label", getattr(obj, "Name", "Plate"))),
                    t_enter_mm=round(t_a, 3),
                    t_exit_mm=round(t_b, 3),
                    thickness_mm=round(t_b - t_a, 3),
                )
            )
    spans.sort(key=lambda sp: sp.t_enter_mm)
    return spans


def generate_bolt_pattern_points(
    origin: FreeCAD.Vector,
    clamp_dir: FreeCAD.Vector,
    pattern_mode: str = "bolt_circle",
    count: int = 8,
    pcd_mm: float = 110.0,
    start_angle_deg: float = 0.0,
    rect_nx: int = 2,
    rect_ny: int = 2,
    pitch_x_mm: float = 80.0,
    pitch_y_mm: float = 60.0,
    perimeter_only: bool = True,
    source_obj: Any = None,
) -> List[FreeCAD.Vector]:
    """Generate world-space bolt coordinates on the clamp entry plane."""
    u_dir, v_dir, w_dir = _orthonormal_basis(clamp_dir)
    mode = pattern_mode.lower().strip()
    pts: List[FreeCAD.Vector] = []

    if mode == "existing_holes" and source_obj is not None and getattr(source_obj, "Shape", None) is not None:
        seen: List[FreeCAD.Vector] = []
        for face in source_obj.Shape.Faces:
            if type(face.Surface).__name__ != "Cylinder":
                continue
            ax = FreeCAD.Vector(face.Surface.Axis)
            ax.normalize()
            if abs(ax.dot(w_dir)) < 0.96:
                continue
            c = FreeCAD.Vector(face.Surface.Center)
            c_plane = c - w_dir * ((c - origin).dot(w_dir))
            if not any((c_plane - prev).Length < 0.5 for prev in seen):
                seen.append(c_plane)
        if seen:
            return seen

    if mode == "rect_array":
        nx = max(1, int(rect_nx))
        ny = max(1, int(rect_ny))
        for ix in range(nx):
            for iy in range(ny):
                if perimeter_only and nx > 2 and ny > 2 and (0 < ix < nx - 1) and (0 < iy < ny - 1):
                    continue
                ux = (ix - 0.5 * (nx - 1)) * float(pitch_x_mm)
                vy = (iy - 0.5 * (ny - 1)) * float(pitch_y_mm)
                pts.append(origin + u_dir * ux + v_dir * vy)
        return pts

    if mode == "single":
        return [FreeCAD.Vector(origin)]

    # Default: circular bolt pattern (PCD)
    n = max(1, int(count))
    r = 0.5 * max(10.0, float(pcd_mm))
    ang0 = math.radians(float(start_angle_deg))
    for k in range(n):
        theta = ang0 + (2.0 * math.pi * k) / n
        pts.append(origin + u_dir * (r * math.cos(theta)) + v_dir * (r * math.sin(theta)))
    return pts


def _make_local_countersink_bolt(spec: str, length_mm: float) -> Tuple[Part.Shape, str, str]:
    s = THREAD_SPECS[spec]
    hs = HOLE_SERIES_SPECS[spec]
    d = float(s["major"])
    L = max(6.0, float(length_mm))
    c_d = float(hs["csink_d"])
    c_h = float(hs["csink_h"])

    # Flat countersunk head spans z = [-c_h, 0.0]; shank spans z = [-L, -c_h]
    cone = Part.makeCone(0.5 * d, 0.5 * c_d, c_h, FreeCAD.Vector(0.0, 0.0, -c_h))
    hex_sock = _make_hex_prism(max(1.5, 0.65 * d), 0.72 * c_h, z0=-0.72 * c_h)
    cone = cone.cut(hex_sock)
    shank_len = max(1.0, L - c_h)
    shank = Part.makeCylinder(0.5 * d, shank_len, FreeCAD.Vector(0.0, 0.0, -L))
    return cone.fuse(shank), f"ISO 10642 Flat SHCS {spec} × {L:g}", "ISO 10642"


def _make_local_bolt_shape(head_type: str, spec: str, length_mm: float) -> Tuple[Part.Shape, str, str]:
    s = THREAD_SPECS[spec]
    d = float(s["major"])
    L = max(6.0, float(length_mm))
    ht = head_type.lower().strip()
    if ht == "iso10642_fshcs":
        return _make_local_countersink_bolt(spec, L)
    if ht == "iso4017_hex_bolt":
        head = _make_hex_prism(s["hex_af"], s["hex_h"], z0=0.0)
        shank = Part.makeCylinder(0.5 * d, L, FreeCAD.Vector(0.0, 0.0, -L))
        return head.fuse(shank), f"ISO 4017 Hex Bolt {spec} × {L:g}", "ISO 4017"
    # Default: ISO 4762 SHCS
    head = Part.makeCylinder(0.5 * s["shcs_d"], s["shcs_h"])
    sock = _make_hex_prism(max(1.5, 0.80 * d), 0.56 * s["shcs_h"], z0=0.45 * s["shcs_h"])
    head = head.cut(sock)
    shank = Part.makeCylinder(0.5 * d, L, FreeCAD.Vector(0.0, 0.0, -L))
    return head.fuse(shank), f"ISO 4762 SHCS {spec} × {L:g}", "ISO 4762"


def _make_local_washer_shape(spec: str, outer_d: Optional[float] = None) -> Tuple[Part.Shape, str, str]:
    s = THREAD_SPECS[spec]
    d = float(s["major"])
    od = float(outer_d) if outer_d is not None else float(s["washer_od"])
    wt = float(s["washer_t"])
    outer = Part.makeCylinder(0.5 * od, wt)
    inner = Part.makeCylinder(0.5 * (d + 0.4), wt + 2.0, FreeCAD.Vector(0.0, 0.0, -1.0))
    std = "ISO 7092" if outer_d is not None and od < float(s["washer_od"]) - 0.1 else "ISO 7089"
    lbl = f"{std} Washer {spec} (Ø{od:g})"
    return outer.cut(inner), lbl, std


def _make_local_nut_shape(spec: str) -> Tuple[Part.Shape, str, str]:
    s = THREAD_SPECS[spec]
    nut = _make_hex_prism(s["hex_af"], s["nut_h"], z0=0.0)
    bore = Part.makeCylinder(0.5 * s["tap_drill"], s["nut_h"] + 2.0, FreeCAD.Vector(0.0, 0.0, -1.0))
    return nut.cut(bore), f"ISO 4032 Hex Nut {spec}", "ISO 4032"


def _build_preset_plates(
    doc,
    preset: str,
    spec: str,
    pcd_mm: float,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> Tuple[List[Any], FreeCAD.Vector, FreeCAD.Vector, List[Tuple[float, float, float]]]:
    s = THREAD_SPECS[spec]
    d = float(s["major"])
    clamp_dir = FreeCAD.Vector(0.0, 0.0, -1.0)

    if preset == "lap_plates_through_nut":
        t_p = max(10.0, 1.25 * d)
        lx = max(120.0, float(pitch_x_mm) + 4.5 * d + 28.0)
        wy = max(80.0, float(pitch_y_mm) + 4.5 * d)

        top_box = Part.makeBox(lx, wy, t_p, FreeCAD.Vector(-0.5 * lx - 14.0, -0.5 * wy, t_p))
        bot_box = Part.makeBox(lx, wy, t_p, FreeCAD.Vector(-0.5 * lx + 14.0, -0.5 * wy, 0.0))

        top_obj = doc.addObject("Part::Feature", "UpperLapPlate_Src")
        top_obj.Label = "Upper Splice Plate"
        top_obj.Shape = top_box

        bot_obj = doc.addObject("Part::Feature", "LowerLapPlate_Src")
        bot_obj.Label = "Lower Splice Plate"
        bot_obj.Shape = bot_box
        doc.recompute()
        origin = FreeCAD.Vector(0.0, 0.0, 2.0 * t_p)
        return [top_obj, bot_obj], origin, clamp_dir, [(0.30, 0.52, 0.76), (0.46, 0.50, 0.56)]

    # Default: "flange_blind_tapped" stepped industrial cover flange + blind housing base
    t_top = max(12.0, 1.6 * d)
    t_bot = max(22.0, 3.0 * d)
    od = max(90.0, float(pcd_mm) + 3.8 * d)
    bore_d = max(16.0, float(pcd_mm) - 4.8 * d)
    hub_d = min(od - 2.6 * d, max(bore_d + 12.0, float(pcd_mm) - 2.4 * d))

    flange_disk = Part.makeCylinder(0.5 * od, t_top, FreeCAD.Vector(0.0, 0.0, t_bot))
    if hub_d > bore_d + 4.0:
        hub = Part.makeCylinder(0.5 * hub_d, 14.0, FreeCAD.Vector(0.0, 0.0, t_bot + t_top))
        flange_disk = flange_disk.fuse(hub)
    flange_bore = Part.makeCylinder(0.5 * bore_d, t_top + 20.0, FreeCAD.Vector(0.0, 0.0, t_bot - 2.0))
    flange_shape = flange_disk.cut(flange_bore)

    base_disk = Part.makeCylinder(0.5 * od, t_bot, FreeCAD.Vector(0.0, 0.0, 0.0))
    base_bore = Part.makeCylinder(0.5 * bore_d, t_bot + 4.0, FreeCAD.Vector(0.0, 0.0, -2.0))
    base_shape = base_disk.cut(base_bore)

    top_obj = doc.addObject("Part::Feature", "UpperFlange_Src")
    top_obj.Label = "Upper Cover Flange"
    top_obj.Shape = flange_shape

    bot_obj = doc.addObject("Part::Feature", "LowerHousing_Src")
    bot_obj.Label = "Lower Blind Housing"
    bot_obj.Shape = base_shape
    doc.recompute()
    origin = FreeCAD.Vector(0.0, 0.0, t_bot + t_top)
    return [top_obj, bot_obj], origin, clamp_dir, [(0.28, 0.50, 0.74), (0.43, 0.47, 0.53)]


def build_bolted_connection(
    doc,
    preset: str = "flange_blind_tapped",
    solids: Optional[List[Any]] = None,
    origin: Optional[FreeCAD.Vector] = None,
    clamp_dir: Optional[FreeCAD.Vector] = None,
    spec: str = "M8",
    grade: str = "8.8",
    head_type: str = "iso4762_shcs",
    head_recess: str = "counterbore",
    termination: str = "blind_tapped",
    clearance_fit: str = "medium",
    pattern_mode: str = "bolt_circle",
    bolt_count: int = 8,
    pcd_mm: float = 110.0,
    start_angle_deg: float = 0.0,
    rect_nx: int = 2,
    rect_ny: int = 2,
    pitch_x_mm: float = 80.0,
    pitch_y_mm: float = 60.0,
    add_top_washer: bool = True,
    add_bottom_washer: bool = True,
    axial_load_kn: float = 18.0,
    shear_load_kn: float = 6.0,
    section_cutaway: bool = False,
    connection_name: str = "BoltedConnection",
) -> Tuple[Any, BoltedConnectionReport]:
    """Generate multi-part clearance/counterbore/tapped Hole Series, auto-sized ISO hardware, and VDI 2230 check."""
    if doc is None:
        raise ValueError("No active document.")

    spec_key = spec if spec in HOLE_SERIES_SPECS else "M8"
    grade_key = grade if grade in BOLT_PROPERTY_CLASSES else "8.8"
    s = THREAD_SPECS[spec_key]
    hs = HOLE_SERIES_SPECS[spec_key]
    d = float(s["major"])
    pitch = float(s["pitch"])

    preset_mode = preset.lower().strip()
    is_preset = preset_mode in ("flange_blind_tapped", "lap_plates_through_nut")

    source_colors: List[Tuple[float, float, float]] = []
    if is_preset:
        src_objs, inferred_origin, inferred_dir, source_colors = _build_preset_plates(
            doc, preset_mode, spec_key, pcd_mm, pitch_x_mm, pitch_y_mm
        )
        eff_origin = FreeCAD.Vector(origin) if origin is not None else inferred_origin
        eff_dir = FreeCAD.Vector(clamp_dir) if clamp_dir is not None else inferred_dir
    else:
        if solids:
            src_objs = [o for o in solids if getattr(o, "Shape", None) is not None and not o.Shape.isNull()]
        else:
            src_objs = [
                o
                for o in doc.Objects
                if getattr(o, "Shape", None) is not None
                and not o.Shape.isNull()
                and getattr(o.Shape, "Volume", 0.0) > 1.0
                and not getattr(o, "Name", "").startswith("BoltedConn")
                and (getattr(o, "ViewObject", None) is None or o.ViewObject.Visibility)
            ]
        if not src_objs:
            raise ValueError("Select at least one solid plate/flange object or choose a Joint preset.")
        eff_dir = FreeCAD.Vector(clamp_dir) if clamp_dir is not None else FreeCAD.Vector(0.0, 0.0, -1.0)
        eff_dir.normalize()
        if origin is not None:
            eff_origin = FreeCAD.Vector(origin)
        else:
            xs = [o.Shape.BoundBox.Center.x for o in src_objs]
            ys = [o.Shape.BoundBox.Center.y for o in src_objs]
            z_max = max(o.Shape.BoundBox.ZMax for o in src_objs)
            eff_origin = FreeCAD.Vector(sum(xs) / len(xs), sum(ys) / len(ys), z_max)

        for idx_o, o in enumerate(src_objs):
            col = (0.34, 0.52, 0.72) if idx_o == 0 else (0.48, 0.52, 0.58)
            vo = getattr(o, "ViewObject", None)
            if vo is not None:
                try:
                    sc = vo.ShapeColor
                    col = (float(sc[0]), float(sc[1]), float(sc[2]))
                except Exception:
                    pass
            source_colors.append(col)

    u_dir, v_dir, w_dir = _orthonormal_basis(eff_dir)
    rot_z_up = FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), -w_dir)

    bolt_pts = generate_bolt_pattern_points(
        eff_origin,
        w_dir,
        pattern_mode=pattern_mode,
        count=bolt_count,
        pcd_mm=pcd_mm,
        start_angle_deg=start_angle_deg,
        rect_nx=rect_nx,
        rect_ny=rect_ny,
        pitch_x_mm=pitch_x_mm,
        pitch_y_mm=pitch_y_mm,
        source_obj=src_objs[0],
    )
    if not bolt_pts:
        raise ValueError("No bolt locations generated for the requested pattern.")
    n_bolts = len(bolt_pts)

    # Probe plate stack at first bolt point (and fallback to origin)
    layers = discover_plate_stack(src_objs, bolt_pts[0], w_dir, probe_offset_mm=max(6.0, 0.8 * d))
    if not layers:
        layers = discover_plate_stack(src_objs, eff_origin, w_dir, probe_offset_mm=max(6.0, 0.8 * d))
    if not layers:
        raise ValueError("Selected solids do not intersect the clamp axis.")

    # Coerce head recess when flat countersunk head is active
    recess_mode = "countersink" if head_type == "iso10642_fshcs" else head_recess.lower().strip()
    term_mode = termination.lower().strip()
    fit_key = clearance_fit if clearance_fit in ("close", "medium", "loose") else "medium"
    clear_d = float(hs[fit_key])

    top_layer = layers[0]
    bot_layer = layers[-1]
    t_entry_top = top_layer.t_enter_mm
    t_exit_last = bot_layer.t_exit_mm
    total_grip = round(t_exit_last - t_entry_top, 2)

    # Recess geometry on top plate
    cbore_h_eff = 0.0
    csink_h_eff = 0.0
    t_bolt_seat = t_entry_top
    top_washer_used = bool(add_top_washer) and recess_mode != "countersink"
    eff_top_washer_od = float(s["washer_od"])

    if recess_mode == "counterbore" and top_layer.thickness_mm > 2.0:
        cbore_h_eff = min(float(hs["cbore_h"]), round(0.70 * top_layer.thickness_mm, 2))
        if top_washer_used:
            eff_top_washer_od = min(float(s["washer_od"]), round(float(hs["cbore_d"]) - 0.8, 1))
        t_head_floor = t_entry_top + cbore_h_eff
        t_bolt_seat = t_head_floor - (float(s["washer_t"]) if top_washer_used else 0.0)
    elif recess_mode == "countersink" and top_layer.thickness_mm > 1.5:
        csink_h_eff = min(float(hs["csink_h"]), round(0.82 * top_layer.thickness_mm, 2))
        top_washer_used = False
        t_bolt_seat = t_entry_top
    else:
        t_bolt_seat = t_entry_top - (float(s["washer_t"]) if top_washer_used else 0.0)

    # Determine auto-sized standard bolt length & thread engagement
    if term_mode == "blind_tapped":
        bot_t = bot_layer.thickness_mm
        t_tap_start = bot_layer.t_enter_mm
        max_len = (t_exit_last - t_bolt_seat) - 1.5
        desired_eng = max(1.35 * d, min(2.2 * d, 0.78 * bot_t))
        min_len = (t_tap_start - t_bolt_seat) + desired_eng
        bolt_len = select_standard_bolt_length(min_len, max_length_mm=max(8.0, max_len))
        thread_eng = max(0.0, min(bot_t - 1.0, (t_bolt_seat + bolt_len) - t_tap_start))
        cone_h = 0.30 * float(s["tap_drill"])
        tap_cyl_depth = min(max(3.0, bot_t - cone_h - 1.2), max(thread_eng + 2.0, 1.5 * d))
    else:
        nut_h = float(s["nut_h"])
        bot_wt = float(s["washer_t"]) if add_bottom_washer else 0.0
        protrusion = max(2.0, 2.0 * pitch)
        min_len = (t_exit_last - t_bolt_seat) + bot_wt + nut_h + protrusion
        bolt_len = select_standard_bolt_length(min_len)
        thread_eng = nut_h

    # Build group container
    conn_grp = doc.addObject("App::DocumentObjectGroup", connection_name)
    conn_grp.Label = f"{connection_name} ({n_bolts}× {spec_key} × {bolt_len:g})"

    # Prepare cutaway inspection block (90° front-right quadrant: u > 0, v < 0)
    cutaway_solid: Optional[Part.Shape] = None
    if section_cutaway:
        u_max = max(220.0, float(pcd_mm) + 200.0)
        z_Span = max(220.0, total_grip + 180.0)
        q_local = Part.makeBox(u_max, u_max, z_Span, FreeCAD.Vector(0.0, -u_max, -0.5 * z_Span))
        # Orient right-handed basis (u_dir, v_dir, -w_dir)
        mat = FreeCAD.Matrix(
            u_dir.x, v_dir.x, -w_dir.x, eff_origin.x,
            u_dir.y, v_dir.y, -w_dir.y, eff_origin.y,
            u_dir.z, v_dir.z, -w_dir.z, eff_origin.z,
            0.0, 0.0, 0.0, 1.0,
        )
        q_local.transformShape(mat)
        cutaway_solid = q_local

    # Machine exact Hole Series into each plate layer
    tapped_plate_obj = None
    thread_rings: List[Part.Shape] = []
    tap_callout = f"{n_bolts}× {spec_key}x{pitch:g} 6H"

    src_color_map = {getattr(o, "Name", str(i)): source_colors[min(i, len(source_colors) - 1)] for i, o in enumerate(src_objs)}

    for idx_layer, layer in enumerate(layers):
        is_top = idx_layer == 0
        is_last = idx_layer == len(layers) - 1
        cutters: List[Part.Shape] = []
        callout_parts: List[str] = []

        if is_last and term_mode == "blind_tapped":
            tap_d = float(s["tap_drill"])
            cone_h = 0.30 * tap_d
            callout = (
                f"{n_bolts}× Ø{tap_d:g} THRU → {tap_callout} DEPTH {tap_cyl_depth:.1f} mm"
                if len(layers) == 1
                else f"{n_bolts}× Ø{tap_d:g} ↧{tap_cyl_depth:.1f} | {spec_key}x{pitch:g}-6H"
            )
            layer.hole_callout = callout

            for pt in bolt_pts:
                pt_entry = pt + w_dir * (layer.t_enter_mm - 0.5)
                c_tap = Part.makeCylinder(0.5 * tap_d, tap_cyl_depth + 0.5, pt_entry, w_dir)
                tip_pt = pt + w_dir * (layer.t_enter_mm + tap_cyl_depth)
                cone = Part.makeCone(0.5 * tap_d, 0.05, cone_h, tip_pt, w_dir)
                cutters.append(c_tap.fuse(cone))

                # Cyan cosmetic thread rings inside tapped zone
                n_rings = max(4, min(10, int(round(thread_eng / max(pitch, 0.6)))))
                for kr in range(n_rings):
                    t_r = layer.t_enter_mm + 1.0 + (kr + 0.5) * (max(2.0, thread_eng - 1.5) / n_rings)
                    thread_rings.append(Part.makeCircle(0.5 * d, pt + w_dir * t_r, w_dir))
        else:
            callout_parts.append(f"{n_bolts}× Ø{clear_d:g} THRU ({fit_key})")
            if is_top and recess_mode == "counterbore" and cbore_h_eff > 0.2:
                callout_parts.append(f"⌴ Ø{hs['cbore_d']:g} ↧{cbore_h_eff:.1f}")
            elif is_top and recess_mode == "countersink" and csink_h_eff > 0.2:
                callout_parts.append(f"⌵ Ø{hs['csink_d']:g} × 90°")
            layer.hole_callout = " | ".join(callout_parts)

            for pt in bolt_pts:
                pt_start = pt + w_dir * (layer.t_enter_mm - 0.8)
                bore = Part.makeCylinder(0.5 * clear_d, layer.thickness_mm + 1.6, pt_start, w_dir)
                c_hole = bore
                if is_top and recess_mode == "counterbore" and cbore_h_eff > 0.2:
                    pt_cb = pt + w_dir * (layer.t_enter_mm - 0.5)
                    cb = Part.makeCylinder(0.5 * float(hs["cbore_d"]), cbore_h_eff + 0.5, pt_cb, w_dir)
                    c_hole = c_hole.fuse(cb)
                elif is_top and recess_mode == "countersink" and csink_h_eff > 0.2:
                    c_top_d = 2.0 * (0.5 * float(hs["csink_d"]) + 0.5)
                    pt_cs = pt + w_dir * (layer.t_enter_mm - 0.5)
                    cs = Part.makeCone(0.5 * c_top_d, 0.5 * clear_d, csink_h_eff + 0.5, pt_cs, w_dir)
                    c_hole = c_hole.fuse(cs)
                cutters.append(c_hole)

        new_shape = layer.obj.Shape.cut(Part.makeCompound(cutters))
        if cutaway_solid is not None:
            try:
                new_shape = new_shape.cut(cutaway_solid)
            except Exception:
                pass

        plate_feat = doc.addObject("Part::Feature", f"{connection_name}_Plate_{idx_layer + 1}")
        plate_feat.Label = f"{layer.label} [Machined]"
        plate_feat.Shape = new_shape
        if getattr(plate_feat, "ViewObject", None) is not None:
            col = src_color_map.get(getattr(layer.obj, "Name", ""), (0.36, 0.52, 0.72))
            plate_feat.ViewObject.ShapeColor = col
        if is_last and term_mode == "blind_tapped":
            tapped_plate_obj = plate_feat
            _ensure_prop(plate_feat, "App::PropertyBool", "Threaded", "Thread", True)
            _ensure_prop(plate_feat, "App::PropertyString", "ThreadSize", "Thread", f"{spec_key}x{pitch:g}")
            _ensure_prop(plate_feat, "App::PropertyString", "ThreadClass", "Thread", "6H")
            _ensure_prop(plate_feat, "App::PropertyFloat", "Diameter", "Thread", d)
            _ensure_prop(plate_feat, "App::PropertyString", "DepthType", "Thread", "Dimension")
            _ensure_prop(plate_feat, "App::PropertyFloat", "Depth", "Thread", round(tap_cyl_depth, 2))
            _ensure_prop(plate_feat, "App::PropertyString", "CosmeticThreadCallout", "Thread", f"{n_bolts}X {spec_key}x{pitch:g} 6H DEPTH {tap_cyl_depth:.1f} mm")

        conn_grp.addObject(plate_feat)
        if getattr(layer.obj, "ViewObject", None) is not None:
            layer.obj.ViewObject.Visibility = False
        if is_preset:
            # Remove temporary unmachined preset source once drilled solid replaces it
            try:
                doc.removeObject(layer.obj.Name)
            except Exception:
                pass

    # Add cyan cosmetic thread overlay if blind-tapped
    if thread_rings:
        cos_obj = doc.addObject("Part::Feature", f"{connection_name}_CosmeticThreads")
        cos_obj.Label = f"Cosmetic Threads ({n_bolts}× {spec_key}-6H)"
        cos_obj.Shape = Part.makeCompound(thread_rings)
        if getattr(cos_obj, "ViewObject", None) is not None:
            try:
                cos_obj.ViewObject.LineColor = (0.12, 0.85, 0.98)
                cos_obj.ViewObject.LineWidth = 1.6
            except Exception:
                pass
        conn_grp.addObject(cos_obj)

    # Create 3D Fastener Stack (Bolts, Washers, Hex Nuts)
    bom_items: List[BoltedBomItem] = []
    steel_g_per_mm3 = 7.85e-3  # g / mm^3

    bolt_shape_local, bolt_label, bolt_std = _make_local_bolt_shape(head_type, spec_key, bolt_len)
    bolt_unit_g = round(abs(bolt_shape_local.Volume) * steel_g_per_mm3, 2)
    bom_items.append(BoltedBomItem(1, bolt_label, bolt_std, n_bolts, bolt_unit_g, round(n_bolts * bolt_unit_g, 2)))

    top_washer_local = None
    if top_washer_used:
        top_washer_local, tw_label, tw_std = _make_local_washer_shape(spec_key, outer_d=eff_top_washer_od)
        tw_unit_g = round(abs(top_washer_local.Volume) * steel_g_per_mm3, 2)
        bom_items.append(BoltedBomItem(len(bom_items) + 1, tw_label, tw_std, n_bolts, tw_unit_g, round(n_bolts * tw_unit_g, 2)))

    bot_washer_local = None
    nut_local = None
    if term_mode == "through_nut":
        if add_bottom_washer:
            bot_washer_local, bw_label, bw_std = _make_local_washer_shape(spec_key)
            bw_unit_g = round(abs(bot_washer_local.Volume) * steel_g_per_mm3, 2)
            bom_items.append(BoltedBomItem(len(bom_items) + 1, bw_label, bw_std, n_bolts, bw_unit_g, round(n_bolts * bw_unit_g, 2)))
        nut_local, nut_label, nut_std = _make_local_nut_shape(spec_key)
        nut_unit_g = round(abs(nut_local.Volume) * steel_g_per_mm3, 2)
        bom_items.append(BoltedBomItem(len(bom_items) + 1, nut_label, nut_std, n_bolts, nut_unit_g, round(n_bolts * nut_unit_g, 2)))

    for k, pt in enumerate(bolt_pts):
        b_obj = doc.addObject("Part::Feature", f"{connection_name}_Bolt_{k + 1}")
        b_obj.Label = f"{bolt_label} #{k + 1}"
        b_obj.Shape = bolt_shape_local
        b_obj.Placement = FreeCAD.Placement(pt + w_dir * t_bolt_seat, rot_z_up)
        if getattr(b_obj, "ViewObject", None) is not None:
            b_obj.ViewObject.ShapeColor = (0.78, 0.81, 0.86)
        conn_grp.addObject(b_obj)

        if top_washer_local is not None:
            w1_obj = doc.addObject("Part::Feature", f"{connection_name}_TopWasher_{k + 1}")
            w1_obj.Label = f"Top Washer {spec_key} #{k + 1}"
            w1_obj.Shape = top_washer_local
            w1_obj.Placement = FreeCAD.Placement(pt + w_dir * (t_bolt_seat + float(s["washer_t"])), rot_z_up)
            if getattr(w1_obj, "ViewObject", None) is not None:
                w1_obj.ViewObject.ShapeColor = (0.86, 0.74, 0.44)
            conn_grp.addObject(w1_obj)

        if bot_washer_local is not None:
            w2_obj = doc.addObject("Part::Feature", f"{connection_name}_BotWasher_{k + 1}")
            w2_obj.Label = f"Bottom Washer {spec_key} #{k + 1}"
            w2_obj.Shape = bot_washer_local
            w2_obj.Placement = FreeCAD.Placement(pt + w_dir * (t_exit_last + float(s["washer_t"])), rot_z_up)
            if getattr(w2_obj, "ViewObject", None) is not None:
                w2_obj.ViewObject.ShapeColor = (0.86, 0.74, 0.44)
            conn_grp.addObject(w2_obj)

        if nut_local is not None:
            bot_wt_eff = float(s["washer_t"]) if bot_washer_local is not None else 0.0
            n_obj = doc.addObject("Part::Feature", f"{connection_name}_HexNut_{k + 1}")
            n_obj.Label = f"ISO 4032 Nut {spec_key} #{k + 1}"
            n_obj.Shape = nut_local
            n_obj.Placement = FreeCAD.Placement(pt + w_dir * (t_exit_last + bot_wt_eff + float(s["nut_h"])), rot_z_up)
            if getattr(n_obj, "ViewObject", None) is not None:
                n_obj.ViewObject.ShapeColor = (0.64, 0.68, 0.74)
            conn_grp.addObject(n_obj)

    vdi = evaluate_bolted_joint_vdi2230(
        spec=spec_key,
        bolt_count=n_bolts,
        grade=grade_key,
        head_type=head_type,
        thread_engagement_mm=thread_eng,
        axial_load_kn=axial_load_kn,
        shear_load_kn=shear_load_kn,
    )
    total_mass_g = round(sum(item.total_mass_g for item in bom_items), 2)

    doc.recompute()
    report = BoltedConnectionReport(
        connection_name=conn_grp.Label,
        spec=spec_key,
        head_type=head_type,
        head_recess=recess_mode,
        termination=term_mode,
        clearance_fit=fit_key,
        bolt_length_mm=float(bolt_len),
        bolt_count=n_bolts,
        total_grip_mm=total_grip,
        thread_engagement_mm=round(thread_eng, 2),
        layers=layers,
        bom_items=bom_items,
        total_hardware_mass_g=total_mass_g,
        vdi_check=vdi,
    )
    return conn_grp, report


def export_bolted_joint_csv(report: BoltedConnectionReport, filepath: str) -> str:
    """Export hardware BOM + Hole-Series callout table to CSV."""
    with open(filepath, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Section", "Item / Layer", "Specification / Hole Callout", "Standard / Thickness", "Qty", "Unit Mass (g)", "Total Mass (g)"])
        for item in report.bom_items:
            w.writerow(["Hardware BOM", f"#{item.item_no}", item.part_label, item.standard, item.quantity, f"{item.unit_mass_g:.2f}", f"{item.total_mass_g:.2f}"])
        for idx, layer in enumerate(report.layers):
            w.writerow(["Hole Series", f"Plate {idx + 1}: {layer.label}", layer.hole_callout, f"t = {layer.thickness_mm:.2f} mm", report.bolt_count, "", ""])
        if report.vdi_check is not None:
            v = report.vdi_check
            w.writerow(["VDI 2230", f"Class {v.grade} ({v.status})", f"T_install = {v.tightening_torque_nm:.1f} N.m | F_M = {v.preload_per_bolt_kn:.1f} kN", f"SF_yield={v.sf_yield:.2f} SF_clamp={v.sf_clamp:.2f} SF_slip={v.sf_slip:.2f}", v.bolt_count, "", f"{report.total_hardware_mass_g:.2f}"])
    return filepath


def _build_stack_svg(report: BoltedConnectionReport) -> str:
    w_svg, h_svg = 520, 220
    cx = 210.0
    svg_parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w_svg} {h_svg}' width='100%' height='220' style='background:#0f172a;border-radius:6px'>",
    ]
    total_t = max(12.0, sum(l.thickness_mm for l in report.layers))
    scale = 115.0 / total_t
    y_cur = 52.0
    plate_fills = ["#3b82f6", "#64748b", "#475569", "#334155"]
    for idx, layer in enumerate(report.layers):
        ph = max(14.0, layer.thickness_mm * scale)
        col = plate_fills[idx % len(plate_fills)]
        svg_parts.append(f"<rect x='70' y='{y_cur:.1f}' width='112' height='{ph:.1f}' fill='{col}' stroke='#020617' stroke-width='1.2'/>")
        svg_parts.append(f"<rect x='238' y='{y_cur:.1f}' width='112' height='{ph:.1f}' fill='{col}' stroke='#020617' stroke-width='1.2'/>")
        svg_parts.append(f"<text x='362' y='{y_cur + 0.55 * ph:.1f}' fill='#e2e8f0' font-size='11' font-family='sans-serif'>{_html.escape(layer.label[:20])} ({layer.thickness_mm:.1f} mm)</text>")
        y_cur += ph
    # Bolt head, shank, nut/thread schematic
    svg_parts.append(f"<rect x='{cx - 24:.1f}' y='28' width='48' height='18' rx='3' fill='#f59e0b' stroke='#020617' stroke-width='1.4'/>")
    svg_parts.append(f"<rect x='{cx - 12:.1f}' y='46' width='24' height='{max(30.0, y_cur - 38.0):.1f}' fill='#cbd5e1' stroke='#020617' stroke-width='1.4'/>")
    if report.termination == "through_nut":
        svg_parts.append(f"<rect x='{cx - 22:.1f}' y='{y_cur:.1f}' width='44' height='14' rx='2' fill='#f59e0b' stroke='#020617' stroke-width='1.4'/>")
    else:
        svg_parts.append(f"<line x1='{cx - 12:.1f}' y1='{y_cur - 18:.1f}' x2='{cx + 12:.1f}' y2='{y_cur - 18:.1f}' stroke='#38bdf8' stroke-width='2' stroke-dasharray='3,2'/>")
    svg_parts.append("</svg>")
    return "\n".join(svg_parts)


def export_bolted_joint_html(report: BoltedConnectionReport, filepath: str) -> str:
    """Export printable HTML + SVG engineering sheet with Hole-Series callouts, BOM, and VDI 2230 verification."""
    v = report.vdi_check or evaluate_bolted_joint_vdi2230(report.spec, report.bolt_count)
    badge_bg = {"PASS": "#16a34a", "WARN": "#d97706", "FAIL": "#dc2626"}.get(v.status, "#334155")

    bom_rows = "".join(
        f"<tr><td>#{it.item_no}</td><td>{_html.escape(it.part_label)}</td><td>{_html.escape(it.standard)}</td>"
        f"<td>{it.quantity}×</td><td>{it.unit_mass_g:.2f} g</td><td>{it.total_mass_g:.2f} g</td></tr>"
        for it in report.bom_items
    )
    hole_rows = "".join(
        f"<tr><td>Plate {idx + 1}: {_html.escape(ly.label)}</td><td>{ly.thickness_mm:.2f} mm</td><td><code>{_html.escape(ly.hole_callout)}</code></td></tr>"
        for idx, ly in enumerate(report.layers)
    )
    svg_markup = _build_stack_svg(report)

    doc_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{_html.escape(report.connection_name)} — VDI 2230 Report</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:940px;margin:28px auto;color:#0f172a;line-height:1.45}}
h1{{margin:0 0 6px;font-size:22px}} .badge{{display:inline-block;padding:3px 10px;border-radius:999px;color:#fff;font-weight:700;background:{badge_bg}}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}} .card{{border:1px solid #cbd5e1;border-radius:8px;padding:12px}}
table{{width:100%;border-collapse:collapse;margin:10px 0 18px;font-size:13px}}
th,td{{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}} th{{background:#f1f5f9}}
</style></head><body>
<h1>Smart Bolted Connection &amp; Hole-Series Sheet <span class="badge">VDI 2230: {v.status}</span></h1>
<p><b>Connection:</b> {_html.escape(report.connection_name)} &nbsp;|&nbsp; <b>Total Grip:</b> {report.total_grip_mm:.2f} mm &nbsp;|&nbsp; <b>Bolt Length:</b> {report.bolt_length_mm:g} mm &nbsp;|&nbsp; <b>Hardware Mass:</b> {report.total_hardware_mass_g:.1f} g</p>
<div class="grid">
  <div class="card"><h3>VDI 2230 / ISO 898-1 Preload &amp; Safety</h3>
    <p><b>Property Class:</b> {v.grade} (A<sub>s</sub> = {v.stress_area_mm2:.2f} mm²)<br>
    <b>Installation Torque:</b> {v.tightening_torque_nm:.1f} N·m<br>
    <b>Nominal Preload:</b> {v.preload_per_bolt_kn:.2f} kN/bolt ({v.total_clamp_kn:.1f} kN total)<br>
    <b>Residual Clamp Force:</b> {v.residual_clamp_kn:.1f} kN under F<sub>A</sub>={v.axial_load_kn:.1f} kN, F<sub>Q</sub>={v.shear_load_kn:.1f} kN<br>
    <b>Safety Factors:</b> SF<sub>yield</sub>={v.sf_yield:.2f} &bull; SF<sub>clamp</sub>={v.sf_clamp:.2f} &bull; SF<sub>slip</sub>={v.sf_slip:.2f}<br>
    <b>Advisory:</b> {_html.escape(v.advisory)}</p>
  </div>
  <div class="card"><h3>Cross-Section Stack Schematic</h3>{svg_markup}</div>
</div>
<h3>Multi-Part Hole-Series Machining Schedule</h3>
<table><thead><tr><th>Clamped Layer</th><th>Thickness</th><th>Machining Callout</th></tr></thead><tbody>{hole_rows}</tbody></table>
<h3>Fastener Hardware Bill of Materials</h3>
<table><thead><tr><th>Item</th><th>Description</th><th>Standard</th><th>Qty</th><th>Unit Mass</th><th>Total Mass</th></tr></thead><tbody>{bom_rows}</tbody></table>
</body></html>"""
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return filepath
