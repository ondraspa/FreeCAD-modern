# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 29 — Power Transmission Studio: parametric involute spur, helical & epicyclic
planetary gears, synchronous timing pulleys & wrapped 3D belt drives, DIN 6885 keyways,
ISO 6336 bending/pitting checks, and synchronous belt tension checks.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
import html as _html
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import FreeCAD
import Part


# ---------------------------------------------------------------------------
# Engineering Material & Synchronous Belt Catalogs
# ---------------------------------------------------------------------------

GEAR_MATERIALS: Dict[str, Dict[str, Any]] = {
    "steel_16mncr5": {
        "name": "16MnCr5 Case-Hardened Steel",
        "e_gpa": 210.0,
        "nu": 0.30,
        "sigma_flim_mpa": 430.0,
        "sigma_hlim_mpa": 1500.0,
        "density_g_cm3": 7.85,
        "color_rgb": (0.66, 0.71, 0.77),
    },
    "steel_c45": {
        "name": "C45 Normalized Carbon Steel",
        "e_gpa": 206.0,
        "nu": 0.30,
        "sigma_flim_mpa": 260.0,
        "sigma_hlim_mpa": 680.0,
        "density_g_cm3": 7.85,
        "color_rgb": (0.56, 0.61, 0.68),
    },
    "bronze_cusn12": {
        "name": "CuSn12 Gear Bronze",
        "e_gpa": 105.0,
        "nu": 0.34,
        "sigma_flim_mpa": 140.0,
        "sigma_hlim_mpa": 420.0,
        "density_g_cm3": 8.80,
        "color_rgb": (0.82, 0.63, 0.30),
    },
    "alu_6061_t6": {
        "name": "6061-T6 Anodized Aluminum",
        "e_gpa": 69.0,
        "nu": 0.33,
        "sigma_flim_mpa": 110.0,
        "sigma_hlim_mpa": 310.0,
        "density_g_cm3": 2.70,
        "color_rgb": (0.76, 0.80, 0.85),
    },
    "pom_delrin": {
        "name": "POM-C / Acetal Homopolymer",
        "e_gpa": 3.1,
        "nu": 0.35,
        "sigma_flim_mpa": 38.0,
        "sigma_hlim_mpa": 72.0,
        "density_g_cm3": 1.41,
        "color_rgb": (0.91, 0.92, 0.94),
    },
    "pa12_nylon": {
        "name": "PA12 / SLS Nylon",
        "e_gpa": 1.8,
        "nu": 0.38,
        "sigma_flim_mpa": 28.0,
        "sigma_hlim_mpa": 54.0,
        "density_g_cm3": 1.02,
        "color_rgb": (0.25, 0.27, 0.30),
    },
}

TIMING_BELT_PROFILES: Dict[str, Dict[str, Any]] = {
    "GT2_2M": {
        "name": "GT2 (2.0 mm Pitch)",
        "pitch_mm": 2.0,
        "tooth_depth_mm": 0.75,
        "tooth_radius_mm": 0.55,
        "pld_mm": 0.254,
        "belt_thickness_mm": 1.38,
        "default_width_mm": 6.0,
        "specific_cap_n_per_mm": 18.0,
    },
    "HTD_5M": {
        "name": "HTD 5M (5.0 mm Pitch)",
        "pitch_mm": 5.0,
        "tooth_depth_mm": 2.06,
        "tooth_radius_mm": 1.49,
        "pld_mm": 0.57,
        "belt_thickness_mm": 3.80,
        "default_width_mm": 15.0,
        "specific_cap_n_per_mm": 62.0,
    },
    "HTD_8M": {
        "name": "HTD 8M (8.0 mm Pitch)",
        "pitch_mm": 8.0,
        "tooth_depth_mm": 3.36,
        "tooth_radius_mm": 2.40,
        "pld_mm": 0.686,
        "belt_thickness_mm": 6.00,
        "default_width_mm": 25.0,
        "specific_cap_n_per_mm": 115.0,
    },
    "T5_5M": {
        "name": "T5 Metric (5.0 mm Pitch)",
        "pitch_mm": 5.0,
        "tooth_depth_mm": 1.20,
        "tooth_radius_mm": 0.80,
        "pld_mm": 0.50,
        "belt_thickness_mm": 2.20,
        "default_width_mm": 10.0,
        "specific_cap_n_per_mm": 40.0,
    },
}


def din6885_keyway_dims(bore_d_mm: float) -> Tuple[float, float]:
    """Return DIN 6885-1 parallel key width b and hub keyway slot depth t2 (mm)."""
    d = float(bore_d_mm)
    if d <= 8.0:
        return (2.0, 1.0)
    if d <= 10.0:
        return (3.0, 1.4)
    if d <= 12.0:
        return (4.0, 1.8)
    if d <= 17.0:
        return (5.0, 2.3)
    if d <= 22.0:
        return (6.0, 2.8)
    if d <= 30.0:
        return (8.0, 3.3)
    if d <= 38.0:
        return (10.0, 3.3)
    if d <= 44.0:
        return (12.0, 3.3)
    return (14.0, 3.8)


def _format_bore_callout(bore_d_mm: float, bore_type: str) -> str:
    if bore_type == "solid" or bore_d_mm <= 1.0:
        return "Solid / Pilot"
    if bore_type == "din6885_keyway":
        b_kw, t2 = din6885_keyway_dims(bore_d_mm)
        return f"Ø{bore_d_mm:.1f} H7 + DIN 6885 {b_kw:.0f}×{t2:.1f}"
    if bore_type == "d_flat":
        return f"Ø{bore_d_mm:.1f} H7 D-Shaft ({0.88 * bore_d_mm:.1f} mm)"
    return f"Ø{bore_d_mm:.1f} H7 Plain"


def _cut_shaft_bore(
    solid: Part.Shape,
    bore_d_mm: float,
    bore_type: str,
    height_mm: float,
) -> Part.Shape:
    """Cut central bore with optional DIN 6885 parallel keyway or D-flat from solid."""
    if bore_type == "solid" or bore_d_mm <= 1.0:
        return solid
    r_b = 0.5 * float(bore_d_mm)
    h_cut = float(height_mm) + 4.0
    z_bot = -2.0
    cyl = Part.makeCylinder(r_b, h_cut, FreeCAD.Vector(0.0, 0.0, z_bot))
    if bore_type == "d_flat":
        clip = Part.makeBox(
            2.0 * r_b,
            2.4 * r_b,
            h_cut,
            FreeCAD.Vector(-r_b, -1.2 * r_b, z_bot),
        )
        # Keep material past x = +0.76 * r_b as the D-flat chord
        d_box = Part.makeBox(
            1.76 * r_b + 1.0,
            2.4 * r_b + 2.0,
            h_cut,
            FreeCAD.Vector(-r_b - 1.0, -1.2 * r_b - 1.0, z_bot),
        )
        cyl = cyl.common(clip).common(d_box)
        return solid.cut(cyl)
    res = solid.cut(cyl)
    if bore_type == "din6885_keyway":
        b_kw, t2 = din6885_keyway_dims(bore_d_mm)
        kw_box = Part.makeBox(
            r_b + t2,
            b_kw,
            h_cut,
            FreeCAD.Vector(0.0, -0.5 * b_kw, z_bot),
        )
        res = res.cut(kw_box)
    return res


# ---------------------------------------------------------------------------
# Engineering Verification Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class Iso6336GearCheck:
    status: str
    ratio_u: float
    center_distance_mm: float
    contact_ratio_alpha: float
    overlap_ratio_beta: float
    total_contact_ratio: float
    torque_pinion_nm: float
    torque_wheel_nm: float
    rpm_out: float
    pitch_velocity_ms: float
    ft_n: float
    fr_n: float
    fa_n: float
    sigma_f1_mpa: float
    sigma_f2_mpa: float
    sf_1: float
    sf_2: float
    sigma_h_mpa: float
    sh: float
    summary: str


@dataclass
class TimingBeltDriveCheck:
    status: str
    ratio_u: float
    belt_profile: str
    belt_teeth: int
    belt_pitch_length_mm: float
    exact_center_distance_mm: float
    wrap_angle_small_deg: float
    teeth_in_mesh: int
    belt_speed_ms: float
    effective_pull_n: float
    tight_tension_n: float
    slack_tension_n: float
    shaft_load_n: float
    sf_belt: float
    summary: str


@dataclass
class TransmissionPartRow:
    item_id: str
    name: str
    spec: str
    pitch_diam_mm: float
    outer_diam_mm: float
    bore_callout: str
    mass_g: float


@dataclass
class PowerTransmissionReport:
    mode: str
    group_name: str
    ratio: float
    center_distance_mm: float
    total_mass_g: float
    parts: List[TransmissionPartRow] = field(default_factory=list)
    gear_check: Optional[Iso6336GearCheck] = None
    belt_check: Optional[TimingBeltDriveCheck] = None


# ---------------------------------------------------------------------------
# Exact Involute Gear Geometry Builder (Spur, Helical & Internal Ring)
# ---------------------------------------------------------------------------

def _polar_v(r: float, theta: float, z: float = 0.0) -> FreeCAD.Vector:
    return FreeCAD.Vector(r * math.cos(theta), r * math.sin(theta), z)


def _inv_angle(alpha_rad: float) -> float:
    return math.tan(alpha_rad) - alpha_rad


def _build_involute_gear_wire(
    teeth: int,
    module_mm: float,
    pressure_angle_deg: float,
    helix_angle_deg: float,
    profile_shift_x: float,
    backlash_mm: float,
    is_internal: bool,
    phase_angle_rad: float,
    z_plane: float = 0.0,
) -> Part.Wire:
    z = max(8, int(teeth))
    beta = math.radians(helix_angle_deg)
    cos_b = max(0.35, math.cos(beta))
    m_t = float(module_mm) / cos_b
    alpha_n = math.radians(pressure_angle_deg)
    alpha_t = math.atan(math.tan(alpha_n) / cos_b)

    r_p = 0.5 * m_t * z
    r_b = r_p * math.cos(alpha_t)
    if is_internal:
        r_a = r_p + float(module_mm) * (1.25 + profile_shift_x)
        r_f = max(1.0, r_p - float(module_mm) * (1.0 - profile_shift_x))
    else:
        r_a = r_p + float(module_mm) * (1.0 + profile_shift_x)
        r_f = max(1.0, r_p - float(module_mm) * (1.25 - profile_shift_x))

    # Avoid pointed/self-crossing tooth tips when profile shift is positive on small pinions
    backlash_ang = float(backlash_mm) / (2.0 * max(r_p, 1.0))
    theta_p = (math.pi + 4.0 * profile_shift_x * math.tan(alpha_n)) / (2.0 * z) + (
        backlash_ang if is_internal else -backlash_ang
    )
    theta_b = min(0.90 * math.pi / z, max(0.15 * math.pi / z, theta_p + _inv_angle(alpha_t)))

    min_psi_tip = 0.08 / float(z)
    while r_a > r_b + 0.05:
        alpha_a = math.acos(min(1.0, r_b / r_a))
        psi_tip = theta_b - _inv_angle(alpha_a)
        if psi_tip >= min_psi_tip:
            break
        r_a = 0.5 * (r_a + max(r_b, r_p))
        if r_a - max(r_b, r_p) < 0.02:
            break

    r_start = max(r_b, r_f)
    edges: List[Part.Edge] = []
    n_samples = 7

    def _psi_at_r(rad: float) -> float:
        if rad <= r_b + 1.0e-7:
            return theta_b
        ang = math.acos(min(1.0, r_b / rad))
        return theta_b - _inv_angle(ang)

    psi_root = theta_b if r_f < r_start - 1.0e-4 else _psi_at_r(r_start)

    for k in range(z):
        gamma_k = phase_angle_rad + (2.0 * math.pi * k) / float(z)
        gamma_next = phase_angle_rad + (2.0 * math.pi * (k + 1)) / float(z)

        # 1. Optional straight radial flank below base circle
        if r_f < r_start - 1.0e-4:
            p_rf = _polar_v(r_f, gamma_k - theta_b, z_plane)
            p_rb = _polar_v(r_start, gamma_k - theta_b, z_plane)
            edges.append(Part.LineSegment(p_rf, p_rb).toShape())

        # 2. Right involute flank (root/base -> tip, monotonically increasing angle)
        right_pts: List[FreeCAD.Vector] = []
        for si in range(n_samples):
            rr = r_start + (r_a - r_start) * (si / float(n_samples - 1))
            psi = _psi_at_r(rr)
            right_pts.append(_polar_v(rr, gamma_k - psi, z_plane))
        bs_r = Part.BSplineCurve()
        bs_r.interpolate(right_pts)
        edges.append(bs_r.toShape())

        # 3. Outer top land circular arc
        psi_a = _psi_at_r(r_a)
        p_tip_r = right_pts[-1]
        p_tip_mid = _polar_v(r_a, gamma_k, z_plane)
        p_tip_l = _polar_v(r_a, gamma_k + psi_a, z_plane)
        if psi_a > 1.0e-4:
            edges.append(Part.Arc(p_tip_r, p_tip_mid, p_tip_l).toShape())
        elif p_tip_r.distanceToPoint(p_tip_l) > 1.0e-4:
            edges.append(Part.LineSegment(p_tip_r, p_tip_l).toShape())

        # 4. Left involute flank (tip -> base/root, monotonically increasing angle)
        left_pts: List[FreeCAD.Vector] = [p_tip_l]
        for si in range(1, n_samples):
            rr = r_a - (r_a - r_start) * (si / float(n_samples - 1))
            psi = _psi_at_r(rr)
            left_pts.append(_polar_v(rr, gamma_k + psi, z_plane))
        bs_l = Part.BSplineCurve()
        bs_l.interpolate(left_pts)
        edges.append(bs_l.toShape())

        # 5. Optional straight radial segment down to root circle
        if r_f < r_start - 1.0e-4:
            p_lb = left_pts[-1]
            p_lf = _polar_v(r_f, gamma_k + theta_b, z_plane)
            edges.append(Part.LineSegment(p_lb, p_lf).toShape())
        else:
            p_lf = left_pts[-1]

        # 6. Root land circular arc connecting to next tooth
        t0 = gamma_k + psi_root
        t1 = gamma_next - psi_root
        p_next_rf = _polar_v(r_f, t1, z_plane)
        if t1 - t0 > 1.0e-4:
            p_root_mid = _polar_v(r_f, 0.5 * (t0 + t1), z_plane)
            edges.append(Part.Arc(p_lf, p_root_mid, p_next_rf).toShape())
        elif p_lf.distanceToPoint(p_next_rf) > 1.0e-4:
            edges.append(Part.LineSegment(p_lf, p_next_rf).toShape())

    return Part.Wire(edges)


def build_involute_gear_solid(
    teeth: int,
    module_mm: float = 2.0,
    pressure_angle_deg: float = 20.0,
    helix_angle_deg: float = 0.0,
    face_width_mm: float = 15.0,
    profile_shift_x: float = 0.0,
    backlash_mm: float = 0.04,
    bore_d_mm: float = 12.0,
    bore_type: str = "din6885_keyway",
    hub_d_mm: float = 0.0,
    hub_h_mm: float = 0.0,
    is_internal: bool = False,
    ring_rim_thickness_mm: float = 8.0,
    phase_angle_rad: float = 0.0,
) -> Part.Shape:
    """Build a valid OCCT 3D involute gear solid (spur, helical loft, or internal ring)."""
    z = max(8, int(teeth))
    w_face = max(2.0, float(face_width_mm))
    beta = math.radians(helix_angle_deg)
    cos_b = max(0.35, math.cos(beta))
    m_t = float(module_mm) / cos_b
    r_p = 0.5 * m_t * z

    wire0 = _build_involute_gear_wire(
        teeth=z,
        module_mm=float(module_mm),
        pressure_angle_deg=float(pressure_angle_deg),
        helix_angle_deg=float(helix_angle_deg),
        profile_shift_x=float(profile_shift_x),
        backlash_mm=float(backlash_mm),
        is_internal=is_internal,
        phase_angle_rad=float(phase_angle_rad),
        z_plane=0.0,
    )

    if abs(helix_angle_deg) <= 0.05 or is_internal:
        face0 = Part.Face(wire0)
        gear_solid = face0.extrude(FreeCAD.Vector(0.0, 0.0, w_face))
    else:
        twist_deg = math.degrees(w_face * math.tan(beta) / max(r_p, 1.0))
        n_sec = max(4, min(9, int(math.ceil(abs(twist_deg) / 4.0)) + 1))
        wires: List[Part.Wire] = []
        for si in range(n_sec):
            frac = si / float(n_sec - 1)
            w_copy = wire0.copy()
            w_copy.rotate(FreeCAD.Vector(0.0, 0.0, 0.0), FreeCAD.Vector(0.0, 0.0, 1.0), twist_deg * frac)
            w_copy.translate(FreeCAD.Vector(0.0, 0.0, w_face * frac))
            wires.append(w_copy)
        gear_solid = Part.makeLoft(wires, True, False)

    if is_internal:
        r_a_cut = r_p + float(module_mm) * (1.25 + profile_shift_x)
        r_outer = r_a_cut + max(3.0, float(ring_rim_thickness_mm))
        outer_cyl = Part.makeCylinder(r_outer, w_face)
        return outer_cyl.cut(gear_solid)

    eff_hub_h = max(0.0, float(hub_h_mm))
    if float(hub_d_mm) > float(bore_d_mm) + 2.5 and eff_hub_h > 0.2:
        # Clamp hub below root diameter so it never overlaps root fillet cleanly
        r_f = max(2.0, r_p - float(module_mm) * (1.25 - profile_shift_x))
        r_hub = min(0.5 * float(hub_d_mm), max(0.5 * float(bore_d_mm) + 2.0, r_f - 0.8))
        if r_hub > 0.5 * float(bore_d_mm) + 1.5:
            hub_cyl = Part.makeCylinder(r_hub, w_face + eff_hub_h)
            gear_solid = gear_solid.fuse(hub_cyl)
        else:
            eff_hub_h = 0.0
    else:
        eff_hub_h = 0.0

    return _cut_shaft_bore(gear_solid, float(bore_d_mm), bore_type, w_face + eff_hub_h)


# ---------------------------------------------------------------------------
# Synchronous Timing Pulley & Wrapped 3D Timing Belt Builders
# ---------------------------------------------------------------------------

def build_timing_pulley_solid(
    teeth: int,
    profile_id: str = "HTD_5M",
    belt_width_mm: float = 15.0,
    bore_d_mm: float = 10.0,
    bore_type: str = "din6885_keyway",
    add_flanges: bool = True,
    hub_h_mm: float = 8.0,
    phase_angle_rad: float = 0.0,
) -> Part.Shape:
    """Build a synchronous timing pulley with curvilinear/trapezoidal pockets, dual retention flanges & bore/keyway."""
    prof = TIMING_BELT_PROFILES.get(profile_id, TIMING_BELT_PROFILES["HTD_5M"])
    z = max(12, int(teeth))
    pitch = float(prof["pitch_mm"])
    d_p = z * pitch / math.pi
    r_o = max(3.5, 0.5 * d_p - float(prof["pld_mm"]))
    r_root = max(2.0, r_o - float(prof["tooth_depth_mm"]))
    flange_t = 1.6 if add_flanges else 0.0
    w_body = max(3.0, float(belt_width_mm) + 1.2)
    z_bot = flange_t
    tot_w = w_body + 2.0 * flange_t

    # Fast single-wire 2D grooved perimeter profile (monotonic CCW angles)
    d_th = 2.0 * math.pi / float(z)
    half_pocket = min(0.32 * d_th, max(0.18 * d_th, (float(prof["tooth_radius_mm"]) / max(r_o, 1.0))))
    half_flat = 0.55 * half_pocket
    edges: List[Part.Edge] = []
    for k in range(z):
        ang_c = phase_angle_rad + k * d_th
        ang_next = phase_angle_rad + (k + 1) * d_th
        p0 = _polar_v(r_o, ang_c - half_pocket, z_bot)
        p1 = _polar_v(r_root, ang_c - half_flat, z_bot)
        p2 = _polar_v(r_root, ang_c, z_bot)
        p3 = _polar_v(r_root, ang_c + half_flat, z_bot)
        p4 = _polar_v(r_o, ang_c + half_pocket, z_bot)
        p5 = _polar_v(r_o, 0.5 * (ang_c + half_pocket + ang_next - half_pocket), z_bot)
        p6 = _polar_v(r_o, ang_next - half_pocket, z_bot)
        edges.append(Part.LineSegment(p0, p1).toShape())
        edges.append(Part.Arc(p1, p2, p3).toShape())
        edges.append(Part.LineSegment(p3, p4).toShape())
        edges.append(Part.Arc(p4, p5, p6).toShape())

    pulley = Part.Face(Part.Wire(edges)).extrude(FreeCAD.Vector(0.0, 0.0, w_body))

    if add_flanges:
        r_flange = 0.5 * d_p + max(1.6, 0.35 * pitch)
        f_bot = Part.makeCylinder(r_flange, flange_t, FreeCAD.Vector(0.0, 0.0, 0.0))
        f_top = Part.makeCylinder(r_flange, flange_t, FreeCAD.Vector(0.0, 0.0, z_bot + w_body))
        pulley = pulley.fuse(f_bot).fuse(f_top)

    eff_hub_h = max(0.0, float(hub_h_mm))
    if eff_hub_h > 0.5 and (0.5 * float(bore_d_mm) + 4.5) < (r_root - 0.8):
        r_hub = min(r_root - 0.8, max(0.5 * float(bore_d_mm) + 4.5, 0.62 * r_root))
        hub = Part.makeCylinder(r_hub, eff_hub_h, FreeCAD.Vector(0.0, 0.0, tot_w))
        pulley = pulley.fuse(hub)
        tot_w += eff_hub_h

    return _cut_shaft_bore(pulley, float(bore_d_mm), bore_type, tot_w)


def _stadium_loop_wire(c2_x: float, r1: float, r2: float, z_plane: float) -> Part.Wire:
    """Build exact tangent closed stadium loop around (0, 0) [r1] and (c2_x, 0) [r2]."""
    cos_b = max(-0.92, min(0.92, (r1 - r2) / max(c2_x, 1.0e-4)))
    beta = math.acos(cos_b)  # in (0, pi)
    p1_top = _polar_v(r1, beta, z_plane)
    p1_left = _polar_v(r1, math.pi, z_plane)
    p1_bot = _polar_v(r1, 2.0 * math.pi - beta, z_plane)

    p2_top = FreeCAD.Vector(c2_x + r2 * math.cos(beta), r2 * math.sin(beta), z_plane)
    p2_right = FreeCAD.Vector(c2_x + r2, 0.0, z_plane)
    p2_bot = FreeCAD.Vector(c2_x + r2 * math.cos(beta), -r2 * math.sin(beta), z_plane)

    e1 = Part.LineSegment(p2_top, p1_top).toShape()
    e2 = Part.Arc(p1_top, p1_left, p1_bot).toShape()
    e3 = Part.LineSegment(p1_bot, p2_bot).toShape()
    e4 = Part.Arc(p2_bot, p2_right, p2_top).toShape()
    return Part.Wire([e1, e2, e3, e4])


def build_wrapped_timing_belt_solid(
    z1: int,
    z2: int,
    center_distance_mm: float,
    profile_id: str = "HTD_5M",
    belt_width_mm: float = 15.0,
    z_offset_mm: float = 1.6,
) -> Part.Shape:
    """Build a closed synchronous 3D timing belt solid wrapped around both pulley pitch diameters."""
    prof = TIMING_BELT_PROFILES.get(profile_id, TIMING_BELT_PROFILES["HTD_5M"])
    pitch = float(prof["pitch_mm"])
    r1_p = 0.5 * z1 * pitch / math.pi
    r2_p = 0.5 * z2 * pitch / math.pi
    t_back = max(1.0, float(prof["belt_thickness_mm"]) - 0.55 * float(prof["tooth_depth_mm"]))
    r1_in = max(2.0, r1_p - float(prof["pld_mm"]) - 0.25 * float(prof["tooth_depth_mm"]))
    r2_in = max(2.0, r2_p - float(prof["pld_mm"]) - 0.25 * float(prof["tooth_depth_mm"]))
    r1_out = r1_in + t_back + 0.55 * float(prof["tooth_depth_mm"])
    r2_out = r2_in + t_back + 0.55 * float(prof["tooth_depth_mm"])

    c_eff = max(float(center_distance_mm), r1_p + r2_p + 6.0)
    z0 = float(z_offset_mm)
    bw = float(belt_width_mm)
    w_outer = _stadium_loop_wire(c_eff, r1_out, r2_out, z0)
    w_inner = _stadium_loop_wire(c_eff, r1_in, r2_in, z0 - 0.5)
    outer_sol = Part.Face(w_outer).extrude(FreeCAD.Vector(0.0, 0.0, bw))
    inner_sol = Part.Face(w_inner).extrude(FreeCAD.Vector(0.0, 0.0, bw + 1.0))
    return outer_sol.cut(inner_sol)


# ---------------------------------------------------------------------------
# ISO 6336 Gear Stress & Timing Belt Engineering Evaluators
# ---------------------------------------------------------------------------

def evaluate_gear_pair_iso6336(
    z1: int,
    z2: int,
    module_mm: float = 2.0,
    pressure_angle_deg: float = 20.0,
    helix_angle_deg: float = 0.0,
    face_width_mm: float = 16.0,
    mat1_id: str = "steel_16mncr5",
    mat2_id: str = "steel_c45",
    power_kw: float = 1.5,
    rpm_in: float = 1450.0,
    ka_factor: float = 1.25,
    is_internal: bool = False,
    load_share_branches: int = 1,
) -> Iso6336GearCheck:
    """Evaluate ISO 6336-2 pitting (sigma_H / S_H) & ISO 6336-3 root bending (sigma_F / S_F)."""
    m1 = GEAR_MATERIALS.get(mat1_id, GEAR_MATERIALS["steel_16mncr5"])
    m2 = GEAR_MATERIALS.get(mat2_id, GEAR_MATERIALS["steel_c45"])

    z_1 = max(8, int(z1))
    z_2 = max(10, int(z2))
    beta = math.radians(abs(float(helix_angle_deg)))
    cos_b = max(0.45, math.cos(beta))
    m_n = max(0.3, float(module_mm))
    m_t = m_n / cos_b
    alpha_n = math.radians(float(pressure_angle_deg))
    alpha_t = math.atan(math.tan(alpha_n) / cos_b)

    d1 = z_1 * m_t
    d2 = z_2 * m_t
    u = z_2 / float(z_1)
    if is_internal:
        center_mm = 0.5 * abs(d2 - d1)
    else:
        center_mm = 0.5 * (d1 + d2)

    r_p1, r_b1, r_a1 = 0.5 * d1, 0.5 * d1 * math.cos(alpha_t), 0.5 * d1 + m_n
    r_p2, r_b2, r_a2 = 0.5 * d2, 0.5 * d2 * math.cos(alpha_t), 0.5 * d2 + m_n
    pb_t = math.pi * m_t * math.cos(alpha_t)
    len_loA = (
        math.sqrt(max(0.0, r_a1**2 - r_b1**2))
        + math.sqrt(max(0.0, r_a2**2 - r_b2**2))
        - center_mm * math.sin(alpha_t)
    )
    eps_alpha = max(0.95, abs(len_loA) / max(pb_t, 1.0e-4))
    eps_beta = (float(face_width_mm) * math.sin(beta)) / (math.pi * m_n)
    eps_gamma = eps_alpha + eps_beta

    rpm_eff = max(1.0, float(rpm_in))
    t1_nm = 9549.3 * float(power_kw) / rpm_eff
    t2_nm = t1_nm * u * 0.98
    rpm_out = rpm_eff / u
    v_ms = (math.pi * d1 * rpm_eff) / 60000.0

    n_branches = max(1, int(load_share_branches))
    branch_share = 1.0 if n_branches == 1 else (1.12 / float(n_branches))  # ISO planetary unequal load sharing Km
    ft_n = (2000.0 * t1_nm * branch_share) / max(d1, 1.0)
    fr_n = ft_n * math.tan(alpha_t)
    fa_n = ft_n * math.tan(beta)

    # ISO 6336-1 application/dynamic/face factors
    kv = 1.0 + 0.025 * min(25.0, v_ms)
    k_load = float(ka_factor) * kv * (1.12 if abs(helix_angle_deg) <= 0.1 else 1.08)

    # Lewis / ISO form factor Y_Fa * Y_Sa approximation and helix Y_beta factor
    y_f1 = 2.15 + 11.5 / float(z_1)
    y_f2 = 2.10 + 11.5 / float(z_2)
    y_eps = 0.25 + 0.75 / max(1.0, eps_alpha)
    y_beta = max(0.75, 1.0 - min(30.0, abs(float(helix_angle_deg))) / 120.0)

    b_eff = max(2.0, float(face_width_mm))
    sigma_f1 = (ft_n * k_load / (b_eff * m_n)) * y_f1 * y_eps * y_beta
    sigma_f2 = (ft_n * k_load / (b_eff * m_n)) * y_f2 * y_eps * y_beta
    sf_1 = (float(m1["sigma_flim_mpa"]) * 1.15) / max(sigma_f1, 0.1)
    sf_2 = (float(m2["sigma_flim_mpa"]) * 1.15) / max(sigma_f2, 0.1)

    # ISO 6336-2 surface contact (Hertzian) stress
    e1 = float(m1["e_gpa"]) * 1000.0
    nu1 = float(m1["nu"])
    e2 = float(m2["e_gpa"]) * 1000.0
    nu2 = float(m2["nu"])
    z_e = math.sqrt(1.0 / (math.pi * ((1.0 - nu1**2) / e1 + (1.0 - nu2**2) / e2)))
    z_h = math.sqrt((2.0 * math.cos(beta)) / (math.cos(alpha_t) ** 2 * math.tan(alpha_t)))
    z_eps = math.sqrt(max(0.45, (4.0 - min(eps_alpha, 2.2)) / 3.0))
    u_eff = max(0.15, (u - 1.0) / max(1.0, u)) if is_internal else ((u + 1.0) / max(u, 0.2))
    sigma_h = z_e * z_h * z_eps * math.sqrt((ft_n * k_load * u_eff) / max(b_eff * d1, 1.0))

    sh_lim = min(float(m1["sigma_hlim_mpa"]), float(m2["sigma_hlim_mpa"]))
    sh = sh_lim / max(sigma_h, 0.1)

    min_sf = min(sf_1, sf_2)
    if min_sf >= 1.40 and sh >= 1.10:
        status = "PASS"
    elif min_sf >= 1.00 and sh >= 0.90:
        status = "WARN"
    else:
        status = "FAIL"

    summary = (
        f"Ratio u={u:.2f}:1 | a={center_mm:.2f} mm | ε_γ={eps_gamma:.2f} | "
        f"T1={t1_nm:.1f} N·m → T2={t2_nm:.1f} N·m | σ_F={max(sigma_f1, sigma_f2):.0f} MPa (SF={min_sf:.2f}) | "
        f"σ_H={sigma_h:.0f} MPa (SH={sh:.2f}) [{status}]"
    )
    return Iso6336GearCheck(
        status=status,
        ratio_u=round(u, 3),
        center_distance_mm=round(center_mm, 3),
        contact_ratio_alpha=round(eps_alpha, 3),
        overlap_ratio_beta=round(eps_beta, 3),
        total_contact_ratio=round(eps_gamma, 3),
        torque_pinion_nm=round(t1_nm, 2),
        torque_wheel_nm=round(t2_nm, 2),
        rpm_out=round(rpm_out, 1),
        pitch_velocity_ms=round(v_ms, 2),
        ft_n=round(ft_n, 1),
        fr_n=round(fr_n, 1),
        fa_n=round(fa_n, 1),
        sigma_f1_mpa=round(sigma_f1, 1),
        sigma_f2_mpa=round(sigma_f2, 1),
        sf_1=round(sf_1, 2),
        sf_2=round(sf_2, 2),
        sigma_h_mpa=round(sigma_h, 1),
        sh=round(sh, 2),
        summary=summary,
    )


def evaluate_timing_belt_drive(
    z1: int,
    z2: int,
    profile_id: str = "HTD_5M",
    belt_width_mm: float = 15.0,
    nominal_center_mm: float = 140.0,
    power_kw: float = 1.5,
    rpm_in: float = 1450.0,
    ka_factor: float = 1.25,
) -> TimingBeltDriveCheck:
    """Compute exact integer-tooth synchronous belt length, exact center distance & tension check."""
    prof = TIMING_BELT_PROFILES.get(profile_id, TIMING_BELT_PROFILES["HTD_5M"])
    z_1 = max(12, int(z1))
    z_2 = max(12, int(z2))
    pitch = float(prof["pitch_mm"])
    d1 = z_1 * pitch / math.pi
    d2 = z_2 * pitch / math.pi
    u = z_2 / float(z_1)

    c_nom = max(float(nominal_center_mm), 0.52 * (d1 + d2) + 8.0)
    l_approx = 2.0 * c_nom + 0.5 * math.pi * (d2 + d1) + ((d2 - d1) ** 2) / max(4.0 * c_nom, 1.0)
    z_belt = max(z_1 + z_2, int(round(l_approx / pitch)))
    l_pitch = z_belt * pitch

    # Solve exact center distance from quadratic formula B = L - pi/2*(D+d)
    b_term = l_pitch - 0.5 * math.pi * (d2 + d1)
    disc = max(0.0, b_term**2 - 2.0 * (d2 - d1) ** 2)
    c_exact = max(0.51 * (d1 + d2) + 4.0, (b_term + math.sqrt(disc)) / 4.0)

    sin_half = min(0.95, abs(d2 - d1) / (2.0 * c_exact))
    wrap_small_deg = 180.0 - 2.0 * math.degrees(math.asin(sin_half))
    teeth_mesh = max(1, int(math.floor(z_1 * (wrap_small_deg / 360.0))))

    rpm_eff = max(1.0, float(rpm_in))
    belt_v_ms = (math.pi * d1 * rpm_eff) / 60000.0
    fe_n = (1000.0 * float(power_kw) * float(ka_factor)) / max(belt_v_ms, 0.25)
    t_slack = 0.22 * fe_n
    t_tight = fe_n + t_slack
    f_shaft = math.sqrt(t_tight**2 + t_slack**2 + 2.0 * t_tight * t_slack * math.cos(math.radians(180.0 - wrap_small_deg)))

    mesh_factor = min(1.0, teeth_mesh / 6.0)
    belt_allow_n = float(prof["specific_cap_n_per_mm"]) * max(3.0, float(belt_width_mm)) * mesh_factor
    sf_belt = belt_allow_n / max(t_tight, 1.0)

    if sf_belt >= 1.35 and teeth_mesh >= 6:
        status = "PASS"
    elif sf_belt >= 1.00 and teeth_mesh >= 4:
        status = "WARN"
    else:
        status = "FAIL"

    summary = (
        f"{prof['name']} {z_belt}T (L={l_pitch:.1f} mm) | u={u:.2f}:1 | C={c_exact:.2f} mm | "
        f"TIM={teeth_mesh} teeth | Fe={fe_n:.0f} N | Shaft={f_shaft:.0f} N | SF={sf_belt:.2f} [{status}]"
    )
    return TimingBeltDriveCheck(
        status=status,
        ratio_u=round(u, 3),
        belt_profile=str(prof["name"]),
        belt_teeth=z_belt,
        belt_pitch_length_mm=round(l_pitch, 2),
        exact_center_distance_mm=round(c_exact, 2),
        wrap_angle_small_deg=round(wrap_small_deg, 1),
        teeth_in_mesh=teeth_mesh,
        belt_speed_ms=round(belt_v_ms, 2),
        effective_pull_n=round(fe_n, 1),
        tight_tension_n=round(t_tight, 1),
        slack_tension_n=round(t_slack, 1),
        shaft_load_n=round(f_shaft, 1),
        sf_belt=round(sf_belt, 2),
        summary=summary,
    )


# ---------------------------------------------------------------------------
# Parametric 3D Assembly Builder & Reports
# ---------------------------------------------------------------------------

def build_power_transmission_drive(
    doc: Any,
    mode: str = "spur_pair",
    z1: int = 18,
    z2: int = 42,
    module_mm: float = 2.0,
    pressure_angle_deg: float = 20.0,
    helix_angle_deg: float = 18.0,
    face_width_mm: float = 16.0,
    planet_count: int = 3,
    belt_profile: str = "HTD_5M",
    belt_width_mm: float = 15.0,
    nominal_center_mm: float = 140.0,
    bore1_mm: float = 12.0,
    bore2_mm: float = 16.0,
    bore_type: str = "din6885_keyway",
    mat1_id: str = "steel_16mncr5",
    mat2_id: str = "steel_c45",
    power_kw: float = 1.5,
    rpm_in: float = 1450.0,
    ka_factor: float = 1.25,
    drive_name: str = "PowerTransmission",
    origin_xyz_mm: Tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Tuple[Any, PowerTransmissionReport]:
    """Build meshed 3D power transmission components in doc and return verification report."""
    grp = doc.addObject("App::DocumentObjectGroup", drive_name)
    m1 = GEAR_MATERIALS.get(mat1_id, GEAR_MATERIALS["steel_16mncr5"])
    m2 = GEAR_MATERIALS.get(mat2_id, GEAR_MATERIALS["steel_c45"])
    ox, oy, oz = origin_xyz_mm
    parts: List[TransmissionPartRow] = []
    gear_chk: Optional[Iso6336GearCheck] = None
    belt_chk: Optional[TimingBeltDriveCheck] = None

    def _add_part(
        obj_name: str,
        label: str,
        shape: Part.Shape,
        placement_vec: Tuple[float, float, float],
        rgb: Tuple[float, float, float],
        dens_g_cm3: float,
        spec_txt: str,
        d_p: float,
        d_o: float,
        bore_txt: str,
        transp: int = 0,
    ) -> Any:
        obj = doc.addObject("Part::Feature", obj_name)
        obj.Label = label
        obj.Shape = shape
        obj.Placement = FreeCAD.Placement(
            FreeCAD.Vector(ox + placement_vec[0], oy + placement_vec[1], oz + placement_vec[2]),
            FreeCAD.Rotation(),
        )
        grp.addObject(obj)
        if FreeCAD.GuiUp and obj.ViewObject:
            obj.ViewObject.ShapeColor = rgb
            obj.ViewObject.Transparency = transp
        mass_g = (shape.Volume / 1000.0) * dens_g_cm3
        parts.append(
            TransmissionPartRow(
                item_id=f"T{len(parts)+1}",
                name=label,
                spec=spec_txt,
                pitch_diam_mm=round(d_p, 2),
                outer_diam_mm=round(d_o, 2),
                bore_callout=bore_txt,
                mass_g=round(mass_g, 1),
            )
        )
        return obj

    if mode in ("spur_pair", "helical_pair"):
        eff_helix = 0.0 if mode == "spur_pair" else float(helix_angle_deg)
        gear_chk = evaluate_gear_pair_iso6336(
            z1=z1,
            z2=z2,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            helix_angle_deg=eff_helix,
            face_width_mm=face_width_mm,
            mat1_id=mat1_id,
            mat2_id=mat2_id,
            power_kw=power_kw,
            rpm_in=rpm_in,
            ka_factor=ka_factor,
        )
        cos_b = max(0.35, math.cos(math.radians(eff_helix)))
        m_t = float(module_mm) / cos_b
        d1_p = z1 * m_t
        d2_p = z2 * m_t
        center_mm = 0.5 * (d1_p + d2_p)

        s_pinion = build_involute_gear_solid(
            teeth=z1,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            helix_angle_deg=eff_helix,
            face_width_mm=face_width_mm,
            backlash_mm=0.06,
            bore_d_mm=bore1_mm,
            bore_type=bore_type,
            hub_d_mm=bore1_mm * 1.9,
            hub_h_mm=min(10.0, 0.55 * face_width_mm),
            phase_angle_rad=0.0,
        )
        s_wheel = build_involute_gear_solid(
            teeth=z2,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            helix_angle_deg=-eff_helix,
            face_width_mm=face_width_mm,
            backlash_mm=0.06,
            bore_d_mm=bore2_mm,
            bore_type=bore_type,
            hub_d_mm=bore2_mm * 1.8,
            hub_h_mm=min(10.0, 0.55 * face_width_mm),
            phase_angle_rad=math.pi + math.pi / float(max(8, z2)),
        )
        tag = "Spur" if mode == "spur_pair" else f"Helical β={eff_helix:.0f}°"
        _add_part(
            f"{drive_name}_Pinion",
            f"Pinion Z{z1} ({tag})",
            s_pinion,
            (0.0, 0.0, 0.0),
            tuple(m1["color_rgb"]),
            float(m1["density_g_cm3"]),
            f"m={module_mm:.2f}, Z={z1}, {m1['name']}",
            d1_p,
            d1_p + 2.0 * module_mm,
            _format_bore_callout(bore1_mm, bore_type),
        )
        _add_part(
            f"{drive_name}_Wheel",
            f"Driven Wheel Z{z2} ({tag})",
            s_wheel,
            (center_mm, 0.0, 0.0),
            tuple(m2["color_rgb"]),
            float(m2["density_g_cm3"]),
            f"m={module_mm:.2f}, Z={z2}, {m2['name']}",
            d2_p,
            d2_p + 2.0 * module_mm,
            _format_bore_callout(bore2_mm, bore_type),
        )
        ratio_out = gear_chk.ratio_u
        c_dist_out = gear_chk.center_distance_mm

    elif mode == "planetary_stage":
        n_pl = max(2, min(6, int(planet_count)))
        z_sun = max(10, int(z1))
        z_pl = max(10, int(z2))
        z_ring = z_sun + 2 * z_pl
        # Ensure epicyclic assembly condition: (z_sun + z_ring) % n_pl == 0
        rem = (z_sun + z_ring) % n_pl
        if rem != 0:
            z_sun += n_pl - rem
            z_ring = z_sun + 2 * z_pl
        r_carrier = 0.5 * float(module_mm) * (z_sun + z_pl)
        # Planetary fixed-ring carrier ratio: i = 1 + Z_ring / Z_sun
        ratio_pl = 1.0 + z_ring / float(z_sun)

        gear_chk = evaluate_gear_pair_iso6336(
            z1=z_sun,
            z2=z_pl,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            helix_angle_deg=0.0,
            face_width_mm=face_width_mm,
            mat1_id=mat1_id,
            mat2_id=mat2_id,
            power_kw=power_kw,
            rpm_in=rpm_in,
            ka_factor=ka_factor,
            load_share_branches=n_pl,
        )
        gear_chk.ratio_u = round(ratio_pl, 3)
        gear_chk.torque_wheel_nm = round(gear_chk.torque_pinion_nm * ratio_pl * 0.96, 2)
        gear_chk.rpm_out = round(max(1.0, float(rpm_in)) / ratio_pl, 1)
        gear_chk.summary = (
            f"Planetary Zs={z_sun} / {n_pl}×Zp={z_pl} / Zr={z_ring} | Carrier Ratio={ratio_pl:.2f}:1 | "
            f"R_orb={r_carrier:.2f} mm | σ_F={max(gear_chk.sigma_f1_mpa, gear_chk.sigma_f2_mpa):.0f} MPa "
            f"(SF={min(gear_chk.sf_1, gear_chk.sf_2):.2f}) [{gear_chk.status}]"
        )

        s_sun = build_involute_gear_solid(
            teeth=z_sun,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            face_width_mm=face_width_mm,
            backlash_mm=0.06,
            bore_d_mm=bore1_mm,
            bore_type=bore_type,
            phase_angle_rad=0.0,
        )
        _add_part(
            f"{drive_name}_Sun",
            f"Sun Gear Z{z_sun}",
            s_sun,
            (0.0, 0.0, 0.0),
            (0.95, 0.65, 0.16),
            float(m1["density_g_cm3"]),
            f"m={module_mm:.2f}, Z_s={z_sun}",
            z_sun * module_mm,
            (z_sun + 2.0) * module_mm,
            _format_bore_callout(bore1_mm, bore_type),
        )

        pin_bore = max(6.0, min(bore2_mm, 0.42 * z_pl * module_mm))
        for j in range(n_pl):
            phi_j = (2.0 * math.pi * j) / float(n_pl)
            psi_j = phi_j + math.pi + (z_sun * phi_j - math.pi) / float(z_pl)
            s_pl = build_involute_gear_solid(
                teeth=z_pl,
                module_mm=module_mm,
                pressure_angle_deg=pressure_angle_deg,
                face_width_mm=face_width_mm,
                backlash_mm=0.06,
                bore_d_mm=pin_bore,
                bore_type="plain_bore",
                phase_angle_rad=psi_j,
            )
            _add_part(
                f"{drive_name}_Planet_{j+1}",
                f"Planet Gear P{j+1} Z{z_pl}",
                s_pl,
                (r_carrier * math.cos(phi_j), r_carrier * math.sin(phi_j), 0.0),
                tuple(m2["color_rgb"]),
                float(m2["density_g_cm3"]),
                f"m={module_mm:.2f}, Z_p={z_pl}",
                z_pl * module_mm,
                (z_pl + 2.0) * module_mm,
                f"Ø{pin_bore:.1f} Pin",
            )

        ring_phase = ((z_pl + 1) % 2) * (math.pi / float(z_ring))
        s_ring = build_involute_gear_solid(
            teeth=z_ring,
            module_mm=module_mm,
            pressure_angle_deg=pressure_angle_deg,
            face_width_mm=face_width_mm,
            backlash_mm=0.08,
            is_internal=True,
            ring_rim_thickness_mm=max(6.0, 3.2 * module_mm),
            phase_angle_rad=ring_phase,
        )
        _add_part(
            f"{drive_name}_Ring",
            f"Internal Ring Gear Z{z_ring}",
            s_ring,
            (0.0, 0.0, 0.0),
            (0.32, 0.56, 0.84),
            float(m2["density_g_cm3"]),
            f"Internal m={module_mm:.2f}, Z_r={z_ring}",
            z_ring * module_mm,
            (z_ring + 2.5) * module_mm + 2.0 * max(6.0, 3.2 * module_mm),
            "Internal Housing Ring",
            transp=35,
        )

        # Lower carrier spider plate linking planet pins
        r_arm = r_carrier + 0.65 * pin_bore
        carrier_disc = Part.makeCylinder(r_arm, 4.0, FreeCAD.Vector(0.0, 0.0, -5.0))
        carrier_disc = carrier_disc.cut(Part.makeCylinder(0.5 * bore1_mm + 2.0, 8.0, FreeCAD.Vector(0.0, 0.0, -7.0)))
        for j in range(n_pl):
            phi_j = (2.0 * math.pi * j) / float(n_pl)
            pin_c = Part.makeCylinder(
                0.5 * pin_bore,
                face_width_mm + 5.0,
                FreeCAD.Vector(r_carrier * math.cos(phi_j), r_carrier * math.sin(phi_j), -4.0),
            )
            carrier_disc = carrier_disc.fuse(pin_c)
        _add_part(
            f"{drive_name}_Carrier",
            f"Planet Carrier ({n_pl}-Pin)",
            carrier_disc,
            (0.0, 0.0, 0.0),
            (0.28, 0.32, 0.38),
            7.85,
            f"R_orb={r_carrier:.1f} mm ({n_pl} pins)",
            2.0 * r_carrier,
            2.0 * r_arm,
            f"{n_pl}× Ø{pin_bore:.1f} Pins",
            transp=40,
        )
        ratio_out = ratio_pl
        c_dist_out = r_carrier

    else:  # "timing_belt_drive"
        belt_chk = evaluate_timing_belt_drive(
            z1=z1,
            z2=z2,
            profile_id=belt_profile,
            belt_width_mm=belt_width_mm,
            nominal_center_mm=nominal_center_mm,
            power_kw=power_kw,
            rpm_in=rpm_in,
            ka_factor=ka_factor,
        )
        prof = TIMING_BELT_PROFILES.get(belt_profile, TIMING_BELT_PROFILES["HTD_5M"])
        pitch = float(prof["pitch_mm"])
        d1_p = z1 * pitch / math.pi
        d2_p = z2 * pitch / math.pi
        c_exact = belt_chk.exact_center_distance_mm

        s_p1 = build_timing_pulley_solid(
            teeth=z1,
            profile_id=belt_profile,
            belt_width_mm=belt_width_mm,
            bore_d_mm=bore1_mm,
            bore_type=bore_type,
            add_flanges=True,
            hub_h_mm=7.0,
        )
        s_p2 = build_timing_pulley_solid(
            teeth=z2,
            profile_id=belt_profile,
            belt_width_mm=belt_width_mm,
            bore_d_mm=bore2_mm,
            bore_type=bore_type,
            add_flanges=True,
            hub_h_mm=8.0,
        )
        s_belt = build_wrapped_timing_belt_solid(
            z1=z1,
            z2=z2,
            center_distance_mm=c_exact,
            profile_id=belt_profile,
            belt_width_mm=belt_width_mm,
            z_offset_mm=2.2,
        )
        _add_part(
            f"{drive_name}_DriverPulley",
            f"Driver Pulley Z{z1} ({prof['name']})",
            s_p1,
            (0.0, 0.0, 0.0),
            (0.75, 0.80, 0.86),
            2.70,
            f"{prof['name']}, Z={z1}, w={belt_width_mm:.0f} mm",
            d1_p,
            d1_p - 2.0 * float(prof["pld_mm"]),
            _format_bore_callout(bore1_mm, bore_type),
        )
        _add_part(
            f"{drive_name}_DrivenPulley",
            f"Driven Pulley Z{z2} ({prof['name']})",
            s_p2,
            (c_exact, 0.0, 0.0),
            (0.56, 0.62, 0.70),
            2.70,
            f"{prof['name']}, Z={z2}, w={belt_width_mm:.0f} mm",
            d2_p,
            d2_p - 2.0 * float(prof["pld_mm"]),
            _format_bore_callout(bore2_mm, bore_type),
        )
        _add_part(
            f"{drive_name}_TimingBelt",
            f"Synchronous Belt {belt_chk.belt_teeth}T ({prof['name']})",
            s_belt,
            (0.0, 0.0, 0.0),
            (0.16, 0.17, 0.20),
            1.25,
            f"{belt_chk.belt_teeth} teeth, Lp={belt_chk.belt_pitch_length_mm:.1f} mm, b={belt_width_mm:.0f} mm",
            belt_chk.belt_pitch_length_mm / math.pi,
            belt_chk.belt_pitch_length_mm / math.pi,
            "Fiberglass Cord Neoprene",
        )
        ratio_out = belt_chk.ratio_u
        c_dist_out = c_exact

    doc.recompute()
    total_mass = round(sum(r.mass_g for r in parts), 1)
    rep = PowerTransmissionReport(
        mode=mode,
        group_name=grp.Name,
        ratio=round(ratio_out, 3),
        center_distance_mm=round(c_dist_out, 2),
        total_mass_g=total_mass,
        parts=parts,
        gear_check=gear_chk,
        belt_check=belt_chk,
    )
    return grp, rep


def export_power_transmission_csv(report: PowerTransmissionReport, out_path: str) -> str:
    """Export power transmission BOM & stress summary to CSV."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Item", "Component", "Spec", "Pitch_mm", "OD_mm", "Bore_Keyway", "Mass_g"])
        for row in report.parts:
            w.writerow([row.item_id, row.name, row.spec, row.pitch_diam_mm, row.outer_diam_mm, row.bore_callout, row.mass_g])
    return out_path


def export_power_transmission_html(report: PowerTransmissionReport, out_path: str) -> str:
    """Export clean HTML + embedded SVG engineering verification sheet for the gear/belt drive."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    c_dist = max(40.0, float(report.center_distance_mm))
    r1 = max(12.0, 0.5 * (report.parts[0].pitch_diam_mm if report.parts else 36.0))
    r2 = max(15.0, 0.5 * (report.parts[1].pitch_diam_mm if len(report.parts) > 1 else 72.0))
    sc = min(190.0 / max(c_dist + r1 + r2, 60.0), 110.0 / max(r2, 20.0))
    cx1 = 230.0 - 0.5 * c_dist * sc
    cx2 = cx1 + c_dist * sc
    cy = 125.0

    svg_shapes = (
        f"<circle cx='{cx1:.1f}' cy='{cy:.1f}' r='{r1 * sc:.1f}' fill='#bae6fd' fill-opacity='0.45' stroke='#0284c7' stroke-width='2' stroke-dasharray='6,3'/>"
        f"<circle cx='{cx2:.1f}' cy='{cy:.1f}' r='{r2 * sc:.1f}' fill='#fde68a' fill-opacity='0.45' stroke='#d97706' stroke-width='2' stroke-dasharray='6,3'/>"
        f"<line x1='{cx1:.1f}' y1='{cy:.1f}' x2='{cx2:.1f}' y2='{cy:.1f}' stroke='#0f172a' stroke-width='1.5'/>"
        f"<text x='{0.5 * (cx1 + cx2):.1f}' y='{cy - 8:.1f}' text-anchor='middle' font-size='11' font-weight='700' fill='#0f172a'>Center a = {report.center_distance_mm:.2f} mm</text>"
    )
    svg_box = f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 460 250' width='460' height='250'><rect width='460' height='250' rx='8' fill='#f8fafc' stroke='#cbd5e1'/>{svg_shapes}</svg>"

    chk_summary = report.gear_check.summary if report.gear_check else (report.belt_check.summary if report.belt_check else "")
    verdict = report.gear_check.status if report.gear_check else (report.belt_check.status if report.belt_check else "PASS")
    v_col = "#16a34a" if verdict == "PASS" else ("#d97706" if verdict == "WARN" else "#dc2626")

    rows_html = "".join(
        f"<tr><td><b>{_html.escape(r.item_id)}</b></td><td>{_html.escape(r.name)}</td>"
        f"<td>{_html.escape(r.spec)}</td><td style='text-align:right'>{r.pitch_diam_mm:.2f}</td>"
        f"<td style='text-align:right'>{r.outer_diam_mm:.2f}</td><td>{_html.escape(r.bore_callout)}</td>"
        f"<td style='text-align:right'>{r.mass_g:.1f} g</td></tr>"
        for r in report.parts
    )
    std_lbl = "ISO 6336-2 / ISO 6336-3 / DIN 6885" if report.gear_check else "ISO 13050 / HTD Synchronous Drive Spec"
    doc_html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>Power Transmission Verification — {_html.escape(report.group_name)}</title>
<style>
body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 24px 30px; }}
.hdr {{ background: #0f172a; color: #f8fafc; padding: 16px 20px; border-radius: 8px; display:flex; justify-content:space-between; align-items:center; }}
.badge {{ background: {v_col}; color: #fff; padding: 8px 14px; border-radius: 6px; font-weight:700; }}
table {{ width:100%; border-collapse:collapse; margin-top:14px; font-size:12.5px; }}
th, td {{ border:1px solid #cbd5e1; padding:6px 8px; }}
th {{ background:#f1f5f9; text-align:left; }}
</style></head><body>
<div class="hdr"><div><div style="font-size:11px;color:#38bdf8">{std_lbl}</div>
<h2 style="margin:4px 0">{_html.escape(report.group_name)} ({_html.escape(report.mode)})</h2>
<div>Ratio: <b>{report.ratio:.3f}:1</b> | Center: <b>{report.center_distance_mm:.2f} mm</b> | Total Mass: <b>{report.total_mass_g:.1f} g</b></div></div>
<div class="badge">{verdict}</div></div>
<p style="margin-top:14px"><b>Engineering Check:</b> {_html.escape(chk_summary)}</p>
<div style="margin:12px 0">{svg_box}</div>
<table><thead><tr><th>Item</th><th>Component</th><th>Spec / Material</th><th>Pitch Ø (mm)</th><th>Outer Ø (mm)</th><th>Bore &amp; Keyway</th><th>Mass</th></tr></thead>
<tbody>{rows_html}</tbody></table></body></html>"""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return out_path
