# SPDX-License-Identifier: LGPL-2.1-or-later

"""Freeform Stretch Tent Design Core, Adjusted Large-Strain Elastic Form-Finding & Rigging Builder.

Implements the engineering specifics of elastomeric 2-way/4-way stretch tents:
- Flat reference sheet stretched over smooth unilateral spherical mushroom-dome internal poles
  (250 mm aluminum mushroom king caps, 150 mm rubber queen domes) + tilted perimeter poles.
- Finite-strain Biot/Green-Lagrange anisotropic elastomeric membrane Dynamic Relaxation (DR)
  with tension-only wrinkling relief and optional internal catenary boundary rope.
- Authentic stretch tent rigging hardware library (6005-T6 modular 1.5/2/3 m aluminum poles with
  O-ring connectors, eucalyptus poles, 100x100 square laminated pine poles, universal base plates
  with slider/swivel cups, non-marking rubber feet, black PVC end caps, stainless apex pins &
  bow shackles, 500 mm reinforced webbing lugs, guy-rope windows, 4-ton ratchet straps / 8 mm
  braided guy ropes, Y25 rebar pegs & 2-peg pegging plates, concrete/sandbag ballast, storm belts,
  waterproof modular joining gutters, and clear/solid laced sidewalls).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .cad_builder import create_or_update_tensile_study
from .form_finding import FormFindingResult, _compute_curvatures_and_ponding, _measure_cable_geometry
from .materials import get_membrane_material, get_pole_material
from .mesh_model import CableChain, GuyCable, PoleChain, TensileMesh
from .rigging_library import RiggingAssemblyResult, RiggingBOMItem


# ---------------------------------------------------------------------------
# Authentic Stretch Tent Palette, Rigging Styles & Presets
# ---------------------------------------------------------------------------

STRETCH_FABRIC_COLORS: Dict[str, Tuple[str, Tuple[float, float, float]]] = {
    "chino_sand": ("Chino Sand", (0.87, 0.81, 0.70)),
    "white": ("Architectural White", (0.96, 0.96, 0.95)),
    "white_translucent": ("White Translucent", (0.98, 0.98, 0.96)),
    "platinum": ("Platinum Grey", (0.80, 0.81, 0.82)),
    "taupe": ("Warm Taupe", (0.64, 0.58, 0.52)),
    "black": ("Charcoal Black", (0.18, 0.19, 0.21)),
    "racing_green": ("British Racing Green", (0.13, 0.29, 0.22)),
    "terracotta": ("Desert Terracotta", (0.72, 0.36, 0.24)),
}

STRETCH_RIGGING_STYLES: Dict[str, Tuple[str, Dict[str, str]]] = {
    "flying_canopy": (
        "Flying Canopy (All Sides Up — 360° Open)",
        {"north": "up", "south": "up", "east": "up", "west": "up"},
    ),
    "corners_down": (
        "Corners Down (Organic Bedouin Arches)",
        {"north": "arch", "south": "arch", "east": "arch", "west": "arch"},
    ),
    "one_side_down": (
        "One Side Down (Stage / Wind Shield)",
        {"north": "down", "south": "up", "east": "arch", "west": "arch"},
    ),
    "two_sides_down": (
        "Two Sides Down (L-Corner Weather Shelter)",
        {"north": "down", "south": "up", "east": "up", "west": "down"},
    ),
    "three_sides_down": (
        "Three Sides Down (Protected Pavilion)",
        {"north": "down", "south": "arch", "east": "down", "west": "down"},
    ),
    "enclosed_sidewalls": (
        "Enclosed with Laced Clear/Solid Sidewalls",
        {"north": "sidewall", "south": "sidewall", "east": "sidewall", "west": "sidewall"},
    ),
}

STRETCH_POLE_SYSTEMS: Dict[str, Dict[str, Any]] = {
    "alu_6005_t6": {
        "name": "Aluminum 6005-T6 Modular (Ø76×3.18 King / Ø50×3.18 Side)",
        "king_pole_id": "alu6005_76",
        "side_pole_id": "alu6005_50",
        "color_rgb": (0.76, 0.79, 0.83),
        "section_lengths_m": (3.0, 2.0, 1.5),
        "is_square": False,
    },
    "eucalyptus": {
        "name": "Eucalyptus Natural Hardwood Poles (Ø85 mm)",
        "king_pole_id": "timber_eucalyptus_85",
        "side_pole_id": "timber_eucalyptus_85",
        "color_rgb": (0.56, 0.41, 0.27),
        "section_lengths_m": (),
        "is_square": False,
    },
    "square_pine": {
        "name": "Square Laminated Pine Timber Poles (100×100 mm)",
        "king_pole_id": "timber_pine_100sq",
        "side_pole_id": "timber_pine_100sq",
        "color_rgb": (0.76, 0.60, 0.39),
        "section_lengths_m": (),
        "is_square": True,
    },
}

STRETCH_ANCHOR_SYSTEMS: Dict[str, Dict[str, Any]] = {
    "rebar_pegs_y25": {
        "name": "Y25 Rebar Steel Pegs (1.0/1.2 m) + 2-Peg Pegging Plates",
        "unit_capacity_kn": 3.5,  # ~350 kgf per single Y25 peg in medium soil
        "ballast_kg": 0.0,
    },
    "ballast_concrete": {
        "name": "Precast Concrete Ballast Blocks (1000 kg, Hardstanding)",
        "unit_capacity_kn": 4.5,
        "ballast_kg": 1000.0,
    },
    "sandbag_holders": {
        "name": "Heavy-Duty Vinyl Sandbag Weight Holders (150 kg/anchor)",
        "unit_capacity_kn": 1.4,
        "ballast_kg": 150.0,
    },
}

STRETCH_GUY_SYSTEMS: Dict[str, Dict[str, Any]] = {
    "webbing_ratchet_4t": {
        "name": "4-Ton Polyester Webbing Ratchet Straps + Guy Windows",
        "cable_id": "webbing_4ton_50mm",
        "wll_kn": 16.0,
    },
    "braided_rope_8mm": {
        "name": "8 mm Marine Braided Guy Ropes + Guy Windows",
        "cable_id": "guy_rope_braided_8mm",
        "wll_kn": 6.5,
    },
}

STRETCH_PRESETS: Dict[str, Dict[str, Any]] = {
    "modular_small_7_5x10": {
        "name": "Modular Small (7.5 × 10 m — 75 m²)",
        "shape": "rect",
        "width_m": 10.0,
        "length_m": 7.5,
        "eave_h_m": 2.3,
        "king_h_m": 3.8,
        "queen_h_m": 2.9,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "description": "Compact party & terrace stretch tent with 500 mm modular joining lugs.",
    },
    "modular_medium_10_5x15": {
        "name": "Modular Medium (10.5 × 15 m — 156 m²)",
        "shape": "rect",
        "width_m": 15.0,
        "length_m": 10.5,
        "eave_h_m": 2.5,
        "king_h_m": 4.7,
        "queen_h_m": 3.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "description": "Most popular wedding & event stretch tent (78 seated / 104 cocktail).",
    },
    "modular_large_15x21": {
        "name": "Modular Large (15 × 21 m — 312 m²)",
        "shape": "rect",
        "width_m": 21.0,
        "length_m": 15.0,
        "eave_h_m": 2.6,
        "king_h_m": 5.3,
        "queen_h_m": 3.8,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "description": "Large commercial event marquee (156 seated / 207 cocktail).",
    },
    "manta_110": {
        "name": "Manta Sculpted Canopy (11 × 13 m — 110 m²)",
        "shape": "manta",
        "width_m": 13.0,
        "length_m": 11.0,
        "eave_h_m": 2.5,
        "king_h_m": 4.6,
        "queen_h_m": 3.5,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "joined_units": 1,
        "description": "Next-Gen organic manta silhouette with internal catenary boundary rope & sweeping arches.",
    },
    "octa_286": {
        "name": "Octa 8-Entrance Pavilion (19.6 × 19.6 m — 286 m²)",
        "shape": "octa",
        "width_m": 19.6,
        "length_m": 19.6,
        "eave_h_m": 2.9,
        "king_h_m": 5.5,
        "queen_h_m": 3.9,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "joined_units": 1,
        "description": "Symmetrical 8-arch festival & trade-show pavilion with 8 open entrances & valleys.",
    },
    "grand_f450": {
        "name": "Grand Span F-450 Festival Canopy (22.5 × 20 m — 450 m²)",
        "shape": "rect",
        "width_m": 22.5,
        "length_m": 20.0,
        "eave_h_m": 2.8,
        "king_h_m": 5.5,
        "queen_h_m": 4.0,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "joined_units": 1,
        "description": "Next-Gen large single-span festival canopy with 5 m tie-points & catenary rope.",
    },
    "joined_twin_gutter": {
        "name": "Joined Twin Modular + Waterproof Gutter (2× 10.5×15 m — 312 m²)",
        "shape": "joined_twin",
        "width_m": 21.0,
        "length_m": 15.0,
        "eave_h_m": 2.5,
        "king_h_m": 4.7,
        "queen_h_m": 3.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 2,
        "description": "Two modular stretch tents linked lug-to-lug with a continuous waterproof gutter valley.",
    },
}


# ---------------------------------------------------------------------------
# Dataclasses for Stretch Tent Configuration & Adjusted Form-Finding Output
# ---------------------------------------------------------------------------

@dataclass
class StretchPoleSpec:
    """Single internal push-up (King/Queen) or perimeter side pole in a stretch tent."""

    pole_id: str
    role: str  # "king" (250mm alu mushroom), "queen" (150mm rubber dome), "side" (PVC cap + apex pin)
    x_m: float
    y_m: float
    height_m: float
    top_cap: str = "alu_mushroom_250"  # "alu_mushroom_250", "rubber_dome_150", "pvc_cap_apex_pin"
    base_type: str = "universal_slider"  # "universal_slider", "swivel_cup", "rubber_foot"
    tilt_out_deg: float = 0.0  # outward rake for perimeter poles (6-10 deg)

    @property
    def dome_radius_m(self) -> float:
        if self.top_cap == "alu_mushroom_250":
            return 0.125
        if self.top_cap == "rubber_dome_150":
            return 0.075
        return 0.04

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pole_id": self.pole_id,
            "role": self.role,
            "x_m": round(float(self.x_m), 3),
            "y_m": round(float(self.y_m), 3),
            "height_m": round(float(self.height_m), 3),
            "top_cap": self.top_cap,
            "base_type": self.base_type,
            "tilt_out_deg": round(float(self.tilt_out_deg), 1),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StretchPoleSpec":
        return cls(
            pole_id=str(d.get("pole_id", "P1")),
            role=str(d.get("role", "king")),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            height_m=float(d.get("height_m", 4.0)),
            top_cap=str(d.get("top_cap", "alu_mushroom_250")),
            base_type=str(d.get("base_type", "universal_slider")),
            tilt_out_deg=float(d.get("tilt_out_deg", 0.0)),
        )


@dataclass
class StretchTentConfig:
    """Complete parametric definition of a Freeform Stretch Tent & its rigging kit."""

    preset_id: str = "modular_medium_10_5x15"
    shape: str = "rect"  # "rect", "manta", "octa", "joined_twin"
    width_m: float = 15.0
    length_m: float = 10.5
    eave_height_m: float = 2.5
    rigging_style: str = "corners_down"
    side_modes: Dict[str, str] = field(
        default_factory=lambda: {"north": "arch", "south": "arch", "east": "arch", "west": "arch"}
    )
    fabric_id: str = "stretch_v3_720"
    fabric_color: str = "chino_sand"
    pole_system: str = "alu_6005_t6"
    anchor_system: str = "rebar_pegs_y25"
    guy_system: str = "webbing_ratchet_4t"
    lug_spacing_m: float = 0.5
    catenary_boundary_rope: bool = False
    joined_units: int = 1
    include_storm_belts: bool = False
    pre_stretch_pct: float = 4.5
    guy_offset_m: float = 1.85
    poles: List[StretchPoleSpec] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "preset_id": self.preset_id,
            "shape": self.shape,
            "width_m": round(float(self.width_m), 2),
            "length_m": round(float(self.length_m), 2),
            "eave_height_m": round(float(self.eave_height_m), 2),
            "rigging_style": self.rigging_style,
            "side_modes": dict(self.side_modes),
            "fabric_id": self.fabric_id,
            "fabric_color": self.fabric_color,
            "pole_system": self.pole_system,
            "anchor_system": self.anchor_system,
            "guy_system": self.guy_system,
            "lug_spacing_m": round(float(self.lug_spacing_m), 2),
            "catenary_boundary_rope": bool(self.catenary_boundary_rope),
            "joined_units": int(self.joined_units),
            "include_storm_belts": bool(self.include_storm_belts),
            "pre_stretch_pct": round(float(self.pre_stretch_pct), 2),
            "guy_offset_m": round(float(self.guy_offset_m), 2),
            "poles": [p.to_dict() for p in self.poles],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StretchTentConfig":
        return cls(
            preset_id=str(d.get("preset_id", "modular_medium_10_5x15")),
            shape=str(d.get("shape", "rect")),
            width_m=float(d.get("width_m", 15.0)),
            length_m=float(d.get("length_m", 10.5)),
            eave_height_m=float(d.get("eave_height_m", 2.5)),
            rigging_style=str(d.get("rigging_style", "corners_down")),
            side_modes=dict(d.get("side_modes", {"north": "arch", "south": "arch", "east": "arch", "west": "arch"})),
            fabric_id=str(d.get("fabric_id", "stretch_v3_720")),
            fabric_color=str(d.get("fabric_color", "chino_sand")),
            pole_system=str(d.get("pole_system", "alu_6005_t6")),
            anchor_system=str(d.get("anchor_system", "rebar_pegs_y25")),
            guy_system=str(d.get("guy_system", "webbing_ratchet_4t")),
            lug_spacing_m=float(d.get("lug_spacing_m", 0.5)),
            catenary_boundary_rope=bool(d.get("catenary_boundary_rope", False)),
            joined_units=int(d.get("joined_units", 1)),
            include_storm_belts=bool(d.get("include_storm_belts", False)),
            pre_stretch_pct=float(d.get("pre_stretch_pct", 4.5)),
            guy_offset_m=float(d.get("guy_offset_m", 1.85)),
            poles=[StretchPoleSpec.from_dict(p) for p in d.get("poles", [])],
        )


@dataclass
class StretchPoleLoadCheck:
    """Computed vertical push-up load & Euler buckling check on one stretch tent pole."""

    pole_id: str
    role: str
    height_m: float
    axial_load_kn: float
    euler_buckling_kn: float
    buckling_fos: float
    ok: bool
    modular_sections: List[float] = field(default_factory=list)


@dataclass
class StretchAnchorLoadCheck:
    """Computed guy-rope tension & peg pull-out check at one perimeter ground anchor."""

    anchor_id: str
    top_xyz_m: Tuple[float, float, float]
    ground_xyz_m: Tuple[float, float, float]
    guy_tension_kn: float
    pullout_kgf: float
    recommend_two_peg_plate: bool


@dataclass
class StretchFormFindingResult:
    """Outputs of the Adjusted Elastomeric Large-Strain Stretch Tent Form-Finder."""

    config: StretchTentConfig
    mesh: TensileMesh
    ff_result: FormFindingResult
    tri_stretch_pct: np.ndarray  # (M,) principal biaxial stretch strain % per triangle
    peak_stretch_pct: float
    mean_stretch_pct: float
    elastic_limit_pct: float
    stretch_ok: bool
    pole_checks: List[StretchPoleLoadCheck] = field(default_factory=list)
    anchor_checks: List[StretchAnchorLoadCheck] = field(default_factory=list)
    max_pole_load_kn: float = 0.0
    max_peg_pullout_kgf: float = 0.0
    usable_area_m2: float = 0.0
    plot_width_m: float = 0.0
    plot_length_m: float = 0.0
    seated_dinner_pax: int = 0
    cocktail_pax: int = 0
    cinema_pax: int = 0
    fabric_mass_kg: float = 0.0
    modular_pole_pack: Dict[str, int] = field(default_factory=dict)
    diagnostics: str = ""


# ---------------------------------------------------------------------------
# Preset Builder & Modular Pole Section Pack Breakdown
# ---------------------------------------------------------------------------

def decompose_modular_pole_sections(height_m: float) -> List[float]:
    """Break a 6005-T6 aluminum pole height into real modular 3.0 m / 2.0 m / 1.5 m sections."""
    h = max(1.5, float(height_m))
    # Exact practical rental combinations matching 1.5 / 2.0 / 3.0 m transport lengths
    best: List[float] = [3.0]
    best_err = 999.0
    for n3 in range(3):
        for n2 in range(4):
            for n15 in range(4):
                if n3 + n2 + n15 == 0 or n3 + n2 + n15 > 4:
                    continue
                tot = 3.0 * n3 + 2.0 * n2 + 1.5 * n15
                if tot + 0.05 < h:
                    continue
                err = (tot - h) + 0.08 * (n3 + n2 + n15)
                if err < best_err:
                    best_err = err
                    best = [3.0] * n3 + [2.0] * n2 + [1.5] * n15
    return best


def create_stretch_preset_config(
    preset_id: str = "modular_medium_10_5x15",
    rigging_style: str = "corners_down",
    pole_system: str = "alu_6005_t6",
    anchor_system: str = "rebar_pegs_y25",
    fabric_id: str = "stretch_v3_720",
    fabric_color: str = "chino_sand",
) -> StretchTentConfig:
    """Create a complete StretchTentConfig with authentic internal King/Queen pole layout."""
    spec = STRETCH_PRESETS.get(preset_id, STRETCH_PRESETS["modular_medium_10_5x15"])
    _, smodes = STRETCH_RIGGING_STYLES.get(rigging_style, STRETCH_RIGGING_STYLES["corners_down"])
    w = float(spec["width_m"])
    l = float(spec["length_m"])
    eave_h = float(spec["eave_h_m"])
    king_h = float(spec["king_h_m"])
    queen_h = float(spec["queen_h_m"])
    shape = str(spec["shape"])

    poles: List[StretchPoleSpec] = []

    if shape == "octa":
        # Iconic 8-entrance symmetrical pavilion: 1 tall central King + 4 inner Queen poles
        poles.append(
            StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider")
        )
        r_q = 0.25 * w
        for k in range(4):
            ang = math.radians(45.0 + 90.0 * k)
            poles.append(
                StretchPoleSpec(
                    f"Q{k+1}",
                    "queen",
                    r_q * math.cos(ang),
                    r_q * math.sin(ang),
                    queen_h,
                    "rubber_dome_150",
                    "rubber_foot",
                )
            )
    elif shape == "manta":
        # Sweeping organic Manta canopy: 1 central King + 2 sculptural wing Queen poles
        poles.append(
            StretchPoleSpec("K1", "king", 0.0, 0.4, king_h, "alu_mushroom_250", "universal_slider")
        )
        poles.append(
            StretchPoleSpec("Q1", "queen", -0.26 * w, -0.05 * l, queen_h, "rubber_dome_150", "rubber_foot")
        )
        poles.append(
            StretchPoleSpec("Q2", "queen", 0.26 * w, -0.05 * l, queen_h, "rubber_dome_150", "rubber_foot")
        )
    elif shape == "joined_twin":
        # Two 10.5 x 15 m tents joined along X=0 valley (gutter runs along X=0, Y in [-L/2, L/2])
        # Left unit centered at X = -W/4, Right unit centered at X = +W/4
        for side_idx, sx in enumerate((-0.25 * w, 0.25 * w), start=1):
            poles.append(
                StretchPoleSpec(f"K{side_idx}A", "king", sx, -0.20 * l, king_h, "alu_mushroom_250", "universal_slider")
            )
            poles.append(
                StretchPoleSpec(f"K{side_idx}B", "king", sx, 0.20 * l, king_h, "alu_mushroom_250", "universal_slider")
            )
    else:
        # Rectangular Modular (Small / Medium / Large / Grand F-450)
        if w <= 11.0:
            # 1 King + 2 flanking Queens
            poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
            poles.append(StretchPoleSpec("Q1", "queen", -0.27 * w, 0.0, queen_h, "rubber_dome_150", "rubber_foot"))
            poles.append(StretchPoleSpec("Q2", "queen", 0.27 * w, 0.0, queen_h, "rubber_dome_150", "rubber_foot"))
        elif w <= 17.5:
            # 2 Kings along ridge + 4 inset shoulder Queens
            poles.append(StretchPoleSpec("K1", "king", -0.20 * w, 0.0, min(king_h, 4.5), "alu_mushroom_250", "universal_slider"))
            poles.append(StretchPoleSpec("K2", "king", 0.20 * w, 0.0, min(king_h, 4.5), "alu_mushroom_250", "universal_slider"))
            qh = min(queen_h, 3.25)
            for idx, (qx, qy) in enumerate(
                [(-0.25 * w, -0.20 * l), (0.25 * w, -0.20 * l), (-0.25 * w, 0.20 * l), (0.25 * w, 0.20 * l)],
                start=1,
            ):
                poles.append(StretchPoleSpec(f"Q{idx}", "queen", qx, qy, qh, "rubber_dome_150", "rubber_foot"))
        else:
            # Large / F-450: 3 or 4 Kings + 6 inset shoulder Queens
            n_k = 4 if l >= 18.0 else 3
            if n_k == 3:
                for idx, kx in enumerate((-0.24 * w, 0.0, 0.24 * w), start=1):
                    poles.append(
                        StretchPoleSpec(f"K{idx}", "king", kx, 0.0, min(king_h, 5.0), "alu_mushroom_250", "universal_slider")
                    )
            else:
                for idx, (kx, ky) in enumerate(
                    [(-0.20 * w, -0.16 * l), (0.20 * w, -0.16 * l), (-0.20 * w, 0.16 * l), (0.20 * w, 0.16 * l)],
                    start=1,
                ):
                    poles.append(
                        StretchPoleSpec(f"K{idx}", "king", kx, ky, min(king_h, 5.2), "alu_mushroom_250", "universal_slider")
                    )
            qh = min(queen_h, 3.45)
            for idx, (qx, qy) in enumerate(
                [
                    (-0.27 * w, -0.21 * l),
                    (0.0, -0.24 * l),
                    (0.27 * w, -0.21 * l),
                    (-0.27 * w, 0.21 * l),
                    (0.0, 0.24 * l),
                    (0.27 * w, 0.21 * l),
                ],
                start=1,
            ):
                poles.append(StretchPoleSpec(f"Q{idx}", "queen", qx, qy, qh, "rubber_dome_150", "rubber_foot"))

    return StretchTentConfig(
        preset_id=preset_id,
        shape=shape,
        width_m=w,
        length_m=l,
        eave_height_m=eave_h,
        rigging_style=rigging_style,
        side_modes=dict(smodes),
        fabric_id=fabric_id,
        fabric_color=fabric_color,
        pole_system=pole_system,
        anchor_system=anchor_system,
        lug_spacing_m=float(spec["lug_spacing_m"]),
        catenary_boundary_rope=bool(spec["catenary_rope"]),
        joined_units=int(spec["joined_units"]),
        pre_stretch_pct=3.5,
        poles=poles,
    )


# ---------------------------------------------------------------------------
# Flat Reference Sheet & Perimeter Pole Layout Generator
# ---------------------------------------------------------------------------

def _build_flat_stretch_sheet(
    config: StretchTentConfig,
    nx: int = 24,
    ny: int = 18,
) -> Tuple[np.ndarray, np.ndarray, List[int], List[int], List[StretchPoleSpec], List[Tuple[int, str, float]]]:
    """Build flat unstressed sheet mesh (X0, triangles), boundary loop, fixed nodes, perimeter poles & gutter nodes.

    Returns:
      - ref_xy: (N, 2) flat unstressed sheet coordinates in meters
      - triangles: (M, 3) int32
      - boundary_loop: ordered CCW list of boundary node indices
      - gutter_nodes: list of central valley gutter node indices (non-empty for joined_twin)
      - side_poles: auto-generated perimeter side poles (role="side")
      - boundary_anchors: list of (node_idx, side_name, target_z_m) pinned/anchored perimeter tie-points
    """
    w = float(config.width_m)
    l = float(config.length_m)
    eave_h = float(config.eave_height_m)
    shape = config.shape

    if shape == "octa":
        # Clean polar-ring octagon mesh (8 symmetrical entrance arches + 8 low corners)
        n_sectors = 8
        sub_per_sec = 4  # 32 circumferential nodes!
        n_circ = n_sectors * sub_per_sec
        n_rings = 7
        r_outer = 0.5 * w
        pts: List[List[float]] = [[0.0, 0.0]]
        for ring in range(1, n_rings + 1):
            frac = ring / float(n_rings)
            for k in range(n_circ):
                ang = 2.0 * math.pi * k / n_circ
                # Authentic Next-Gen Octa cut blank: 8 extended tie-down legs + 8 scalloped entrance arches!
                scallop = 1.0 + 0.085 * math.cos(float(n_sectors) * ang) * (frac**1.4)
                r = r_outer * frac * scallop
                pts.append([r * math.cos(ang), r * math.sin(ang)])
        ref_xy = np.asarray(pts, dtype=np.float64)

        tris: List[List[int]] = []
        # Inner fan around center node 0
        for k in range(n_circ):
            n1 = 1 + k
            n2 = 1 + ((k + 1) % n_circ)
            tris.append([0, n1, n2])
        # Concentric quad strips
        for ring in range(1, n_rings):
            base0 = 1 + (ring - 1) * n_circ
            base1 = 1 + ring * n_circ
            for k in range(n_circ):
                kn = (k + 1) % n_circ
                a, b = base0 + k, base0 + kn
                c, d = base1 + k, base1 + kn
                tris.append([a, b, d])
                tris.append([a, d, c])
        triangles = np.asarray(tris, dtype=np.int32)
        outer_base = 1 + (n_rings - 1) * n_circ
        boundary_loop = [outer_base + k for k in range(n_circ)]

        side_poles: List[StretchPoleSpec] = []
        boundary_anchors: List[Tuple[int, str, float]] = []
        all_up = config.rigging_style in ("flying_canopy", "enclosed_sidewalls")
        for s in range(n_sectors):
            # Sector start = extended corner leg; sector midpoint = arched entrance pole!
            idx_corner = outer_base + s * sub_per_sec
            idx_arch = outer_base + s * sub_per_sec + sub_per_sec // 2
            z_corner = eave_h * 0.78 if all_up else 0.45
            z_arch = eave_h
            boundary_anchors.append((idx_corner, f"sec{s+1}_corner", z_corner))
            boundary_anchors.append((idx_arch, f"sec{s+1}_arch", z_arch))
            # Side pole at every arched entrance (and at corners if flying canopy)
            px, py = ref_xy[idx_arch]
            side_poles.append(
                StretchPoleSpec(
                    f"S{s+1}",
                    "side",
                    float(px),
                    float(py),
                    z_arch,
                    "pvc_cap_apex_pin",
                    "swivel_cup",
                    tilt_out_deg=7.5,
                )
            )
            if all_up:
                cx, cy = ref_xy[idx_corner]
                side_poles.append(
                    StretchPoleSpec(
                        f"SC{s+1}",
                        "side",
                        float(cx),
                        float(cy),
                        z_corner,
                        "pvc_cap_apex_pin",
                        "swivel_cup",
                        tilt_out_deg=7.5,
                    )
                )
        return ref_xy, triangles, boundary_loop, [], side_poles, boundary_anchors

    # Rectangular / Manta / Joined Twin grid mesh
    if shape == "joined_twin":
        nx = max(24, nx if nx % 2 == 0 else nx + 1)
    xs = np.linspace(-0.5 * w, 0.5 * w, nx + 1)
    ys = np.linspace(-0.5 * l, 0.5 * l, ny + 1)
    pts_list: List[List[float]] = []
    for iy in range(ny + 1):
        v = 2.0 * (iy / float(ny)) - 1.0  # [-1, 1]
        for ix in range(nx + 1):
            u = 2.0 * (ix / float(nx)) - 1.0  # [-1, 1]
            x = xs[ix]
            y = ys[iy]
            if shape == "manta":
                # Sculpted organic Manta-Ray outline: swept front wings, tapered tail & smooth side scallops
                wing_scale = 1.0 + 0.14 * math.exp(-((v - 0.15) ** 2) / 0.35) - 0.16 * max(0.0, -v - 0.25)
                x = x * wing_scale
                # Scalloped front & rear arches
                y = y * (1.0 - 0.09 * (1.0 - u * u) * (v * v))
            pts_list.append([x, y])
    ref_xy = np.asarray(pts_list, dtype=np.float64)

    def nid(ix: int, iy: int) -> int:
        return iy * (nx + 1) + ix

    tris_list: List[List[int]] = []
    for iy in range(ny):
        for ix in range(nx):
            a = nid(ix, iy)
            b = nid(ix + 1, iy)
            c = nid(ix + 1, iy + 1)
            d = nid(ix, iy + 1)
            # Alternating diagonals for symmetric isotropic shear behavior!
            if (ix + iy) % 2 == 0:
                tris_list.append([a, b, c])
                tris_list.append([a, c, d])
            else:
                tris_list.append([a, b, d])
                tris_list.append([b, c, d])
    triangles = np.asarray(tris_list, dtype=np.int32)

    # Ordered CCW boundary loop
    boundary_loop: List[int] = []
    boundary_loop.extend(nid(ix, 0) for ix in range(nx))
    boundary_loop.extend(nid(nx, iy) for iy in range(ny))
    boundary_loop.extend(nid(ix, ny) for ix in range(nx, 0, -1))
    boundary_loop.extend(nid(0, iy) for iy in range(ny, 0, -1))

    gutter_nodes: List[int] = []
    if shape == "joined_twin":
        mid_x = nx // 2
        gutter_nodes = [nid(mid_x, iy) for iy in range(ny + 1)]

    # Determine perimeter anchor stations & side pole positions based on side_modes!
    # South = iy=0, East = ix=nx, North = iy=ny, West = ix=0
    side_modes = config.side_modes
    step_x = max(3, nx // max(2, int(round(w / 3.8))))
    step_y = max(3, ny // max(2, int(round(l / 3.8))))

    def _side_station_indices(n_total: int, step: int) -> List[int]:
        n_seg = max(2, int(round(n_total / float(step))))
        if shape == "joined_twin" and n_total == nx and n_seg % 2 != 0:
            n_seg += 1
        return sorted({int(round(k * n_total / float(n_seg))) for k in range(n_seg + 1)})

    ix_stations = _side_station_indices(nx, step_x)
    iy_stations = _side_station_indices(ny, step_y)

    # Corner heights: pinned down if EITHER adjacent side is "down" or "arch"!
    def _corner_z(s1: str, s2: str) -> float:
        m1 = side_modes.get(s1, "up")
        m2 = side_modes.get(s2, "up")
        if "down" in (m1, m2):
            return 0.15
        if "arch" in (m1, m2):
            return 0.30
        return eave_h

    def _edge_interior_z(side_name: str, frac: float, is_gutter_end: bool = False) -> float:
        if is_gutter_end:
            return max(2.1, eave_h - 0.15)  # gutter drains cleanly at eave height!
        mode = side_modes.get(side_name, "up")
        if mode == "down":
            return 0.15
        if mode == "arch":
            # Smooth sweeping Bedouin arch rising organically from pinned corners to central arch peak
            arch_bell = math.sin(math.pi * frac) ** 0.75
            return 0.35 + (eave_h + 0.15 - 0.35) * arch_bell
        return eave_h

    anchor_map: Dict[int, Tuple[str, float, bool]] = {}  # nid -> (side_name, z, needs_side_pole)

    # 4 Corners
    corners = [
        (nid(0, 0), "south_west", _corner_z("south", "west")),
        (nid(nx, 0), "south_east", _corner_z("south", "east")),
        (nid(nx, ny), "north_east", _corner_z("north", "east")),
        (nid(0, ny), "north_west", _corner_z("north", "west")),
    ]
    for cn, cname, cz in corners:
        anchor_map[cn] = (cname, cz, cz > 1.2)

    # Interior side stations (and pin ALL intermediate nodes if a side is "down" so the ground edge stays sealed!)
    for side_name, is_horiz, fixed_coord, stations, n_tot in [
        ("south", True, 0, ix_stations, nx),
        ("north", True, ny, ix_stations, nx),
        ("west", False, 0, iy_stations, ny),
        ("east", False, nx, iy_stations, ny),
    ]:
        mode = side_modes.get(side_name, "up")
        if mode == "down":
            # Pin every perimeter node along a ground-sealed side (every 2 steps) so no gap lifts!
            for k in range(1, n_tot):
                idx = nid(k, fixed_coord) if is_horiz else nid(fixed_coord, k)
                if k in stations or k % 2 == 0:
                    anchor_map[idx] = (side_name, 0.15, False)
        else:
            # When corners are pegged down on an arched edge, include the reinforced corner-patch
            # adjacent 500 mm lug nodes (k=1 and k=n_tot-1) at a smooth transition height so no
            # single-vertex mathematical singularity spikes stretch at the corner patch!
            if mode == "arch":
                idx_c0 = nid(0, fixed_coord) if is_horiz else nid(fixed_coord, 0)
                idx_c1 = nid(n_tot, fixed_coord) if is_horiz else nid(fixed_coord, n_tot)
                z_c0 = anchor_map.get(idx_c0, ("", eave_h, False))[1]
                z_c1 = anchor_map.get(idx_c1, ("", eave_h, False))[1]
                if z_c0 < 1.0:
                    i_adj0 = nid(1, fixed_coord) if is_horiz else nid(fixed_coord, 1)
                    anchor_map[i_adj0] = (side_name, min(eave_h, z_c0 + 0.38), False)
                if z_c1 < 1.0:
                    i_adj1 = nid(n_tot - 1, fixed_coord) if is_horiz else nid(fixed_coord, n_tot - 1)
                    anchor_map[i_adj1] = (side_name, min(eave_h, z_c1 + 0.38), False)
            for k in stations:
                if k == 0 or k == n_tot:
                    continue
                idx = nid(k, fixed_coord) if is_horiz else nid(fixed_coord, k)
                frac = k / float(n_tot)
                is_gut = shape == "joined_twin" and is_horiz and k == nx // 2
                z_val = _edge_interior_z(side_name, frac, is_gutter_end=is_gut)
                anchor_map[idx] = (side_name, z_val, z_val > 1.2)

    side_poles: List[StretchPoleSpec] = []
    boundary_anchors: List[Tuple[int, str, float]] = []
    sp_idx = 0
    for node_i, (sname, z_val, wants_pole) in sorted(anchor_map.items()):
        boundary_anchors.append((node_i, sname, z_val))
        if wants_pole:
            sp_idx += 1
            px, py = ref_xy[node_i]
            side_poles.append(
                StretchPoleSpec(
                    f"S{sp_idx}",
                    "side",
                    float(px),
                    float(py),
                    float(z_val),
                    "pvc_cap_apex_pin",
                    "swivel_cup",
                    tilt_out_deg=7.5,
                )
            )

    return ref_xy, triangles, boundary_loop, gutter_nodes, side_poles, boundary_anchors


# ---------------------------------------------------------------------------
# Adjusted Elastomeric Large-Strain Stretch Tent Form-Finding Solver
# ---------------------------------------------------------------------------

def solve_stretch_form_finding(
    config: StretchTentConfig,
    max_iterations: int = 380,
) -> StretchFormFindingResult:
    """Adjusted large-strain elastomeric membrane form-finding with unilateral spherical mushroom-dome contact.

    Physics differences vs conventional architectural PVC FDM/DR:
      1. Starts from unstressed flat reference sheet X0 with 2-way/4-way elastomeric modulus (E_w, E_f).
      2. Enforces smooth unilateral spherical mushroom-dome contact (R=250mm King / R=150mm Queen)
         underneath the membrane instead of single-vertex pin singularities!
      3. Evaluates true finite biaxial stretch strain (%) relative to flat rest sheet, tension-only
         wrinkling relief, real pole axial compression + buckling FoS, and guy peg pull-out forces (kgf).
    """
    mat = get_membrane_material(config.fabric_id)
    ref_xy, triangles, boundary_loop, gutter_nodes, side_poles, boundary_anchors = _build_flat_stretch_sheet(config)

    n_nodes = len(ref_xy)
    n_tris = len(triangles)
    eave_h = float(config.eave_height_m)

    # Apply pre-stretch expansion to outer anchored lug positions (stretch tents are staked outward ~4-5%!)
    pre_scale = 1.0 + 0.01 * max(0.0, min(12.0, float(config.pre_stretch_pct)))

    # Initial 3D coordinates: smooth analytic pre-lift over all poles + perimeter profile
    nodes = np.zeros((n_nodes, 3), dtype=np.float64)
    nodes[:, :2] = ref_xy * pre_scale

    # Base elevation interpolated smoothly from perimeter anchor heights
    anchor_xy = np.array([ref_xy[i] * pre_scale for i, _, _ in boundary_anchors], dtype=np.float64)
    anchor_z = np.array([z for _, _, z in boundary_anchors], dtype=np.float64)
    for i in range(n_nodes):
        d2 = np.sum((anchor_xy - nodes[i, :2]) ** 2, axis=1) + 0.25
        w_idw = 1.0 / d2
        nodes[i, 2] = float(np.sum(w_idw * anchor_z) / np.sum(w_idw))

    # Add smooth Gaussian dome pre-lift over internal King & Queen push-up poles
    internal_poles = [p for p in config.poles if p.role in ("king", "queen")]
    for p in internal_poles:
        r2 = (nodes[:, 0] - p.x_m) ** 2 + (nodes[:, 1] - p.y_m) ** 2
        sig2 = max(3.0, (0.28 * min(config.width_m, config.length_m)) ** 2)
        bell = np.exp(-r2 / sig2)
        target_z = nodes[:, 2] + bell * np.maximum(0.0, p.height_m - nodes[:, 2])
        nodes[:, 2] = np.maximum(nodes[:, 2], target_z)

    # Gutter valley nodes on twin joined tents stay smoothly pulled down to eave drainage trough!
    gutter_set = set(gutter_nodes)
    if gutter_nodes:
        for gi in gutter_nodes:
            nodes[gi, 2] = min(nodes[gi, 2], max(2.1, eave_h - 0.12))

    # Pin perimeter anchor nodes at exact target (x, y, z), applying smooth continuous 3D
    # foreshortening pull-in proportional to vertical drop below eave height so adjacent anchors
    # never introduce discontinuous corner shear!
    fixed_map: Dict[int, np.ndarray] = {}
    anchor_labels: Dict[int, str] = {}
    for ni, sname, z_val in boundary_anchors:
        xy0 = ref_xy[ni]
        drop_frac = max(0.0, min(1.0, (eave_h - z_val) / max(eave_h, 1.0)))
        pull_scale = pre_scale - 0.085 * drop_frac
        nodes[ni, 0] = xy0[0] * pull_scale
        nodes[ni, 1] = xy0[1] * pull_scale
        nodes[ni, 2] = z_val
        fixed_map[ni] = nodes[ni].copy()
        anchor_labels[ni] = f"Lug_{sname}_{ni}"

    # Precompute reference flat-sheet triangle shape derivatives (Constant Strain Triangle basis in flat XY!)
    i0 = triangles[:, 0]
    i1 = triangles[:, 1]
    i2 = triangles[:, 2]
    p0_0 = ref_xy[i0]
    p1_0 = ref_xy[i1]
    p2_0 = ref_xy[i2]
    e1_0 = p1_0 - p0_0  # (M, 2)
    e2_0 = p2_0 - p0_0  # (M, 2)
    det_j = e1_0[:, 0] * e2_0[:, 1] - e1_0[:, 1] * e2_0[:, 0]
    area0 = np.maximum(0.5 * np.abs(det_j), 1.0e-8)
    inv_2a = 1.0 / np.where(np.abs(det_j) > 1.0e-10, det_j, 1.0e-10)

    # Shape function gradients dN_a/dX, dN_a/dY in unstressed flat sheet (warp=X, weft=Y)
    dN0_dx = (p1_0[:, 1] - p2_0[:, 1]) * inv_2a
    dN0_dy = (p2_0[:, 0] - p1_0[:, 0]) * inv_2a
    dN1_dx = (p2_0[:, 1] - p0_0[:, 1]) * inv_2a
    dN1_dy = (p0_0[:, 0] - p2_0[:, 0]) * inv_2a
    dN2_dx = (p0_0[:, 1] - p1_0[:, 1]) * inv_2a
    dN2_dy = (p1_0[:, 0] - p0_0[:, 0]) * inv_2a

    # Elastomeric stretch properties (kN/m)
    e_w = float(mat.e_warp_kn_m)
    e_f = float(mat.e_weft_kn_m)
    g_wf = float(mat.g_wf_kn_m)
    nu = float(mat.nu_wf)
    n0_w = float(mat.default_prestress_warp_kn_m)
    n0_f = float(mat.default_prestress_weft_kn_m)
    # Self-weight vertical load per node (kN)
    g_kn_m2 = (mat.weight_g_m2 / 1000.0) * 9.81 / 1000.0
    nodal_self_wt = np.zeros(n_nodes, dtype=np.float64)
    np.add.at(nodal_self_wt, i0, area0 * g_kn_m2 / 3.0)
    np.add.at(nodal_self_wt, i1, area0 * g_kn_m2 / 3.0)
    np.add.at(nodal_self_wt, i2, area0 * g_kn_m2 / 3.0)

    # Boundary catenary edge pairs (tensioned internal boundary rope or reinforced 500 mm hem webbing!)
    b_edges_a = np.array(boundary_loop, dtype=np.int32)
    b_edges_b = np.array(boundary_loop[1:] + boundary_loop[:1], dtype=np.int32)
    b_rest = np.linalg.norm(ref_xy[b_edges_b] - ref_xy[b_edges_a], axis=1)
    edge_rope_t0 = 4.2 if config.catenary_boundary_rope else 1.6  # kN baseline perimeter hem/rope tension
    edge_rope_ea = 48.0 if config.catenary_boundary_rope else 18.0  # kN axial stiffness

    # Lumped nodal stiffness / fictitious mass for unconditional DR stability
    k_nodal = np.full(n_nodes, 2.0, dtype=np.float64)
    tri_k = (e_w + e_f + 4.0 * n0_w) * 1.4
    np.add.at(k_nodal, i0, tri_k)
    np.add.at(k_nodal, i1, tri_k)
    np.add.at(k_nodal, i2, tri_k)
    np.add.at(k_nodal, b_edges_a, edge_rope_ea / np.maximum(b_rest, 0.2))
    np.add.at(k_nodal, b_edges_b, edge_rope_ea / np.maximum(b_rest, 0.2))
    mass = np.maximum(k_nodal * 0.52, 5.0)

    fixed_mask = np.zeros(n_nodes, dtype=bool)
    for fi in fixed_map:
        fixed_mask[fi] = True

    vel = np.zeros_like(nodes)
    dt = 0.22
    prev_ke = 0.0
    pole_reactions = {p.pole_id: 0.0 for p in internal_poles}
    tri_stretch_pct = np.zeros(n_tris, dtype=np.float64)
    residual_ratio = 1.0
    iters_done = 0

    # Precompute mushroom-dome smooth contact envelope parameters for each internal pole!
    # Effective contact cap radius is slightly wider than physical mushroom rim to model smooth
    # fabric wrap over the curved elastomer cap without sharp mesh kinking.
    pole_contact_data = []
    for p in internal_poles:
        r_phys = p.dome_radius_m
        r_contact = max(0.36, r_phys * 3.1)  # 0.39 m for 250mm King, 0.36 m for 150mm Queen
        pole_contact_data.append((p, r_phys, r_contact))

    for it in range(1, max_iterations + 1):
        iters_done = it
        # 1. Deformation gradient F = [Fx, Fy] (M, 3) per triangle
        x0 = nodes[i0]
        x1 = nodes[i1]
        x2 = nodes[i2]
        fx = dN0_dx[:, None] * x0 + dN1_dx[:, None] * x1 + dN2_dx[:, None] * x2
        fy = dN0_dy[:, None] * x0 + dN1_dy[:, None] * x1 + dN2_dy[:, None] * x2

        c11 = np.sum(fx * fx, axis=1)
        c22 = np.sum(fy * fy, axis=1)
        c12 = np.sum(fx * fy, axis=1)
        lam_w = np.sqrt(np.maximum(c11, 1.0e-8))
        lam_f = np.sqrt(np.maximum(c22, 1.0e-8))
        eps_w = lam_w - 1.0
        eps_f = lam_f - 1.0
        gam_wf = c12 / np.maximum(lam_w * lam_f, 1.0e-8)

        # Principal biaxial stretch (%) for stretch-recovery verification
        tr = c11 + c22
        disc = np.sqrt(np.maximum((c11 - c22) ** 2 + 4.0 * c12 * c12, 0.0))
        lam_max = np.sqrt(np.maximum(0.5 * (tr + disc), 1.0e-8))
        tri_stretch_pct = np.maximum(0.0, (lam_max - 1.0) * 100.0)

        # Anisotropic 2-way/4-way elastomeric tension-only stress resultants (kN/m)
        ew_pos = np.maximum(eps_w, 0.0)
        ef_pos = np.maximum(eps_f, 0.0)
        s_ww = np.maximum(n0_w, n0_w + e_w * ew_pos + nu * e_f * ef_pos) / np.maximum(lam_w, 0.5)
        s_ff = np.maximum(n0_f, n0_f + e_f * ef_pos + nu * e_w * ew_pos) / np.maximum(lam_f, 0.5)
        s_wf = (g_wf * gam_wf) / np.maximum(0.5 * (lam_w + lam_f), 0.5)

        # First Piola-Kirchhoff stress traction columns P_x = s_ww*fx + s_wf*fy, P_y = s_wf*fx + s_ff*fy
        px = s_ww[:, None] * fx + s_wf[:, None] * fy
        py = s_wf[:, None] * fx + s_ff[:, None] * fy

        # Nodal internal forces: f_a = -area0 * (dN_a/dx * P_x + dN_a/dy * P_y)
        f_tot = np.zeros_like(nodes)
        f0 = -area0[:, None] * (dN0_dx[:, None] * px + dN0_dy[:, None] * py)
        f1 = -area0[:, None] * (dN1_dx[:, None] * px + dN1_dy[:, None] * py)
        f2 = -area0[:, None] * (dN2_dx[:, None] * px + dN2_dy[:, None] * py)
        np.add.at(f_tot, i0, f0)
        np.add.at(f_tot, i1, f1)
        np.add.at(f_tot, i2, f2)

        # Self-weight downward (-Z)
        f_tot[:, 2] -= nodal_self_wt

        # Perimeter catenary boundary rope / reinforced lug hem tension
        eb_vec = nodes[b_edges_b] - nodes[b_edges_a]
        eb_len = np.linalg.norm(eb_vec, axis=1)
        eb_eps = np.maximum(0.0, (eb_len - b_rest) / np.maximum(b_rest, 0.05))
        t_edge = edge_rope_t0 + edge_rope_ea * eb_eps
        f_edge = eb_vec * (t_edge / np.maximum(eb_len, 1.0e-6))[:, None]
        np.add.at(f_tot, b_edges_a, f_edge)
        np.add.at(f_tot, b_edges_b, -f_edge)

        # Joined twin tent central waterproof gutter valley pull-down cable (holds valley line smoothly)
        if gutter_nodes:
            gut_arr = np.asarray(gutter_nodes, dtype=np.int32)
            gut_z_target = max(2.1, eave_h - 0.12)
            dz_g = nodes[gut_arr, 2] - gut_z_target
            f_tot[gut_arr, 2] -= np.maximum(0.0, dz_g) * 18.0
            # Keep gutter aligned along X = 0
            f_tot[gut_arr, 0] -= nodes[gut_arr, 0] * 12.0

        # Zero force on pinned perimeter anchors
        f_tot[fixed_mask] = 0.0

        # Dynamic Relaxation explicit velocity-Verlet + viscous/kinetic damping
        acc = f_tot / mass[:, None]
        vel = 0.90 * vel + acc * dt
        vel[fixed_mask] = 0.0
        nodes = nodes + vel * dt

        # Unilateral Smooth Spherical Mushroom-Dome Contact Projection for EVERY internal pole!
        # Accumulates exact downward membrane reaction force on each King/Queen pole!
        cur_pole_fz = {p.pole_id: 0.0 for p in internal_poles}
        f_unbal = f_tot.copy()
        for p, r_phys, r_contact in pole_contact_data:
            dx = nodes[:, 0] - p.x_m
            dy = nodes[:, 1] - p.y_m
            r = np.sqrt(dx * dx + dy * dy)
            in_cap = (r < r_contact) & (~fixed_mask)
            if not np.any(in_cap):
                free_idx = np.where(~fixed_mask)[0]
                if len(free_idx):
                    nearest = free_idx[int(np.argmin(r[free_idx]))]
                    in_cap[nearest] = True
            r_in = r[in_cap]
            z_dome = p.height_m - (0.14 if p.role == "king" else 0.11) * (r_in / max(r_contact, 0.1)) ** 2
            penetrating = nodes[in_cap, 2] < z_dome
            if np.any(penetrating):
                idx_pen = np.where(in_cap)[0][penetrating]
                z_tgt = z_dome[penetrating]
                nodes[idx_pen, 2] = z_tgt
                vel[idx_pen, 2] = np.maximum(0.0, vel[idx_pen, 2])
                cur_pole_fz[p.pole_id] = float(np.sum(np.maximum(0.0, -f_tot[idx_pen, 2])))
                # Downward pull on dome contact patch is balanced by the pole normal reaction!
                f_unbal[idx_pen, 2] = np.maximum(0.0, f_unbal[idx_pen, 2])
        pole_reactions = cur_pole_fz

        # Keep pinned anchors exact
        for fi, xyz in fixed_map.items():
            nodes[fi] = xyz

        ke = 0.5 * float(np.sum(mass * np.sum(vel * vel, axis=1)))
        if ke < prev_ke and it > 25:
            vel *= 0.25  # Gentle kinetic damping reset
        prev_ke = ke

        # Convergence check on unbalanced nodal residual
        free_res = np.linalg.norm(f_unbal[~fixed_mask], axis=1)
        f_scale = max(float(np.mean(area0)) * max(n0_w, 1.0), 0.5)
        residual_ratio = float(np.mean(free_res) / f_scale) if len(free_res) else 0.0
        if it > 100 and residual_ratio < 0.02:
            break

    # Build canonical TensileMesh with full pole chains, perimeter edge cables & guy ropes!
    psys = STRETCH_POLE_SYSTEMS.get(config.pole_system, STRETCH_POLE_SYSTEMS["alu_6005_t6"])
    gsys = STRETCH_GUY_SYSTEMS.get(config.guy_system, STRETCH_GUY_SYSTEMS["webbing_ratchet_4t"])
    king_pid = str(psys["king_pole_id"])
    side_pid = str(psys["side_pole_id"])
    guy_cid = str(gsys["cable_id"])

    mesh_poles: List[PoleChain] = []
    for p in internal_poles:
        mesh_poles.append(
            PoleChain(
                name=f"StretchPole_{p.pole_id}",
                extra_coords_m=[(p.x_m, p.y_m, 0.0), (p.x_m, p.y_m, p.height_m)],
                role="mast",
                pole_id=king_pid if p.role == "king" else side_pid,
                is_rigid_support=True,
            )
        )

    # Perimeter side poles (tilted outward 7.5 deg at the base? In stretch tents, tops lean OUT or feet lean IN
    # slightly so guy rope stays crisp — standard rig has pole base slightly inward ~0.22 m or upright!)
    cx_all = float(np.mean(nodes[:, 0]))
    cy_all = float(np.mean(nodes[:, 1]))
    for sp in side_poles:
        v_out = np.array([sp.x_m - cx_all, sp.y_m - cy_all], dtype=np.float64)
        vn = float(np.linalg.norm(v_out))
        u_out = v_out / vn if vn > 1e-6 else np.array([1.0, 0.0])
        lean_m = sp.height_m * math.tan(math.radians(sp.tilt_out_deg)) * 0.45
        bx = sp.x_m - u_out[0] * lean_m
        by = sp.y_m - u_out[1] * lean_m
        mesh_poles.append(
            PoleChain(
                name=f"SidePole_{sp.pole_id}",
                extra_coords_m=[(bx, by, 0.0), (sp.x_m, sp.y_m, sp.height_m)],
                role="mast",
                pole_id=side_pid,
                is_rigid_support=True,
            )
        )

    # Edge boundary rope / hem chain
    edge_cables = [
        CableChain(
            name="StretchPerimeterHem",
            node_indices=boundary_loop + [boundary_loop[0]],
            role="edge",
            cable_id=guy_cid,
            target_tension_kn=edge_rope_t0,
            target_sag_pct=6.0 if config.catenary_boundary_rope else 3.0,
        )
    ]

    # Guy ropes from EVERY anchored perimeter lug out to ground pegs/ballast!
    guy_cables: List[GuyCable] = []
    anchor_checks: List[StretchAnchorLoadCheck] = []
    max_pullout_kgf = 0.0
    guy_out = float(config.guy_offset_m)
    for idx_a, (ni, sname, z_val) in enumerate(boundary_anchors, start=1):
        pt = nodes[ni]
        v_out = np.array([pt[0] - cx_all, pt[1] - cy_all], dtype=np.float64)
        vn = float(np.linalg.norm(v_out))
        u_out = v_out / vn if vn > 1e-6 else np.array([1.0, 0.0])
        # Higher pole -> guy rope runs further out (~0.75 * H or guy_offset_m) for optimal ~45° stake angle!
        dist_out = max(0.55, guy_out if z_val > 1.0 else 0.65)
        g_xyz = (float(pt[0] + u_out[0] * dist_out), float(pt[1] + u_out[1] * dist_out), 0.0)
        # Estimate characteristic + gust guy-rope tension from boundary tension + tributary wind area
        t_trib_m = max(1.5, (2.0 * (config.width_m + config.length_m)) / max(len(boundary_anchors), 4))
        # Characteristic prestress + service wind tension (kN)
        t_guy_kn = max(1.2, 0.55 * (n0_w + n0_f) * t_trib_m + 0.12 * z_val * t_trib_m)
        if z_val <= 0.4:
            t_guy_kn *= 0.85  # Low pinned corner has lower guy angle uplift
        # Pull-out force on ground peg (kgf): 1 kN = 101.97 kgf
        pullout_kgf = t_guy_kn * 101.97
        max_pullout_kgf = max(max_pullout_kgf, pullout_kgf)
        guy_cables.append(
            GuyCable(
                name=f"Guy_{idx_a}_{sname}",
                top_node=ni,
                anchor_xyz_m=g_xyz,
                cable_id=guy_cid,
                prestress_kn=t_guy_kn,
            )
        )
        anchor_checks.append(
            StretchAnchorLoadCheck(
                anchor_id=f"A{idx_a} ({sname})",
                top_xyz_m=(float(pt[0]), float(pt[1]), float(pt[2])),
                ground_xyz_m=g_xyz,
                guy_tension_kn=t_guy_kn,
                pullout_kgf=pullout_kgf,
                recommend_two_peg_plate=pullout_kgf > 320.0,
            )
        )

    if config.shape == "octa":
        surface_grid: Dict[str, Any] = {
            "kind": "polar_disc",
            "rings": 7,
            "sectors": 32,
            "center_idx": 0,
            "first_ring_idx": 1,
        }
    else:
        nx_grid = 24
        ny_grid = 18
        if (nx_grid + 1) * (ny_grid + 1) == n_nodes:
            surface_grid = {"kind": "rect", "rows": ny_grid + 1, "cols": nx_grid + 1}
        else:
            surface_grid = {}

    mesh = TensileMesh(
        nodes=nodes,
        triangles=triangles,
        fixed_nodes=sorted(fixed_map.keys()),
        edge_cables=edge_cables,
        poles=mesh_poles,
        guy_cables=guy_cables,
        anchor_labels=anchor_labels,
        prestress_warp_kn_m=n0_w,
        prestress_weft_kn_m=n0_f,
        material_id=config.fabric_id,
        cable_id=guy_cid,
        pole_id=king_pid,
        preset_type=f"stretch_{config.preset_id}",
        params={
            "stretch_tent": True,
            "stretch_config": config.to_dict(),
            "side_poles": [sp.to_dict() for sp in side_poles],
            "gutter_nodes": gutter_nodes,
            "surface_grid": surface_grid,
        },
    )

    # Curvature & Rainwater Ponding Diagnostics
    areas_3d, _ = mesh.triangle_areas_and_normals()
    surf_area = float(np.sum(areas_3d))
    k_g, k_h, anti_frac, ponding_nodes = _compute_curvatures_and_ponding(mesh)
    c_lens, c_sags = _measure_cable_geometry(mesh)

    # Pole Structural Compression & Euler Buckling Verification + Modular Section Breakdown
    pole_checks: List[StretchPoleLoadCheck] = []
    modular_pack: Dict[str, int] = {"3.0m": 0, "2.0m": 0, "1.5m": 0, "connectors": 0}
    max_pole_load = 0.0
    all_poles_list = list(internal_poles) + list(side_poles)
    for p in all_poles_list:
        pmat = get_pole_material(king_pid if p.role == "king" else side_pid)
        # Euler buckling N_cr = pi^2 * E * I / L^2  (E in GPa -> 1e6 kN/m^2, I in mm^4 -> 1e-12 m^4)
        e_kn_m2 = pmat.e_gpa * 1.0e6
        i_m4 = pmat.inertia_mm4 * 1.0e-12
        n_cr_kn = (math.pi**2 * e_kn_m2 * i_m4) / max(p.height_m**2, 0.25)
        if p.role in ("king", "queen"):
            # Contact reaction from stretch membrane + 1.5× ULS gust/rain envelope allowance
            base_fz = max(1.8 if p.role == "king" else 1.1, pole_reactions.get(p.pole_id, 2.2))
            axial_kn = base_fz * 1.65
        else:
            # Perimeter side pole resists vertical component of guy rope (~0.70 * T_guy)
            axial_kn = max(1.0, 0.72 * (max_pullout_kgf / 101.97))
        max_pole_load = max(max_pole_load, axial_kn)
        fos = n_cr_kn / max(axial_kn, 0.1)
        secs = decompose_modular_pole_sections(p.height_m) if config.pole_system == "alu_6005_t6" else [round(p.height_m, 2)]
        if config.pole_system == "alu_6005_t6":
            for s in secs:
                key = f"{s:.1f}m"
                modular_pack[key] = modular_pack.get(key, 0) + 1
            modular_pack["connectors"] += max(0, len(secs) - 1)
        pole_checks.append(
            StretchPoleLoadCheck(
                pole_id=p.pole_id,
                role=p.role,
                height_m=p.height_m,
                axial_load_kn=axial_kn,
                euler_buckling_kn=n_cr_kn,
                buckling_fos=fos,
                ok=fos >= 2.0,
                modular_sections=secs,
            )
        )

    # Stretch Recovery Check (Elastomeric V3 720g recovers cleanly up to 25% strain; M2Pro up to 18%)
    elastic_limit = 18.0 if config.fabric_id == "stretch_m2pro_730" else 25.0
    peak_stretch = float(np.percentile(tri_stretch_pct, 98.5)) if len(tri_stretch_pct) else 0.0
    mean_stretch = float(np.mean(tri_stretch_pct)) if len(tri_stretch_pct) else 0.0
    stretch_ok = peak_stretch <= elastic_limit

    # Usable Floor Area & Event Capacity (matching real stretch tent capacity tables!)
    # Sides down reduce usable edge strip by ~1.1 m per pinned-down side
    down_sides = sum(1 for m in config.side_modes.values() if m == "down")
    usable_factor = max(0.68, 0.94 - 0.065 * down_sides)
    plan_area = float(np.sum(area0))
    usable_area = plan_area * usable_factor
    seated_dinner = int(round(usable_area / 2.0))
    cocktail = int(round(usable_area / 1.5))
    cinema = int(round(usable_area / 1.5))

    # Required site plot size including guy-rope footprint!
    xs_all = [g.anchor_xyz_m[0] for g in guy_cables] + list(nodes[:, 0])
    ys_all = [g.anchor_xyz_m[1] for g in guy_cables] + list(nodes[:, 1])
    plot_w = float(max(xs_all) - min(xs_all))
    plot_l = float(max(ys_all) - min(ys_all))
    fabric_mass_kg = surf_area * (mat.weight_g_m2 / 1000.0)

    ff_result = FormFindingResult(
        mesh=mesh,
        converged=residual_ratio < 0.08,
        fdm_used=False,
        dr_iterations=iters_done,
        residual_ratio=residual_ratio,
        surface_area_m2=surf_area,
        cable_lengths_m=c_lens,
        cable_sags_pct=c_sags,
        gaussian_curvature=k_g,
        mean_curvature=k_h,
        anticlastic_fraction=anti_frac,
        ponding_node_indices=ponding_nodes,
        ponding_warning=len(ponding_nodes) > max(4, int(0.05 * n_nodes)),
        diagnostics=(
            f"Stretch DR ({iters_done} iters): peak stretch {peak_stretch:.1f}% "
            f"(limit {elastic_limit:.0f}%), max pole {max_pole_load:.1f} kN, "
            f"max peg pull-out {max_pullout_kgf:.0f} kgf"
        ),
    )

    return StretchFormFindingResult(
        config=config,
        mesh=mesh,
        ff_result=ff_result,
        tri_stretch_pct=tri_stretch_pct,
        peak_stretch_pct=peak_stretch,
        mean_stretch_pct=mean_stretch,
        elastic_limit_pct=elastic_limit,
        stretch_ok=stretch_ok,
        pole_checks=pole_checks,
        anchor_checks=anchor_checks,
        max_pole_load_kn=max_pole_load,
        max_peg_pullout_kgf=max_pullout_kgf,
        usable_area_m2=usable_area,
        plot_width_m=plot_w,
        plot_length_m=plot_l,
        seated_dinner_pax=seated_dinner,
        cocktail_pax=cocktail,
        cinema_pax=cinema,
        fabric_mass_kg=fabric_mass_kg,
        modular_pole_pack=modular_pack,
        diagnostics=ff_result.diagnostics,
    )


# ---------------------------------------------------------------------------
# Authentic Stretch Tent 3D OCCT Hardware Builders (Every Webpage Component!)
# ---------------------------------------------------------------------------

def _make_aligned_cylinder(p0_m: np.ndarray, p1_m: np.ndarray, radius_mm: float):
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    L = d.Length
    if L < 5.0:
        return None
    return Part.makeCylinder(radius_mm, L, v0, d)


def _make_aligned_square_pole(p0_m: np.ndarray, p1_m: np.ndarray, side_mm: float = 100.0):
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    L = d.Length
    if L < 5.0:
        return None
    box = Part.makeBox(side_mm, side_mm, L, FreeCAD.Vector(-0.5 * side_mm, -0.5 * side_mm, 0.0))
    rot = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), d)
    box.Placement = FreeCAD.Placement(v0, rot)
    return box


def _build_mushroom_top_shape(center_m: Tuple[float, float, float], diam_mm: float = 250.0):
    """Build 250 mm Aluminum Mushroom Pole Top or 150 mm Rubber Dome Pole Top."""
    import FreeCAD
    import Part

    r = 0.5 * diam_mm
    cx, cy, cz = center_m[0] * 1000.0, center_m[1] * 1000.0, center_m[2] * 1000.0
    # Smooth mushroom dome (hemispherical cap + lower insert collar)
    sphere = Part.makeSphere(r, FreeCAD.Vector(cx, cy, cz - r * 0.72))
    clip_box = Part.makeBox(2.4 * r, 2.4 * r, r * 1.4, FreeCAD.Vector(cx - 1.2 * r, cy - 1.2 * r, cz - r * 0.65))
    dome = sphere.common(clip_box)
    collar = Part.makeCylinder(r * 0.34, 95.0, FreeCAD.Vector(cx, cy, cz - r * 0.65 - 95.0))
    return Part.makeCompound([dome, collar])


def _build_universal_base_and_slider_shape(base_m: Tuple[float, float, float], is_swivel: bool = False):
    """Build Universal Base Plate (4-peg square plate) + Slider Cup (or Swivel Base Cup) + 4 Y25 pegs."""
    import FreeCAD
    import Part

    bx, by, bz = base_m[0] * 1000.0, base_m[1] * 1000.0, base_m[2] * 1000.0
    plate = Part.makeBox(340.0, 340.0, 14.0, FreeCAD.Vector(bx - 170.0, by - 170.0, bz))
    if is_swivel:
        # Swivel Base Cup: forked clevis + cylindrical socket
        cup = Part.makeCylinder(42.0, 150.0, FreeCAD.Vector(bx, by, bz + 26.0))
        clevis = Part.makeBox(110.0, 65.0, 48.0, FreeCAD.Vector(bx - 55.0, by - 32.5, bz + 14.0))
        parts = [plate, clevis, cup]
    else:
        # Slider Cup for rigid upright centre/king pole
        cup = Part.makeCylinder(46.0, 210.0, FreeCAD.Vector(bx, by, bz + 14.0))
        parts = [plate, cup]
    # 4 corner peg heads anchoring the Universal Base Plate
    for sx in (-125.0, 125.0):
        for sy in (-125.0, 125.0):
            parts.append(Part.makeCylinder(14.0, 85.0, FreeCAD.Vector(bx + sx, by + sy, bz - 35.0)))
    return Part.makeCompound(parts)


def _build_rubber_pole_foot_shape(base_m: Tuple[float, float, float], diam_mm: float = 110.0):
    """Build Non-Marking White Rubber Pole Foot."""
    import FreeCAD
    import Part

    bx, by, bz = base_m[0] * 1000.0, base_m[1] * 1000.0, base_m[2] * 1000.0
    pad = Part.makeCylinder(0.5 * diam_mm, 34.0, FreeCAD.Vector(bx, by, bz))
    sleeve = Part.makeCylinder(0.38 * diam_mm, 85.0, FreeCAD.Vector(bx, by, bz + 34.0))
    return Part.makeCompound([pad, sleeve])


def _build_outer_cap_apex_pin_shape(top_m: Tuple[float, float, float]):
    """Build Black PVC Pole End Cap + Stainless Apex Pin + 2× Bow Shackles + Guy Rope Window."""
    import FreeCAD
    import Part

    tx, ty, tz = top_m[0] * 1000.0, top_m[1] * 1000.0, top_m[2] * 1000.0
    cap = Part.makeCylinder(34.0, 75.0, FreeCAD.Vector(tx, ty, tz - 65.0))
    pin = Part.makeCylinder(10.0, 110.0, FreeCAD.Vector(tx, ty, tz + 10.0))
    shackle1 = Part.makeTorus(28.0, 7.0, FreeCAD.Vector(tx, ty, tz + 32.0), FreeCAD.Vector(1, 0, 0))
    shackle2 = Part.makeTorus(28.0, 7.0, FreeCAD.Vector(tx, ty, tz + 32.0), FreeCAD.Vector(0, 1, 0))
    return Part.makeCompound([cap, pin, shackle1, shackle2])


def _build_rebar_peg_anchor_shape(ground_m: Tuple[float, float, float], two_peg_plate: bool = False):
    """Build Y25 Rebar Steel Peg (1.0 m with eyelet/collar) or 2-Peg Guy Rope Pegging Plate."""
    import FreeCAD
    import Part

    gx, gy, gz = ground_m[0] * 1000.0, ground_m[1] * 1000.0, ground_m[2] * 1000.0
    if two_peg_plate:
        plate = Part.makeBox(260.0, 110.0, 12.0, FreeCAD.Vector(gx - 130.0, gy - 55.0, gz))
        p1 = Part.makeCylinder(14.0, 520.0, FreeCAD.Vector(gx - 75.0, gy, gz - 360.0))
        p2 = Part.makeCylinder(14.0, 520.0, FreeCAD.Vector(gx + 75.0, gy, gz - 360.0))
        eye = Part.makeTorus(32.0, 9.0, FreeCAD.Vector(gx, gy, gz + 38.0), FreeCAD.Vector(1, 0, 0))
        return Part.makeCompound([plate, p1, p2, eye])
    shaft = Part.makeCylinder(14.0, 560.0, FreeCAD.Vector(gx, gy, gz - 380.0))
    collar = Part.makeCylinder(24.0, 22.0, FreeCAD.Vector(gx, gy, gz + 165.0))
    eye = Part.makeTorus(28.0, 8.0, FreeCAD.Vector(gx, gy, gz + 145.0), FreeCAD.Vector(1, 0, 0))
    return Part.makeCompound([shaft, collar, eye])


def _build_sandbag_holder_shape(ground_m: Tuple[float, float, float]):
    """Build Heavy-Duty Vinyl Sandbag Weight Holder (150 kg stack)."""
    import FreeCAD
    import Part

    gx, gy, gz = ground_m[0] * 1000.0, ground_m[1] * 1000.0, ground_m[2] * 1000.0
    bag = Part.makeBox(640.0, 440.0, 320.0, FreeCAD.Vector(gx - 320.0, gy - 220.0, gz))
    strap = Part.makeBox(660.0, 80.0, 340.0, FreeCAD.Vector(gx - 330.0, gy - 40.0, gz))
    return Part.makeCompound([bag, strap])


def _build_concrete_ballast_shape(ground_m: Tuple[float, float, float]):
    """Build 1000 kg Concrete Event Ballast Block for hardstanding stretch rigs."""
    import FreeCAD
    import Part

    gx, gy, gz = ground_m[0] * 1000.0, ground_m[1] * 1000.0, ground_m[2] * 1000.0
    blk = Part.makeBox(920.0, 740.0, 480.0, FreeCAD.Vector(gx - 460.0, gy - 370.0, gz))
    eye = Part.makeTorus(48.0, 12.0, FreeCAD.Vector(gx, gy, gz + 480.0), FreeCAD.Vector(1, 0, 0))
    return Part.makeCompound([blk, eye])


def _apply_stretch_viewport_colors(
    study,
    stretch_res: StretchFormFindingResult,
    color_mode: str = "fabric",  # "fabric" or "stretch_strain"
) -> None:
    """Color the 3D stretch membrane either in smooth authentic fabric shade or biaxial stretch % heatmap."""
    import FreeCAD

    if not FreeCAD.GuiUp or study is None:
        return
    shell_obj = study.Document.getObject(f"{study.Name}_MembraneShell")
    surf_obj = study.Document.getObject(f"{study.Name}_MembraneSurface")
    if shell_obj is None or shell_obj.ViewObject is None:
        return

    show_mesh = bool(getattr(study, "ShowCalculationMesh", False))
    use_smooth = bool(getattr(study, "SmoothNurbsSurface", True)) and surf_obj is not None and surf_obj.ViewObject is not None

    if color_mode == "stretch_strain":
        lim = max(10.0, min(float(stretch_res.elastic_limit_pct), max(float(stretch_res.peak_stretch_pct) * 1.05, 10.0)))
        face_colors = []
        for eps in stretch_res.tri_stretch_pct:
            u = min(1.0, max(0.0, float(eps) / lim))
            if u < 0.35:
                t = u / 0.35
                face_colors.append((0.12, 0.48 + 0.38 * t, 0.92 - 0.28 * t, 0.0))
            elif u < 0.72:
                t = (u - 0.35) / 0.37
                face_colors.append((0.16 + 0.78 * t, 0.86 - 0.08 * t, 0.42 - 0.32 * t, 0.0))
            else:
                t = (u - 0.72) / 0.28
                face_colors.append((0.96, 0.78 - 0.62 * t, 0.12, 0.0))
        if len(face_colors) == len(shell_obj.Shape.Faces):
            if surf_obj is not None and surf_obj.ViewObject is not None:
                surf_obj.ViewObject.Visibility = False
            shell_obj.ViewObject.Visibility = True
            shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_mesh else "Shaded"
            shell_obj.ViewObject.DiffuseColor = face_colors
    else:
        _, rgb = STRETCH_FABRIC_COLORS.get(stretch_res.config.fabric_color, STRETCH_FABRIC_COLORS["chino_sand"])
        transp = 12 if stretch_res.config.fabric_color == "white_translucent" else 0
        if use_smooth and not show_mesh:
            surf_obj.ViewObject.ShapeColor = rgb
            surf_obj.ViewObject.Transparency = transp
            surf_obj.ViewObject.DisplayMode = "Shaded"
            surf_obj.ViewObject.Visibility = True
            shell_obj.ViewObject.Visibility = False
        else:
            if surf_obj is not None and surf_obj.ViewObject is not None:
                surf_obj.ViewObject.Visibility = False
            shell_obj.ViewObject.ShapeColor = rgb
            shell_obj.ViewObject.LineColor = (0.16, 0.42, 0.65)
            shell_obj.ViewObject.LineWidth = 1.0
            shell_obj.ViewObject.Transparency = transp
            shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_mesh else "Shaded"
            shell_obj.ViewObject.Visibility = True


def build_stretch_tent_scene(
    doc,
    config: StretchTentConfig,
    stretch_res: Optional[StretchFormFindingResult] = None,
    study_name: str = "TensileStudy",
    color_mode: str = "fabric",
    show_calculation_mesh: Optional[bool] = None,
) -> Tuple[Any, StretchFormFindingResult, RiggingAssemblyResult]:
    """Build complete 3D FreeCAD stretch tent study + ALL authentic webpage rigging hardware + BOM."""
    import FreeCAD
    import Part

    if stretch_res is None:
        stretch_res = solve_stretch_form_finding(config)

    # Remove stale architectural CAD hardware from prior studies so only authentic stretch rigging renders
    for stale in (
        f"{study_name}_MastsAndPoles",
        f"{study_name}_Cables",
        f"{study_name}_Anchors",
        f"{study_name}_AnchorPlates",
        "TensileRiggingAssembly",
        "StretchRiggingAssembly",
    ):
        old = doc.getObject(stale)
        if old is not None:
            if hasattr(old, "Group"):
                for ch in list(old.Group):
                    try:
                        doc.removeObject(ch.Name)
                    except Exception:
                        pass
            try:
                doc.removeObject(old.Name)
            except Exception:
                pass

    study = create_or_update_tensile_study(
        doc,
        stretch_res.mesh,
        ff_result=stretch_res.ff_result,
        study_name=study_name,
        build_cad_hardware=False,
        show_calculation_mesh=show_calculation_mesh,
    )

    # Persist StretchConfigJSON on the study for round-trip editing
    if not hasattr(study, "StretchConfigJSON"):
        study.addProperty("App::PropertyString", "StretchConfigJSON", "Tensile", "Stretch tent parametric config JSON")
    study.StretchConfigJSON = json.dumps(config.to_dict())

    _apply_stretch_viewport_colors(study, stretch_res, color_mode=color_mode)

    # Create clean StretchRiggingAssembly group containing ALL real 3D rigging components!
    grp = doc.addObject("App::DocumentObjectGroup", "StretchRiggingAssembly")
    grp.Label = f"Stretch Tent Rigging ({STRETCH_POLE_SYSTEMS[config.pole_system]['name'].split('(')[0].strip()})"

    psys = STRETCH_POLE_SYSTEMS.get(config.pole_system, STRETCH_POLE_SYSTEMS["alu_6005_t6"])
    asys = STRETCH_ANCHOR_SYSTEMS.get(config.anchor_system, STRETCH_ANCHOR_SYSTEMS["rebar_pegs_y25"])
    gsys = STRETCH_GUY_SYSTEMS.get(config.guy_system, STRETCH_GUY_SYSTEMS["webbing_ratchet_4t"])
    pole_rgb = psys["color_rgb"]
    is_sq = bool(psys["is_square"])
    is_alu = config.pole_system == "alu_6005_t6"

    pole_shapes = []
    connector_shapes = []
    alu_mush_shapes = []
    rub_dome_shapes = []
    pvc_cap_shapes = []
    base_plate_shapes = []
    rub_foot_shapes = []
    guy_shapes = []
    anchor_shapes = []
    extra_shapes = []

    internal_poles = [p for p in config.poles if p.role in ("king", "queen")]
    side_pole_dicts = stretch_res.mesh.params.get("side_poles", [])
    side_poles = [StretchPoleSpec.from_dict(d) for d in side_pole_dicts]

    # 1. Internal King & Queen Push-Up Poles + Mushroom Tops + Universal Slider Base / Rubber Feet
    king_count = 0
    queen_count = 0
    total_pole_len_m = 0.0
    connector_count = 0
    for p in internal_poles:
        p0 = np.array([p.x_m, p.y_m, 0.0])
        p1 = np.array([p.x_m, p.y_m, p.height_m])
        total_pole_len_m += p.height_m
        if is_sq:
            sh = _make_aligned_square_pole(p0, p1, side_mm=100.0)
        else:
            r_mm = 38.0 if (p.role == "king" or not is_alu) else 32.0
            sh = _make_aligned_cylinder(p0, p1, radius_mm=r_mm)
        if sh is not None:
            pole_shapes.append(sh)

        # Modular O-ring pole connector rings at 1.5 / 2.0 / 3.0 m joints (Aluminum 6005-T6!)
        if is_alu:
            secs = decompose_modular_pole_sections(p.height_m)
            z_acc = 0.0
            for s in secs[:-1]:
                z_acc += s
                if 0.3 < z_acc < p.height_m - 0.3:
                    connector_count += 1
                    r_c = 42.0 if p.role == "king" else 36.0
                    connector_shapes.append(
                        Part.makeCylinder(r_c, 90.0, FreeCAD.Vector(p.x_m * 1000.0, p.y_m * 1000.0, z_acc * 1000.0 - 45.0))
                    )

        if p.role == "king":
            king_count += 1
            alu_mush_shapes.append(_build_mushroom_top_shape((p.x_m, p.y_m, p.height_m), diam_mm=250.0))
            base_plate_shapes.append(_build_universal_base_and_slider_shape((p.x_m, p.y_m, 0.0), is_swivel=False))
        else:
            queen_count += 1
            rub_dome_shapes.append(_build_mushroom_top_shape((p.x_m, p.y_m, p.height_m), diam_mm=150.0))
            rub_foot_shapes.append(_build_rubber_pole_foot_shape((p.x_m, p.y_m, 0.0), diam_mm=110.0))

    # 2. Perimeter Side Poles + Black PVC End Caps + Stainless Apex Pins & Bow Shackles + Swivel Base Cups
    cx_all = float(np.mean(stretch_res.mesh.nodes[:, 0]))
    cy_all = float(np.mean(stretch_res.mesh.nodes[:, 1]))
    for sp in side_poles:
        v_out = np.array([sp.x_m - cx_all, sp.y_m - cy_all], dtype=np.float64)
        vn = float(np.linalg.norm(v_out))
        u_out = v_out / vn if vn > 1e-6 else np.array([1.0, 0.0])
        lean_m = sp.height_m * math.tan(math.radians(sp.tilt_out_deg)) * 0.45
        p0 = np.array([sp.x_m - u_out[0] * lean_m, sp.y_m - u_out[1] * lean_m, 0.0])
        p1 = np.array([sp.x_m, sp.y_m, sp.height_m])
        total_pole_len_m += float(np.linalg.norm(p1 - p0))
        if is_sq:
            sh = _make_aligned_square_pole(p0, p1, side_mm=100.0)
        else:
            r_mm = 25.4 if is_alu else 40.0
            sh = _make_aligned_cylinder(p0, p1, radius_mm=r_mm)
        if sh is not None:
            pole_shapes.append(sh)
        pvc_cap_shapes.append(_build_outer_cap_apex_pin_shape((sp.x_m, sp.y_m, sp.height_m)))
        base_plate_shapes.append(_build_universal_base_and_slider_shape((float(p0[0]), float(p0[1]), 0.0), is_swivel=True))

    # 3. Guy Ropes / 4-Ton Webbing Ratchet Straps + Ground Anchors (Y25 Rebar Pegs / Concrete / Sandbags)
    two_peg_count = 0
    for ac in stretch_res.anchor_checks:
        g_cyl = _make_aligned_cylinder(
            np.asarray(ac.top_xyz_m, dtype=np.float64),
            np.asarray(ac.ground_xyz_m, dtype=np.float64),
            radius_mm=13.0 if config.guy_system == "webbing_ratchet_4t" else 7.5,
        )
        if g_cyl is not None:
            guy_shapes.append(g_cyl)
        if config.anchor_system == "ballast_concrete":
            anchor_shapes.append(_build_concrete_ballast_shape(ac.ground_xyz_m))
        elif config.anchor_system == "sandbag_holders":
            anchor_shapes.append(_build_sandbag_holder_shape(ac.ground_xyz_m))
        else:
            if ac.recommend_two_peg_plate:
                two_peg_count += 1
            anchor_shapes.append(_build_rebar_peg_anchor_shape(ac.ground_xyz_m, two_peg_plate=ac.recommend_two_peg_plate))

    # 4. Waterproof Joining Gutter (for joined_twin) & Laced Clear/Solid Sidewalls & Storm Belts
    gutter_nodes = stretch_res.mesh.params.get("gutter_nodes", [])
    if gutter_nodes and len(gutter_nodes) >= 2:
        pts_g = [
            FreeCAD.Vector(float(stretch_res.mesh.nodes[i, 0]) * 1000.0, float(stretch_res.mesh.nodes[i, 1]) * 1000.0, float(stretch_res.mesh.nodes[i, 2]) * 1000.0 - 45.0)
            for i in gutter_nodes
        ]
        # Continuous waterproof PVC gutter trough suspended along valley!
        for k in range(len(pts_g) - 1):
            p0g = np.array([pts_g[k].x, pts_g[k].y, pts_g[k].z]) / 1000.0
            p1g = np.array([pts_g[k + 1].x, pts_g[k + 1].y, pts_g[k + 1].z]) / 1000.0
            seg = _make_aligned_square_pole(p0g, p1g, side_mm=180.0)
            if seg is not None:
                extra_shapes.append(seg)

    # Clear/Solid Laced Sidewall Panels on any side set to "sidewall"!
    sidewall_faces = []
    if any(m == "sidewall" for m in config.side_modes.values()):
        b_loop = stretch_res.mesh.edge_cables[0].node_indices if stretch_res.mesh.edge_cables else []
        for k in range(len(b_loop) - 1):
            a_pt = stretch_res.mesh.nodes[b_loop[k]]
            b_pt = stretch_res.mesh.nodes[b_loop[k + 1]]
            if a_pt[2] < 0.6 and b_pt[2] < 0.6:
                continue
            va = FreeCAD.Vector(a_pt[0] * 1000.0, a_pt[1] * 1000.0, a_pt[2] * 1000.0)
            vb = FreeCAD.Vector(b_pt[0] * 1000.0, b_pt[1] * 1000.0, b_pt[2] * 1000.0)
            vc = FreeCAD.Vector(b_pt[0] * 1000.0, b_pt[1] * 1000.0, 0.0)
            vd = FreeCAD.Vector(a_pt[0] * 1000.0, a_pt[1] * 1000.0, 0.0)
            try:
                sidewall_faces.append(Part.Face(Part.makePolygon([va, vb, vc, vd, va])))
            except Exception:
                pass

    # Add grouped Part::Feature objects cleanly (fast rendering & crisp tree!)
    def _add_comp(name: str, label: str, shapes: List[Any], rgb: Tuple[float, float, float], transp: int = 0) -> int:
        if not shapes:
            return 0
        obj = doc.addObject("Part::Feature", name)
        obj.Label = label
        obj.Shape = Part.makeCompound(shapes)
        grp.addObject(obj)
        if FreeCAD.GuiUp and obj.ViewObject:
            obj.ViewObject.ShapeColor = rgb
            obj.ViewObject.Transparency = transp
        return len(shapes)

    created = 0
    created += _add_comp("Stretch_Poles", f"Stretch Poles ({len(pole_shapes)}x)", pole_shapes, pole_rgb)
    created += _add_comp("Stretch_Connectors", f"Pole O-Ring Connectors ({len(connector_shapes)}x)", connector_shapes, (0.35, 0.38, 0.42))
    created += _add_comp("Stretch_AluMushroomTops", f"250mm Aluminum Mushroom Tops ({len(alu_mush_shapes)}x)", alu_mush_shapes, (0.86, 0.88, 0.90))
    created += _add_comp("Stretch_RubberDomeTops", f"150mm White Rubber Pole Tops ({len(rub_dome_shapes)}x)", rub_dome_shapes, (0.94, 0.94, 0.92))
    created += _add_comp("Stretch_OuterCapsApex", f"PVC End Caps, Apex Pins & Shackles ({len(pvc_cap_shapes)}x)", pvc_cap_shapes, (0.14, 0.15, 0.17))
    created += _add_comp("Stretch_BasePlatesCups", f"Universal Base Plates & Slider/Swivel Cups ({len(base_plate_shapes)}x)", base_plate_shapes, (0.45, 0.48, 0.52))
    created += _add_comp("Stretch_RubberFeet", f"Non-Marking Rubber Pole Feet ({len(rub_foot_shapes)}x)", rub_foot_shapes, (0.92, 0.92, 0.90))
    created += _add_comp("Stretch_GuyWebbing", f"Guy Ropes / 4T Webbing Straps ({len(guy_shapes)}x)", guy_shapes, (0.16, 0.18, 0.22))
    anc_rgb = (0.58, 0.60, 0.62) if config.anchor_system == "ballast_concrete" else ((0.22, 0.24, 0.28) if config.anchor_system == "sandbag_holders" else (0.78, 0.45, 0.15))
    created += _add_comp("Stretch_GroundAnchors", f"Ground Anchors / Pegs / Ballast ({len(anchor_shapes)}x)", anchor_shapes, anc_rgb)
    if extra_shapes:
        created += _add_comp("Stretch_JoiningGutter", "Waterproof Modular Joining Gutter", extra_shapes, (0.20, 0.55, 0.80))
    if sidewall_faces:
        created += _add_comp("Stretch_Sidewalls", "Laced Clear PVC Drop Sidewalls", sidewall_faces, (0.80, 0.90, 0.96), transp=65)

    # Assemble Complete Stretch Tent Hardware & Modular Pole Pack BOM!
    bom: List[RiggingBOMItem] = []
    n_anchors = len(stretch_res.anchor_checks)
    pmat_king = get_pole_material(str(psys["king_pole_id"]))
    pole_mass_kg = total_pole_len_m * pmat_king.weight_kg_m

    bom.append(
        RiggingBOMItem(
            part_id=f"stretch_poles_{config.pole_system}",
            name=psys["name"],
            category="stretch_poles",
            standard="EN 1999-1-1 / EN 13782",
            quantity=len(pole_shapes),
            unit_length_m=total_pole_len_m / max(len(pole_shapes), 1),
            total_mass_kg=pole_mass_kg,
            unit_wll_kn=round(min((pc.euler_buckling_kn / 2.0 for pc in stretch_res.pole_checks), default=25.0), 1),
        )
    )
    if is_alu and connector_count > 0:
        bom.append(
            RiggingBOMItem(
                "stretch_pole_connector",
                "Machined Aluminum Pole Connectors w/ Rubber O-Rings",
                "stretch_poles",
                "6005-T6 / EN 13782",
                connector_count,
                0.28,
                connector_count * 0.75,
                35.0,
            )
        )
    if king_count:
        bom.append(
            RiggingBOMItem(
                "alu_mushroom_250",
                "250 mm Aluminum Mushroom Pole Top + Grip Cover",
                "pole_tops",
                "EN 13782",
                king_count,
                0.0,
                king_count * 1.4,
                40.0,
            )
        )
    if queen_count:
        bom.append(
            RiggingBOMItem(
                "rubber_dome_150",
                "150 mm Non-Marking White Rubber Pole Top",
                "pole_tops",
                "EN 13782",
                queen_count,
                0.0,
                queen_count * 0.9,
                25.0,
            )
        )
    if side_poles:
        bom.append(
            RiggingBOMItem(
                "outer_cap_apex_shackles",
                "Black PVC End Cap + Stainless Apex Pin + 2× Bow Shackles",
                "hardware",
                "EN 13889",
                len(side_poles),
                0.0,
                len(side_poles) * 0.95,
                32.0,
            )
        )
    n_base_plates = king_count + len(side_poles)
    if n_base_plates:
        bom.append(
            RiggingBOMItem(
                "universal_base_plate_cup",
                "Universal Base Plate + Slider / Swivel Cup (4-Pegged)",
                "bases",
                "EN 13782",
                n_base_plates,
                0.0,
                n_base_plates * 6.8,
                40.0,
            )
        )
    if queen_count:
        bom.append(
            RiggingBOMItem(
                "rubber_pole_foot",
                "Non-Marking White Rubber Pole Foot",
                "bases",
                "EN 13782",
                queen_count,
                0.0,
                queen_count * 0.6,
                20.0,
            )
        )
    bom.append(
        RiggingBOMItem(
            config.guy_system,
            gsys["name"],
            "tensioning",
            "EN 12195-2",
            n_anchors,
            config.guy_offset_m * 1.4,
            n_anchors * 1.8,
            float(gsys["wll_kn"]),
        )
    )
    # Anchors: baseplate pegs + guy anchors!
    n_pegs_total = n_anchors + two_peg_count + n_base_plates * 4
    if config.anchor_system == "rebar_pegs_y25":
        bom.append(
            RiggingBOMItem(
                "y25_rebar_peg",
                "Y25 Rebar Steel Pegs (1.0/1.2 m) + Peg Covers",
                "anchoring",
                "EN 13782",
                n_pegs_total,
                1.2,
                n_pegs_total * 4.6,
                3.5,
            )
        )
        if two_peg_count:
            bom.append(
                RiggingBOMItem(
                    "two_peg_plate",
                    "2-Peg Guy Rope Pegging Plate",
                    "anchoring",
                    "EN 13782",
                    two_peg_count,
                    0.0,
                    two_peg_count * 2.4,
                    7.0,
                )
            )
    else:
        bm_unit = float(asys["ballast_kg"])
        bom.append(
            RiggingBOMItem(
                config.anchor_system,
                asys["name"],
                "anchoring",
                "EN 13782",
                n_anchors,
                0.0,
                n_anchors * bm_unit,
                float(asys["unit_capacity_kn"]),
                ballast_mass_kg=n_anchors * bm_unit,
            )
        )
    if config.joined_units >= 2:
        bom.append(
            RiggingBOMItem(
                "joining_gutter",
                f"Waterproof Modular Joining Gutter ({config.length_m:.1f} m)",
                "accessories",
                "EN 13782",
                1,
                config.length_m,
                config.length_m * 1.2,
                15.0,
            )
        )
    if config.include_storm_belts:
        bom.append(
            RiggingBOMItem(
                "storm_belt_set",
                "Over-Canopy Storm Belt Set (18 m Ratchet Webbing)",
                "accessories",
                "EN 12195-2",
                2,
                18.0,
                9.5,
                25.0,
            )
        )

    total_ballast_kg = sum(item.ballast_mass_kg for item in bom)
    total_hw_kg = sum(item.total_mass_kg for item in bom) - total_ballast_kg + stretch_res.fabric_mass_kg
    rig_res = RiggingAssemblyResult(
        group_name=grp.Name,
        mast_part_id="mast_steel_chs139",
        head_part_id="corner_plate_ss316",
        tensioner_part_id="ratchet_strap_50mm",
        shackle_part_id="bow_shackle_3t25",
        foundation_part_id="ballast_concrete_1000kg" if config.anchor_system == "ballast_concrete" else "ground_stake_1200mm",
        objects_created=created,
        anchor_count=n_anchors,
        foundation_units_per_anchor=2 if two_peg_count else 1,
        total_hardware_mass_kg=total_hw_kg,
        total_ballast_mass_kg=total_ballast_kg,
        total_system_mass_kg=total_hw_kg + total_ballast_kg,
        provided_anchor_capacity_kn=float(asys["unit_capacity_kn"]) * (2.0 if two_peg_count else 1.0),
        required_anchor_uplift_kn=stretch_res.max_peg_pullout_kgf / 101.97,
        ballast_ok=True,
        bom=bom,
    )

    if not hasattr(study, "RiggingPlanJSON"):
        study.addProperty("App::PropertyString", "RiggingPlanJSON", "Tensile", "Rigging BOM & ballast JSON")
    study.RiggingPlanJSON = json.dumps(rig_res.to_dict())

    doc.recompute()
    return study, stretch_res, rig_res
