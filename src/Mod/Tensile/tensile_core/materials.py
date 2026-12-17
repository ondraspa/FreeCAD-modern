# SPDX-License-Identifier: LGPL-2.1-or-later

"""Architectural membrane, structural cable, and flexible tent pole material library."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class MembraneMaterial:
    """Orthotropic architectural membrane / tent fabric specification."""

    id: str
    name: str
    category: str  # PVC-Polyester, PTFE-Fiberglass, ETFE-Foil, HDPE-Shade, Ripstop-Nylon
    tensile_strength_warp_kn_m: float  # Ultimate tensile strength warp (kN/m)
    tensile_strength_weft_kn_m: float  # Ultimate tensile strength weft (kN/m)
    e_warp_kn_m: float  # Plane-stress membrane stiffness E_w * t (kN/m)
    e_weft_kn_m: float  # Plane-stress membrane stiffness E_f * t (kN/m)
    g_wf_kn_m: float  # In-plane shear stiffness G_wf * t (kN/m)
    nu_wf: float  # Major Poisson ratio (weft strain per warp strain)
    thickness_mm: float
    weight_g_m2: float
    roll_width_m: float
    comp_warp_pct: float  # Typical fabrication compensation % in warp
    comp_weft_pct: float  # Typical fabrication compensation % in weft
    default_prestress_warp_kn_m: float
    default_prestress_weft_kn_m: float
    translucency_pct: float
    safety_factor_uls: float = 5.0
    color_rgb: Tuple[float, float, float] = (0.95, 0.95, 0.92)


@dataclass(frozen=True)
class CableMaterial:
    """Structural tension cable specification (stainless wire rope & spiral strand)."""

    id: str
    name: str
    diameter_mm: float
    metallic_area_mm2: float
    e_gpa: float
    breaking_load_kn: float
    design_load_kn: float
    weight_kg_m: float


@dataclass(frozen=True)
class PoleMaterial:
    """Rigid mast, truss arch, or flexible bending-active tent pole specification."""

    id: str
    name: str
    category: str  # Steel Mast, Aluminum Arch, GFRP Bending Pole, Aluminum Bending Pole
    outer_diam_mm: float
    wall_mm: float  # == outer_diam_mm / 2 for solid rod
    e_gpa: float
    yield_mpa: float
    min_bend_radius_mm: float
    area_mm2: float
    inertia_mm4: float
    weight_kg_m: float

    @property
    def ei_n_m2(self) -> float:
        """Flexural rigidity E*I in N*m^2."""
        # E [GPa = 1e9 N/m^2], I [mm^4 = 1e-12 m^4] => E*I = e_gpa * inertia_mm4 * 1e-3
        return self.e_gpa * self.inertia_mm4 * 1.0e-3

    @property
    def ea_n(self) -> float:
        """Axial rigidity E*A in N."""
        # E [GPa = 1e9 N/m^2], A [mm^2 = 1e-6 m^2] => E*A = e_gpa * area_mm2 * 1e3
        return self.e_gpa * self.area_mm2 * 1.0e3


def _tube_props(outer_d_mm: float, wall_mm: float, density_kg_m3: float) -> Tuple[float, float, float]:
    """Return (area_mm2, inertia_mm4, weight_kg_m) for a circular hollow or solid rod."""
    import math

    r_out = 0.5 * outer_d_mm
    r_in = max(0.0, r_out - wall_mm)
    area = math.pi * (r_out**2 - r_in**2)
    inertia = 0.25 * math.pi * (r_out**4 - r_in**4)
    weight = area * 1.0e-6 * density_kg_m3
    return round(area, 2), round(inertia, 1), round(weight, 3)


MEMBRANE_MATERIALS: List[MembraneMaterial] = [
    MembraneMaterial(
        id="pvc_type1_502",
        name="PVC Type I — Serge Ferrari Precontraint 502 (570 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=50.0,
        tensile_strength_weft_kn_m=50.0,
        e_warp_kn_m=420.0,
        e_weft_kn_m=320.0,
        g_wf_kn_m=35.0,
        nu_wf=0.35,
        thickness_mm=0.45,
        weight_g_m2=570.0,
        roll_width_m=1.80,
        comp_warp_pct=0.8,
        comp_weft_pct=1.4,
        default_prestress_warp_kn_m=1.5,
        default_prestress_weft_kn_m=1.5,
        translucency_pct=14.0,
        safety_factor_uls=5.0,
        color_rgb=(0.95, 0.94, 0.90),
    ),
    MembraneMaterial(
        id="pvc_type2_702",
        name="PVC Type II — Serge Ferrari Precontraint 702 (750 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=60.0,
        tensile_strength_weft_kn_m=60.0,
        e_warp_kn_m=580.0,
        e_weft_kn_m=440.0,
        g_wf_kn_m=45.0,
        nu_wf=0.38,
        thickness_mm=0.62,
        weight_g_m2=750.0,
        roll_width_m=2.67,
        comp_warp_pct=0.9,
        comp_weft_pct=1.5,
        default_prestress_warp_kn_m=2.0,
        default_prestress_weft_kn_m=2.0,
        translucency_pct=12.0,
        safety_factor_uls=5.0,
        color_rgb=(0.96, 0.96, 0.94),
    ),
    MembraneMaterial(
        id="pvc_type3_1002",
        name="PVC Type III — Serge Ferrari Precontraint 1002 S2 (1050 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=84.0,
        tensile_strength_weft_kn_m=80.0,
        e_warp_kn_m=780.0,
        e_weft_kn_m=610.0,
        g_wf_kn_m=58.0,
        nu_wf=0.40,
        thickness_mm=0.78,
        weight_g_m2=1050.0,
        roll_width_m=2.67,
        comp_warp_pct=1.0,
        comp_weft_pct=1.6,
        default_prestress_warp_kn_m=3.0,
        default_prestress_weft_kn_m=3.0,
        translucency_pct=10.0,
        safety_factor_uls=5.0,
        color_rgb=(0.97, 0.97, 0.96),
    ),
    MembraneMaterial(
        id="pvc_type4_1202",
        name="PVC Type IV — Serge Ferrari Precontraint 1202 S2 (1300 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=112.0,
        tensile_strength_weft_kn_m=108.0,
        e_warp_kn_m=1050.0,
        e_weft_kn_m=820.0,
        g_wf_kn_m=72.0,
        nu_wf=0.42,
        thickness_mm=0.98,
        weight_g_m2=1300.0,
        roll_width_m=2.67,
        comp_warp_pct=1.1,
        comp_weft_pct=1.8,
        default_prestress_warp_kn_m=4.0,
        default_prestress_weft_kn_m=4.0,
        translucency_pct=8.0,
        safety_factor_uls=5.0,
        color_rgb=(0.94, 0.95, 0.97),
    ),
    MembraneMaterial(
        id="pvc_type5_1502",
        name="PVC Type V — Serge Ferrari Precontraint 1502 (1550 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=156.0,
        tensile_strength_weft_kn_m=146.0,
        e_warp_kn_m=1380.0,
        e_weft_kn_m=1100.0,
        g_wf_kn_m=90.0,
        nu_wf=0.42,
        thickness_mm=1.20,
        weight_g_m2=1550.0,
        roll_width_m=2.50,
        comp_warp_pct=1.2,
        comp_weft_pct=2.0,
        default_prestress_warp_kn_m=5.0,
        default_prestress_weft_kn_m=5.0,
        translucency_pct=6.0,
        safety_factor_uls=5.0,
        color_rgb=(0.92, 0.93, 0.95),
    ),
    MembraneMaterial(
        id="mehler_type2",
        name="PVC Type II — Mehler Valmex Mehatop F2 (900 g/m2)",
        category="PVC-Polyester",
        tensile_strength_warp_kn_m=80.0,
        tensile_strength_weft_kn_m=76.0,
        e_warp_kn_m=680.0,
        e_weft_kn_m=490.0,
        g_wf_kn_m=48.0,
        nu_wf=0.40,
        thickness_mm=0.72,
        weight_g_m2=900.0,
        roll_width_m=2.50,
        comp_warp_pct=1.0,
        comp_weft_pct=2.2,
        default_prestress_warp_kn_m=2.5,
        default_prestress_weft_kn_m=2.5,
        translucency_pct=11.0,
        safety_factor_uls=5.0,
        color_rgb=(0.96, 0.95, 0.92),
    ),
    MembraneMaterial(
        id="ptfe_sheerfill_2",
        name="PTFE-Fiberglass — Sheerfill II Architectural (1220 g/m2)",
        category="PTFE-Fiberglass",
        tensile_strength_warp_kn_m=124.0,
        tensile_strength_weft_kn_m=106.0,
        e_warp_kn_m=1850.0,
        e_weft_kn_m=1420.0,
        g_wf_kn_m=110.0,
        nu_wf=0.32,
        thickness_mm=0.80,
        weight_g_m2=1220.0,
        roll_width_m=3.20,
        comp_warp_pct=0.4,
        comp_weft_pct=1.2,
        default_prestress_warp_kn_m=4.5,
        default_prestress_weft_kn_m=4.5,
        translucency_pct=13.0,
        safety_factor_uls=5.0,
        color_rgb=(0.98, 0.98, 0.99),
    ),
    MembraneMaterial(
        id="ptfe_sheerfill_1",
        name="PTFE-Fiberglass — Sheerfill I Heavy Span (1525 g/m2)",
        category="PTFE-Fiberglass",
        tensile_strength_warp_kn_m=148.0,
        tensile_strength_weft_kn_m=132.0,
        e_warp_kn_m=2200.0,
        e_weft_kn_m=1750.0,
        g_wf_kn_m=135.0,
        nu_wf=0.32,
        thickness_mm=0.98,
        weight_g_m2=1525.0,
        roll_width_m=3.20,
        comp_warp_pct=0.35,
        comp_weft_pct=1.0,
        default_prestress_warp_kn_m=6.0,
        default_prestress_weft_kn_m=6.0,
        translucency_pct=10.0,
        safety_factor_uls=5.0,
        color_rgb=(0.97, 0.98, 0.99),
    ),
    MembraneMaterial(
        id="etfe_250um",
        name="ETFE Foil — 250 um Architectural Cushion Film (438 g/m2)",
        category="ETFE-Foil",
        tensile_strength_warp_kn_m=12.5,
        tensile_strength_weft_kn_m=12.5,
        e_warp_kn_m=225.0,
        e_weft_kn_m=225.0,
        g_wf_kn_m=80.0,
        nu_wf=0.43,
        thickness_mm=0.25,
        weight_g_m2=438.0,
        roll_width_m=1.55,
        comp_warp_pct=0.5,
        comp_weft_pct=0.5,
        default_prestress_warp_kn_m=0.6,
        default_prestress_weft_kn_m=0.6,
        translucency_pct=92.0,
        safety_factor_uls=3.5,
        color_rgb=(0.82, 0.92, 0.98),
    ),
    MembraneMaterial(
        id="hdpe_commercial_95",
        name="HDPE Shade Cloth — Commercial 95 (340 g/m2)",
        category="HDPE-Shade",
        tensile_strength_warp_kn_m=26.0,
        tensile_strength_weft_kn_m=34.0,
        e_warp_kn_m=180.0,
        e_weft_kn_m=210.0,
        g_wf_kn_m=24.0,
        nu_wf=0.30,
        thickness_mm=1.10,
        weight_g_m2=340.0,
        roll_width_m=3.00,
        comp_warp_pct=4.0,
        comp_weft_pct=5.5,
        default_prestress_warp_kn_m=0.8,
        default_prestress_weft_kn_m=0.8,
        translucency_pct=22.0,
        safety_factor_uls=4.0,
        color_rgb=(0.88, 0.80, 0.65),
    ),
    MembraneMaterial(
        id="ripstop_40d_silnylon",
        name="Ripstop 40D SilNylon — Lightweight Camping Flysheet (55 g/m2)",
        category="Ripstop-Nylon",
        tensile_strength_warp_kn_m=14.0,
        tensile_strength_weft_kn_m=12.5,
        e_warp_kn_m=85.0,
        e_weft_kn_m=72.0,
        g_wf_kn_m=12.0,
        nu_wf=0.35,
        thickness_mm=0.07,
        weight_g_m2=55.0,
        roll_width_m=1.50,
        comp_warp_pct=1.2,
        comp_weft_pct=2.0,
        default_prestress_warp_kn_m=0.035,
        default_prestress_weft_kn_m=0.035,
        translucency_pct=35.0,
        safety_factor_uls=3.5,
        color_rgb=(0.24, 0.56, 0.44),
    ),
    MembraneMaterial(
        id="stretch_v3_720",
        name="Freeform® F3 Pro — Knitted 4-Way Semi-Elastic FR (720 g/m², ~20% Lock-Up)",
        category="Knitted-Stretch",
        tensile_strength_warp_kn_m=36.0,
        tensile_strength_weft_kn_m=34.0,
        e_warp_kn_m=42.0,
        e_weft_kn_m=38.0,
        g_wf_kn_m=9.5,
        nu_wf=0.22,
        thickness_mm=0.85,
        weight_g_m2=720.0,
        roll_width_m=1.50,
        comp_warp_pct=0.0,
        comp_weft_pct=0.0,
        default_prestress_warp_kn_m=1.4,
        default_prestress_weft_kn_m=1.3,
        translucency_pct=14.0,
        safety_factor_uls=3.5,
        color_rgb=(0.91, 0.87, 0.78),  # Chino Sand default
    ),
    MembraneMaterial(
        id="stretch_m2pro_730",
        name="Knitted 4-Way Semi-Elastic Heavy FR — Semi-Permanent (730 g/m2, ~18% Lock-Up)",
        category="Knitted-Stretch",
        tensile_strength_warp_kn_m=44.0,
        tensile_strength_weft_kn_m=38.0,
        e_warp_kn_m=68.0,
        e_weft_kn_m=56.0,
        g_wf_kn_m=14.0,
        nu_wf=0.24,
        thickness_mm=0.92,
        weight_g_m2=730.0,
        roll_width_m=1.50,
        comp_warp_pct=0.0,
        comp_weft_pct=0.0,
        default_prestress_warp_kn_m=1.8,
        default_prestress_weft_kn_m=1.6,
        translucency_pct=10.0,
        safety_factor_uls=4.0,
        color_rgb=(0.96, 0.96, 0.94),  # Architectural White
    ),
    MembraneMaterial(
        id="stretch_light_560",
        name="Knitted 4-Way Semi-Elastic Event Light FR (560 g/m2, ~22% Lock-Up)",
        category="Knitted-Stretch",
        tensile_strength_warp_kn_m=28.0,
        tensile_strength_weft_kn_m=26.0,
        e_warp_kn_m=32.0,
        e_weft_kn_m=30.0,
        g_wf_kn_m=8.0,
        nu_wf=0.20,
        thickness_mm=0.68,
        weight_g_m2=560.0,
        roll_width_m=1.50,
        comp_warp_pct=0.0,
        comp_weft_pct=0.0,
        default_prestress_warp_kn_m=1.1,
        default_prestress_weft_kn_m=1.0,
        translucency_pct=18.0,
        safety_factor_uls=3.5,
        color_rgb=(0.86, 0.85, 0.82),  # Platinum
    ),
    MembraneMaterial(
        id="stretch_2way_740",
        name="Knitted 2-Way Anisotropic Coated FR (740 g/m2, 14%/22% Lock-Up)",
        category="Knitted-Stretch",
        tensile_strength_warp_kn_m=42.0,
        tensile_strength_weft_kn_m=34.0,
        e_warp_kn_m=72.0,
        e_weft_kn_m=38.0,
        g_wf_kn_m=11.0,
        nu_wf=0.20,
        thickness_mm=0.90,
        weight_g_m2=740.0,
        roll_width_m=1.50,
        comp_warp_pct=0.0,
        comp_weft_pct=0.0,
        default_prestress_warp_kn_m=1.7,
        default_prestress_weft_kn_m=1.2,
        translucency_pct=12.0,
        safety_factor_uls=3.8,
        color_rgb=(0.91, 0.87, 0.78),  # Chino Sand
    ),
]


CABLE_MATERIALS: List[CableMaterial] = [
    CableMaterial("cable_ss_6", "AISI 316 7x19 Wire Rope D6 mm", 6.0, 15.6, 115.0, 21.2, 10.6, 0.14),
    CableMaterial("cable_ss_8", "AISI 316 7x19 Wire Rope D8 mm", 8.0, 27.8, 115.0, 37.7, 18.8, 0.25),
    CableMaterial("cable_ss_10", "AISI 316 7x19 Wire Rope D10 mm", 10.0, 43.4, 115.0, 58.9, 29.5, 0.39),
    CableMaterial("cable_ss_12", "AISI 316 1x19 Strand D12 mm", 12.0, 84.8, 150.0, 106.0, 53.0, 0.69),
    CableMaterial("cable_ss_16", "AISI 316 1x19 Strand D16 mm", 16.0, 151.0, 150.0, 188.0, 94.0, 1.23),
    CableMaterial("cable_spiral_20", "Spiral Strand Structural D20 mm", 20.0, 241.0, 165.0, 315.0, 157.5, 1.98),
    CableMaterial("cable_spiral_26", "Spiral Strand Structural D26 mm", 26.0, 408.0, 165.0, 530.0, 265.0, 3.35),
    CableMaterial("cable_dyneema_4", "Camping Guyline Dyneema D4 mm", 4.0, 8.5, 65.0, 12.0, 4.5, 0.011),
    CableMaterial("webbing_4ton_50mm", "Polyester Stretch-Tent Webbing Strap 50 mm (4-Ton)", 12.0, 95.0, 9.5, 40.0, 16.0, 0.12),
    CableMaterial("guy_rope_braided_8mm", "Braided Marine Polyester Guy Rope D8 mm", 8.0, 36.0, 8.5, 16.0, 6.5, 0.055),
]


def _make_pole(
    pid: str,
    name: str,
    category: str,
    outer_d_mm: float,
    wall_mm: float,
    e_gpa: float,
    yield_mpa: float,
    density_kg_m3: float,
    min_bend_r_mm: float,
) -> PoleMaterial:
    area, inertia, weight = _tube_props(outer_d_mm, wall_mm, density_kg_m3)
    return PoleMaterial(
        id=pid,
        name=name,
        category=category,
        outer_diam_mm=outer_d_mm,
        wall_mm=wall_mm,
        e_gpa=e_gpa,
        yield_mpa=yield_mpa,
        min_bend_radius_mm=min_bend_r_mm,
        area_mm2=area,
        inertia_mm4=inertia,
        weight_kg_m=weight,
    )


POLE_MATERIALS: List[PoleMaterial] = [
    _make_pole(
        "steel_chs_88",
        "Steel S355 Mast CHS 88.9x4.0 mm",
        "Steel Mast",
        88.9,
        4.0,
        210.0,
        355.0,
        7850.0,
        25000.0,
    ),
    _make_pole(
        "steel_chs_139",
        "Steel S355 Mast CHS 139.7x5.0 mm",
        "Steel Mast",
        139.7,
        5.0,
        210.0,
        355.0,
        7850.0,
        40000.0,
    ),
    _make_pole(
        "steel_chs_193",
        "Steel S355 Heavy Mast CHS 193.7x6.3 mm",
        "Steel Mast",
        193.7,
        6.3,
        210.0,
        355.0,
        7850.0,
        55000.0,
    ),
    _make_pole(
        "alu_arch_100",
        "Aluminum 6061-T6 Arch Tube 100x4.0 mm",
        "Aluminum Arch",
        100.0,
        4.0,
        69.0,
        276.0,
        2700.0,
        15000.0,
    ),
    _make_pole(
        "alu6005_76",
        "Aluminum 6005-T6 Stretch Centre Pole D76.0x3.18 mm",
        "Stretch Pole",
        76.0,
        3.18,
        69.0,
        260.0,
        2700.0,
        14000.0,
    ),
    _make_pole(
        "alu6005_76x6_0",
        "Aluminum 6005-T6 Heavy F-Series King Pole D76.0x6.0 mm",
        "Stretch Pole",
        76.0,
        6.0,
        69.0,
        260.0,
        2700.0,
        14000.0,
    ),
    _make_pole(
        "alu6005_50",
        "Aluminum 6005-T6 Stretch Outer Pole D50.0x3.18 mm",
        "Stretch Pole",
        50.0,
        3.18,
        69.0,
        260.0,
        2700.0,
        10000.0,
    ),
    _make_pole(
        "alu6061_76x1_6",
        "Aluminum 6061-T6 Stretch Outer Pole D76.0x1.6 mm",
        "Stretch Pole",
        76.0,
        1.6,
        70.0,
        240.0,
        2700.0,
        14000.0,
    ),
    _make_pole(
        "alu6061_50x1_6",
        "Aluminum 6061-T6 Side Wall Soldier Pole D50.0x1.6 mm",
        "Stretch Pole",
        50.0,
        1.6,
        70.0,
        240.0,
        2700.0,
        10000.0,
    ),
    _make_pole(
        "alu6061_76_2x3_18",
        "RHI Aluminum 6061-T6 Centre/Outer Pole D76.2x3.18 mm (ALUAN76003)",
        "Stretch Pole",
        76.2,
        3.18,
        70.0,
        260.0,
        2700.0,
        14000.0,
    ),
    _make_pole(
        "alu6061_50_8x3_18",
        "RHI Aluminum 6061-T6 Outer Pole D50.8x3.18 mm (ALUAN50803)",
        "Stretch Pole",
        50.8,
        3.18,
        70.0,
        260.0,
        2700.0,
        10000.0,
    ),
    _make_pole(
        "timber_eucalyptus_65",
        "Eucalyptus Hardwood Outer Pole D50-75 mm (2.5-3.5 m)",
        "Stretch Pole",
        65.0,
        32.5,
        14.0,
        45.0,
        720.0,
        16000.0,
    ),
    _make_pole(
        "timber_eucalyptus_85",
        "Eucalyptus Hardwood Stretch Pole D85 mm (Solid)",
        "Stretch Pole",
        85.0,
        42.5,
        14.0,
        45.0,
        720.0,
        18000.0,
    ),
    _make_pole(
        "timber_eucalyptus_90",
        "Eucalyptus Hardwood Centre Pole D75-100 mm (4.0-5.5 m)",
        "Stretch Pole",
        90.0,
        45.0,
        14.0,
        45.0,
        720.0,
        18000.0,
    ),
    _make_pole(
        "timber_pine_100sq",
        "Laminated Square Pine Stretch Pole 100x100 mm",
        "Stretch Pole",
        112.8,
        56.4,
        12.0,
        38.0,
        540.0,
        20000.0,
    ),
    _make_pole(
        "alu_box_truss_290",
        "Aluminum Quad Box Truss 290x290 mm (4x D50x2 mm Chords)",
        "Stretch Truss",
        290.0,
        16.0,
        70.0,
        260.0,
        2700.0,
        30000.0,
    ),
    _make_pole(
        "gfrp_pole_9_5",
        "GFRP Fiberglass Flexible Pole D9.5 mm (Camping)",
        "GFRP Bending Pole",
        9.5,
        2.0,
        28.0,
        520.0,
        1900.0,
        420.0,
    ),
    _make_pole(
        "gfrp_pole_12_7",
        "GFRP Fiberglass Flexible Pole D12.7 mm (Large Dome)",
        "GFRP Bending Pole",
        12.7,
        2.5,
        30.0,
        540.0,
        1900.0,
        620.0,
    ),
    _make_pole(
        "alu7001_pole_9_5",
        "Aluminum 7001-T6 Flexible Tent Pole D9.5x0.7 mm",
        "Aluminum Bending Pole",
        9.5,
        0.7,
        72.0,
        510.0,
        2810.0,
        720.0,
    ),
    _make_pole(
        "alu7001_pole_11",
        "Aluminum 7001-T6 Flexible Tent Pole D11.0x0.8 mm",
        "Aluminum Bending Pole",
        11.0,
        0.8,
        72.0,
        510.0,
        2810.0,
        860.0,
    ),
]


_MEMBRANE_BY_ID: Dict[str, MembraneMaterial] = {m.id: m for m in MEMBRANE_MATERIALS}
_CABLE_BY_ID: Dict[str, CableMaterial] = {c.id: c for c in CABLE_MATERIALS}
_POLE_BY_ID: Dict[str, PoleMaterial] = {p.id: p for p in POLE_MATERIALS}


def get_membrane_material(material_id: str) -> MembraneMaterial:
    """Return a MembraneMaterial by ID or name substring (defaults to PVC Type III)."""
    if material_id in _MEMBRANE_BY_ID:
        return _MEMBRANE_BY_ID[material_id]
    low = (material_id or "").lower()
    for m in MEMBRANE_MATERIALS:
        if low and (low in m.id.lower() or low in m.name.lower()):
            return m
    return _MEMBRANE_BY_ID["pvc_type3_1002"]


def get_cable_material(cable_id: str) -> CableMaterial:
    """Return a CableMaterial by ID or name substring (defaults to D10 mm AISI 316)."""
    if cable_id in _CABLE_BY_ID:
        return _CABLE_BY_ID[cable_id]
    low = (cable_id or "").lower()
    for c in CABLE_MATERIALS:
        if low and (low in c.id.lower() or low in c.name.lower()):
            return c
    return _CABLE_BY_ID["cable_ss_10"]


def get_pole_material(pole_id: str) -> PoleMaterial:
    """Return a PoleMaterial by ID or name substring (defaults to Steel CHS 139.7)."""
    if pole_id in _POLE_BY_ID:
        return _POLE_BY_ID[pole_id]
    low = (pole_id or "").lower()
    for p in POLE_MATERIALS:
        if low and (low in p.id.lower() or low in p.name.lower()):
            return p
    return _POLE_BY_ID["steel_chs_139"]


def list_membrane_materials(category: Optional[str] = None) -> List[MembraneMaterial]:
    if not category:
        return list(MEMBRANE_MATERIALS)
    return [m for m in MEMBRANE_MATERIALS if m.category == category]
