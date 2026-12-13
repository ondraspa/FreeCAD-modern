# SPDX-License-Identifier: LGPL-2.1-or-later

"""Parametric Tent, Membrane & Truss-Stage Rigging Library, Auto-Rigger, and Modular Stage Builder."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .mesh_model import TensileMesh
from .wind_normatives import WindSnowCalcResult


@dataclass(frozen=True)
class RiggingPartSpec:
    """Engineering specification for one catalog rigging / stage / foundation component."""

    part_id: str
    name: str
    category: str  # "truss_mast", "head_plate", "tensioner", "foundation"
    standard: str
    material: str
    wll_kn: float           # Working Load Limit / Design Capacity (kN)
    breaking_load_kn: float # Minimum Breaking Load / Ultimate Capacity (kN)
    mass_kg: float          # Unit mass (or kg/m for linear trusses/masts)
    is_per_meter: bool = False
    ballast_mass_kg: float = 0.0  # Gravity ballast contribution (kg) if ballast block/IBC
    dimensions_mm: str = ""
    color_rgb: Tuple[float, float, float] = (0.72, 0.76, 0.80)
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part_id": self.part_id,
            "name": self.name,
            "category": self.category,
            "standard": self.standard,
            "material": self.material,
            "wll_kn": self.wll_kn,
            "breaking_load_kn": self.breaking_load_kn,
            "mass_kg": self.mass_kg,
            "is_per_meter": self.is_per_meter,
            "ballast_mass_kg": self.ballast_mass_kg,
            "dimensions_mm": self.dimensions_mm,
            "description": self.description,
        }


RIGGING_CATALOG: Dict[str, RiggingPartSpec] = {
    # --- 1. Trusses & Masts ---
    "truss_f34_box": RiggingPartSpec(
        part_id="truss_f34_box",
        name="F34 Square Aluminum Truss 290x290",
        category="truss_mast",
        standard="EN 1999-1-1 / DIN 4113 / TÜV",
        material="EN AW-6082-T6 Aluminum",
        wll_kn=65.0,
        breaking_load_kn=130.0,
        mass_kg=6.2,
        is_per_meter=True,
        dimensions_mm="290 x 290 mm (4x Ø50x2 chords, Ø20x2 braces)",
        color_rgb=(0.80, 0.84, 0.88),
        description="4-chord modular event stage & canopy box truss with conical spigot couplers.",
    ),
    "truss_f33_tri": RiggingPartSpec(
        part_id="truss_f33_tri",
        name="F33 Triangle Aluminum Truss 290",
        category="truss_mast",
        standard="EN 1999-1-1 / TÜV",
        material="EN AW-6082-T6 Aluminum",
        wll_kn=42.0,
        breaking_load_kn=84.0,
        mass_kg=4.6,
        is_per_meter=True,
        dimensions_mm="290 mm triangle (3x Ø50x2 chords)",
        color_rgb=(0.78, 0.82, 0.86),
        description="3-chord lightweight aluminum truss for mid-span stage canopies & shade structures.",
    ),
    "truss_corner_cube_f34": RiggingPartSpec(
        part_id="truss_corner_cube_f34",
        name="F34 6-Way Truss Corner Block 290",
        category="truss_mast",
        standard="EN 1999-1-1",
        material="EN AW-6082-T6 Aluminum",
        wll_kn=65.0,
        breaking_load_kn=130.0,
        mass_kg=4.8,
        dimensions_mm="290 x 290 x 290 mm",
        color_rgb=(0.68, 0.74, 0.80),
        description="Universal 6-way corner junction cube for modular F34 truss bays and stage roofs.",
    ),
    "mast_steel_chs139": RiggingPartSpec(
        part_id="mast_steel_chs139",
        name="Steel CHS Mast Ø139.7x5.0 (S355)",
        category="truss_mast",
        standard="EN 10210 / EN 1993-1-1",
        material="S355J2H Hot-Dip Galvanized Steel",
        wll_kn=180.0,
        breaking_load_kn=360.0,
        mass_kg=16.6,
        is_per_meter=True,
        dimensions_mm="Ø139.7 x 5.0 mm",
        color_rgb=(0.56, 0.62, 0.68),
        description="Architectural circular hollow steel mast with pinned top clevis & base lug.",
    ),
    "mast_steel_chs168": RiggingPartSpec(
        part_id="mast_steel_chs168",
        name="Heavy Steel CHS Mast Ø168.3x6.3 (S355)",
        category="truss_mast",
        standard="EN 10210 / EN 1993-1-1",
        material="S355J2H Hot-Dip Galvanized Steel",
        wll_kn=285.0,
        breaking_load_kn=570.0,
        mass_kg=25.2,
        is_per_meter=True,
        dimensions_mm="Ø168.3 x 6.3 mm",
        color_rgb=(0.50, 0.56, 0.62),
        description="Heavy-duty circus/event center mast for large conic and multi-peak canopies.",
    ),
    "pole_alu_keder": RiggingPartSpec(
        part_id="pole_alu_keder",
        name="Extruded Keder Tent Leg 100x50",
        category="truss_mast",
        standard="EN 13782 / EN 1999-1-1",
        material="EN AW-6061-T6 Anodized Aluminum",
        wll_kn=38.0,
        breaking_load_kn=76.0,
        mass_kg=3.9,
        is_per_meter=True,
        dimensions_mm="100 x 50 mm slotted keder extrusion",
        color_rgb=(0.82, 0.85, 0.88),
        description="Slotted aluminum perimeter leg / rafter extrusion for clear-span keder event tents.",
    ),

    # --- 2. Heads, Bale Rings & Membrane Plates ---
    "bale_ring_steel": RiggingPartSpec(
        part_id="bale_ring_steel",
        name="Welded Steel Bale / Head Ring",
        category="head_plate",
        standard="EN 1993-1-8",
        material="S355J2 Galvanized Steel",
        wll_kn=120.0,
        breaking_load_kn=260.0,
        mass_kg=28.0,
        dimensions_mm="Ø600–1200 mm welded ring + radial clevis lugs",
        color_rgb=(0.48, 0.54, 0.60),
        description="Conic peak head ring distributing radial membrane tension smoothly into center mast.",
    ),
    "mast_top_spindle": RiggingPartSpec(
        part_id="mast_top_spindle",
        name="Articulated Mast Top Cap & Pin",
        category="head_plate",
        standard="EN 1993-1-8",
        material="AISI 316L / S355",
        wll_kn=85.0,
        breaking_load_kn=200.0,
        mass_kg=6.5,
        dimensions_mm="Ø160 x 180 mm pinned head",
        color_rgb=(0.76, 0.80, 0.84),
        description="Swivel spindle top fitting preventing bending moment transfer at mast apex.",
    ),
    "corner_plate_ss316": RiggingPartSpec(
        part_id="corner_plate_ss316",
        name="Membrane Corner Clamping Plate (316L)",
        category="head_plate",
        standard="EN 10088 / EN 1993-1-4",
        material="AISI 316L Stainless Steel",
        wll_kn=45.0,
        breaking_load_kn=120.0,
        mass_kg=2.8,
        dimensions_mm="220 x 180 x 8 mm fan plate + Ø22 shackle eye",
        color_rgb=(0.85, 0.88, 0.92),
        description="Laser-cut stainless steel membrane corner plate with belt/cable clamping bar.",
    ),
    "ridge_saddle_plate": RiggingPartSpec(
        part_id="ridge_saddle_plate",
        name="Ridge Cable Saddle Clamp",
        category="head_plate",
        standard="EN 1993-1-11",
        material="AISI 316L Stainless Steel",
        wll_kn=35.0,
        breaking_load_kn=90.0,
        mass_kg=1.9,
        dimensions_mm="160 x 80 x 45 mm curved saddle",
        color_rgb=(0.80, 0.84, 0.88),
        description="Radiused cable saddle clamp protecting ridge cables over arch/mast crests.",
    ),

    # --- 3. Tensioning & Rigging Hardware ---
    "turnbuckle_m16_ss": RiggingPartSpec(
        part_id="turnbuckle_m16_ss",
        name="Jaw-Jaw Turnbuckle M16 (AISI 316)",
        category="tensioner",
        standard="DIN 1478 / EN 1993-1-11",
        material="AISI 316 Stainless Steel",
        wll_kn=24.0,
        breaking_load_kn=72.0,
        mass_kg=1.35,
        dimensions_mm="M16, L = 320–440 mm, jaw pin Ø16",
        color_rgb=(0.86, 0.89, 0.92),
        description="Closed-body architectural stainless turnbuckle for membrane prestress tensioning.",
    ),
    "turnbuckle_m20_ss": RiggingPartSpec(
        part_id="turnbuckle_m20_ss",
        name="Heavy Jaw-Jaw Turnbuckle M20 (AISI 316)",
        category="tensioner",
        standard="DIN 1478 / EN 1993-1-11",
        material="AISI 316 Stainless Steel",
        wll_kn=38.0,
        breaking_load_kn=115.0,
        mass_kg=2.40,
        dimensions_mm="M20, L = 380–520 mm, jaw pin Ø20",
        color_rgb=(0.84, 0.87, 0.90),
        description="Heavy architectural rigging screw for high-load hypar & conic tie-down cables.",
    ),
    "bow_shackle_3t25": RiggingPartSpec(
        part_id="bow_shackle_3t25",
        name="Forged Bow Shackle 3.25 t (EN 13889)",
        category="tensioner",
        standard="EN 13889 / Safety Factor 6:1",
        material="Alloy Steel Grade 6 Hot-Dip Galv.",
        wll_kn=31.9,
        breaking_load_kn=191.0,
        mass_kg=0.74,
        dimensions_mm="Ø16 bow / Ø19 safety bolt pin",
        color_rgb=(0.20, 0.72, 0.38),
        description="Certified safety-bolt bow shackle connecting corner plates, cables & anchors.",
    ),
    "bow_shackle_6t5": RiggingPartSpec(
        part_id="bow_shackle_6t5",
        name="Heavy Forged Bow Shackle 6.5 t (EN 13889)",
        category="tensioner",
        standard="EN 13889 / Safety Factor 6:1",
        material="Alloy Steel Grade 6 Hot-Dip Galv.",
        wll_kn=63.7,
        breaking_load_kn=382.0,
        mass_kg=1.65,
        dimensions_mm="Ø22 bow / Ø25 safety bolt pin",
        color_rgb=(0.16, 0.65, 0.34),
        description="High-capacity certified bow shackle for primary mast guys & ballast slings.",
    ),
    "swage_fork_12mm": RiggingPartSpec(
        part_id="swage_fork_12mm",
        name="Swage Fork Cable Terminal Ø12 mm",
        category="tensioner",
        standard="EN 13411-8 / EN 1993-1-11",
        material="AISI 316 Stainless Steel",
        wll_kn=28.0,
        breaking_load_kn=85.0,
        mass_kg=0.62,
        dimensions_mm="For Ø10–12 mm wire rope, L=165 mm",
        color_rgb=(0.84, 0.86, 0.90),
        description="Hydraulic swaged fork end-fitting for perimeter and guy wire ropes.",
    ),
    "ratchet_strap_50mm": RiggingPartSpec(
        part_id="ratchet_strap_50mm",
        name="Heavy Ratchet Tie-Down 50 mm (LC 25 kN)",
        category="tensioner",
        standard="EN 12195-2 / EN 13782",
        material="PES Webbing + Galvanized Steel Ratchet",
        wll_kn=25.0,
        breaking_load_kn=50.0,
        mass_kg=2.20,
        dimensions_mm="50 mm wide webbing, LC 2500 daN",
        color_rgb=(0.95, 0.50, 0.12),
        description="Event tent perimeter tie-down ratchet tensioner for rapid ballast/stake rigging.",
    ),

    # --- 4. Foundations, Ground Anchors & Ballast ---
    "ballast_concrete_1000kg": RiggingPartSpec(
        part_id="ballast_concrete_1000kg",
        name="Concrete Event Ballast Block 1000 kg",
        category="foundation",
        standard="EN 13782 §7.2 (Gravity Ballast)",
        material="Reinforced C30/37 Precast Concrete",
        wll_kn=9.81,   # Gravity weight = 9.81 kN (stackable!)
        breaking_load_kn=9.81,
        mass_kg=1000.0,
        ballast_mass_kg=1000.0,
        dimensions_mm="1000 x 800 x 520 mm (forklift pockets + M24 eye)",
        color_rgb=(0.56, 0.58, 0.60),
        description="Non-penetrating precast concrete ballast block for paved plazas & festivals.",
    ),
    "ballast_ibc_1000l": RiggingPartSpec(
        part_id="ballast_ibc_1000l",
        name="Water Ballast IBC Tank 1000 L (1050 kg)",
        category="foundation",
        standard="EN 13782 §7.2 (Water Ballast)",
        material="HDPE Tank + Galvanized Steel Cage",
        wll_kn=10.30,
        breaking_load_kn=10.30,
        mass_kg=1050.0,
        ballast_mass_kg=1050.0,
        dimensions_mm="1200 x 1000 x 1160 mm",
        color_rgb=(0.24, 0.62, 0.88),
        description="Portable 1000 L water-filled IBC ballast tank for rapid festival deployment.",
    ),
    "ground_stake_1200mm": RiggingPartSpec(
        part_id="ground_stake_1200mm",
        name="Heavy Galvanized Steel Tent Stake Ø32x1200",
        category="foundation",
        standard="EN 13782 §7.3 (Earth Anchors)",
        material="S355 Hot-Dip Galvanized Steel",
        wll_kn=12.0,
        breaking_load_kn=24.0,
        mass_kg=7.8,
        dimensions_mm="Ø32 x 1200 mm forged head peg",
        color_rgb=(0.64, 0.68, 0.72),
        description="Driven steel ground stake rated ~12 kN pullout in firm cohesive soil.",
    ),
    "helical_screw_pile": RiggingPartSpec(
        part_id="helical_screw_pile",
        name="Helical Ground Screw Pile Ø89x1600",
        category="foundation",
        standard="EN 1997-1 (Eurocode 7) / EN 13782",
        material="S355 Hot-Dip Galvanized Steel",
        wll_kn=35.0,
        breaking_load_kn=70.0,
        mass_kg=24.0,
        dimensions_mm="Ø89 x 1600 mm + Ø250 helix flange",
        color_rgb=(0.54, 0.60, 0.66),
        description="Removable rotary-driven helical screw anchor for high uplift without concrete.",
    ),
    "baseplate_4bolt_s355": RiggingPartSpec(
        part_id="baseplate_4bolt_s355",
        name="4-Bolt Steel Mast Baseplate 400x400 (S355)",
        category="foundation",
        standard="EN 1993-1-8 / EN 1992-4",
        material="S355 Galvanized Steel + 4x M20 8.8 Anchors",
        wll_kn=95.0,
        breaking_load_kn=190.0,
        mass_kg=26.5,
        dimensions_mm="400 x 400 x 16 mm + pinned clevis ear",
        color_rgb=(0.45, 0.50, 0.56),
        description="Permanent concrete-bolted structural mast baseplate with hinged pin lug.",
    ),
}


def list_rigging_parts(category: Optional[str] = None) -> List[RiggingPartSpec]:
    parts = list(RIGGING_CATALOG.values())
    if category:
        parts = [p for p in parts if p.category == category]
    return parts


def get_rigging_part(part_id: str) -> RiggingPartSpec:
    if part_id not in RIGGING_CATALOG:
        raise KeyError(f"Unknown rigging part ID: {part_id}")
    return RIGGING_CATALOG[part_id]


# ---------------------------------------------------------------------------
# Parametric 3D OCCT Solid Builders (all inputs in meters -> OCCT mm!)
# ---------------------------------------------------------------------------

def _align_shape_along_segment(shape, p0_m: np.ndarray, p1_m: np.ndarray):
    """Align a local +Z shape starting at origin onto 3D segment `p0_m -> p1_m` (mm)."""
    import FreeCAD

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    if d.Length < 1.0:
        return shape
    d.normalize()
    rot = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), d)
    sh = shape.copy()
    sh.Placement = FreeCAD.Placement(v0, rot)
    return sh


def build_truss_segment_shape(
    length_m: float,
    kind: str = "truss_f34_box",
):
    """Build a crisp parametric 3D F34 4-chord or F33 3-chord aluminum box truss (local +Z, mm)."""
    import FreeCAD
    import Part

    L = max(300.0, float(length_m) * 1000.0)
    r_chord = 25.0  # Ø50 mm main chords
    r_brace = 10.0  # Ø20 mm diagonal braces

    if kind == "truss_f33_tri":
        # 3-chord equilateral triangle (side 240 mm)
        R = 138.6
        chords_xy = [
            (R * math.cos(math.radians(90 + 120 * k)), R * math.sin(math.radians(90 + 120 * k)))
            for k in range(3)
        ]
    else:
        # F34 290x290 mm 4-chord box truss (chord centers at ±120 mm)
        h = 120.0
        chords_xy = [(-h, -h), (h, -h), (h, h), (-h, h)]

    solids = []
    # 1. Main longitudinal chords
    for cx, cy in chords_xy:
        solids.append(Part.makeCylinder(r_chord, L, FreeCAD.Vector(cx, cy, 0.0), FreeCAD.Vector(0, 0, 1)))

    # 2. Zigzag diagonal lacings & end rungs on each truss face
    bay_len = 360.0
    n_bays = max(1, int(round(L / bay_len)))
    dz = L / n_bays
    n_c = len(chords_xy)

    for ci in range(n_c):
        x0, y0 = chords_xy[ci]
        x1, y1 = chords_xy[(ci + 1) % n_c]
        # End cross-rungs at z=40 and z=L-40
        for z_end in (35.0, L - 35.0):
            pa = FreeCAD.Vector(x0, y0, z_end)
            pb = FreeCAD.Vector(x1, y1, z_end)
            dv = pb - pa
            if dv.Length > 5.0:
                solids.append(Part.makeCylinder(r_brace, dv.Length, pa, dv))
        # Diagonal zigzag braces
        for bi in range(n_bays):
            za = bi * dz
            zb = (bi + 1) * dz
            if bi % 2 == 0:
                pa, pb = FreeCAD.Vector(x0, y0, za), FreeCAD.Vector(x1, y1, zb)
            else:
                pa, pb = FreeCAD.Vector(x1, y1, za), FreeCAD.Vector(x0, y0, zb)
            dv = pb - pa
            if dv.Length > 5.0:
                solids.append(Part.makeCylinder(r_brace, dv.Length, pa, dv))

    return Part.makeCompound(solids)


def build_truss_corner_cube_shape():
    """Build a 290x290x290 mm F34 6-way corner junction cube with conical coupler spigots."""
    import FreeCAD
    import Part

    h = 120.0
    r_c = 26.0
    solids = []
    # Central solid machined aluminum junction hub + 12 edge frame tubes
    solids.append(Part.makeBox(220.0, 220.0, 220.0, FreeCAD.Vector(-110.0, -110.0, -110.0)))
    for sx in (-h, h):
        for sy in (-h, h):
            solids.append(Part.makeCylinder(r_c, 290.0, FreeCAD.Vector(sx, sy, -145.0), FreeCAD.Vector(0, 0, 1)))
            solids.append(Part.makeCylinder(r_c, 290.0, FreeCAD.Vector(-145.0, sx, sy), FreeCAD.Vector(1, 0, 0)))
            solids.append(Part.makeCylinder(r_c, 290.0, FreeCAD.Vector(sx, -145.0, sy), FreeCAD.Vector(0, 1, 0)))
    return Part.makeCompound(solids)


def build_rigging_part_shape(part_id: str, length_m: float = 1.0, diameter_m: float = 0.6):
    """Build a clean parametric 3D OCCT solid for any catalog part (centered at local origin / +Z, mm)."""
    import FreeCAD
    import Part

    if part_id in ("truss_f34_box", "truss_f33_tri"):
        return build_truss_segment_shape(length_m, kind=part_id)

    if part_id == "truss_corner_cube_f34":
        return build_truss_corner_cube_shape()

    if part_id in ("mast_steel_chs139", "mast_steel_chs168"):
        L = max(300.0, float(length_m) * 1000.0)
        r = 69.85 if part_id == "mast_steel_chs139" else 84.15
        tube = Part.makeCylinder(r, L)
        cap = Part.makeCylinder(r + 14.0, 25.0, FreeCAD.Vector(0, 0, L - 25.0))
        ear = Part.makeBox(24.0, 110.0, 110.0, FreeCAD.Vector(-12.0, -55.0, L))
        return Part.makeCompound([tube, cap, ear])

    if part_id == "pole_alu_keder":
        L = max(300.0, float(length_m) * 1000.0)
        return Part.makeBox(100.0, 50.0, L, FreeCAD.Vector(-50.0, -25.0, 0.0))

    if part_id == "bale_ring_steel":
        r_ring = max(180.0, 0.5 * float(diameter_m) * 1000.0)
        tor = Part.makeTorus(r_ring, 38.0)
        lugs = [tor]
        for k in range(6):
            ang = math.radians(k * 60.0)
            lx = (r_ring + 55.0) * math.cos(ang)
            ly = (r_ring + 55.0) * math.sin(ang)
            lugs.append(Part.makeCylinder(24.0, 20.0, FreeCAD.Vector(lx, ly, -10.0)))
        return Part.makeCompound(lugs)

    if part_id == "mast_top_spindle":
        flange = Part.makeCylinder(85.0, 24.0)
        stem = Part.makeCylinder(28.0, 140.0, FreeCAD.Vector(0, 0, 24.0))
        ball = Part.makeSphere(40.0, FreeCAD.Vector(0, 0, 165.0))
        return Part.makeCompound([flange, stem, ball])

    if part_id == "corner_plate_ss316":
        # Fan-shaped stainless membrane clamping plate aligned along +Z (pull vector)
        pts = [
            FreeCAD.Vector(0.0, -45.0, 0.0),
            FreeCAD.Vector(0.0, 45.0, 0.0),
            FreeCAD.Vector(0.0, 110.0, 180.0),
            FreeCAD.Vector(0.0, -110.0, 180.0),
            FreeCAD.Vector(0.0, -45.0, 0.0),
        ]
        plate = Part.Face(Part.makePolygon(pts)).extrude(FreeCAD.Vector(14.0, 0.0, 0.0))
        plate.translate(FreeCAD.Vector(-7.0, 0.0, 0.0))
        eye = Part.makeCylinder(32.0, 24.0, FreeCAD.Vector(-12.0, 0.0, 10.0), FreeCAD.Vector(1, 0, 0))
        return Part.makeCompound([plate, eye])

    if part_id == "ridge_saddle_plate":
        return Part.makeBox(160.0, 80.0, 40.0, FreeCAD.Vector(-80.0, -40.0, -20.0))

    if part_id in ("turnbuckle_m16_ss", "turnbuckle_m20_ss"):
        r_body = 18.0 if part_id == "turnbuckle_m16_ss" else 23.0
        L = 380.0 if part_id == "turnbuckle_m16_ss" else 460.0
        rod = Part.makeCylinder(r_body * 0.55, L)
        sleeve = Part.makeCylinder(r_body, L * 0.52, FreeCAD.Vector(0, 0, L * 0.24))
        jaw0 = Part.makeBox(r_body * 2.2, r_body * 1.6, 55.0, FreeCAD.Vector(-r_body * 1.1, -r_body * 0.8, 0.0))
        jaw1 = Part.makeBox(r_body * 2.2, r_body * 1.6, 55.0, FreeCAD.Vector(-r_body * 1.1, -r_body * 0.8, L - 55.0))
        return Part.makeCompound([rod, sleeve, jaw0, jaw1])

    if part_id in ("bow_shackle_3t25", "bow_shackle_6t5"):
        sc = 1.0 if part_id == "bow_shackle_3t25" else 1.35
        bow = Part.makeTorus(36.0 * sc, 11.0 * sc, FreeCAD.Vector(0, 0, 48.0 * sc), FreeCAD.Vector(1, 0, 0))
        pin = Part.makeCylinder(12.0 * sc, 95.0 * sc, FreeCAD.Vector(-47.5 * sc, 0.0, 12.0 * sc), FreeCAD.Vector(1, 0, 0))
        return Part.makeCompound([bow, pin])

    if part_id == "swage_fork_12mm":
        shank = Part.makeCylinder(14.0, 120.0)
        fork = Part.makeBox(36.0, 32.0, 50.0, FreeCAD.Vector(-18.0, -16.0, 115.0))
        return Part.makeCompound([shank, fork])

    if part_id == "ratchet_strap_50mm":
        strap = Part.makeBox(12.0, 54.0, 420.0, FreeCAD.Vector(-6.0, -27.0, 0.0))
        mech = Part.makeBox(60.0, 82.0, 140.0, FreeCAD.Vector(-30.0, -41.0, 140.0))
        return Part.makeCompound([strap, mech])

    if part_id == "ballast_concrete_1000kg":
        block = Part.makeBox(1000.0, 800.0, 520.0, FreeCAD.Vector(-500.0, -400.0, 0.0))
        # Cut forklift slots for crisp realistic precast concrete look!
        slot1 = Part.makeBox(180.0, 840.0, 110.0, FreeCAD.Vector(-310.0, -420.0, 0.0))
        slot2 = Part.makeBox(180.0, 840.0, 110.0, FreeCAD.Vector(130.0, -420.0, 0.0))
        eye = Part.makeTorus(55.0, 14.0, FreeCAD.Vector(0.0, 0.0, 520.0), FreeCAD.Vector(1, 0, 0))
        return Part.makeCompound([block.cut(slot1).cut(slot2), eye])

    if part_id == "ballast_ibc_1000l":
        pallet = Part.makeBox(1200.0, 1000.0, 140.0, FreeCAD.Vector(-600.0, -500.0, 0.0))
        tank = Part.makeBox(1120.0, 920.0, 980.0, FreeCAD.Vector(-560.0, -460.0, 140.0))
        cap = Part.makeCylinder(95.0, 55.0, FreeCAD.Vector(0.0, 0.0, 1120.0))
        return Part.makeCompound([pallet, tank, cap])

    if part_id == "ground_stake_1200mm":
        shaft = Part.makeCylinder(22.0, 1200.0, FreeCAD.Vector(0, 0, -900.0), FreeCAD.Vector(0, 0, 1))
        head = Part.makeCylinder(42.0, 35.0, FreeCAD.Vector(0, 0, 265.0))
        ring = Part.makeTorus(45.0, 12.0, FreeCAD.Vector(0, 0, 230.0), FreeCAD.Vector(0, 1, 0))
        return Part.makeCompound([shaft, head, ring])

    if part_id == "helical_screw_pile":
        shaft = Part.makeCylinder(44.5, 1600.0, FreeCAD.Vector(0, 0, -1350.0), FreeCAD.Vector(0, 0, 1))
        flange = Part.makeCylinder(125.0, 18.0, FreeCAD.Vector(0, 0, 232.0))
        helix_disc = Part.makeCylinder(135.0, 16.0, FreeCAD.Vector(0, 0, -900.0))
        return Part.makeCompound([shaft, flange, helix_disc])

    if part_id == "baseplate_4bolt_s355":
        plate = Part.makeBox(400.0, 400.0, 20.0, FreeCAD.Vector(-200.0, -200.0, 0.0))
        lug = Part.makeBox(30.0, 140.0, 120.0, FreeCAD.Vector(-15.0, -70.0, 20.0))
        bolts = [
            Part.makeCylinder(14.0, 55.0, FreeCAD.Vector(sx, sy, 0.0))
            for sx in (-140.0, 140.0)
            for sy in (-140.0, 140.0)
        ]
        return Part.makeCompound([plate, lug] + bolts)

    return Part.makeBox(200.0, 200.0, 200.0, FreeCAD.Vector(-100.0, -100.0, 0.0))


# ---------------------------------------------------------------------------
# Auto-Rigging Assembly Configurator & Modular Truss Stage Builder
# ---------------------------------------------------------------------------

@dataclass
class RiggingBOMItem:
    """Single aggregated line in the Rigging Bill of Materials."""

    part_id: str
    name: str
    category: str
    standard: str
    quantity: int
    unit_length_m: float
    total_mass_kg: float
    unit_wll_kn: float
    ballast_mass_kg: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part_id": self.part_id,
            "name": self.name,
            "category": self.category,
            "standard": self.standard,
            "quantity": self.quantity,
            "unit_length_m": round(self.unit_length_m, 2),
            "total_mass_kg": round(self.total_mass_kg, 1),
            "unit_wll_kn": round(self.unit_wll_kn, 2),
            "ballast_mass_kg": round(self.ballast_mass_kg, 1),
        }


@dataclass
class RiggingAssemblyResult:
    """Summary of a built 3D tent/stage rigging assembly with BOM & wind ballast verification."""

    group_name: str
    mast_part_id: str
    head_part_id: str
    tensioner_part_id: str
    shackle_part_id: str
    foundation_part_id: str
    objects_created: int
    anchor_count: int
    foundation_units_per_anchor: int
    total_hardware_mass_kg: float
    total_ballast_mass_kg: float
    total_system_mass_kg: float
    provided_anchor_capacity_kn: float
    required_anchor_uplift_kn: float
    ballast_ok: bool
    bom: List[RiggingBOMItem] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_name": self.group_name,
            "mast_part_id": self.mast_part_id,
            "head_part_id": self.head_part_id,
            "tensioner_part_id": self.tensioner_part_id,
            "shackle_part_id": self.shackle_part_id,
            "foundation_part_id": self.foundation_part_id,
            "objects_created": self.objects_created,
            "anchor_count": self.anchor_count,
            "foundation_units_per_anchor": self.foundation_units_per_anchor,
            "total_hardware_mass_kg": round(self.total_hardware_mass_kg, 1),
            "total_ballast_mass_kg": round(self.total_ballast_mass_kg, 1),
            "total_system_mass_kg": round(self.total_system_mass_kg, 1),
            "provided_anchor_capacity_kn": round(self.provided_anchor_capacity_kn, 2),
            "required_anchor_uplift_kn": round(self.required_anchor_uplift_kn, 2),
            "ballast_ok": self.ballast_ok,
            "bom": [b.to_dict() for b in self.bom],
        }


def _add_part_obj(doc, group, name: str, label: str, shape, color_rgb: Tuple[float, float, float]):
    import FreeCAD

    obj = doc.addObject("Part::Feature", name)
    obj.Label = label
    obj.Shape = shape
    group.addObject(obj)
    if getattr(FreeCAD, "GuiUp", False) and obj.ViewObject is not None:
        try:
            obj.ViewObject.ShapeColor = color_rgb
        except Exception:
            pass
    return obj


def _clear_or_create_group(doc, name: str, label: str):
    existing = doc.getObject(name)
    if existing is not None:
        for child in list(getattr(existing, "Group", ())):
            try:
                doc.removeObject(child.Name)
            except Exception:
                pass
        return existing
    grp = doc.addObject("App::DocumentObjectGroup", name)
    grp.Label = label
    return grp


def auto_rig_tent_assembly(
    doc,
    mesh: TensileMesh,
    study=None,
    mast_part_id: str = "truss_f34_box",
    head_part_id: str = "corner_plate_ss316",
    tensioner_part_id: str = "turnbuckle_m16_ss",
    shackle_part_id: str = "bow_shackle_3t25",
    foundation_part_id: str = "ballast_concrete_1000kg",
    wind_calc: Optional[WindSnowCalcResult] = None,
) -> RiggingAssemblyResult:
    """Snap-assemble a complete 3D rigging kit directly onto the active tent's masts, corners, cables & anchors!

    Automatically sizes the number of ballast blocks / stakes per anchor when `wind_calc` is supplied.
    """
    import FreeCAD
    import Part

    if doc is None:
        raise ValueError("No active FreeCAD document.")

    mast_spec = get_rigging_part(mast_part_id)
    head_spec = get_rigging_part(head_part_id)
    tens_spec = get_rigging_part(tensioner_part_id)
    shack_spec = get_rigging_part(shackle_part_id)
    fnd_spec = get_rigging_part(foundation_part_id)

    grp_name = f"{study.Name}_RiggingKit" if study is not None else "Tensile_RiggingKit"
    grp = _clear_or_create_group(doc, grp_name, "Tent Rigging & Hardware Assembly")

    bom_counts: Dict[str, Tuple[int, float]] = {}  # part_id -> (count, total_len_m)

    def _record(pid: str, qty: int = 1, length_m: float = 0.0):
        c, tl = bom_counts.get(pid, (0, 0.0))
        bom_counts[pid] = (c + qty, tl + length_m)

    created = 0
    ground_anchors_m: List[Tuple[str, np.ndarray]] = []
    seen_xy: List[Tuple[float, float]] = []

    def _register_anchor(label: str, pt_m: np.ndarray):
        x, y = float(pt_m[0]), float(pt_m[1])
        for sx, sy in seen_xy:
            if math.hypot(x - sx, y - sy) < 0.35:
                return
        seen_xy.append((x, y))
        ground_anchors_m.append((label, np.array([x, y, 0.0], dtype=np.float64)))

    # 1. Build 3D Truss Towers / Steel Masts & Bale Rings at every structural pole/mast
    for pi, pole in enumerate(mesh.poles):
        pts = [np.asarray(p, dtype=np.float64) for p in pole.extra_coords_m]
        if not pts and pole.node_indices:
            pts = [mesh.nodes[i] for i in pole.node_indices]
        if len(pts) < 2:
            continue

        if pole.role == "bale_ring":
            center = np.mean(pts, axis=0)
            rad = float(np.mean([np.linalg.norm(p[:2] - center[:2]) for p in pts]))
            ring_sh = build_rigging_part_shape("bale_ring_steel", diameter_m=max(0.4, 2.0 * rad))
            ring_sh.translate(FreeCAD.Vector(center[0] * 1000.0, center[1] * 1000.0, center[2] * 1000.0))
            _add_part_obj(doc, grp, f"Rig_BaleRing_{pi+1}", f"Bale Ring #{pi+1}", ring_sh, RIGGING_CATALOG["bale_ring_steel"].color_rgb)
            _record("bale_ring_steel", 1)
            created += 1
        elif pole.role == "mast":
            p0, p1 = pts[0], pts[-1]
            # Ensure p0 is lower end (ground)
            if p1[2] < p0[2]:
                p0, p1 = p1, p0
            L_m = float(np.linalg.norm(p1 - p0))
            if L_m > 0.3:
                sh = build_rigging_part_shape(mast_part_id, length_m=L_m)
                sh_al = _align_shape_along_segment(sh, p0, p1)
                _add_part_obj(doc, grp, f"Rig_Mast_{pi+1}", f"{mast_spec.name} #{pi+1} ({L_m:.2f} m)", sh_al, mast_spec.color_rgb)
                _record(mast_part_id, 1, L_m)
                created += 1

                # Add articulated top cap/spindle at mast head
                cap_sh = build_rigging_part_shape("mast_top_spindle")
                cap_sh.translate(FreeCAD.Vector(p1[0] * 1000.0, p1[1] * 1000.0, p1[2] * 1000.0))
                _add_part_obj(doc, grp, f"Rig_MastCap_{pi+1}", f"Mast Top Cap #{pi+1}", cap_sh, RIGGING_CATALOG["mast_top_spindle"].color_rgb)
                _record("mast_top_spindle", 1)
                created += 1

                # Mast baseplate at ground
                bp_sh = build_rigging_part_shape("baseplate_4bolt_s355")
                bp_sh.translate(FreeCAD.Vector(p0[0] * 1000.0, p0[1] * 1000.0, p0[2] * 1000.0))
                _add_part_obj(doc, grp, f"Rig_MastBase_{pi+1}", f"Mast Baseplate #{pi+1}", bp_sh, RIGGING_CATALOG["baseplate_4bolt_s355"].color_rgb)
                _record("baseplate_4bolt_s355", 1)
                created += 1

    # 2. Place Membrane Corner Clamping Plates + Bow Shackles + Turnbuckles along every guy cable or corner tie-down
    centroid = np.mean(mesh.nodes, axis=0)
    for gi, guy in enumerate(mesh.guy_cables):
        p_top = mesh.nodes[guy.top_node]
        p_anc = np.asarray(guy.anchor_xyz_m, dtype=np.float64)
        vec = p_anc - p_top
        dist = float(np.linalg.norm(vec))
        if dist < 0.2:
            continue
        u = vec / dist

        # Membrane corner plate at top node pointing inward toward canopy
        cp_sh = _align_shape_along_segment(build_rigging_part_shape(head_part_id), p_top, p_top - u * 0.25)
        _add_part_obj(doc, grp, f"Rig_CornerPlate_{gi+1}", f"{head_spec.name} #{gi+1}", cp_sh, head_spec.color_rgb)
        _record(head_part_id, 1)
        created += 1

        # Top bow shackle + swage fork
        shk_sh = _align_shape_along_segment(build_rigging_part_shape(shackle_part_id), p_top, p_anc)
        _add_part_obj(doc, grp, f"Rig_ShackleTop_{gi+1}", f"{shack_spec.name} #{gi+1}", shk_sh, shack_spec.color_rgb)
        _record(shackle_part_id, 2)  # top + bottom shackles
        _record("swage_fork_12mm", 2)
        created += 1

        # Turnbuckle / Ratchet tensioner near ground anchor end (0.15 m above anchor along cable)
        p_tb0 = p_anc - u * 0.12
        p_tb1 = p_anc - u * 0.55
        tb_sh = _align_shape_along_segment(build_rigging_part_shape(tensioner_part_id), p_tb0, p_tb1)
        _add_part_obj(doc, grp, f"Rig_Tensioner_{gi+1}", f"{tens_spec.name} #{gi+1}", tb_sh, tens_spec.color_rgb)
        _record(tensioner_part_id, 1)
        created += 1

        _register_anchor(guy.name, p_anc)

    # If tent has fixed corner nodes with NO guy cables (e.g. direct-anchored hypar / star sail / dome),
    # add corner plates, shackles, turnbuckles & perimeter masts/anchors directly!
    if not mesh.guy_cables:
        # Cluster distinct fixed anchor corners (skip dense arch-edge rings)
        for fi, n_idx in enumerate(mesh.fixed_nodes):
            pt = mesh.nodes[n_idx]
            # Check spacing >= 0.8 m to avoid duplicating closely-spaced edge points
            too_close = any(math.hypot(pt[0] - sx, pt[1] - sy) < 0.8 for sx, sy in seen_xy)
            if too_close:
                continue
            inward = centroid - pt
            inward_len = float(np.linalg.norm(inward))
            u_in = inward / max(inward_len, 1e-6)

            cp_sh = _align_shape_along_segment(build_rigging_part_shape(head_part_id), pt, pt + u_in * 0.25)
            _add_part_obj(doc, grp, f"Rig_CornerPlate_{fi+1}", f"{head_spec.name} #{fi+1}", cp_sh, head_spec.color_rgb)
            _record(head_part_id, 1)
            created += 1

            # Elevated anchor node: add vertical truss/mast column down to Z=0 if > 0.6 m high!
            if pt[2] > 0.60:
                p_base = np.array([pt[0], pt[1], 0.0], dtype=np.float64)
                m_sh = _align_shape_along_segment(build_rigging_part_shape(mast_part_id, length_m=pt[2]), p_base, pt)
                _add_part_obj(doc, grp, f"Rig_CornerMast_{fi+1}", f"{mast_spec.name} #{fi+1} ({pt[2]:.2f} m)", m_sh, mast_spec.color_rgb)
                _record(mast_part_id, 1, float(pt[2]))
                created += 1

            # Shackle + Turnbuckle at corner
            tb_sh = _align_shape_along_segment(build_rigging_part_shape(tensioner_part_id), pt, pt - u_in * 0.45)
            _add_part_obj(doc, grp, f"Rig_Tensioner_{fi+1}", f"{tens_spec.name} #{fi+1}", tb_sh, tens_spec.color_rgb)
            _record(tensioner_part_id, 1)
            _record(shackle_part_id, 1)
            created += 1

            _register_anchor(mesh.anchor_labels.get(n_idx, f"Anchor_{fi+1}"), pt)

    # 3. Auto-Size & Place Foundations / Ballast Blocks at EVERY ground anchor!
    req_uplift_kn = float(wind_calc.anchor_uplift_uls_kn) if wind_calc is not None else 8.0
    req_ballast_kg = float(wind_calc.required_ballast_per_anchor_kg) if wind_calc is not None else 1000.0

    if fnd_spec.ballast_mass_kg > 0.0:
        units_per_anchor = max(1, int(math.ceil(req_ballast_kg / fnd_spec.ballast_mass_kg)))
        units_per_anchor = min(units_per_anchor, 6)  # practical stack/pair limit per anchor
        provided_cap_kn = units_per_anchor * fnd_spec.ballast_mass_kg * 9.81 / 1000.0
        # Compare gravity ballast against required characteristic uplift * gamma_stb (encoded in req_ballast_kg)
        ballast_ok = (units_per_anchor * fnd_spec.ballast_mass_kg) >= req_ballast_kg - 1.0
    else:
        units_per_anchor = max(1, int(math.ceil(req_uplift_kn / max(fnd_spec.wll_kn, 1.0))))
        units_per_anchor = min(units_per_anchor, 4)
        provided_cap_kn = units_per_anchor * fnd_spec.wll_kn
        ballast_ok = provided_cap_kn >= req_uplift_kn - 0.1

    for ai, (alabel, apt) in enumerate(ground_anchors_m):
        for ui in range(units_per_anchor):
            f_sh = build_rigging_part_shape(foundation_part_id)
            if fnd_spec.ballast_mass_kg > 0.0:
                # Stack concrete blocks vertically (520mm) or place IBCs side-by-side (1250mm)!
                if foundation_part_id == "ballast_concrete_1000kg":
                    dx_mm, dz_mm = 0.0, ui * 525.0
                else:
                    dx_mm, dz_mm = (ui - 0.5 * (units_per_anchor - 1)) * 1250.0, 0.0
            else:
                dx_mm, dz_mm = (ui - 0.5 * (units_per_anchor - 1)) * 320.0, 0.0
            f_sh.translate(FreeCAD.Vector(apt[0] * 1000.0 + dx_mm, apt[1] * 1000.0, dz_mm))
            _add_part_obj(
                doc,
                grp,
                f"Rig_Fnd_{ai+1}_{ui+1}",
                f"{fnd_spec.name} ({alabel} #{ui+1})",
                f_sh,
                fnd_spec.color_rgb,
            )
            _record(foundation_part_id, 1)
            created += 1

    # 4. Aggregate BOM & Masses
    bom: List[RiggingBOMItem] = []
    hw_mass = 0.0
    bal_mass = 0.0
    for pid, (qty, t_len) in bom_counts.items():
        sp = RIGGING_CATALOG[pid]
        if sp.is_per_meter:
            mass = sp.mass_kg * t_len
            u_len = t_len / max(qty, 1)
        else:
            mass = sp.mass_kg * qty
            u_len = 0.0
        b_mass = sp.ballast_mass_kg * qty
        if b_mass > 0.0:
            bal_mass += b_mass
        else:
            hw_mass += mass
        bom.append(
            RiggingBOMItem(
                part_id=pid,
                name=sp.name,
                category=sp.category,
                standard=sp.standard,
                quantity=qty,
                unit_length_m=u_len,
                total_mass_kg=mass,
                unit_wll_kn=sp.wll_kn,
                ballast_mass_kg=b_mass,
            )
        )

    res = RiggingAssemblyResult(
        group_name=grp.Name,
        mast_part_id=mast_part_id,
        head_part_id=head_part_id,
        tensioner_part_id=tensioner_part_id,
        shackle_part_id=shackle_part_id,
        foundation_part_id=foundation_part_id,
        objects_created=created,
        anchor_count=len(ground_anchors_m),
        foundation_units_per_anchor=units_per_anchor,
        total_hardware_mass_kg=hw_mass,
        total_ballast_mass_kg=bal_mass,
        total_system_mass_kg=hw_mass + bal_mass,
        provided_anchor_capacity_kn=provided_cap_kn,
        required_anchor_uplift_kn=req_uplift_kn,
        ballast_ok=ballast_ok,
        bom=bom,
    )

    if study is not None:
        if not hasattr(study, "RiggingPlanJSON"):
            study.addProperty("App::PropertyString", "RiggingPlanJSON", "Tensile", "Serialized 3D Rigging Assembly & BOM")
        study.RiggingPlanJSON = json.dumps(res.to_dict())

    doc.recompute()
    return res


def build_truss_stage_frame(
    doc,
    span_x_m: float = 10.0,
    span_y_m: float = 8.0,
    eaves_height_m: float = 5.0,
    ridge_rise_m: float = 1.6,
    bays_x: int = 2,
    bays_y: int = 1,
    truss_part_id: str = "truss_f34_box",
    foundation_part_id: str = "ballast_concrete_1000kg",
    include_canopy_tent: bool = True,
) -> Dict[str, Any]:
    """Web-simulator style 1-click Modular Truss Stage & Event Tent Frame Generator!

    Builds vertical truss towers, 6-way F34 corner blocks, overhead horizontal perimeter beams,
    pitched gable/ridge roof trusses, baseplates, and ballast blocks at every tower foot —
    and optionally generates & form-finds a tensioned PVC canopy stretched directly across the roof!
    """
    import FreeCAD

    if doc is None:
        raise ValueError("No active FreeCAD document.")

    sx = max(4.0, float(span_x_m))
    sy = max(4.0, float(span_y_m))
    h = max(2.5, float(eaves_height_m))
    rise = max(0.0, float(ridge_rise_m))
    nx = max(1, min(6, int(bays_x)))
    ny = max(1, min(4, int(bays_y)))

    truss_spec = get_rigging_part(truss_part_id)
    fnd_spec = get_rigging_part(foundation_part_id)
    cube_spec = get_rigging_part("truss_corner_cube_f34")
    bp_spec = get_rigging_part("baseplate_4bolt_s355")

    grp = _clear_or_create_group(doc, "TrussStage_Assembly", f"Modular Truss Stage ({sx:g}x{sy:g}x{h:g} m)")

    xs = np.linspace(-0.5 * sx, 0.5 * sx, nx + 1)
    ys = np.linspace(-0.5 * sy, 0.5 * sy, ny + 1)
    created = 0
    total_truss_m = 0.0
    tower_count = 0
    cube_count = 0

    # 1. Vertical Perimeter Truss Towers + Baseplates + Ballast + Corner Cubes
    tower_xy = []
    for ix, x in enumerate(xs):
        for iy, y in enumerate(ys):
            if ix in (0, nx) or iy in (0, ny):
                tower_xy.append((float(x), float(y)))

    for ti, (tx, ty) in enumerate(tower_xy):
        p0 = np.array([tx, ty, 0.0])
        p1 = np.array([tx, ty, h])
        t_sh = _align_shape_along_segment(build_rigging_part_shape(truss_part_id, length_m=h), p0, p1)
        _add_part_obj(doc, grp, f"Stage_Tower_{ti+1}", f"Truss Tower #{ti+1} ({h:g} m)", t_sh, truss_spec.color_rgb)
        total_truss_m += h
        tower_count += 1
        created += 1

        # Top 6-way corner cube
        c_sh = build_truss_corner_cube_shape()
        c_sh.translate(FreeCAD.Vector(tx * 1000.0, ty * 1000.0, h * 1000.0))
        _add_part_obj(doc, grp, f"Stage_Cube_{ti+1}", f"Corner Block #{ti+1}", c_sh, cube_spec.color_rgb)
        cube_count += 1
        created += 1

        # Steel baseplate
        b_sh = build_rigging_part_shape("baseplate_4bolt_s355")
        b_sh.translate(FreeCAD.Vector(tx * 1000.0, ty * 1000.0, 0.0))
        _add_part_obj(doc, grp, f"Stage_Base_{ti+1}", f"Baseplate #{ti+1}", b_sh, bp_spec.color_rgb)
        created += 1

        # Ballast block tucked neatly outside tower base
        out_x = 0.75 if tx >= 0 else -0.75
        f_sh = build_rigging_part_shape(foundation_part_id)
        f_sh.translate(FreeCAD.Vector((tx + out_x) * 1000.0, ty * 1000.0, 0.0))
        _add_part_obj(doc, grp, f"Stage_Ballast_{ti+1}", f"{fnd_spec.name} #{ti+1}", f_sh, fnd_spec.color_rgb)
        created += 1

    # 2. Horizontal Eaves Perimeter Beams along X and Y
    beam_idx = 0
    for iy in (0, ny):
        y = float(ys[iy])
        for ix in range(nx):
            beam_idx += 1
            p0 = np.array([float(xs[ix]), y, h])
            p1 = np.array([float(xs[ix + 1]), y, h])
            seg_l = float(np.linalg.norm(p1 - p0))
            sh = _align_shape_along_segment(build_rigging_part_shape(truss_part_id, length_m=seg_l), p0, p1)
            _add_part_obj(doc, grp, f"Stage_BeamX_{beam_idx}", f"Eaves Truss X #{beam_idx}", sh, truss_spec.color_rgb)
            total_truss_m += seg_l
            created += 1

    for ix in (0, nx):
        x = float(xs[ix])
        for iy in range(ny):
            beam_idx += 1
            p0 = np.array([x, float(ys[iy]), h])
            p1 = np.array([x, float(ys[iy + 1]), h])
            seg_l = float(np.linalg.norm(p1 - p0))
            sh = _align_shape_along_segment(build_rigging_part_shape(truss_part_id, length_m=seg_l), p0, p1)
            _add_part_obj(doc, grp, f"Stage_BeamY_{beam_idx}", f"Eaves Truss Y #{beam_idx}", sh, truss_spec.color_rgb)
            total_truss_m += seg_l
            created += 1

    # 3. Pitched Roof Rafters & Ridge Beam at each X bay station
    if rise > 0.1:
        for ix, x in enumerate(xs):
            p_left = np.array([float(x), -0.5 * sy, h])
            p_peak = np.array([float(x), 0.0, h + rise])
            p_right = np.array([float(x), 0.5 * sy, h])
            for side_name, pa, pb in (("L", p_left, p_peak), ("R", p_right, p_peak)):
                rl = float(np.linalg.norm(pb - pa))
                r_sh = _align_shape_along_segment(build_rigging_part_shape("truss_f33_tri", length_m=rl), pa, pb)
                _add_part_obj(doc, grp, f"Stage_Rafter_{ix+1}_{side_name}", f"Roof Rafter #{ix+1}{side_name}", r_sh, truss_spec.color_rgb)
                total_truss_m += rl
                created += 1
        # Ridge beam along X
        p_r0 = np.array([-0.5 * sx, 0.0, h + rise])
        p_r1 = np.array([0.5 * sx, 0.0, h + rise])
        r_sh = _align_shape_along_segment(build_rigging_part_shape("truss_f33_tri", length_m=sx), p_r0, p_r1)
        _add_part_obj(doc, grp, "Stage_RidgeBeam", f"Ridge Truss ({sx:g} m)", r_sh, truss_spec.color_rgb)
        total_truss_m += sx
        created += 1

    study_obj = None
    if include_canopy_tent:
        from .cad_builder import create_or_update_tensile_study
        from .form_finding import solve_form_finding
        from .presets import generate_preset

        for stale in ("TensileStudy_MastsAndPoles", "TensileStudy_Cables", "TensileStudy_AnchorPlates"):
            old_obj = doc.getObject(stale)
            if old_obj is not None:
                try:
                    doc.removeObject(old_obj.Name)
                except Exception:
                    pass

        mesh = generate_preset(
            "ridge_valley",
            n_bays=nx,
            bay_width_m=sx / float(nx),
            span_y_m=sy,
            ridge_z_m=h + rise + 0.20,
            valley_z_m=h + 0.25,
            eave_z_m=h + 0.15,
        )
        ff = solve_form_finding(mesh)
        study_obj = create_or_update_tensile_study(
            doc, ff.mesh, ff_result=ff, study_name="TensileStudy", build_cad_hardware=False
        )

    doc.recompute()
    total_truss_kg = total_truss_m * truss_spec.mass_kg + cube_count * cube_spec.mass_kg + tower_count * bp_spec.mass_kg
    total_ballast_kg = tower_count * fnd_spec.ballast_mass_kg
    return {
        "group": grp,
        "study": study_obj,
        "tower_count": tower_count,
        "cube_count": cube_count,
        "total_truss_m": round(total_truss_m, 2),
        "total_truss_mass_kg": round(total_truss_kg, 1),
        "total_ballast_kg": round(total_ballast_kg, 1),
        "objects_created": created,
    }
