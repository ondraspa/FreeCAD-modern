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
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .cad_builder import _study_sync_guard, create_or_update_tensile_study
from .form_finding import FormFindingResult, _compute_curvatures_and_ponding, _measure_cable_geometry
from .materials import get_membrane_material, get_pole_material
from .mesh_model import CableChain, GuyCable, PoleChain, TensileMesh
from .rigging_library import RiggingAssemblyResult, RiggingBOMItem
from .stretch_physics import (
    KNITTED_FABRIC_MODELS,
    SITE_TERRAIN_MODES,
    KnittedFabricModel,
    PoleStabilityAnalysis,
    SiteObstacleSpec,
    SiteTerrainConfig,
    StretchPondingResult,
    StretchWindGustResult,
    analyze_pole_wrap_and_slip,
    build_terrain_and_obstacles_3d,
    check_obstacle_clearances,
    classify_knit_lockup_zones,
    compute_obstacle_contact_floor,
    compute_water_ponding_depths_m,
    eval_terrain_z,
    eval_terrain_z_array,
    evaluate_knitted_stress_resultants,
    get_knitted_fabric_model,
    recommended_max_pole_height_m,
)
from .freeform_rigging_catalog import (
    FREEFORM_POLE_SOCK_COLORS,
    FREEFORM_RIGGING_CATALOG,
    FreeformRiggingItem,
    build_anchor_base_plate_4fs00260,
    build_framed_clear_sidewall_shapes,
    build_freeform_v_peg_strap_and_stakes,
    build_groundsheet_or_deck_shape,
    build_halfpipe_joining_gutter_v3,
    build_human_scale_figure_shape,
    build_internal_border_inset_rope_shapes,
    build_keder_rail_shapes,
    build_mushroom_grip_cover_shape,
    build_protruding_outer_pole_apex_shape,
    build_side_wall_j_peg_shape,
    build_slider_pole_base_assembly,
    build_u_peg_shape,
)


# ---------------------------------------------------------------------------
# Authentic Stretch Tent Palette, Rigging Styles & Presets
# ---------------------------------------------------------------------------

STRETCH_PRESET_CATEGORIES: Dict[str, str] = {
    "modular": "Modular & EN 13782 Benchmark",
    "custom_fit": "Custom Fit, Žižkov & SketchUp",
    "border_tech": "Border Insets & 720 g/m² V-Bridles",
    "festival": "Manta, Octa & F-Series Festival",
    "multipole": "Coupled Twin & Custom Multi-Pole",
    "site_special": "Stage, Enclosed, Asymmetric & Hillside",
}

STRETCH_FABRIC_COLORS: Dict[str, Tuple[str, Tuple[float, float, float]]] = {
    "chino_sand": ("Chino Sand", (0.87, 0.81, 0.70)),
    "white": ("Architectural White", (0.96, 0.96, 0.95)),
    "white_translucent": ("White Translucent (TR)", (0.98, 0.98, 0.96)),
    "platinum": ("Platinum Grey", (0.80, 0.81, 0.82)),
    "taupe": ("Warm Taupe", (0.64, 0.58, 0.52)),
    "grey": ("Slate Grey", (0.58, 0.60, 0.62)),
    "black": ("Charcoal Black", (0.18, 0.19, 0.21)),
    "red": ("Signal Red", (0.76, 0.18, 0.19)),
    "yellow": ("Saffron Yellow", (0.91, 0.75, 0.20)),
    "orange": ("Burnt Orange", (0.88, 0.45, 0.16)),
    "pink": ("Magenta Pink", (0.85, 0.36, 0.58)),
    "racing_green": ("British Racing Green", (0.13, 0.29, 0.22)),
    "terracotta": ("Desert Terracotta", (0.72, 0.36, 0.24)),
}

STRETCH_LUG_COLORS: Dict[str, str] = {
    "black": "Black (LB115580)",
    "grey": "Grey (LB115610)",
    "chino": "Chino",
    "taupe": "Taupe",
    "white": "White",
}

STRETCH_FABRIC_GRADES: Dict[str, Tuple[str, str, float]] = {
    "v3_720": ("FreeformFlex® V3 Original (720 g/m² FR: M2/B1/BS7837)", "stretch_v3_720", 720.0),
    "m2pro_730": ("FreeformFlex® M2Pro Premium (730 g/m² FR)", "stretch_m2pro_730", 730.0),
    "natural_720": ("FreeformFlex® Natural (720 g/m² Non-FR)", "stretch_v3_720", 720.0),
    "rhi_sf50_710": ("RHI All-Weather SF50 (710 g/m² B1 FR)", "stretch_v3_720", 710.0),
    "light_560": ("FreeformFlex® Light / Drifter (560 g/m²)", "stretch_light_560", 560.0),
}


def resolve_stretch_fabric_color(color_id: str) -> Tuple[str, Tuple[float, float, float]]:
    """Resolve colour ID or Freeform email alias (e.g. 'chino' -> 'chino_sand', 'white tr' -> 'white_translucent')."""
    key = str(color_id or "chino_sand").strip().lower().replace(" ", "_")
    aliases = {
        "chino": "chino_sand",
        "sand": "chino_sand",
        "white_tr": "white_translucent",
        "tr_white": "white_translucent",
    }
    key = aliases.get(key, key)
    return STRETCH_FABRIC_COLORS.get(key, STRETCH_FABRIC_COLORS["chino_sand"])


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
        "is_truss": False,
    },
    "alu_f_series_hd": {
        "name": "Freeform HD Aluminum 6005-T6 (Ø76×6.0 King / Ø76×3.18 Side)",
        "king_pole_id": "alu6005_76x6_0",
        "side_pole_id": "alu6005_76",
        "color_rgb": (0.72, 0.76, 0.80),
        "section_lengths_m": (3.0, 2.0, 1.5),
        "is_square": False,
        "is_truss": False,
    },
    "rhi_alu_6061": {
        "name": "RHI Anodised Aluminum 6061-T6 (Ø76.2×3.18 King / Ø50.8×3.18 Side)",
        "king_pole_id": "alu6061_76_2x3_18",
        "side_pole_id": "alu6061_50_8x3_18",
        "color_rgb": (0.78, 0.81, 0.85),
        "section_lengths_m": (4.0, 3.0, 2.0),
        "is_square": False,
        "is_truss": False,
    },
    "eucalyptus": {
        "name": "Eucalyptus Natural Hardwood Poles (Ø50–100 mm)",
        "king_pole_id": "timber_eucalyptus_90",
        "side_pole_id": "timber_eucalyptus_65",
        "color_rgb": (0.56, 0.41, 0.27),
        "section_lengths_m": (),
        "is_square": False,
        "is_truss": False,
    },
    "square_pine": {
        "name": "Square Laminated Pine Timber Poles (100×100 mm)",
        "king_pole_id": "timber_pine_100sq",
        "side_pole_id": "timber_pine_100sq",
        "color_rgb": (0.76, 0.60, 0.39),
        "section_lengths_m": (),
        "is_square": True,
        "is_truss": False,
    },
    "alu_truss_290": {
        "name": "Aluminum Quad Box Truss Masts (290×290 mm King / Ø76×3.18 Side)",
        "king_pole_id": "alu_box_truss_290",
        "side_pole_id": "alu6005_76",
        "color_rgb": (0.74, 0.77, 0.81),
        "section_lengths_m": (3.0, 2.0, 1.0),
        "is_square": False,
        "is_truss": True,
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
        "category": "modular",
        "shape": "rect",
        "width_m": 10.0,
        "length_m": 7.5,
        "eave_h_m": 2.3,
        "king_h_m": 3.25,
        "queen_h_m": 2.9,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "use_window_v_bridles": True,
        "description": "Compact party & terrace stretch tent with single center King pole (3.25 m peak).",
    },
    "modular_medium_10_5x15": {
        "name": "Modular Medium (10.5 × 15 m — 156 m²)",
        "category": "modular",
        "shape": "rect",
        "width_m": 15.0,
        "length_m": 10.5,
        "eave_h_m": 2.5,
        "king_h_m": 3.8,
        "queen_h_m": 3.2,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "use_window_v_bridles": True,
        "description": "Wedding & event stretch tent with two 5.0 m-spaced center King poles (3.8 m peaks).",
    },
    "tentbook_12x15": {
        "name": "Modular 12 × 15 m (EN 13782 Tentbook — 180 m²)",
        "category": "modular",
        "shape": "rect",
        "width_m": 15.0,
        "length_m": 12.0,
        "eave_h_m": 2.85,
        "king_h_m": 4.5,
        "queen_h_m": 3.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "use_window_v_bridles": True,
        "description": "EN 13782 benchmark 12×15 m modular marquee (18×21 m guy plot, 500 mm perimeter patches, V-bridle guys).",
    },
    "classic_15x20": {
        "name": "Classic Event (15 × 20 m — 300 m²)",
        "category": "modular",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.6,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "use_window_v_bridles": True,
        "description": "Flagship 15×20 m Freeform event tent: 5-pole quincunx (1× 5.0 m center King + 4× 4.15 m quadrant poles at ≥ 5.0 m spacing).",
    },
    "modular_large_15x21": {
        "name": "Modular Large (15 × 21 m — 312 m²)",
        "category": "modular",
        "shape": "rect",
        "width_m": 21.0,
        "length_m": 15.0,
        "eave_h_m": 2.6,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "use_window_v_bridles": True,
        "description": "Large commercial event marquee (156 seated / 207 cocktail, 5-pole quincunx: 5.0 m center King + 4× 4.15 m quadrant poles).",
    },
    "inset_arches_12x15": {
        "name": "Border Inset Arches + Ø12 mm Rope (12 × 15 m — 180 m²)",
        "category": "border_tech",
        "shape": "rect",
        "width_m": 15.0,
        "length_m": 12.0,
        "eave_h_m": 2.8,
        "king_h_m": 4.5,
        "queen_h_m": 3.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "border_inset_pct": 8.5,
        "border_rope_tension_kn": 2.8,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "joined_units": 1,
        "description": "Scalloped inset version with little arches between outer poles tensioned by an internal Ø12 mm braided border rope.",
    },
    "inset_arches_15x20": {
        "name": "Border Inset Arches + Ø12 mm Rope (15 × 20 m — 300 m²)",
        "category": "border_tech",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.65,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "border_inset_pct": 8.0,
        "border_rope_tension_kn": 2.8,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Event 15×20 m inset canopy combining scalloped border arches, internal tension rope, and 5-pole quincunx (5.0 m King + 4× 4.15 m Queens).",
    },
    "vbridle_taut_15x20": {
        "name": "F3 Pro 720 g/m² Taut V-Bridle Flying Canopy (15 × 20 m)",
        "category": "border_tech",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.75,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "use_window_v_bridles": True,
        "fabric_weight_g_m2": 720.0,
        "default_rigging_style": "flying_canopy",
        "joined_units": 1,
        "description": "720 g/m² Freeform F3 Pro 5-pole flying canopy rigged with 3-leg V-bridles [4FS00020] stretching borders outward along rope lines.",
    },
    "unbridled_hanging_15x20": {
        "name": "F3 Pro 720 g/m² Hanging Border Comparison (No V-Bridle)",
        "category": "border_tech",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.75,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "use_window_v_bridles": False,
        "fabric_weight_g_m2": 720.0,
        "default_rigging_style": "flying_canopy",
        "joined_units": 1,
        "description": "Reference 720 g/m² 5-pole canopy with V-bridles turned OFF to demonstrate natural fabric self-weight eave droop between outer poles.",
    },
    "manta_110": {
        "name": "Manta Sculpted Canopy (11 × 13 m — 110 m²)",
        "category": "festival",
        "shape": "manta",
        "width_m": 13.0,
        "length_m": 11.0,
        "eave_h_m": 2.5,
        "king_h_m": 3.9,
        "queen_h_m": 3.2,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 2.4,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Organic manta silhouette with internal catenary boundary rope & sweeping arches.",
    },
    "octa_286": {
        "name": "Octa 8-Entrance Pavilion (19.6 × 19.6 m — 286 m²)",
        "category": "festival",
        "shape": "octa",
        "width_m": 19.6,
        "length_m": 19.6,
        "eave_h_m": 2.8,
        "king_h_m": 5.1,
        "queen_h_m": 4.05,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 2.4,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Symmetrical 8-arch festival pavilion (5.1 m King + 4 staggered Queens at ≥ 5 m spacing).",
    },
    "octa_380": {
        "name": "Octa-380 8-Arch Festival Pavilion (22.6 × 22.6 m — 380 m²)",
        "category": "festival",
        "shape": "octa",
        "width_m": 22.6,
        "length_m": 22.6,
        "eave_h_m": 3.1,
        "king_h_m": 6.0,
        "queen_h_m": 4.4,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 2.6,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "pole_sock_color": "chino_sand",
        "joined_units": 1,
        "description": "Freeform® Octa-380 Sketchfab flagship: 6.0 m center King + 4× 4.4 m Queens, 8 Swivel outer arch poles & 8 Anchor Base Plates.",
    },
    "grand_f450": {
        "name": "Grand Span F-450 Festival Canopy (20 × 22.5 m — 450 m²)",
        "category": "festival",
        "shape": "rect",
        "width_m": 22.5,
        "length_m": 20.0,
        "eave_h_m": 2.8,
        "king_h_m": 5.1,
        "queen_h_m": 4.15,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 2.5,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Freeform® F-450 festival canopy with 9 internal poles (3 central ridge Kings + 6 flanking Queens at ≥ 5.0 m spacing).",
    },
    "f_600": {
        "name": "F-600 Next-Gen Festival Canopy (26 × 24 m — 580 m²)",
        "category": "festival",
        "shape": "f_series",
        "width_m": 26.0,
        "length_m": 24.0,
        "eave_h_m": 3.0,
        "king_h_m": 5.6,
        "queen_h_m": 4.2,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 2.8,
        "use_window_v_bridles": False,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Freeform® F-600 hybrid festival canopy: 4 central ridge Kings + 8 flanking Queens (12 internal poles), Swivel & Anchor Base Plates.",
    },
    "f_1000": {
        "name": "F-1000 Mega Event Stretch Canopy (36 × 28 m — 1000 m²)",
        "category": "festival",
        "shape": "f_series",
        "width_m": 36.0,
        "length_m": 28.0,
        "eave_h_m": 3.2,
        "king_h_m": 6.2,
        "queen_h_m": 4.5,
        "lug_spacing_m": 5.0,
        "catenary_rope": True,
        "border_inset_pct": 7.5,
        "border_rope_tension_kn": 3.0,
        "use_window_v_bridles": False,
        "include_storm_belts": True,
        "default_rigging_style": "corners_down",
        "joined_units": 1,
        "description": "Freeform® F-1000 mega festival structure: 6 central ridge Kings + 10 flanking Queens (16 internal poles) & full F-Series hardware.",
    },
    "joined_twin_gutter": {
        "name": "Joined Twin Modular + Waterproof Gutter (2× 10.5×15 m — 312 m²)",
        "category": "multipole",
        "shape": "joined_twin",
        "width_m": 21.0,
        "length_m": 15.0,
        "eave_h_m": 2.5,
        "king_h_m": 3.9,
        "queen_h_m": 3.3,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 2,
        "include_storm_belts": True,
        "default_rigging_style": "corners_down",
        "description": "Two modular stretch tents linked lug-to-lug with a continuous waterproof gutter valley.",
    },
    "tentbook_12x30_coupled": {
        "name": "Coupled Twin 12 × 30 m (2× 12×15 m EN 13782 — 360 m²)",
        "category": "multipole",
        "shape": "joined_twin",
        "width_m": 30.0,
        "length_m": 12.0,
        "eave_h_m": 2.85,
        "king_h_m": 4.6,
        "queen_h_m": 3.6,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 2,
        "include_storm_belts": True,
        "default_rigging_style": "corners_down",
        "description": "Coupled twin 12×15 m marquee (18×36 m plot, 4× centerline poles at 5.8 m spacing, V3 joining gutter & storm belts).",
    },
    "zizkov_custom_venue_28x20": {
        "name": "Žižkov Custom Multi-Pole Venue Tent (28 × 20 m — 12 Poles)",
        "category": "multipole",
        "shape": "rect",
        "width_m": 28.0,
        "length_m": 20.0,
        "eave_h_m": 2.9,
        "king_h_m": 5.2,
        "queen_h_m": 4.3,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "include_storm_belts": True,
        "default_rigging_style": "corners_down",
        "default_floor_deck": "timber_deck",
        "use_window_v_bridles": True,
        "description": "Large custom venue pavilion (4 ridge Kings + 8 flanking Queens, Timber Deck, 6000 daN Storm Belts & full perimeter rigging).",
    },
    "stage_canopy_15x20": {
        "name": "Stage / Concert Wind-Shield Canopy (15 × 20 m — Back Wall Down)",
        "category": "site_special",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.7,
        "king_h_m": 5.2,
        "queen_h_m": 4.2,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "include_storm_belts": True,
        "default_rigging_style": "one_side_down",
        "default_perimeter_overrides": {"south_1": {"height_m": 3.4}, "south_2": {"height_m": 3.4}},
        "use_window_v_bridles": True,
        "description": "Rear acoustic wind-wall staked down on north border with raised 3.4 m front stage arch poles along south frontage.",
    },
    "enclosed_winter_12x15": {
        "name": "Enclosed Winter Marquee + Clear PVC V3 Sidewalls (12 × 15 m)",
        "category": "site_special",
        "shape": "rect",
        "width_m": 15.0,
        "length_m": 12.0,
        "eave_h_m": 2.6,
        "king_h_m": 4.5,
        "queen_h_m": 3.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "include_storm_belts": True,
        "default_rigging_style": "enclosed_sidewalls",
        "default_floor_deck": "timber_deck",
        "default_sidewall_style": "clear_pvc",
        "use_window_v_bridles": True,
        "description": "All-weather winter setup with laced Clear PVC V3 wall panels, perimeter soldier poles, timber deck & storm belts.",
    },
    "asymmetric_rigged_15x20": {
        "name": "Asymmetric Custom-Rigged Tent (15 × 20 m — Slid Patches & Bollards)",
        "category": "site_special",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.6,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "default_perimeter_overrides": {
            "corner_sw": {"height_m": 2.4},
            "south_1": {"height_m": 3.3, "tilt_out_deg": 19.0},
        },
        "default_ground_anchor_overrides": {"south_1": [-5.2, -10.8]},
        "default_site_anchor_points": [
            {"id": "STAGE_BOLLARD_W", "x_m": -5.2, "y_m": -10.8},
            {"id": "TERRACE_PIN_E", "x_m": 5.5, "y_m": -10.6},
        ],
        "use_window_v_bridles": True,
        "description": "Pre-rigged demonstration with lifted SW entrance corner, taller raked south pole & shared site bollards ready for live 3D drag.",
    },
    "hillside_courtyard_15x20": {
        "name": "Hillside & Courtyard Site Tent (15 × 20 m — Slope + Tree + Wall)",
        "category": "site_special",
        "shape": "rect",
        "width_m": 20.0,
        "length_m": 15.0,
        "eave_h_m": 2.6,
        "king_h_m": 5.0,
        "queen_h_m": 4.15,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "default_terrain": {"mode": "sloped_hill", "slope_x_pct": 5.0, "slope_y_pct": 1.0},
        "default_obstacles": [
            {
                "obs_id": "Tree1",
                "kind": "tree",
                "x_m": -5.2,
                "y_m": 3.6,
                "radius_m": 0.34,
                "height_m": 5.8,
                "width_m": 2.0,
                "crown_base_z_m": 2.8,
            },
            {
                "obs_id": "Wall1",
                "kind": "wall",
                "x_m": 3.8,
                "y_m": -4.6,
                "radius_m": 2.6,
                "height_m": 2.1,
                "width_m": 0.35,
                "wall_axis": "x",
            },
        ],
        "use_window_v_bridles": True,
        "description": "Uneven hillside rig (+5% ground grade) incorporating tree crown clearance and a 2.1 m courtyard stone wall.",
    },
    "custom_multi_pole": {
        "name": "Custom Big Multi-Pole Tent (30 × 22 m — Unlimited Center Poles)",
        "category": "multipole",
        "shape": "rect",
        "width_m": 30.0,
        "length_m": 22.0,
        "eave_h_m": 2.9,
        "king_h_m": 5.4,
        "queen_h_m": 4.2,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "description": "Big custom venue stretch tent starting with 12 center poles (4 ridge Kings + 8 flanking Queens) — expand to any count via grid or click.",
    },
    # Authentic Freeform & RHI Gmail CMT / SketchUp / Quote Engineering Presets
    "zizkov_27x30_8_custom": {
        "name": "Žižkov 27 × 30.8 m Custom Fit Trapezoid (V3 Platinum, 8 Alu Domes)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 27.0,
        "length_m": 30.803,
        "eave_h_m": 2.8,
        "king_h_m": 5.5,
        "queen_h_m": 4.2,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "platinum",
        "fabric_grade": "v3_720",
        "fabric_weight_g_m2": 720.0,
        "lug_color": "grey",
        "pole_top_type": "alu_mushroom_250",
        "include_storm_belts": True,
        "storm_belt_count": 4,
        "keder_edges": ["south", "east", "north", "west"],
        "custom_polygon_pts_m": [
            [-13.5, -13.326],
            [13.5, -13.326],
            [13.5, 17.477],
            [-13.5, 9.175],
        ],
        "description": "4-point trapezoid CMT custom fit (27000 × 22501 × 28248 × 30803 mm, 719.6 m² actual / 758.3 m² used), 218 Grey lugs & 8× 250 mm Alu Domes.",
    },
    "zizkov_37x30_8_5pt_custom": {
        "name": "Žižkov 37 × 30.8 m 5-Point Custom Pentagon (CMT V1, 1028 m²)",
        "category": "custom_fit",
        "shape": "polygon",
        "width_m": 37.0,
        "length_m": 30.803,
        "eave_h_m": 2.8,
        "king_h_m": 5.5,
        "queen_h_m": 4.2,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "platinum",
        "fabric_grade": "v3_720",
        "fabric_weight_g_m2": 720.0,
        "lug_color": "grey",
        "pole_top_type": "alu_mushroom_250",
        "include_storm_belts": True,
        "storm_belt_count": 4,
        "custom_polygon_pts_m": [
            [-18.5, -13.326],
            [18.5, -13.326],
            [18.5, 17.477],
            [8.5, 17.477],
            [-18.5, 9.175],
        ],
        "description": "5-point pentagon CMT custom fit (37000 × 22501 × 28248 × 10000 × 30803 mm, 1028 m² actual / 1056 m² used), 255× LB115580 lugs & 5 corners.",
    },
    "skp_30x16_catenaries": {
        "name": "SketchUp 30 × 16 m Scalloped Catenaries (22 Bays, White TR)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 30.0,
        "length_m": 16.0,
        "eave_h_m": 2.7,
        "king_h_m": 5.2,
        "queen_h_m": 4.0,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 8.0,
        "outer_pole_spacing_m": 4.29,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "white_translucent",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "Freeform SketchUp CMT (467.73 m² actual / 514.55 m² used): 7×4286 mm × 4×4000 mm scalloped bays, 22× rigger lugs + M12 bow shackles & 8 mm border rope.",
    },
    "skp_18_5x13_5_custom": {
        "name": "SketchUp 18.5 × 13.5 m Custom Fit Catenary (14 Bays)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 18.5,
        "length_m": 13.5,
        "eave_h_m": 2.6,
        "king_h_m": 4.8,
        "queen_h_m": 3.7,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 8.0,
        "outer_pole_spacing_m": 4.6,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "white_translucent",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "Freeform SketchUp custom fit (240.11 m² actual / 270.27 m² used): 4×4625 mm × 3×4500 mm bays with 14× M12 bow shackles & 64.4 m rope sleeve.",
    },
    "custom_12x17_82_insets": {
        "name": "Freeform 12 × 17.82 m Custom Insets (Chino, 5 Alu Domes)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 17.82,
        "length_m": 12.0,
        "eave_h_m": 2.55,
        "king_h_m": 4.6,
        "queen_h_m": 3.8,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 8.5,
        "outer_pole_spacing_m": 4.45,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "chino_sand",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "STR008 Finished Size CMT (213.84 m² actual / 216 m² across 12 strips): 14× M12 bow shackles & 5× 250 mm Aluminium Domes.",
    },
    "custom_9_2x3_3_keder_wall": {
        "name": "Keder Wall Terrace Canopy 9.2 × 3.3 m (LC116000 + 3 Scallops)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 9.2,
        "length_m": 3.3,
        "eave_h_m": 2.3,
        "king_h_m": 2.95,
        "queen_h_m": 2.55,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 6.5,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "taupe",
        "fabric_grade": "v3_720",
        "pole_top_type": "rubber_cap_76",
        "keder_edges": ["north"],
        "description": "SUN020 Keder Wall Patio Canopy (28.2 m² actual / 42.19 m² used): 9.2 m extruded 30×6 mm Black Keder north wall + 2800/3600/2800 mm south scallops.",
    },
    "custom_10x36_tribune": {
        "name": "Tribune 10 × 36 m Grandstand Canopy (6-Peak, 375 m²)",
        "category": "custom_fit",
        "shape": "rect",
        "width_m": 36.0,
        "length_m": 10.0,
        "eave_h_m": 2.7,
        "king_h_m": 4.8,
        "queen_h_m": 3.6,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 7.5,
        "outer_pole_spacing_m": 4.5,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_color": "platinum",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "STR008 Tribuna 005 grandstand canopy: 6 synchronized center peaks, 16× M12 bow shackles & 375 m² welded roll area.",
    },
    "f200_series175": {
        "name": "Freeform F-200 Series 175 (21.184 × 12.0 m, 3-Peak 5296 mm Pitch)",
        "category": "festival",
        "shape": "rect",
        "width_m": 21.184,
        "length_m": 12.0,
        "eave_h_m": 2.6,
        "king_h_m": 4.4,
        "queen_h_m": 3.6,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "outer_pole_spacing_m": 4.59,
        "joined_units": 1,
        "include_storm_belts": True,
        "storm_belt_count": 2,
        "default_rigging_style": "corners_down",
        "default_fabric_color": "chino_sand",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "Freeform F-200 Series 175 m² (238 m² used across 8 strips): 3 center Kings at exact 5296 mm pitch + 4592 mm scalloped bays.",
    },
    "f450_open3sides": {
        "name": "Freeform F-450 Open 3 Sides (26.658 × 18.85 m, 11 Internal Poles)",
        "category": "festival",
        "shape": "f_series",
        "width_m": 26.658,
        "length_m": 18.85,
        "eave_h_m": 3.0,
        "king_h_m": 5.5,
        "queen_h_m": 4.0,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "include_storm_belts": True,
        "storm_belt_count": 4,
        "default_rigging_style": "one_side_down",
        "default_fabric_color": "white",
        "fabric_grade": "v3_720",
        "pole_top_type": "alu_mushroom_250",
        "description": "Official F-450 V1 festival tent: 5.5 m center + 2×5.0 m + 8×4.0 m internal poles & 12 outer 3.0 m poles on 4 storm belts.",
    },
    "f1000_open": {
        "name": "Freeform F-1000 Big-Top Festival (53.137 × 20.0 m, 7.0 m Trussed)",
        "category": "festival",
        "shape": "f_series",
        "width_m": 53.137,
        "length_m": 20.0,
        "eave_h_m": 2.5,
        "king_h_m": 7.0,
        "queen_h_m": 5.5,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "include_storm_belts": True,
        "storm_belt_count": 6,
        "default_rigging_style": "corners_down",
        "default_fabric_color": "white",
        "fabric_grade": "m2pro_730",
        "fabric_weight_g_m2": 730.0,
        "pole_top_type": "alu_mushroom_250",
        "description": "Official F-1000 Visual flagship: 7 spine Kings peaking at Ø150×5 mm 7.0 m Trussed + 12 side poles + 6 × 10000 kg storm belts.",
    },
    "drifter_42": {
        "name": "Freeform Drifter 42 Glamping Flysheet (7.6 × 6.35 m)",
        "category": "festival",
        "shape": "rect",
        "width_m": 7.6,
        "length_m": 6.35,
        "eave_h_m": 2.15,
        "king_h_m": 3.15,
        "queen_h_m": 2.55,
        "lug_spacing_m": 0.5,
        "catenary_rope": True,
        "joined_units": 1,
        "border_inset_pct": 6.5,
        "use_window_v_bridles": False,
        "default_rigging_style": "flying_canopy",
        "default_fabric_id": "stretch_light_560",
        "default_fabric_color": "chino_sand",
        "fabric_grade": "light_560",
        "fabric_weight_g_m2": 560.0,
        "pole_top_type": "rubber_cap_76",
        "description": "Freeform Drifter 42 safari/glamping cabin stretch roof canopy with inset bays and 76 mm cap hardware.",
    },
    "rhi_sf50_21x10_5": {
        "name": "RHI SF50 B1 Complete Kit (21 × 10.5 m, 63 m Double Velcro)",
        "category": "modular",
        "shape": "rect",
        "width_m": 21.0,
        "length_m": 10.5,
        "eave_h_m": 2.6,
        "king_h_m": 4.8,
        "queen_h_m": 3.7,
        "lug_spacing_m": 0.5,
        "catenary_rope": False,
        "joined_units": 1,
        "default_rigging_style": "corners_down",
        "default_fabric_color": "white",
        "fabric_grade": "rhi_sf50_710",
        "fabric_weight_g_m2": 710.0,
        "pole_top_type": "alu_mushroom_250",
        "keder_edges": ["north", "south", "east", "west"],
        "description": "RHI 11629 SF50 710 g/m² B1 kit with 63 m full-perimeter double Velcro flaps & 6061-T6 50.8/76.2 mm pole rigging.",
    },
}


# ---------------------------------------------------------------------------
# Dataclasses for Stretch Tent Configuration & Adjusted Form-Finding Output
# ---------------------------------------------------------------------------

@dataclass
class StretchPerimeterPatch:
    """Reinforced 500 mm 3-layer HF-welded perimeter webbing patch (lug/corner/inset) hugging canopy slope."""

    patch_id: str
    side: str
    lug_index: int
    x_m: float
    y_m: float
    z_m: float
    normal_xy: Tuple[float, float] = (0.0, 1.0)
    role: str = "lug"  # "lug", "pole_patch", "bridle_patch", "corner_patch", "ground_tie", "coupled_seam"
    tangent_xyz: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    inward_xyz: Tuple[float, float, float] = (0.0, -1.0, 0.0)
    surface_normal_xyz: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    edge_offset_mm: float = 500.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "patch_id": self.patch_id,
            "side": self.side,
            "lug_index": int(self.lug_index),
            "x_m": round(float(self.x_m), 3),
            "y_m": round(float(self.y_m), 3),
            "z_m": round(float(self.z_m), 3),
            "normal_xy": [round(float(self.normal_xy[0]), 4), round(float(self.normal_xy[1]), 4)],
            "role": self.role,
            "tangent_xyz": [round(float(v), 5) for v in self.tangent_xyz],
            "inward_xyz": [round(float(v), 5) for v in self.inward_xyz],
            "surface_normal_xyz": [round(float(v), 5) for v in self.surface_normal_xyz],
            "edge_offset_mm": round(float(self.edge_offset_mm), 1),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StretchPerimeterPatch":
        nxy = d.get("normal_xy", [0.0, 1.0])
        txyz = d.get("tangent_xyz")
        ixyz = d.get("inward_xyz")
        snxyz = d.get("surface_normal_xyz")
        if not txyz or not ixyz or not snxyz:
            nx, ny = float(nxy[0]), float(nxy[1])
            mag = math.hypot(nx, ny)
            ux, uy = (nx / mag, ny / mag) if mag > 1e-6 else (0.0, 1.0)
            ixyz = (-ux, -uy, 0.0)
            txyz = (-uy, ux, 0.0)
            snxyz = (0.0, 0.0, 1.0)
        return cls(
            patch_id=str(d.get("patch_id", "P0")),
            side=str(d.get("side", "south")),
            lug_index=int(d.get("lug_index", 0)),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            z_m=float(d.get("z_m", 0.0)),
            normal_xy=(float(nxy[0]), float(nxy[1])),
            role=str(d.get("role", "lug")),
            tangent_xyz=(float(txyz[0]), float(txyz[1]), float(txyz[2])),
            inward_xyz=(float(ixyz[0]), float(ixyz[1]), float(ixyz[2])),
            surface_normal_xyz=(float(snxyz[0]), float(snxyz[1]), float(snxyz[2])),
            edge_offset_mm=float(d.get("edge_offset_mm", 500.0)),
        )


@dataclass
class StretchStormBeltSpec:
    """Over-canopy 6000 daN PES safety storm belt path and ground anchors."""

    belt_id: str
    start_anchor_xyz_m: Tuple[float, float, float]
    end_anchor_xyz_m: Tuple[float, float, float]
    arch_points_xyz_m: List[Tuple[float, float, float]] = field(default_factory=list)
    is_coupled_seam: bool = False
    tension_kn: float = 2.5


@dataclass
class StretchPoleSpec:
    """Single internal push-up (King/Queen), side wall soldier pole, or perimeter side pole."""

    pole_id: str
    role: str  # "king" (250mm alu mushroom), "queen" (150mm rubber dome), "side" (PVC cap + apex pin), "soldier" (Ø50×1.6 wall pole)
    x_m: float
    y_m: float
    height_m: float
    top_cap: str = "alu_mushroom_250"  # "alu_mushroom_250", "rubber_dome_150", "rubber_dome_50", "pvc_cap_apex_pin"
    base_type: str = "universal_slider"  # "universal_slider", "swivel_cup", "rubber_foot"
    tilt_out_deg: float = 0.0  # outward rake for perimeter poles (10-15 deg)
    edge_side: str = ""
    normal_xy: Tuple[float, float] = (0.0, 0.0)
    erection_order: int = 0
    station_id: str = ""  # deterministic perimeter anchor/pole key (e.g. "south_1", "corner_sw")

    @property
    def dome_radius_m(self) -> float:
        if self.top_cap == "alu_mushroom_250":
            return 0.125
        if self.top_cap == "rubber_dome_150":
            return 0.075
        if self.top_cap == "rubber_dome_50":
            return 0.045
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
            "edge_side": self.edge_side,
            "normal_xy": [round(float(self.normal_xy[0]), 4), round(float(self.normal_xy[1]), 4)],
            "erection_order": int(self.erection_order),
            "station_id": str(self.station_id),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StretchPoleSpec":
        nxy = d.get("normal_xy", [0.0, 0.0])
        return cls(
            pole_id=str(d.get("pole_id", "P1")),
            role=str(d.get("role", "king")),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            height_m=float(d.get("height_m", 4.0)),
            top_cap=str(d.get("top_cap", "alu_mushroom_250")),
            base_type=str(d.get("base_type", "universal_slider")),
            tilt_out_deg=float(d.get("tilt_out_deg", 0.0)),
            edge_side=str(d.get("edge_side", "")),
            normal_xy=(float(nxy[0]), float(nxy[1])),
            erection_order=int(d.get("erection_order", 0)),
            station_id=str(d.get("station_id", "")),
        )


@dataclass
class StretchTentConfig:
    """Complete parametric definition of a Freeform Stretch Tent, terrain/obstacles & rigging kit."""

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
    pre_stretch_pct: float = 12.0  # Perimeter ratchet stretch driving 4-way knit toward ~16-20% lock-up!
    guy_offset_m: float = 3.0  # Standard 3.0 m outrigger perimeter guy clearance ((W+6m) x (L+6m))
    poles: List[StretchPoleSpec] = field(default_factory=list)
    # Realistic semi-elastic knitted physics, rigging sequence & non-flat site options
    terrain: SiteTerrainConfig = field(default_factory=SiteTerrainConfig)
    obstacles: List[SiteObstacleSpec] = field(default_factory=list)
    rigging_stage: int = 3  # 1 = Staked on ground, 2 = Poles Lifted, 3 = Ratchet Tensioned (Locked)
    wind_gust_kmh: float = 80.0
    simulate_pole_slip: bool = True
    run_wind_gust_check: bool = True
    run_ponding_check: bool = True
    # Authentic Freeform® Sketchfab hardware & finish options
    pole_sock_color: str = "none"  # "none", "black", "chino_sand", "white", "navy"
    use_v_peg_straps: bool = True  # Freeform 4FS00043 V-shaped twin-peg anchor straps
    use_window_v_bridles: bool = True  # Freeform 4FS00020 3-leg V-bridle border stretchers preventing 720 g/m² eave hang
    use_outer_swivel_bases: bool = False  # 4FS00265 Swivel Base Cups + 4FS00242 Plates on outer poles
    include_peg_and_ratchet_covers: bool = True  # 4FS00074 Ratchet Covers, PEGC0001 Peg Covers, GL114800 Mushroom Covers
    include_groundsheet_deck: str = "none"  # "none", "groundsheet", "timber_deck"
    show_scale_figure: bool = True  # 1.78 m standing rigger reference figure
    sidewall_style: str = "clear_pvc"  # "clear_pvc" (framed Drop-Down Side V3) or "solid_fabric"
    fabric_weight_g_m2: float = 0.0  # 0.0 = use active fabric GSM (720 g/m² for Freeform F3 Pro); or custom override
    border_inset_pct: float = 7.5  # Scalloped arch inset depth (% of outer pole bay span) when catenary_boundary_rope=True
    border_rope_tension_kn: float = 2.4  # Adjustable tension (kN) on internal Ø12 mm perimeter border rope
    outer_pole_spacing_m: float = 0.0  # 0.0 = Freeform auto (~5.0 m within 3.5-6.0 m); or explicit 3.5..6.0 m bay spacing
    pegs_per_guy: str = "auto"  # "auto" (load/V-strap), "one_peg" (1 peg per guy), "two_pegs" (2 pegs per guy)
    corner_guy_mode: str = "auto"  # "auto" (45° down / dual 90° up), "single_rope_1peg", "single_rope_2peg", "dual_ortho"
    # Custom-fit polygon, CMT grade/lug finish, pole cap variant, keder rails & multi-tent coupling
    custom_polygon_pts_m: List[Tuple[float, float]] = field(default_factory=list)
    fabric_grade: str = "v3_720"  # "v3_720", "m2pro_730", "natural_720", "rhi_sf50_710", "light_560"
    lug_color: str = "black"  # "black", "grey", "chino", "taupe", "white"
    pole_top_type: str = "auto"  # "auto", "alu_mushroom_250", "rubber_cap_76"
    storm_belt_count: int = 0  # 0 = auto, >0 = explicit count of 33m/40m over-canopy storm belts
    keder_edges: List[str] = field(default_factory=list)  # e.g. ["north"] for LC116000 30x6 mm black Keder rail
    coupled_tents: List[Dict[str, Any]] = field(default_factory=list)  # [{"preset_id": ..., "side": "east"}]
    # Interactive 3D & 2D rigging drag overrides (station heights, patch relocation, custom ground anchors)
    perimeter_overrides: Dict[str, Dict[str, float]] = field(default_factory=dict)
    ground_anchor_overrides: Dict[str, Any] = field(default_factory=dict)
    soldier_overrides: Dict[str, Dict[str, float]] = field(default_factory=dict)
    site_anchor_points: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        ga_ser: Dict[str, Any] = {}
        for k, v in (self.ground_anchor_overrides or {}).items():
            if isinstance(v, dict) and "x_m" in v and "y_m" in v:
                ent: Dict[str, Any] = {"x_m": round(float(v["x_m"]), 3), "y_m": round(float(v["y_m"]), 3)}
                if "pegs" in v:
                    ent["pegs"] = int(v["pegs"])
                ga_ser[str(k)] = ent
            elif isinstance(v, (list, tuple)) and len(v) >= 2:
                ga_ser[str(k)] = [round(float(v[0]), 3), round(float(v[1]), 3)]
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
            "terrain": self.terrain.to_dict(),
            "obstacles": [o.to_dict() for o in self.obstacles],
            "rigging_stage": int(self.rigging_stage),
            "wind_gust_kmh": round(float(self.wind_gust_kmh), 1),
            "simulate_pole_slip": bool(self.simulate_pole_slip),
            "run_wind_gust_check": bool(self.run_wind_gust_check),
            "run_ponding_check": bool(self.run_ponding_check),
            "pole_sock_color": str(self.pole_sock_color),
            "use_v_peg_straps": bool(self.use_v_peg_straps),
            "use_window_v_bridles": bool(self.use_window_v_bridles),
            "use_outer_swivel_bases": bool(self.use_outer_swivel_bases),
            "include_peg_and_ratchet_covers": bool(self.include_peg_and_ratchet_covers),
            "include_groundsheet_deck": str(self.include_groundsheet_deck),
            "show_scale_figure": bool(self.show_scale_figure),
            "sidewall_style": str(self.sidewall_style),
            "fabric_weight_g_m2": round(float(self.fabric_weight_g_m2), 1),
            "border_inset_pct": round(float(self.border_inset_pct), 2),
            "border_rope_tension_kn": round(float(self.border_rope_tension_kn), 2),
            "outer_pole_spacing_m": round(float(self.outer_pole_spacing_m), 2),
            "pegs_per_guy": str(self.pegs_per_guy),
            "corner_guy_mode": str(self.corner_guy_mode),
            "custom_polygon_pts_m": [[round(float(pt[0]), 4), round(float(pt[1]), 4)] for pt in (self.custom_polygon_pts_m or []) if len(pt) >= 2],
            "fabric_grade": str(self.fabric_grade),
            "lug_color": str(self.lug_color),
            "pole_top_type": str(self.pole_top_type),
            "storm_belt_count": int(self.storm_belt_count),
            "keder_edges": [str(e) for e in (self.keder_edges or [])],
            "coupled_tents": [dict(c) for c in (self.coupled_tents or [])],
            "perimeter_overrides": {
                str(k): {str(pk): round(float(pv), 5) for pk, pv in v.items()}
                for k, v in (self.perimeter_overrides or {}).items()
            },
            "ground_anchor_overrides": ga_ser,
            "soldier_overrides": {
                str(k): {str(sk): round(float(sv), 3) for sk, sv in v.items()}
                for k, v in (self.soldier_overrides or {}).items()
            },
            "site_anchor_points": [
                {"id": str(pt.get("id", f"PT{i+1}")), "x_m": round(float(pt.get("x_m", 0.0)), 3), "y_m": round(float(pt.get("y_m", 0.0)), 3)}
                for i, pt in enumerate(self.site_anchor_points or [])
            ],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StretchTentConfig":
        raw_po = d.get("perimeter_overrides", {}) or {}
        perim_ov = {
            str(k): {str(pk): float(pv) for pk, pv in v.items()}
            for k, v in raw_po.items()
            if isinstance(v, dict)
        }
        raw_ga = d.get("ground_anchor_overrides", {}) or {}
        ga_ov: Dict[str, Any] = {}
        for k, v in raw_ga.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                ga_ov[str(k)] = [float(v[0]), float(v[1])]
            elif isinstance(v, dict) and "x_m" in v and "y_m" in v:
                if "pegs" in v:
                    ga_ov[str(k)] = {"x_m": float(v["x_m"]), "y_m": float(v["y_m"]), "pegs": int(v["pegs"])}
                else:
                    ga_ov[str(k)] = [float(v["x_m"]), float(v["y_m"])]
        raw_so = d.get("soldier_overrides", {}) or {}
        sol_ov = {
            str(k): {str(sk): float(sv) for sk, sv in v.items()}
            for k, v in raw_so.items()
            if isinstance(v, dict)
        }
        raw_sap = d.get("site_anchor_points", []) or []
        sap_list = [
            {"id": str(pt.get("id", f"PT{i+1}")), "x_m": float(pt.get("x_m", 0.0)), "y_m": float(pt.get("y_m", 0.0))}
            for i, pt in enumerate(raw_sap)
            if isinstance(pt, dict)
        ]
        raw_poly = d.get("custom_polygon_pts_m", []) or []
        poly_list = [
            (float(pt[0]), float(pt[1]))
            for pt in raw_poly
            if isinstance(pt, (list, tuple)) and len(pt) >= 2
        ]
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
            pre_stretch_pct=float(d.get("pre_stretch_pct", 12.0)),
            guy_offset_m=float(d.get("guy_offset_m", 3.0)),
            poles=[StretchPoleSpec.from_dict(p) for p in d.get("poles", [])],
            terrain=SiteTerrainConfig.from_dict(d.get("terrain")),
            obstacles=[SiteObstacleSpec.from_dict(o) for o in d.get("obstacles", [])],
            rigging_stage=int(d.get("rigging_stage", 3)),
            wind_gust_kmh=float(d.get("wind_gust_kmh", 80.0)),
            simulate_pole_slip=bool(d.get("simulate_pole_slip", True)),
            run_wind_gust_check=bool(d.get("run_wind_gust_check", True)),
            run_ponding_check=bool(d.get("run_ponding_check", True)),
            pole_sock_color=str(d.get("pole_sock_color", "none")),
            use_v_peg_straps=bool(d.get("use_v_peg_straps", True)),
            use_window_v_bridles=bool(d.get("use_window_v_bridles", True)),
            use_outer_swivel_bases=bool(d.get("use_outer_swivel_bases", False)),
            include_peg_and_ratchet_covers=bool(d.get("include_peg_and_ratchet_covers", True)),
            include_groundsheet_deck=str(d.get("include_groundsheet_deck", "none")),
            show_scale_figure=bool(d.get("show_scale_figure", True)),
            sidewall_style=str(d.get("sidewall_style", "clear_pvc")),
            fabric_weight_g_m2=float(d.get("fabric_weight_g_m2", 0.0)),
            border_inset_pct=float(d.get("border_inset_pct", 7.5)),
            border_rope_tension_kn=float(d.get("border_rope_tension_kn", 2.4)),
            outer_pole_spacing_m=float(d.get("outer_pole_spacing_m", 0.0)),
            pegs_per_guy=str(d.get("pegs_per_guy", "auto")),
            corner_guy_mode=str(d.get("corner_guy_mode", "auto")),
            custom_polygon_pts_m=poly_list,
            fabric_grade=str(d.get("fabric_grade", "v3_720")),
            lug_color=str(d.get("lug_color", "black")),
            pole_top_type=str(d.get("pole_top_type", "auto")),
            storm_belt_count=int(d.get("storm_belt_count", 0)),
            keder_edges=[str(e) for e in (d.get("keder_edges", []) or [])],
            coupled_tents=[dict(c) for c in (d.get("coupled_tents", []) or []) if isinstance(c, dict)],
            perimeter_overrides=perim_ov,
            ground_anchor_overrides=ga_ov,
            soldier_overrides=sol_ov,
            site_anchor_points=sap_list,
        )


@dataclass
class StretchPoleLoadCheck:
    """Computed axial load, Euler buckling, 360° overflow wrap, cap friction slip & wind-gust unload check."""

    pole_id: str
    role: str
    height_m: float
    axial_load_kn: float
    euler_buckling_kn: float
    buckling_fos: float
    ok: bool  # Structural Euler buckling safety (FoS >= 2.0)
    modular_sections: List[float] = field(default_factory=list)
    # Realistic stretch-tent frictional pole stability & field spacing fields
    nearest_pole_dist_m: float = 99.0
    nearest_edge_dist_m: float = 5.0
    max_recommended_height_m: float = 3.5
    min_overflow_deg: float = 18.0
    lateral_force_kn: float = 0.0
    slip_ratio: float = 0.0
    predicted_lean_deg: float = 0.0
    slip_vec_xy_m: Tuple[float, float] = (0.0, 0.0)
    wind_gust_load_kn: float = 1.5
    stability_status: str = "LOCKED"  # "LOCKED", "MARGINAL", "SLIP RISK", "UNLOAD RISK"
    stability_ok: bool = True
    warning: str = ""
    terrain_base_z_m: float = 0.0


@dataclass
class StretchAnchorLoadCheck:
    """Computed guy-rope tension, V-bridle window geometry & peg pull-out check at one perimeter ground anchor."""

    anchor_id: str
    top_xyz_m: Tuple[float, float, float]
    ground_xyz_m: Tuple[float, float, float]
    guy_tension_kn: float
    pullout_kgf: float
    recommend_two_peg_plate: bool
    side: str = ""
    anchor_kind: str = "side_guy"  # "side_guy", "corner_45", "corner_ortho_x", "corner_ortho_y", "ground_tie", "coupled_seam", "storm_belt"
    o_ring_xyz_m: Optional[Tuple[float, float, float]] = None
    bridle_left_xyz_m: Optional[Tuple[float, float, float]] = None
    bridle_right_xyz_m: Optional[Tuple[float, float, float]] = None
    pole_id: str = ""
    erection_order: int = 0
    station_id: str = ""
    override_key: str = ""
    pegs_used: int = 2


@dataclass
class StretchFormFindingResult:
    """Outputs of the Semi-Elastic Knitted Stretch Tent Form-Finder, Pole Slip, Wind Gust & Ponding Engine."""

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
    fabric_weight_g_m2: float = 720.0
    fabric_weight_kn: float = 0.0
    border_eave_droop_mm: float = 0.0
    border_droop_no_bridle_mm: float = 0.0
    v_bridle_rope_stretch_mm: float = 0.0
    border_inset_arch_rise_mm: float = 0.0
    border_inset_depth_mm: float = 0.0
    border_rope_tension_kn: float = 0.0
    border_rope_length_m: float = 0.0
    modular_pole_pack: Dict[str, int] = field(default_factory=dict)
    diagnostics: str = ""
    # Knitted lock-up, frictional pole stability, wind gust & coupled rain ponding results
    tri_knit_zones: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int32))
    knit_zone_summary: Dict[str, float] = field(default_factory=dict)
    pole_stability: Dict[str, PoleStabilityAnalysis] = field(default_factory=dict)
    wind_gust: Optional[StretchWindGustResult] = None
    ponding: Optional[StretchPondingResult] = None
    obstacle_warnings: List[str] = field(default_factory=list)
    any_pole_slip_risk: bool = False
    rigging_stage: int = 3
    perimeter_patches: List[StretchPerimeterPatch] = field(default_factory=list)
    soldier_poles: List[StretchPoleSpec] = field(default_factory=list)
    storm_belts: List[StretchStormBeltSpec] = field(default_factory=list)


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


def generate_center_pole_grid(
    width_m: float,
    length_m: float,
    cols: int = 3,
    rows: int = 2,
    pattern: str = "grid",  # "grid", "ridge_plus_queens", "staggered"
    king_height_m: float = 5.0,
    queen_height_m: float = 3.8,
    border_margin_m: Optional[float] = None,
    all_role: str = "king",
) -> List[StretchPoleSpec]:
    """Generate an arbitrary multi-pole internal push-up layout (1 to 50+ center poles) inside any tent footprint."""
    w = max(4.5, float(width_m))
    l = max(4.5, float(length_m))
    nc = max(1, int(cols))
    nr = max(1, int(rows))
    margin_x = float(border_margin_m) if border_margin_m is not None else min(max(2.2, 0.20 * w), 5.5)
    margin_y = float(border_margin_m) if border_margin_m is not None else min(max(2.2, 0.20 * l), 5.5)
    half_x = max(0.5, 0.5 * w - margin_x)
    half_y = max(0.5, 0.5 * l - margin_y)

    xs = [0.0] if nc == 1 else list(np.linspace(-half_x, half_x, nc))
    ys = [0.0] if nr == 1 else list(np.linspace(-half_y, half_y, nr))

    poles: List[StretchPoleSpec] = []
    k_idx = 0
    q_idx = 0

    if pattern == "ridge_plus_queens":
        # Central ridge of King poles along y=0 + flanking Queen rows above & below!
        for x in xs:
            k_idx += 1
            poles.append(
                StretchPoleSpec(
                    f"K{k_idx}",
                    "king",
                    round(float(x), 2),
                    0.0,
                    float(king_height_m),
                    "alu_mushroom_250",
                    "universal_slider",
                )
            )
        n_q_rows = max(1, nr // 2)
        if n_q_rows == 1:
            q_ys = [max(2.5, half_y)]
        else:
            q_ys = list(np.linspace(max(2.5, half_y / float(n_q_rows)), half_y, n_q_rows))
        for qy in q_ys:
            for sgn in (-1.0, 1.0):
                for x in xs:
                    q_idx += 1
                    poles.append(
                        StretchPoleSpec(
                            f"Q{q_idx}",
                            "queen",
                            round(float(x), 2),
                            round(float(sgn * qy), 2),
                            float(queen_height_m),
                            "rubber_dome_150",
                            "rubber_foot",
                        )
                    )
        return poles

    for r_i, y in enumerate(ys):
        row_xs = xs
        if pattern == "staggered" and (r_i % 2 == 1) and nc >= 2:
            step = (2.0 * half_x) / float(nc - 1)
            row_xs = [float(x) + 0.5 * step for x in xs[:-1]]
        for c_i, x in enumerate(row_xs):
            is_inner = (0 < r_i < nr - 1) and (0 < c_i < len(row_xs) - 1)
            if all_role == "queen":
                role = "queen"
            elif all_role == "king" or nr <= 2 or nc <= 2:
                role = "king"
            else:
                role = "king" if is_inner else "queen"
            if role == "king":
                k_idx += 1
                poles.append(
                    StretchPoleSpec(
                        f"K{k_idx}",
                        "king",
                        round(float(x), 2),
                        round(float(y), 2),
                        float(king_height_m),
                        "alu_mushroom_250",
                        "universal_slider",
                    )
                )
            else:
                q_idx += 1
                poles.append(
                    StretchPoleSpec(
                        f"Q{q_idx}",
                        "queen",
                        round(float(x), 2),
                        round(float(y), 2),
                        float(queen_height_m),
                        "rubber_dome_150",
                        "rubber_foot",
                    )
                )
    return poles


def create_stretch_preset_config(
    preset_id: str = "modular_medium_10_5x15",
    rigging_style: Optional[str] = None,
    pole_system: Optional[str] = None,
    anchor_system: Optional[str] = None,
    fabric_id: Optional[str] = None,
    fabric_color: Optional[str] = None,
    apply_preset_defaults: bool = False,
) -> StretchTentConfig:
    """Create a StretchTentConfig honoring real-world rigging spacing (>= 5.0 m) & signature preset hardware."""
    spec = STRETCH_PRESETS.get(preset_id, STRETCH_PRESETS["modular_medium_10_5x15"])
    eff_style = (
        str(spec.get("default_rigging_style", "corners_down"))
        if (rigging_style is None or apply_preset_defaults)
        else str(rigging_style)
    )
    eff_pole_sys = (
        str(spec.get("default_pole_system", pole_system or "alu_6005_t6"))
        if (pole_system is None or apply_preset_defaults)
        else str(pole_system)
    )
    eff_anchor_sys = (
        str(spec.get("default_anchor_system", anchor_system or "rebar_pegs_y25"))
        if (anchor_system is None or apply_preset_defaults)
        else str(anchor_system)
    )
    eff_fabric_id = (
        str(spec.get("default_fabric_id", fabric_id or "stretch_v3_720"))
        if (fabric_id is None or apply_preset_defaults)
        else str(fabric_id)
    )
    eff_fabric_color = (
        str(spec.get("default_fabric_color", fabric_color or "chino_sand"))
        if (fabric_color is None or apply_preset_defaults)
        else str(fabric_color)
    )
    _, smodes = STRETCH_RIGGING_STYLES.get(eff_style, STRETCH_RIGGING_STYLES["corners_down"])
    w = float(spec["width_m"])
    l = float(spec["length_m"])
    eave_h = float(spec["eave_h_m"])
    king_h = float(spec["king_h_m"])
    queen_h = float(spec["queen_h_m"])
    shape = str(spec["shape"])

    poles: List[StretchPoleSpec] = []

    if shape == "octa":
        # Octa 286 / Octa-380 Pavilion: 1 tall central King + 4 surrounding Queens at r >= 5.2 m
        poles.append(
            StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider")
        )
        r_q = max(5.2, 0.275 * w)
        for k in range(4):
            ang = math.radians(45.0 + 90.0 * k)
            poles.append(
                StretchPoleSpec(
                    f"Q{k+1}",
                    "queen",
                    round(r_q * math.cos(ang), 2),
                    round(r_q * math.sin(ang), 2),
                    queen_h,
                    "rubber_dome_150",
                    "rubber_foot",
                )
            )
    elif shape == "f_series" and preset_id in ("f_600", "f_1000"):
        if preset_id == "f_1000" or w >= 32.0:
            # Freeform F-1000: 6 ridge Kings + 10 flanking Queens (16 internal poles!)
            for idx_k, kx in enumerate(np.linspace(-12.5, 12.5, 6), start=1):
                poles.append(
                    StretchPoleSpec(f"K{idx_k}", "king", round(float(kx), 2), 0.0, king_h, "alu_mushroom_250", "universal_slider")
                )
            q_i = 0
            for sy in (-6.8, 6.8):
                for qx in np.linspace(-10.5, 10.5, 5):
                    q_i += 1
                    poles.append(
                        StretchPoleSpec(f"Q{q_i}", "queen", round(float(qx), 2), sy, queen_h, "rubber_dome_150", "rubber_foot")
                    )
        else:
            # Freeform F-600 (Sketchfab model): 4 central ridge Kings + 8 flanking Queens (12 internal poles!)
            for idx_k, kx in enumerate(np.linspace(-7.5, 7.5, 4), start=1):
                poles.append(
                    StretchPoleSpec(f"K{idx_k}", "king", round(float(kx), 2), 0.0, king_h, "alu_mushroom_250", "universal_slider")
                )
            q_i = 0
            for sy in (-5.8, 5.8):
                for qx in np.linspace(-7.5, 7.5, 4):
                    q_i += 1
                    poles.append(
                        StretchPoleSpec(f"Q{q_i}", "queen", round(float(qx), 2), sy, queen_h, "rubber_dome_150", "rubber_foot")
                    )
    elif shape == "manta":
        # 11 x 13 m Manta: 1 sculptural central King (>= 5.0 m from borders)
        poles.append(
            StretchPoleSpec("K1", "king", 0.0, 0.25, king_h, "alu_mushroom_250", "universal_slider")
        )
    elif shape == "joined_twin":
        if w >= 26.0:
            # 12 x 30 m coupled twin marquee: 4 centerline King poles along y=0 at ~5.8 m intervals
            kx_coords = (-0.29 * w, -0.097 * w, 0.097 * w, 0.29 * w)
            kh_vals = (min(king_h, 4.5), king_h, king_h, min(king_h, 4.5))
            for k_idx, (kx_v, kh_v) in enumerate(zip(kx_coords, kh_vals), start=1):
                poles.append(
                    StretchPoleSpec(f"K{k_idx}", "king", round(kx_v, 2), 0.0, kh_v, "alu_mushroom_250", "universal_slider")
                )
        else:
            # Two 10.5 x 15 m tents joined along X=0 valley: 2 Kings per unit, >= 5.0 m apart & >= 5.0 m from borders!
            for side_idx, sx in enumerate((-0.25 * w, 0.25 * w), start=1):
                poles.append(
                    StretchPoleSpec(f"K{side_idx}A", "king", sx, -2.6, king_h, "alu_mushroom_250", "universal_slider")
                )
                poles.append(
                    StretchPoleSpec(f"K{side_idx}B", "king", sx, 2.6, king_h, "alu_mushroom_250", "universal_slider")
                )
    elif preset_id == "zizkov_27x30_8_custom":
        # Exact 8× FB110590 250 mm Alu Domes inside 27×30.8 m Žižkov trapezoid (>= 5.5 m border clearance)
        k_pts_z8 = [
            (-7.5, -5.5, queen_h), (0.0, -5.5, king_h), (7.5, -5.5, queen_h),
            (-6.5, 0.5, king_h), (6.5, 0.5, king_h),
            (-7.5, 5.2, queen_h), (0.0, 7.0, king_h), (7.5, 9.0, queen_h),
        ]
        for z_i, (zx, zy, zh) in enumerate(k_pts_z8, start=1):
            poles.append(
                StretchPoleSpec(f"K{z_i}", "king", zx, zy, zh, "alu_mushroom_250", "universal_slider")
            )
    elif preset_id == "zizkov_37x30_8_5pt_custom":
        # 5-pt Žižkov pentagon: 4 ridge Kings + 6 flanking Queens cleanly inside pentagon boundary
        k_pts_z5 = [(-9.5, -4.0), (-2.5, -1.5), (4.5, 1.0), (11.5, 2.0)]
        q_pts_z5 = [(-11.0, 3.8), (-4.0, 6.2), (4.0, 8.2), (12.0, 9.8), (12.0, -5.8), (-4.5, -6.5)]
        for k_i, (kx, ky) in enumerate(k_pts_z5, start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, ky, king_h, "alu_mushroom_250", "universal_slider"))
        for q_i, (qx, qy) in enumerate(q_pts_z5, start=1):
            poles.append(StretchPoleSpec(f"Q{q_i}", "queen", qx, qy, queen_h, "rubber_dome_150", "rubber_foot"))
    elif preset_id == "custom_10x36_tribune":
        # 6-peak grandstand canopy along 36 m width
        for k_i, kx in enumerate(np.linspace(-13.5, 13.5, 6), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", round(float(kx), 2), 0.0, king_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "custom_9_2x3_3_keder_wall":
        for k_i, kx in enumerate((-2.2, 2.2), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, 0.0, king_h, "rubber_cap_76", "rubber_foot"))
    elif preset_id == "f200_series175":
        # Freeform F-200 Series 175: 3 centerline Kings at exact 5296 mm pitch
        for k_i, kx in enumerate((-5.296, 0.0, 5.296), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", round(kx, 3), 0.0, king_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "f450_open3sides":
        # Freeform F-450 V1.pdf: 5.5m center + 2x5.0m ridge Kings + 8x4.0m flanking Queens (11 internal poles)
        poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
        poles.append(StretchPoleSpec("K2", "king", -6.0, 0.0, 5.0, "alu_mushroom_250", "universal_slider"))
        poles.append(StretchPoleSpec("K3", "king", 6.0, 0.0, 5.0, "alu_mushroom_250", "universal_slider"))
        q_i = 0
        for qy in (-4.8, 4.8):
            for qx in (-7.2, -2.4, 2.4, 7.2):
                q_i += 1
                poles.append(StretchPoleSpec(f"Q{q_i}", "queen", qx, qy, queen_h, "rubber_dome_150", "rubber_foot"))
    elif preset_id == "f1000_open":
        # Freeform F-1000 Visual.pdf: 7 spine poles (peaking 7.0 m Trussed) + 12 side poles (19 total)
        spine_h = (4.5, 5.5, 6.0, king_h, 6.0, 5.5, 4.5)
        for k_i, (kx, kh) in enumerate(zip(np.linspace(-19.5, 19.5, 7), spine_h), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", round(float(kx), 2), 0.0, kh, "alu_mushroom_250", "universal_slider"))
        q_i = 0
        side_h = (4.5, 5.5, 5.5, 5.5, 5.5, 4.5)
        for qy in (-5.3, 5.3):
            for qx, qh in zip(np.linspace(-16.25, 16.25, 6), side_h):
                q_i += 1
                poles.append(StretchPoleSpec(f"Q{q_i}", "queen", round(float(qx), 2), qy, qh, "rubber_dome_150", "rubber_foot"))
    elif preset_id == "drifter_42":
        poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "rubber_cap_76", "rubber_foot"))
    elif preset_id == "skp_30x16_catenaries":
        for k_i, kx in enumerate((-9.0, -3.0, 3.0, 9.0), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "skp_18_5x13_5_custom":
        for k_i, kx in enumerate((-4.5, 0.0, 4.5), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "custom_12x17_82_insets":
        # QU032758 STR008: 5× 250 mm Alu Domes
        poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
        for k_i, (kx, ky) in enumerate([(-4.2, -2.2), (4.2, -2.2), (-4.2, 2.2), (4.2, 2.2)], start=2):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, ky, queen_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "rhi_sf50_21x10_5":
        for k_i, kx in enumerate((-5.25, 0.0, 5.25), start=1):
            poles.append(StretchPoleSpec(f"K{k_i}", "king", kx, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
    elif preset_id == "zizkov_custom_venue_28x20":
        poles = generate_center_pole_grid(
            w, l, cols=4, rows=2, pattern="ridge_plus_queens", king_height_m=king_h, queen_height_m=queen_h, border_margin_m=4.9
        )
    elif preset_id == "custom_multi_pole":
        poles = generate_center_pole_grid(
            w, l, cols=4, rows=3, pattern="ridge_plus_queens", king_height_m=king_h, queen_height_m=queen_h, border_margin_m=5.4
        )
    else:
        # Rectangular Modular / Classic 15x20 / Large / Grand F-450
        # Enforce real field rule: center poles >= 5.0 m from each other and >= 5.0 m from outer borders!
        if w <= 11.5:
            # 7.5 x 10 m -> 1 central King pole (3.5 m peak)
            poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
        elif w <= 17.5:
            # 10.5 x 15 m / 12 x 15 m -> 2 center Kings spaced 5.0 m apart (matches Freeform 10.15x15 & 12x15 manuals!)
            dx_k = max(2.55, 0.17 * w)
            poles.append(StretchPoleSpec("K1", "king", -dx_k, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
            poles.append(StretchPoleSpec("K2", "king", dx_k, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
        elif l < 18.0:
            # 15 x 20 m or 15 x 21 m -> Official Freeform 5-pole Quincunx (2-1-2) from Freeform 15x20 rigging manual!
            # 1 central tall King at (0, 0) + 4 quadrant flanking poles at (±dx_q, ±dy_q) — all >= 5.0 m apart & >= 5.0 m from edges!
            dx_q = round(max(4.85, 0.5 * w - 5.15), 2)
            dy_q = round(max(2.50, 0.5 * l - 5.00), 2)
            poles.append(StretchPoleSpec("K1", "king", 0.0, 0.0, king_h, "alu_mushroom_250", "universal_slider"))
            for q_idx, (qx, qy) in enumerate(
                [(-dx_q, -dy_q), (dx_q, -dy_q), (-dx_q, dy_q), (dx_q, dy_q)],
                start=1,
            ):
                poles.append(
                    StretchPoleSpec(f"Q{q_idx}", "queen", qx, qy, queen_h, "rubber_dome_150", "rubber_foot")
                )
        else:
            # 20 x 22.5 m Grand F-450 -> Official Freeform 9-pole layout (3 ridge Kings + 6 flanking Queens, all >= 5.0 m!)
            dx_k = round(max(5.5, 0.5 * w - 5.65), 2)
            dy_q = round(max(5.1, 0.5 * l - 4.9), 2)
            for k_idx, kx in enumerate((-dx_k, 0.0, dx_k), start=1):
                kh_i = king_h if abs(kx) < 0.1 else round(min(4.5, max(queen_h + 0.35, king_h - 0.6)), 2)
                poles.append(
                    StretchPoleSpec(f"K{k_idx}", "king", kx, 0.0, kh_i, "alu_mushroom_250", "universal_slider")
                )
            q_i = 0
            for qy in (-dy_q, dy_q):
                for qx in (-dx_k, 0.0, dx_k):
                    q_i += 1
                    poles.append(
                        StretchPoleSpec(f"Q{q_i}", "queen", qx, qy, queen_h, "rubber_dome_150", "rubber_foot")
                    )

    use_swivel = (eff_pole_sys == "square_pine") or (shape == "f_series") or (preset_id == "octa_380")
    default_sock = "black" if (shape == "f_series" and eff_pole_sys == "alu_6005_t6") else "none"
    sock_col = str(spec.get("pole_sock_color", default_sock))
    has_catenary = bool(spec["catenary_rope"])
    default_v_bridle = False if has_catenary else bool(spec.get("use_window_v_bridles", True))
    default_storm = bool(spec.get("include_storm_belts", shape == "joined_twin"))
    perim_ov = {
        str(k): {str(pk): float(pv) for pk, pv in v.items()}
        for k, v in (spec.get("default_perimeter_overrides") or {}).items()
    }
    ga_ov = {
        str(k): [float(v[0]), float(v[1])]
        for k, v in (spec.get("default_ground_anchor_overrides") or {}).items()
        if len(v) >= 2
    }
    sap_list = [
        {"id": str(pt["id"]), "x_m": float(pt["x_m"]), "y_m": float(pt["y_m"])}
        for pt in (spec.get("default_site_anchor_points") or [])
    ]
    terrain_cfg = SiteTerrainConfig.from_dict(spec.get("default_terrain"))
    obs_list = [SiteObstacleSpec.from_dict(ob) for ob in (spec.get("default_obstacles") or [])]

    return StretchTentConfig(
        preset_id=preset_id,
        shape=shape,
        width_m=w,
        length_m=l,
        eave_height_m=eave_h,
        rigging_style=eff_style,
        side_modes=dict(smodes),
        fabric_id=eff_fabric_id,
        fabric_color=eff_fabric_color,
        pole_system=eff_pole_sys,
        anchor_system=eff_anchor_sys,
        lug_spacing_m=float(spec["lug_spacing_m"]),
        catenary_boundary_rope=has_catenary,
        joined_units=int(spec["joined_units"]),
        include_storm_belts=default_storm,
        pre_stretch_pct=9.0 if shape == "f_series" else 11.0,
        guy_offset_m=3.0,
        poles=poles,
        terrain=terrain_cfg,
        obstacles=obs_list,
        pole_sock_color=sock_col,
        use_v_peg_straps=True,
        use_window_v_bridles=default_v_bridle,
        use_outer_swivel_bases=use_swivel,
        include_peg_and_ratchet_covers=True,
        include_groundsheet_deck=str(spec.get("default_floor_deck", "none")),
        show_scale_figure=True,
        sidewall_style=str(spec.get("default_sidewall_style", "clear_pvc")),
        fabric_weight_g_m2=float(spec.get("fabric_weight_g_m2", 0.0)),
        border_inset_pct=float(spec.get("border_inset_pct", 7.5)),
        border_rope_tension_kn=float(spec.get("border_rope_tension_kn", 2.4)),
        outer_pole_spacing_m=float(spec.get("outer_pole_spacing_m", 0.0)),
        perimeter_overrides=perim_ov,
        ground_anchor_overrides=ga_ov,
        site_anchor_points=sap_list,
        custom_polygon_pts_m=[tuple(float(c) for c in pt[:2]) for pt in (spec.get("custom_polygon_pts_m") or [])],
        fabric_grade=str(spec.get("fabric_grade", "v3_720")),
        lug_color=str(spec.get("lug_color", "black")),
        pole_top_type=str(spec.get("pole_top_type", "auto")),
        storm_belt_count=int(spec.get("storm_belt_count", 0)),
        keder_edges=list(spec.get("keder_edges") or []),
        coupled_tents=list(spec.get("coupled_tents") or []),
    )


# ---------------------------------------------------------------------------
# Flat Reference Sheet, Side-Patch Outer Poles, Soldier Poles & Guy Geometry
# ---------------------------------------------------------------------------

def _edge_outward_normal_xy(
    side_name: str,
    node_idx: int,
    ref_xy: np.ndarray,
    boundary_loop: List[int],
    shape: str,
) -> Tuple[float, float]:
    """Compute exact perpendicular outward unit normal in XY for an edge or corner station."""
    if shape in ("rect", "joined_twin"):
        # If boundary edge is diagonal (e.g. Žižkov trapezoid), fall through to tangent-derived normal!
        is_slanted_edge = False
        try:
            pos = boundary_loop.index(node_idx)
            n_b = len(boundary_loop)
            p_prev = ref_xy[boundary_loop[(pos - 1) % n_b]]
            p_next = ref_xy[boundary_loop[(pos + 1) % n_b]]
            if "_" not in side_name and abs(float(p_next[0] - p_prev[0])) > 0.05 and abs(float(p_next[1] - p_prev[1])) > 0.05:
                is_slanted_edge = True
        except ValueError:
            pass
        if not is_slanted_edge:
            inv_sqrt2 = 1.0 / math.sqrt(2.0)
            fixed_normals: Dict[str, Tuple[float, float]] = {
                "south": (0.0, -1.0),
                "north": (0.0, 1.0),
                "east": (1.0, 0.0),
                "west": (-1.0, 0.0),
                "south_west": (-inv_sqrt2, -inv_sqrt2),
                "south_east": (inv_sqrt2, -inv_sqrt2),
                "north_east": (inv_sqrt2, inv_sqrt2),
                "north_west": (-inv_sqrt2, inv_sqrt2),
            }
            if side_name in fixed_normals:
                return fixed_normals[side_name]

    # Tangent-derived outward normal along CCW boundary loop (handles sculpted manta & octa arches!)
    try:
        pos = boundary_loop.index(node_idx)
        n_b = len(boundary_loop)
        p_prev = ref_xy[boundary_loop[(pos - 1) % n_b]]
        p_next = ref_xy[boundary_loop[(pos + 1) % n_b]]
        tx = float(p_next[0] - p_prev[0])
        ty = float(p_next[1] - p_prev[1])
        mag = math.hypot(tx, ty)
        if mag > 1.0e-6:
            return (ty / mag, -tx / mag)
    except ValueError:
        pass

    px, py = float(ref_xy[node_idx, 0]), float(ref_xy[node_idx, 1])
    mag = math.hypot(px, py)
    return (px / mag, py / mag) if mag > 1.0e-6 else (1.0, 0.0)


def _generate_closed_side_soldier_poles(
    config: StretchTentConfig,
) -> List[StretchPoleSpec]:
    """Place Ø50×1.6 mm Side Wall Soldier Poles 1.5 m inside every closed ('down') edge."""
    if config.shape == "octa":
        return []
    w = float(config.width_m)
    l = float(config.length_m)
    if min(w, l) < 7.0:
        return []

    h_sol = round(min(2.4, max(1.95, float(config.eave_height_m) - 0.35)), 2)
    inset_m = 1.50
    end_clr = 2.00
    internal_xy = [(float(p.x_m), float(p.y_m)) for p in config.poles if p.role in ("king", "queen")]

    candidates: List[Tuple[str, float, float, Tuple[float, float]]] = []
    # North (+Y), South (-Y), East (+X), West (-X)
    for sname in ("north", "south", "east", "west"):
        if config.side_modes.get(sname, "up") != "down":
            continue
        horiz = sname in ("north", "south")
        span = w if horiz else l
        usable = span - 2.0 * end_clr
        if usable < 2.0:
            stations = [0.0]
        else:
            n_st = max(2, int(round(usable / 3.0)) + 1)
            stations = list(np.linspace(-0.5 * usable, 0.5 * usable, n_st))
        for st in stations:
            if sname == "north":
                px, py, nrm = float(st), 0.5 * l - inset_m, (0.0, 1.0)
            elif sname == "south":
                px, py, nrm = float(st), -0.5 * l + inset_m, (0.0, -1.0)
            elif sname == "east":
                px, py, nrm = 0.5 * w - inset_m, float(st), (1.0, 0.0)
            else:
                px, py, nrm = -0.5 * w + inset_m, float(st), (-1.0, 0.0)
            # Ensure soldier pole stays clear of main internal King/Queen push-up poles
            if any(math.hypot(px - kx, py - ky) < 1.80 for kx, ky in internal_xy):
                continue
            candidates.append((sname, px, py, nrm))

    soldiers: List[StretchPoleSpec] = []
    so_map = config.soldier_overrides or {}
    for sname, px, py, nrm in candidates:
        if any(math.hypot(px - sp.x_m, py - sp.y_m) < 1.85 for sp in soldiers):
            continue
        idx = len(soldiers) + 1
        pid = f"SW{idx}"
        ov = so_map.get(pid, {})
        eff_px = max(-0.46 * w, min(0.46 * w, float(ov.get("x_m", px))))
        eff_py = max(-0.46 * l, min(0.46 * l, float(ov.get("y_m", py))))
        eff_h = max(0.8, min(5.5, float(ov.get("height_m", h_sol))))
        soldiers.append(
            StretchPoleSpec(
                pole_id=pid,
                role="soldier",
                x_m=round(eff_px, 2),
                y_m=round(eff_py, 2),
                height_m=round(eff_h, 2),
                top_cap="rubber_dome_50",
                base_type="rubber_foot",
                tilt_out_deg=0.0,
                edge_side=sname,
                normal_xy=nrm,
                erection_order=0,
                station_id=pid,
            )
        )
    return soldiers


def _build_stretch_grid_axes(
    config: StretchTentConfig,
    nx: int = 24,
    ny: int = 18,
) -> Tuple[np.ndarray, np.ndarray, List[int], List[int]]:
    """Build symmetric 1D grid axes (xs, ys) and outer-pole station indices (ix_stations, iy_stations).

    Guarantees:
      - Outer poles sit on exact 500 mm (0.50 m) rim patch multiples from the corners.
      - Outer-pole bay spacing respects Freeform's 3.5–6.0 m range (or explicit config.outer_pole_spacing_m).
      - Every interior outer pole station has exact ±500 mm (±0.50 m) flanking grid vertices immediately
        adjacent to it so the 3-leg Window V-Bridle clips onto the very next 500 mm patch!
    """
    if config.shape == "octa":
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64), [], []

    w = float(config.width_m)
    l = float(config.length_m)
    shape = str(config.shape)
    patch_step = max(0.35, min(0.75, float(getattr(config, "lug_spacing_m", 0.5) or 0.5)))
    if patch_step > 1.0:
        patch_step = 0.5
    explicit_bay = float(getattr(config, "outer_pole_spacing_m", 0.0) or 0.0)
    use_explicit = explicit_bay > 0.1
    bay_target = (
        max(3.5, min(6.0, explicit_bay))
        if use_explicit
        else (7.5 if shape == "f_series" else 5.25)
    )
    mid_step_target = (
        1.05
        if (w > 22.0 or l > 18.0 or shape == "f_series")
        else max(0.45, min(0.85, min(w, l) / 17.0))
    )

    def _build_axis(span_m: float, force_even: bool) -> Tuple[np.ndarray, List[int]]:
        if shape == "f_series" and not use_explicit:
            n_seg = max(2, int(round(span_m / bay_target)))
        elif use_explicit:
            n_seg = max(2, int(round(span_m / bay_target)))
            if span_m >= 7.0:
                while (span_m / float(n_seg)) > 6.05:
                    n_seg += 1
                while n_seg > 2 and (span_m / float(n_seg)) < 3.45:
                    n_seg -= 1
        else:
            n_seg = max(2, int(math.ceil(span_m / bay_target)))
        if force_even and (n_seg % 2 != 0):
            n_seg += 1

        # Compute symmetric outer-pole station coordinates quantized to 500 mm patches from the corner!
        half_s = 0.5 * span_m
        s_coords = [-half_s] + [0.0] * (n_seg - 1) + [half_s]
        for k in range(1, (n_seg // 2) + 1):
            if n_seg % 2 == 0 and k == n_seg // 2:
                s_coords[k] = 0.0
            else:
                raw_d = k * (span_m / float(n_seg))
                q_d = round(raw_d / patch_step) * patch_step
                # Keep interior station cleanly inside [1.5 m .. half_s - 1.5 m]
                q_d = max(1.5, min(half_s - 0.5 if n_seg > 2 else half_s, q_d))
                c_left = round(-half_s + q_d, 4)
                s_coords[k] = c_left
                s_coords[n_seg - k] = round(-c_left, 4)
        # Ensure strictly increasing stations
        for k in range(1, n_seg):
            if s_coords[k] <= s_coords[k - 1] + 1.2:
                s_coords[k] = round(-half_s + k * (span_m / float(n_seg)), 4)

        coords: List[float] = [s_coords[0]]
        st_indices: List[int] = [0]
        for b_i in range(n_seg):
            a = s_coords[b_i]
            b = s_coords[b_i + 1]
            L_bay = b - a
            add_left_flank = (b_i > 0) and (L_bay >= 1.5)
            add_right_flank = (b_i < n_seg - 1) and (L_bay >= 1.5)
            if add_left_flank and add_right_flank and L_bay < 2.0 * patch_step + 0.35:
                add_left_flank = False
                add_right_flank = False

            inner_a = (a + patch_step) if add_left_flank else a
            inner_b = (b - patch_step) if add_right_flank else b
            if add_left_flank:
                coords.append(round(inner_a, 4))

            rem = inner_b - inner_a
            n_mid = max(1, int(round(rem / mid_step_target)))
            if n_mid > 1:
                for m_i in range(1, n_mid):
                    coords.append(round(inner_a + (m_i * rem) / float(n_mid), 4))

            if add_right_flank:
                coords.append(round(inner_b, 4))

            coords.append(b)
            st_indices.append(len(coords) - 1)

        return np.asarray(coords, dtype=np.float64), st_indices

    xs, ix_st = _build_axis(w, force_even=(shape in ("f_series", "joined_twin")))
    ys, iy_st = _build_axis(l, force_even=(shape == "f_series"))
    return xs, ys, ix_st, iy_st


def _stretch_grid_dims(config: StretchTentConfig, nx: int = 24, ny: int = 18) -> Tuple[int, int]:
    """Return exact topological (nx, ny) grid dimensions matching _build_stretch_grid_axes."""
    poly_pts = getattr(config, "custom_polygon_pts_m", []) or []
    if config.shape in ("octa", "polygon") or len(poly_pts) >= 5:
        return (0, 0)
    xs, ys, _, _ = _build_stretch_grid_axes(config, nx=nx, ny=ny)
    return (len(xs) - 1, len(ys) - 1)


def _find_free_boundary_node_for_u(
    perim_u: float,
    boundary_loop: List[int],
    occupied_set: set,
    exclude_set: set,
) -> Optional[int]:
    """Map normalized perimeter position perim_u in [0, 1) to nearest unoccupied boundary_loop node."""
    n_b = len(boundary_loop)
    if n_b == 0:
        return None
    target_pos = int(round((float(perim_u) % 1.0) * n_b)) % n_b
    for step in range(n_b):
        for cand_pos in ((target_pos,) if step == 0 else ((target_pos + step) % n_b, (target_pos - step) % n_b)):
            nid_c = boundary_loop[cand_pos]
            if nid_c not in occupied_set and nid_c not in exclude_set:
                return nid_c
    return boundary_loop[target_pos]


def _build_flat_stretch_sheet(
    config: StretchTentConfig,
    nx: int = 24,
    ny: int = 18,
) -> Tuple[
    np.ndarray,
    np.ndarray,
    List[int],
    List[int],
    List[StretchPoleSpec],
    List[Tuple[int, str, float, bool]],
    List[Tuple[int, float]],
    List[StretchPoleSpec],
    Dict[int, str],
]:
    """Build flat unstressed sheet mesh (X0, triangles), boundary loop, perimeter side poles,
    boundary anchor stations, extra transition fixed pins, inset Soldier Poles, and node->station_id map.
    """
    w = float(config.width_m)
    l = float(config.length_m)
    eave_h = float(config.eave_height_m)
    shape = config.shape
    perim_ov = config.perimeter_overrides or {}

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
                scallop = 1.0 + 0.085 * math.cos(float(n_sectors) * ang) * (frac**1.4)
                r = r_outer * frac * scallop
                pts.append([r * math.cos(ang), r * math.sin(ang)])
        ref_xy = np.asarray(pts, dtype=np.float64)

        tris: List[List[int]] = []
        for k in range(n_circ):
            n1 = 1 + k
            n2 = 1 + ((k + 1) % n_circ)
            tris.append([0, n1, n2])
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
        boundary_anchors: List[Tuple[int, str, float, bool]] = []
        station_id_map: Dict[int, str] = {}
        all_up = config.rigging_style in ("flying_canopy", "enclosed_sidewalls")
        use_swivel_base = bool(config.use_outer_swivel_bases or config.preset_id == "octa_380")
        corner_nodes_octa = {outer_base + s * sub_per_sec for s in range(n_sectors)}
        occupied_octa = set(corner_nodes_octa)
        for s in range(n_sectors):
            idx_corner = outer_base + s * sub_per_sec
            st_c = f"sec{s+1}_corner"
            ov_c = perim_ov.get(st_c, {})
            z_corner_def = eave_h * 0.78 if all_up else 0.40
            z_corner = max(0.12, min(6.5, float(ov_c["height_m"]))) if "height_m" in ov_c else z_corner_def
            tilt_c = float(ov_c.get("tilt_out_deg", 11.0))

            idx_arch = outer_base + s * sub_per_sec + sub_per_sec // 2
            st_a = f"sec{s+1}_arch"
            ov_a = perim_ov.get(st_a, {})
            if "perim_u" in ov_a:
                idx_cand = _find_free_boundary_node_for_u(
                    float(ov_a["perim_u"]), boundary_loop, occupied_octa, corner_nodes_octa
                )
                if idx_cand is not None:
                    idx_arch = idx_cand
            occupied_octa.add(idx_arch)
            z_arch = max(0.12, min(6.5, float(ov_a["height_m"]))) if "height_m" in ov_a else eave_h
            tilt_a = float(ov_a.get("tilt_out_deg", 11.0))

            boundary_anchors.append((idx_corner, st_c, z_corner, True))
            station_id_map[idx_corner] = st_c
            boundary_anchors.append((idx_arch, st_a, z_arch, False))
            station_id_map[idx_arch] = st_a

            if z_arch > 0.65:
                px, py = ref_xy[idx_arch]
                nrm_a = _edge_outward_normal_xy(st_a, idx_arch, ref_xy, boundary_loop, shape)
                side_poles.append(
                    StretchPoleSpec(
                        f"S{s+1}",
                        "side",
                        float(px),
                        float(py),
                        z_arch,
                        "pvc_cap_apex_pin",
                        "swivel_cup" if use_swivel_base else "rubber_foot",
                        tilt_out_deg=tilt_a,
                        edge_side=st_a,
                        normal_xy=nrm_a,
                        erection_order=s + 1,
                        station_id=st_a,
                    )
                )
            if z_corner > 0.65:
                cx_p, cy_p = ref_xy[idx_corner]
                nrm_c = _edge_outward_normal_xy(st_c, idx_corner, ref_xy, boundary_loop, shape)
                side_poles.append(
                    StretchPoleSpec(
                        f"SC{s+1}",
                        "side",
                        float(cx_p),
                        float(cy_p),
                        z_corner,
                        "pvc_cap_apex_pin",
                        "swivel_cup" if use_swivel_base else "rubber_foot",
                        tilt_out_deg=tilt_c,
                        edge_side=st_c,
                        normal_xy=nrm_c,
                        erection_order=n_sectors + s + 1,
                        station_id=st_c,
                    )
                )
        return ref_xy, triangles, boundary_loop, [], side_poles, boundary_anchors, [], [], station_id_map

    poly_pts = [tuple(float(v) for v in pt[:2]) for pt in (getattr(config, "custom_polygon_pts_m", []) or []) if len(pt) >= 2]
    if shape == "polygon" or len(poly_pts) >= 5:
        if len(poly_pts) < 3:
            poly_pts = [
                (-0.5 * w, -0.45 * l),
                (0.5 * w, -0.45 * l),
                (0.5 * w, 0.5 * l),
                (0.0, 0.5 * l),
                (-0.5 * w, 0.25 * l),
            ]
        n_pts = len(poly_pts)
        # Ensure CCW vertex winding around polygon centroid
        cx_p = sum(p[0] for p in poly_pts) / float(n_pts)
        cy_p = sum(p[1] for p in poly_pts) / float(n_pts)
        signed_a = 0.0
        for kp in range(n_pts):
            ax, ay = poly_pts[kp]
            bx, by = poly_pts[(kp + 1) % n_pts]
            signed_a += ax * by - bx * ay
        if signed_a < 0.0:
            poly_pts = list(reversed(poly_pts))

        sub_per_edge = 4
        n_circ = n_pts * sub_per_edge
        n_rings = 7
        pts_poly: List[List[float]] = [[cx_p, cy_p]]
        for ring in range(1, n_rings + 1):
            frac = ring / float(n_rings)
            for kp in range(n_pts):
                ax, ay = poly_pts[kp]
                bx, by = poly_pts[(kp + 1) % n_pts]
                for s in range(sub_per_edge):
                    t = s / float(sub_per_edge)
                    ex = (1.0 - t) * ax + t * bx
                    ey = (1.0 - t) * ay + t * by
                    pts_poly.append([cx_p + frac * (ex - cx_p), cy_p + frac * (ey - cy_p)])
        ref_xy = np.asarray(pts_poly, dtype=np.float64)

        tris_poly: List[List[int]] = []
        for k in range(n_circ):
            tris_poly.append([0, 1 + k, 1 + ((k + 1) % n_circ)])
        for ring in range(1, n_rings):
            b0 = 1 + (ring - 1) * n_circ
            b1 = 1 + ring * n_circ
            for k in range(n_circ):
                kn = (k + 1) % n_circ
                tris_poly.append([b0 + k, b0 + kn, b1 + kn])
                tris_poly.append([b0 + k, b1 + kn, b1 + k])
        triangles = np.asarray(tris_poly, dtype=np.int32)
        outer_base = 1 + (n_rings - 1) * n_circ
        boundary_loop = [outer_base + k for k in range(n_circ)]

        side_poles = []
        boundary_anchors = []
        station_id_map = {}
        all_up = config.rigging_style in ("flying_canopy", "enclosed_sidewalls")
        use_swivel_base = bool(config.use_outer_swivel_bases or config.pole_system == "square_pine")
        z_c_def = eave_h * 0.88 if all_up else 0.40
        for kp in range(n_pts):
            idx_c = outer_base + kp * sub_per_edge
            st_c = f"poly_c{kp+1}"
            ov_c = perim_ov.get(st_c, {})
            z_c = max(0.12, min(6.5, float(ov_c["height_m"]))) if "height_m" in ov_c else z_c_def
            tilt_c = float(ov_c.get("tilt_out_deg", 11.0))
            boundary_anchors.append((idx_c, f"corner_{kp+1}", z_c, True))
            station_id_map[idx_c] = st_c
            if z_c > 0.65:
                px, py = ref_xy[idx_c]
                nrm_c = _edge_outward_normal_xy(f"corner_{kp+1}", idx_c, ref_xy, boundary_loop, "polygon")
                side_poles.append(
                    StretchPoleSpec(
                        f"C{kp+1}",
                        "side",
                        float(px),
                        float(py),
                        z_c,
                        "pvc_cap_apex_pin",
                        "swivel_cup" if use_swivel_base else "rubber_foot",
                        tilt_out_deg=tilt_c,
                        edge_side=f"edge_{kp+1}",
                        normal_xy=nrm_c,
                        erection_order=n_pts + kp + 1,
                        station_id=st_c,
                    )
                )

            idx_mid = outer_base + kp * sub_per_edge + sub_per_edge // 2
            st_m = f"poly_e{kp+1}"
            ov_m = perim_ov.get(st_m, {})
            z_m = max(0.12, min(6.5, float(ov_m["height_m"]))) if "height_m" in ov_m else eave_h
            tilt_m = float(ov_m.get("tilt_out_deg", 11.0))
            boundary_anchors.append((idx_mid, f"edge_{kp+1}", z_m, False))
            station_id_map[idx_mid] = st_m
            if z_m > 0.65:
                mx, my = ref_xy[idx_mid]
                nrm_m = _edge_outward_normal_xy(f"edge_{kp+1}", idx_mid, ref_xy, boundary_loop, "polygon")
                side_poles.append(
                    StretchPoleSpec(
                        f"S{kp+1}",
                        "side",
                        float(mx),
                        float(my),
                        z_m,
                        "pvc_cap_apex_pin",
                        "swivel_cup" if use_swivel_base else "rubber_foot",
                        tilt_out_deg=tilt_m,
                        edge_side=f"edge_{kp+1}",
                        normal_xy=nrm_m,
                        erection_order=kp + 1,
                        station_id=st_m,
                    )
                )
        return ref_xy, triangles, boundary_loop, [], side_poles, boundary_anchors, [], [], station_id_map

    # Rectangular / Trapezoid / Manta / Joined Twin / F-Series grid mesh with exact 500 mm flanking vertices at every outer pole
    xs, ys, ix_stations, iy_stations = _build_stretch_grid_axes(config, nx=nx, ny=ny)
    nx = len(xs) - 1
    ny = len(ys) - 1
    xs_unif = np.linspace(-0.5 * w, 0.5 * w, nx + 1)
    ys_unif = np.linspace(-0.5 * l, 0.5 * l, ny + 1)
    pts_list: List[List[float]] = []
    half_w = max(0.5 * w, 1.0e-6)
    half_l = max(0.5 * l, 1.0e-6)
    is_quad_poly = len(poly_pts) == 4
    if is_quad_poly:
        p0q, p1q, p2q, p3q = poly_pts[0], poly_pts[1], poly_pts[2], poly_pts[3]
    for iy in range(ny + 1):
        d_edge_y = min(iy, ny - iy)
        wx = 1.0 if d_edge_y == 0 else (0.45 if d_edge_y == 1 else 0.0)
        for ix in range(nx + 1):
            d_edge_x = min(ix, nx - ix)
            wy = 1.0 if d_edge_x == 0 else (0.45 if d_edge_x == 1 else 0.0)
            x0 = wx * float(xs[ix]) + (1.0 - wx) * float(xs_unif[ix])
            y0 = wy * float(ys[iy]) + (1.0 - wy) * float(ys_unif[iy])
            u = x0 / half_w
            v = y0 / half_l
            x = x0
            y = y0
            if is_quad_poly:
                uu = 0.5 * (u + 1.0)
                vv = 0.5 * (v + 1.0)
                x = (1.0 - uu) * (1.0 - vv) * p0q[0] + uu * (1.0 - vv) * p1q[0] + uu * vv * p2q[0] + (1.0 - uu) * vv * p3q[0]
                y = (1.0 - uu) * (1.0 - vv) * p0q[1] + uu * (1.0 - vv) * p1q[1] + uu * vv * p2q[1] + (1.0 - uu) * vv * p3q[1]
            elif shape == "manta":
                wing_scale = 1.0 + 0.14 * math.exp(-((v - 0.15) ** 2) / 0.35) - 0.16 * max(0.0, -v - 0.25)
                x = x * wing_scale
                y = y * (1.0 - 0.09 * (1.0 - u * u) * (v * v))
            elif shape == "f_series":
                # Freeform F-Series organic stadium-rounded festival silhouette on clean NURBS grid
                x = x * (1.0 - 0.055 * (v * v) * (u * u))
                y = y * (1.0 - 0.055 * (u * u) * (v * v))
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
            if (ix + iy) % 2 == 0:
                tris_list.append([a, b, c])
                tris_list.append([a, c, d])
            else:
                tris_list.append([a, b, d])
                tris_list.append([b, c, d])
    triangles = np.asarray(tris_list, dtype=np.int32)

    boundary_loop = []
    boundary_loop.extend(nid(ix, 0) for ix in range(nx))
    boundary_loop.extend(nid(nx, iy) for iy in range(ny))
    boundary_loop.extend(nid(ix, ny) for ix in range(nx, 0, -1))
    boundary_loop.extend(nid(0, iy) for iy in range(ny, 0, -1))

    gutter_nodes: List[int] = []
    mid_x = int(np.argmin(np.abs(xs)))
    if shape == "joined_twin":
        gutter_nodes = [nid(mid_x, iy) for iy in range(ny + 1)]

    side_modes = config.side_modes

    def _corner_z(s1: str, s2: str) -> float:
        m1 = side_modes.get(s1, "up")
        m2 = side_modes.get(s2, "up")
        if "down" in (m1, m2):
            return 0.15
        if "arch" in (m1, m2):
            return 0.45 if shape == "f_series" else 0.30
        return eave_h

    def _edge_interior_z(side_name: str, frac: float, st_ord: int = 1, is_gutter_end: bool = False) -> float:
        if is_gutter_end:
            return max(2.1, eave_h - 0.15)
        mode = side_modes.get(side_name, "up")
        if mode == "down":
            return 0.15
        if shape == "f_series" and mode == "arch":
            # Authentic Freeform F-Series wide sweeping arches alternating with 4-peg Anchor Base Plate touchdowns!
            return (eave_h + 0.15) if (st_ord % 2 == 1) else 0.50
        if mode == "arch":
            arch_bell = math.sin(math.pi * frac) ** 0.75
            return 0.35 + (eave_h + 0.15 - 0.35) * arch_bell
        return eave_h + (0.15 if shape == "f_series" else 0.0)

    def _side_for_loop_pos(pos_b: int) -> str:
        if pos_b < nx:
            return "south"
        if pos_b < nx + ny:
            return "east"
        if pos_b < 2 * nx + ny:
            return "north"
        return "west"

    default_tilt = 9.0 if shape == "f_series" else 11.0
    # nid -> (station_id, side_name, z, is_corner, wants_pole, tilt_out_deg)
    anchor_map: Dict[int, Tuple[str, str, float, bool, bool, float]] = {}
    extra_pin_map: Dict[int, float] = {}

    corners = [
        (nid(0, 0), "corner_sw", "south_west", _corner_z("south", "west")),
        (nid(nx, 0), "corner_se", "south_east", _corner_z("south", "east")),
        (nid(nx, ny), "corner_ne", "north_east", _corner_z("north", "east")),
        (nid(0, ny), "corner_nw", "north_west", _corner_z("north", "west")),
    ]
    corner_node_ids = {cn for cn, _cid, _cn, _cz in corners}
    for cn, st_id, cname, cz in corners:
        ov_c = perim_ov.get(st_id, {})
        eff_cz = max(0.12, min(6.5, float(ov_c["height_m"]))) if "height_m" in ov_c else cz
        eff_tilt = float(ov_c.get("tilt_out_deg", default_tilt))
        anchor_map[cn] = (st_id, cname, eff_cz, True, eff_cz > 0.65, eff_tilt)

    relocated_pins_to_clear: List[int] = []
    for side_name, is_horiz, fixed_coord, stations, n_tot, span_len in [
        ("south", True, 0, ix_stations, nx, w),
        ("north", True, ny, ix_stations, nx, w),
        ("west", False, 0, iy_stations, ny, l),
        ("east", False, nx, iy_stations, ny, l),
    ]:
        mode = side_modes.get(side_name, "up")
        if mode == "down":
            # Tie down closed side perimeter every ~1.5 m (every 3rd 500 mm patch) + extra smoothness pins
            tie_stride = max(2, int(round(1.5 * n_tot / max(span_len, 1.0))))
            for k in range(1, n_tot):
                idx = nid(k, fixed_coord) if is_horiz else nid(fixed_coord, k)
                if k % tie_stride == 0:
                    st_id = f"{side_name}_tie_{k}"
                    ov = perim_ov.get(st_id, {})
                    z_val = max(0.12, min(6.5, float(ov["height_m"]))) if "height_m" in ov else 0.15
                    eff_tilt = float(ov.get("tilt_out_deg", default_tilt))
                    anchor_map[idx] = (st_id, side_name, z_val, False, z_val > 0.65, eff_tilt)
                else:
                    extra_pin_map[idx] = 0.15
        else:
            if mode == "arch" and shape != "f_series":
                idx_c0 = nid(0, fixed_coord) if is_horiz else nid(fixed_coord, 0)
                idx_c1 = nid(n_tot, fixed_coord) if is_horiz else nid(fixed_coord, n_tot)
                z_c0 = anchor_map.get(idx_c0, ("", "", eave_h, True, False, default_tilt))[2]
                z_c1 = anchor_map.get(idx_c1, ("", "", eave_h, True, False, default_tilt))[2]
                if z_c0 < 1.0:
                    i_adj0 = nid(1, fixed_coord) if is_horiz else nid(fixed_coord, 1)
                    extra_pin_map[i_adj0] = min(eave_h, z_c0 + 0.38)
                if z_c1 < 1.0:
                    i_adj1 = nid(n_tot - 1, fixed_coord) if is_horiz else nid(fixed_coord, n_tot - 1)
                    extra_pin_map[i_adj1] = min(eave_h, z_c1 + 0.38)
            for st_ord, k in enumerate(stations):
                if k == 0 or k == n_tot:
                    continue
                idx = nid(k, fixed_coord) if is_horiz else nid(fixed_coord, k)
                frac = (float(xs[k]) + 0.5 * w) / max(w, 1e-6) if is_horiz else (float(ys[k]) + 0.5 * l) / max(l, 1e-6)
                is_gut = shape == "joined_twin" and is_horiz and k == mid_x
                st_id = f"coupled_seam_{side_name}" if is_gut else f"{side_name}_{st_ord}"
                sname_eff = "coupled_seam" if is_gut else side_name
                ov = perim_ov.get(st_id, {})

                if ("perim_u" in ov) and (not is_gut):
                    cand = _find_free_boundary_node_for_u(
                        float(ov["perim_u"]), boundary_loop, set(anchor_map.keys()), corner_node_ids
                    )
                    if cand is not None:
                        idx = cand
                        try:
                            pos_b = boundary_loop.index(idx)
                            sname_eff = _side_for_loop_pos(pos_b)
                            relocated_pins_to_clear.extend(
                                [
                                    boundary_loop[pos_b],
                                    boundary_loop[(pos_b - 1) % len(boundary_loop)],
                                    boundary_loop[(pos_b + 1) % len(boundary_loop)],
                                ]
                            )
                        except ValueError:
                            pass

                z_default = _edge_interior_z(side_name, frac, st_ord=st_ord, is_gutter_end=is_gut)
                z_val = max(0.12, min(6.5, float(ov["height_m"]))) if "height_m" in ov else z_default
                eff_tilt = float(ov.get("tilt_out_deg", default_tilt))
                is_f_touchdown = (shape == "f_series") and (z_val <= 0.6)
                wants_pole = (z_val > 0.65) and (not is_gut)
                if wants_pole and idx in extra_pin_map:
                    del extra_pin_map[idx]
                anchor_map[idx] = (st_id, sname_eff, z_val, is_f_touchdown, wants_pole, eff_tilt)

    for ni_clr in relocated_pins_to_clear:
        if ni_clr in extra_pin_map:
            del extra_pin_map[ni_clr]

    side_poles: List[StretchPoleSpec] = []
    boundary_anchors: List[Tuple[int, str, float, bool]] = []
    station_id_map: Dict[int, str] = {}
    # Number open side poles first (erection order 1..N_side), then corner poles
    side_pole_nodes: List[Tuple[int, str, str, float, bool, float]] = []
    for node_i, (st_id, sname, z_val, is_corner, wants_pole, tilt_d) in sorted(anchor_map.items()):
        boundary_anchors.append((node_i, sname, z_val, is_corner))
        station_id_map[node_i] = st_id
        if wants_pole:
            side_pole_nodes.append((node_i, st_id, sname, z_val, is_corner, tilt_d))

    use_swivel_outer = bool(
        config.use_outer_swivel_bases or config.pole_system == "square_pine" or shape == "f_series"
    )
    ordered_pole_nodes = [t for t in side_pole_nodes if not t[4]] + [t for t in side_pole_nodes if t[4]]
    for seq_idx, (node_i, st_id, sname, z_val, is_corner, tilt_d) in enumerate(ordered_pole_nodes, start=1):
        px, py = ref_xy[node_i]
        nrm = _edge_outward_normal_xy(sname, node_i, ref_xy, boundary_loop, shape)
        pole_tag = f"C{seq_idx}" if is_corner else f"S{seq_idx}"
        side_poles.append(
            StretchPoleSpec(
                pole_tag,
                "side",
                float(px),
                float(py),
                float(z_val),
                "pvc_cap_apex_pin",
                "swivel_cup" if use_swivel_outer else "rubber_foot",
                tilt_out_deg=float(tilt_d),
                edge_side=sname,
                normal_xy=nrm,
                erection_order=seq_idx,
                station_id=st_id,
            )
        )

    extra_fixed_pins = [(ni, zv) for ni, zv in sorted(extra_pin_map.items()) if ni not in anchor_map]
    soldier_poles = _generate_closed_side_soldier_poles(config)
    return (
        ref_xy,
        triangles,
        boundary_loop,
        gutter_nodes,
        side_poles,
        boundary_anchors,
        extra_fixed_pins,
        soldier_poles,
        station_id_map,
    )


# ---------------------------------------------------------------------------
# Interactive 3D & 2D Rigging Part Manipulation Helpers
# ---------------------------------------------------------------------------

def set_stretch_pole_height(
    config: StretchTentConfig,
    target_id: str,
    height_m: float,
    res: Optional[StretchFormFindingResult] = None,
) -> float:
    """Shorten or lengthen an internal King/Queen pole, Soldier pole, or Perimeter pole/corner."""
    for p in config.poles:
        if p.pole_id == target_id:
            h = max(1.4, min(9.5, float(height_m)))
            p.height_m = round(h, 3)
            return p.height_m

    if target_id.startswith("SW"):
        h = max(0.8, min(5.5, float(height_m)))
        config.soldier_overrides.setdefault(target_id, {})["height_m"] = round(h, 3)
        return round(h, 3)

    station_id = target_id
    if res is not None and getattr(res, "mesh", None) is not None:
        for sp in (getattr(res.mesh, "params", None) or {}).get("side_poles", []):
            if sp.get("pole_id") == target_id and sp.get("station_id"):
                station_id = str(sp["station_id"])
                break

    h = max(0.15, min(6.5, float(height_m)))
    config.perimeter_overrides.setdefault(station_id, {})["height_m"] = round(h, 3)
    return round(h, 3)


def move_stretch_internal_pole(
    config: StretchTentConfig,
    pole_id: str,
    x_m: float,
    y_m: float,
) -> Tuple[float, float]:
    """Reposition an internal King/Queen pole or Soldier pole within tent bounds."""
    if config.shape == "octa":
        r_lim = 0.44 * float(config.width_m)
        r = math.hypot(float(x_m), float(y_m))
        if r > r_lim and r > 1.0e-6:
            cx, cy = float(x_m) * (r_lim / r), float(y_m) * (r_lim / r)
        else:
            cx, cy = float(x_m), float(y_m)
    else:
        cx = max(-0.45 * float(config.width_m), min(0.45 * float(config.width_m), float(x_m)))
        cy = max(-0.45 * float(config.length_m), min(0.45 * float(config.length_m), float(y_m)))

    cx = round(cx, 2)
    cy = round(cy, 2)
    for p in config.poles:
        if p.pole_id == pole_id:
            p.x_m = cx
            p.y_m = cy
            return cx, cy

    if pole_id.startswith("SW"):
        ov = config.soldier_overrides.setdefault(pole_id, {})
        ov["x_m"] = cx
        ov["y_m"] = cy
    return cx, cy


def move_stretch_outer_pole_to_patch(
    config: StretchTentConfig,
    station_id: str,
    target_xy_m: Tuple[float, float],
    res: Optional[StretchFormFindingResult] = None,
) -> Tuple[float, str]:
    """Slide/relocate an outer perimeter pole to the nearest 500 mm perimeter webbing patch anchoring point."""
    if res is not None and res.mesh.edge_cables:
        b_raw = res.mesh.edge_cables[0].node_indices
        boundary_loop = b_raw[:-1] if len(b_raw) > 2 and b_raw[0] == b_raw[-1] else list(b_raw)
        pts_xy = res.mesh.nodes[:, :2]
        raw_sid_map = res.mesh.params.get("station_id_map", {}) or {}
        occupied = {
            int(k)
            for k, v in raw_sid_map.items()
            if str(v) != station_id
        }
        if config.shape == "octa":
            corners = {boundary_loop[k] for k in range(0, len(boundary_loop), 4)}
        else:
            nx, ny = _stretch_grid_dims(config)
            corners = {
                0,
                nx,
                (ny + 1) * (nx + 1) - 1,
                ny * (nx + 1),
            }
    else:
        ref_xy, _, boundary_loop, _, _, boundary_anchors, _, _, sid_map = _build_flat_stretch_sheet(config)
        pts_xy = ref_xy
        occupied = {ni for ni, sid in sid_map.items() if sid != station_id}
        corners = {ni for ni, _sn, _zv, is_c in boundary_anchors if is_c}

    n_b = len(boundary_loop)
    if n_b == 0:
        return 0.0, ""
    tx, ty = float(target_xy_m[0]), float(target_xy_m[1])
    best_pos = 0
    best_d2 = 1.0e12
    for pos_i, ni in enumerate(boundary_loop):
        if ni in corners or ni in occupied:
            continue
        dx = float(pts_xy[ni, 0]) - tx
        dy = float(pts_xy[ni, 1]) - ty
        d2 = dx * dx + dy * dy
        if d2 < best_d2:
            best_d2 = d2
            best_pos = pos_i

    perim_u = round(float(best_pos) / float(n_b), 5)
    config.perimeter_overrides.setdefault(station_id, {})["perim_u"] = perim_u

    patch_id = ""
    if res is not None and getattr(res, "perimeter_patches", None):
        ni_sel = boundary_loop[best_pos]
        px, py = float(pts_xy[ni_sel, 0]), float(pts_xy[ni_sel, 1])
        nearest = min(res.perimeter_patches, key=lambda ptc: math.hypot(ptc.x_m - px, ptc.y_m - py))
        patch_id = nearest.patch_id
    return perim_u, patch_id


def set_stretch_outer_pole_base_xy(
    config: StretchTentConfig,
    station_id: str,
    base_xy_m: Tuple[float, float],
    top_xy_m: Tuple[float, float],
    height_m: float,
    normal_xy: Tuple[float, float],
) -> float:
    """Adjust an outer perimeter pole's outward rake/tilt angle by dragging its base foot radially."""
    nmag = math.hypot(float(normal_xy[0]), float(normal_xy[1]))
    nx_u, ny_u = (float(normal_xy[0]) / nmag, float(normal_xy[1]) / nmag) if nmag > 1.0e-6 else (1.0, 0.0)
    proj = (float(top_xy_m[0]) - float(base_xy_m[0])) * nx_u + (float(top_xy_m[1]) - float(base_xy_m[1])) * ny_u
    ratio = max(-0.26, min(0.47, proj / max(float(height_m), 0.8)))
    tilt_deg = round(max(-15.0, min(28.0, math.degrees(math.asin(ratio)))), 1)
    config.perimeter_overrides.setdefault(station_id, {})["tilt_out_deg"] = tilt_deg
    return tilt_deg


def move_stretch_ground_anchor(
    config: StretchTentConfig,
    override_key: str,
    target_xy_m: Tuple[float, float],
    res: Optional[StretchFormFindingResult] = None,
    snap_radius_m: float = 0.45,
) -> Tuple[float, float, str]:
    """Relocate a perimeter guy / V-bridle ground anchor to a custom location or snap onto another anchoring point."""
    tx, ty = float(target_xy_m[0]), float(target_xy_m[1])
    best_dist = float(snap_radius_m)
    snap_xy: Optional[Tuple[float, float]] = None
    snap_id = ""

    for pt in (config.site_anchor_points or []):
        px, py = float(pt.get("x_m", 0.0)), float(pt.get("y_m", 0.0))
        d = math.hypot(px - tx, py - ty)
        if d < best_dist:
            best_dist = d
            snap_xy = (px, py)
            snap_id = str(pt.get("id", "SiteAnchor"))

    if res is not None:
        for ac in res.anchor_checks:
            if not ac.override_key or ac.override_key == override_key or ac.anchor_kind == "ground_tie":
                continue
            px, py = float(ac.ground_xyz_m[0]), float(ac.ground_xyz_m[1])
            d = math.hypot(px - tx, py - ty)
            if d < best_dist:
                best_dist = d
                snap_xy = (px, py)
                snap_id = ac.anchor_id

    gx, gy = snap_xy if snap_xy is not None else (round(tx, 2), round(ty, 2))
    config.ground_anchor_overrides[override_key] = [round(gx, 3), round(gy, 3)]
    return round(gx, 3), round(gy, 3), snap_id


def reset_stretch_rigging_overrides(config: StretchTentConfig) -> None:
    """Clear all interactive pole height, patch position, soldier, and ground anchor overrides."""
    config.perimeter_overrides.clear()
    config.ground_anchor_overrides.clear()
    config.soldier_overrides.clear()


# ---------------------------------------------------------------------------
# Semi-Elastic Knitted Stretch Tent Physics Solver (J-Curve + Friction + V-Bridle Border Gravity + Wind + Ponding)
# ---------------------------------------------------------------------------

def _find_bridle_flank_nodes(
    pole_node_idx: int,
    offset_m: float,
    nodes_xy: np.ndarray,
    boundary_loop: List[int],
    stop_node_set: set,
) -> Tuple[Optional[int], Optional[int], List[int]]:
    """Find actual left (-1) and right (+1) flanking boundary nodes clipped by a 3-leg Window V-Bridle
    (~1.15 m along the hem from an outer pole) plus the boundary edge indices stretched by that bridle."""
    if not boundary_loop or pole_node_idx not in boundary_loop:
        return None, None, []
    n_b = len(boundary_loop)
    pos0 = boundary_loop.index(pole_node_idx)
    flank_nodes: List[Optional[int]] = [None, None]
    bridled_edge_pos: List[int] = []

    for slot, direction in enumerate((-1, +1)):
        acc = 0.0
        cur_pos = pos0
        best_nid: Optional[int] = None
        for _step in range(max(1, n_b // 4)):
            nxt_pos = (cur_pos + direction) % n_b
            nxt_nid = boundary_loop[nxt_pos]
            if nxt_nid in stop_node_set:
                break
            cur_nid = boundary_loop[cur_pos]
            seg = float(np.linalg.norm(nodes_xy[nxt_nid] - nodes_xy[cur_nid]))
            acc += seg
            edge_i = cur_pos if direction > 0 else nxt_pos
            bridled_edge_pos.append(edge_i)
            best_nid = nxt_nid
            cur_pos = nxt_pos
            if acc >= offset_m:
                break
        flank_nodes[slot] = best_nid

    return flank_nodes[0], flank_nodes[1], bridled_edge_pos


def _apply_border_inset_cut_to_ref_xy(
    ref_xy: np.ndarray,
    boundary_loop: List[int],
    boundary_anchors: List[Tuple[int, str, float, bool]],
    inset_pct: float,
    shape: str,
) -> Tuple[np.ndarray, float]:
    """Carve authentic scalloped perimeter insets (catenary arch cutouts) between outer poles
    in the flat unstressed reference sheet when the border-inset + internal-rope version is active.
    Returns (modified_ref_xy, max_inset_depth_mm).
    """
    eff_pct = max(0.0, min(16.0, float(inset_pct)))
    if eff_pct < 0.2 or len(boundary_loop) < 6 or shape == "octa":
        return ref_xy, 0.0

    out_xy = ref_xy.copy()
    n_b = len(boundary_loop)
    anchor_z_map = {int(ni): float(zv) for ni, _sn, zv, _ic in boundary_anchors}
    anchor_pos = [k for k, ni in enumerate(boundary_loop) if ni in anchor_z_map]
    if len(anchor_pos) < 2:
        return out_xy, 0.0

    cx = float(np.mean(out_xy[:, 0]))
    cy = float(np.mean(out_xy[:, 1]))
    b_set = set(boundary_loop)
    int_idx = np.array([i for i in range(len(out_xy)) if i not in b_set], dtype=np.int32)

    shift_b = np.zeros((len(out_xy), 2), dtype=np.float64)
    carved_pts: List[np.ndarray] = []
    carved_vecs: List[np.ndarray] = []
    max_inset_m = 0.0

    for ai in range(len(anchor_pos)):
        p0 = anchor_pos[ai]
        p1 = anchor_pos[(ai + 1) % len(anchor_pos)]
        span_pos: List[int] = [p0]
        cur = p0
        while cur != p1 and len(span_pos) <= n_b:
            cur = (cur + 1) % n_b
            span_pos.append(cur)
        if len(span_pos) <= 2:
            continue

        ni0 = boundary_loop[p0]
        ni1 = boundary_loop[p1]
        # Only carve scalloped insets along open elevated eaves (closed 'down' walls remain straight along ground)
        if anchor_z_map.get(ni0, 0.0) < 0.95 or anchor_z_map.get(ni1, 0.0) < 0.95:
            continue

        chord = out_xy[ni1] - out_xy[ni0]
        L_bay = float(np.linalg.norm(chord))
        if L_bay < 1.2:
            continue

        # Inward perpendicular normal pointing toward canopy centroid
        mid = 0.5 * (out_xy[ni0] + out_xy[ni1])
        perp = np.array([-chord[1], chord[0]], dtype=np.float64) / L_bay
        if float(np.dot(perp, np.array([cx - mid[0], cy - mid[1]]))) < 0.0:
            perp = -perp

        d_inset = min(0.72, (eff_pct / 100.0) * L_bay)
        max_inset_m = max(max_inset_m, d_inset)
        chord_l2 = max(L_bay * L_bay, 1.0e-6)
        for lk in range(1, len(span_pos) - 1):
            ni_cur = boundary_loop[span_pos[lk]]
            if ni_cur in anchor_z_map:
                continue
            s = max(0.0, min(1.0, float(np.dot(out_xy[ni_cur] - out_xy[ni0], chord)) / chord_l2))
            parab = 4.0 * s * (1.0 - s)
            vec = perp * (d_inset * parab)
            shift_b[ni_cur] = vec
            carved_pts.append(out_xy[ni_cur].copy())
            carved_vecs.append(vec)

    for ni in boundary_loop:
        if ni not in anchor_z_map:
            out_xy[ni] += shift_b[ni]

    # Blend inward scallop smoothly into nearby interior reference mesh nodes to preserve triangle quality
    if carved_pts and len(int_idx) > 0:
        c_pts = np.asarray(carved_pts, dtype=np.float64)
        c_vecs = np.asarray(carved_vecs, dtype=np.float64)
        i_pts = out_xy[int_idx]
        diff = i_pts[:, None, :] - c_pts[None, :, :]
        d2 = np.sum(diff * diff, axis=2)
        near_j = np.argmin(d2, axis=1)
        near_d = np.sqrt(d2[np.arange(len(int_idx)), near_j])
        r_blend = 2.0
        mask = near_d < r_blend
        if np.any(mask):
            idx_m = int_idx[mask]
            w = 0.5 * (1.0 + np.cos(math.pi * near_d[mask] / r_blend)) * 0.72
            out_xy[idx_m] += c_vecs[near_j[mask]] * w[:, None]

    return out_xy, round(max_inset_m * 1000.0, 1)


def _apply_border_gravity_droop_equilibrium(
    nodes: np.ndarray,
    boundary_loop: List[int],
    fixed_anchor_set: set,
    v_bridle_node_set: set,
    obs_floor_z: np.ndarray,
    eff_gsm: float,
    ratchet_frac: float,
    has_catenary_rope: bool,
    use_v_bridles: bool,
    terrain: SiteTerrainConfig,
    obstacles: List[SiteObstacleSpec],
    border_inset_pct: float = 7.5,
    border_rope_tension_kn: float = 2.4,
    v_bridle_pull_map: Optional[Dict[int, np.ndarray]] = None,
    pre_stretch_pct: float = 12.0,
) -> Tuple[np.ndarray, float, float, float, float, float]:
    """Compute and apply authentic heavy-fabric (e.g. 720 g/m² Freeform F3 Pro) border equilibrium
    along open elevated eave bays between outer poles, supporting ALL THREE real rigging systems:

      1. Straight Modular WITHOUT V-Bridles: heavy 720 g/m² border + 3-ply hem hangs visibly downward
         between outer poles: delta = q_border * L_bay^2 / (8 * T_hem) (~150-430 mm droop!).
      2. Straight Modular WITH 3-Leg Window V-Bridles (4FS00020): flanking bridle legs clip onto the
         exact 500 mm rim patches immediately adjacent to each outer pole and stretch the knitted
         border OUTWARD and DOWNWARD directly in the 3D direction of the V-bridle ropes toward the
         O-ring (matching Freeform rigging photos), pulling open bays taut and slashing droop >80%.
      3. Scalloped Border Insets + Internal Border Tension Rope (BORDER_ROPE_12MM): curved little
         arch cutouts between outer poles lift naturally into a crisp arch above the pole chord,
         tensioned as needed by the internal Ø12 mm hem rope (border_rope_tension_kn)! Tightening
         the internal rope pulls the little arch high & taut; loosening lets 720 g/m² gravity sag it!
    """
    if len(boundary_loop) < 6:
        return nodes, 0.0, 0.0, 0.0, 0.0, 0.0

    out = nodes.copy()
    n_b = len(boundary_loop)
    vb_map = v_bridle_pull_map or {}
    # Effective downward line weight (kN/m) of the heavy fabric overhang apron + 3-layer reinforced border hem
    g_kn_m2 = (max(200.0, float(eff_gsm)) / 1000.0) * 9.81e-3
    hem_kn_m = 0.0054 * (max(200.0, float(eff_gsm)) / 720.0)
    q_border_kn_m = g_kn_m2 * 1.75 + hem_kn_m

    anchor_positions = [k for k, ni in enumerate(boundary_loop) if ni in fixed_anchor_set]
    if len(anchor_positions) < 2:
        return out, 0.0, 0.0, 0.0, 0.0, 0.0

    cx_m = float(np.mean(out[:, 0]))
    cy_m = float(np.mean(out[:, 1]))
    b_set = set(boundary_loop)
    interior_idx = np.array([i for i in range(len(out)) if i not in b_set and i not in fixed_anchor_set], dtype=np.int32)

    delta_b_z = np.zeros(len(out), dtype=np.float64)
    delta_b_xy = np.zeros((len(out), 2), dtype=np.float64)
    touched_b = np.zeros(len(out), dtype=bool)
    max_actual_droop_m = 0.0
    max_no_bridle_droop_m = 0.0
    max_arch_rise_m = 0.0
    max_inset_depth_m = 0.0
    max_vb_stretch_m = 0.0
    border_pts_xy: List[np.ndarray] = []
    border_dz_vals: List[float] = []

    t_free_unbridled = max(0.08, 0.16 * max(0.45, float(ratchet_frac)))
    t_bridled = max(0.42, 1.32 * max(0.35, float(ratchet_frac)))
    t_inset_rope = max(0.28, float(border_rope_tension_kn)) * max(0.45, float(ratchet_frac))
    eff_inset_pct = max(0.0, min(16.0, float(border_inset_pct)))

    # Measure true 3D directional stretch achieved by the 3-leg V-bridle ropes inside the coupled DR solver
    if use_v_bridles and (not has_catenary_rope) and vb_map:
        for ai in range(len(anchor_positions)):
            p0 = anchor_positions[ai]
            p1 = anchor_positions[(ai + 1) % len(anchor_positions)]
            span_pos: List[int] = [p0]
            cur = p0
            while cur != p1 and len(span_pos) <= n_b:
                cur = (cur + 1) % n_b
                span_pos.append(cur)
            if len(span_pos) <= 2:
                continue
            ni0 = boundary_loop[p0]
            ni1 = boundary_loop[p1]
            p_a0 = out[ni0]
            p_b0 = out[ni1]
            chord_xy = p_b0[:2] - p_a0[:2]
            chord_l2 = max(float(np.dot(chord_xy, chord_xy)), 1.0e-6)
            n_sp = len(span_pos) - 1
            for lk in range(1, n_sp):
                ni_f = boundary_loop[span_pos[lk]]
                if ni_f not in vb_map or ni_f in fixed_anchor_set:
                    continue
                oring = np.asarray(vb_map[ni_f], dtype=np.float64)
                s_lin = max(0.0, min(1.0, float(np.dot(out[ni_f, :2] - p_a0[:2], chord_xy)) / chord_l2))
                base_xyz = (1.0 - s_lin) * p_a0 + s_lin * p_b0
                rope_vec = oring - base_xyz
                rope_len = float(np.linalg.norm(rope_vec))
                if rope_len < 0.20:
                    continue
                u_rope = rope_vec / rope_len
                along_m = float(np.dot(out[ni_f] - base_xyz, u_rope))
                if along_m > 0.0:
                    max_vb_stretch_m = max(max_vb_stretch_m, along_m)

    for ai in range(len(anchor_positions)):
        p0 = anchor_positions[ai]
        p1 = anchor_positions[(ai + 1) % len(anchor_positions)]
        span_pos = [p0]
        cur = p0
        while cur != p1 and len(span_pos) <= n_b:
            cur = (cur + 1) % n_b
            span_pos.append(cur)
        if len(span_pos) <= 2:
            continue

        ni0 = boundary_loop[p0]
        ni1 = boundary_loop[p1]
        zg0 = eval_terrain_z(float(out[ni0, 0]), float(out[ni0, 1]), terrain, obstacles)
        zg1 = eval_terrain_z(float(out[ni1, 0]), float(out[ni1, 1]), terrain, obstacles)
        h0 = float(out[ni0, 2]) - zg0
        h1 = float(out[ni1, 2]) - zg1
        if h0 < 0.95 or h1 < 0.95:
            continue

        bay_vec = out[ni1, :2] - out[ni0, :2]
        L_bay = float(np.linalg.norm(bay_vec))
        if L_bay < 1.0:
            continue

        # Analytical baseline droop if this bay had NO V-bridles & NO internal border rope
        droop_nb = min(0.62, (q_border_kn_m * L_bay * L_bay) / (8.0 * t_free_unbridled))
        max_no_bridle_droop_m = max(max_no_bridle_droop_m, droop_nb)

        # Inward perpendicular direction toward canopy center
        mid_pt = 0.5 * (out[ni0, :2] + out[ni1, :2])
        perp_in = np.array([-bay_vec[1], bay_vec[0]], dtype=np.float64) / L_bay
        if float(np.dot(perp_in, np.array([cx_m - mid_pt[0], cy_m - mid_pt[1]]))) < 0.0:
            perp_in = -perp_in

        if has_catenary_rope:
            # Scalloped Inset Arch + Tensionable Internal Border Rope!
            d_inset = min(0.72, (eff_inset_pct / 100.0) * L_bay)
            max_inset_depth_m = max(max_inset_depth_m, d_inset)
            sub_droop_max = min(0.36, (q_border_kn_m * L_bay * L_bay) / (8.0 * t_inset_rope))
            max_actual_droop_m = max(max_actual_droop_m, sub_droop_max)

            arch_geo_m = min(0.56, 0.92 * d_inset)
            net_arch_m = arch_geo_m - sub_droop_max
            max_arch_rise_m = max(max_arch_rise_m, max(0.0, net_arch_m))

            z_chord_a = float(out[ni0, 2])
            z_chord_b = float(out[ni1, 2])
            xy_a = out[ni0, :2].copy()
            xy_b = out[ni1, :2].copy()
            bay_l2 = max(L_bay * L_bay, 1.0e-6)
            tension_shape = max(0.72, min(1.08, 0.72 + 0.14 * float(border_rope_tension_kn)))

            for lk in range(1, len(span_pos) - 1):
                ni_cur = boundary_loop[span_pos[lk]]
                if ni_cur in fixed_anchor_set:
                    continue
                s = max(0.0, min(1.0, float(np.dot(out[ni_cur, :2] - xy_a, bay_vec)) / bay_l2))
                arch_parab = 4.0 * s * (1.0 - s)
                z_chord = (1.0 - s) * z_chord_a + s * z_chord_b
                target_z = z_chord + net_arch_m * arch_parab
                dz = target_z - float(out[ni_cur, 2])
                delta_b_z[ni_cur] = dz
                touched_b[ni_cur] = True

                target_xy = (1.0 - s) * xy_a + s * xy_b + perp_in * (d_inset * tension_shape * arch_parab)
                dxy = target_xy - out[ni_cur, :2]
                delta_b_xy[ni_cur] = dxy
                border_pts_xy.append(target_xy.copy())
                border_dz_vals.append(dz)
            continue

        # Straight Modular Border: partition bay at active V-bridle flanking patch nodes
        sub_breaks = [0]
        if use_v_bridles:
            for local_k in range(1, len(span_pos) - 1):
                if boundary_loop[span_pos[local_k]] in v_bridle_node_set:
                    sub_breaks.append(local_k)
        sub_breaks.append(len(span_pos) - 1)

        for sb_i in range(len(sub_breaks) - 1):
            k_a = sub_breaks[sb_i]
            k_b = sub_breaks[sb_i + 1]
            na = boundary_loop[span_pos[k_a]]
            nb = boundary_loop[span_pos[k_b]]
            sub_vec = out[nb, :2] - out[na, :2]
            L_sub = float(np.linalg.norm(sub_vec))
            sub_l2 = max(L_sub * L_sub, 1.0e-6)
            if use_v_bridles and (na in v_bridle_node_set or nb in v_bridle_node_set):
                t_eff = t_bridled
            else:
                t_eff = t_free_unbridled

            sub_droop_max = min(0.62, (q_border_kn_m * L_sub * L_sub) / (8.0 * t_eff))
            if use_v_bridles and L_sub > 0.6:
                sub_droop_max = max(sub_droop_max, min(0.032, 0.014 * (eff_gsm / 720.0) * (L_sub / 1.5)))
            max_actual_droop_m = max(max_actual_droop_m, sub_droop_max)

            if use_v_bridles:
                # DR solver already equilibrated 3D directional V-bridle rope stretch across both wings & mid-bays!
                # Preserve the exact DR equilibrium shape (zero post-DR XY shock) and apply only tiny gravity check.
                z_chord_a = float(out[na, 2])
                z_chord_b = float(out[nb, 2])
                for lk in range(k_a + 1, k_b):
                    ni_cur = boundary_loop[span_pos[lk]]
                    if ni_cur in fixed_anchor_set or ni_cur in v_bridle_node_set:
                        continue
                    s = max(0.0, min(1.0, float(np.dot(out[ni_cur, :2] - out[na, :2], sub_vec)) / sub_l2))
                    arch_parab = 4.0 * s * (1.0 - s)
                    z_chord = (1.0 - s) * z_chord_a + s * z_chord_b
                    target_z = z_chord - sub_droop_max * arch_parab
                    if float(out[ni_cur, 2]) > target_z:
                        dz = target_z - float(out[ni_cur, 2])
                        delta_b_z[ni_cur] = min(delta_b_z[ni_cur], dz)
                        touched_b[ni_cur] = True
                        border_pts_xy.append(out[ni_cur, :2].copy())
                        border_dz_vals.append(dz)
                continue

            # Un-bridled heavy knitted border (V-bridles OFF): hangs visibly downward under self-weight!
            z_chord_a = float(out[na, 2])
            z_chord_b = float(out[nb, 2])
            for lk in range(k_a + 1, k_b):
                ni_cur = boundary_loop[span_pos[lk]]
                if ni_cur in fixed_anchor_set:
                    continue
                s = max(0.0, min(1.0, float(np.dot(out[ni_cur, :2] - out[na, :2], sub_vec)) / sub_l2))
                arch_parab = 4.0 * s * (1.0 - s)
                z_chord = (1.0 - s) * z_chord_a + s * z_chord_b
                target_z = z_chord - sub_droop_max * arch_parab
                dz = min(0.0, target_z - float(out[ni_cur, 2]))
                delta_b_z[ni_cur] = min(delta_b_z[ni_cur], dz)
                delta_b_xy[ni_cur] += perp_in * (0.42 * sub_droop_max * arch_parab)
                touched_b[ni_cur] = True
                border_pts_xy.append(out[ni_cur, :2].copy())
                border_dz_vals.append(dz)

    # Apply border vertical & horizontal deflection cleanly
    for ni in boundary_loop:
        if ni in fixed_anchor_set or not touched_b[ni]:
            continue
        out[ni, 2] = max(float(obs_floor_z[ni]), float(out[ni, 2]) + float(delta_b_z[ni]))
        out[ni, 0] += float(delta_b_xy[ni, 0])
        out[ni, 1] += float(delta_b_xy[ni, 1])

    # Blend border arch lift / hanging droop smoothly ~1.75 m inward in Z
    if border_pts_xy and len(interior_idx) > 0:
        h_xy = np.asarray(border_pts_xy, dtype=np.float64)
        h_dz = np.asarray(border_dz_vals, dtype=np.float64)
        int_xy = out[interior_idx, :2]
        diff = int_xy[:, None, :] - h_xy[None, :, :]
        d2 = np.sum(diff * diff, axis=2)
        near_j = np.argmin(d2, axis=1)
        near_d2 = d2[np.arange(len(interior_idx)), near_j]
        near_mask = near_d2 < (1.75 ** 2)
        if np.any(near_mask):
            idx_m = interior_idx[near_mask]
            w_fade = np.exp(-near_d2[near_mask] / (0.85 ** 2)) * 0.65
            dz_int = h_dz[near_j[near_mask]] * w_fade
            out[idx_m, 2] = np.maximum(obs_floor_z[idx_m], out[idx_m, 2] + dz_int)

    return (
        out,
        round(max_actual_droop_m * 1000.0, 1),
        round(max_no_bridle_droop_m * 1000.0, 1),
        round(max_arch_rise_m * 1000.0, 1),
        round(max_inset_depth_m * 1000.0, 1),
        round(max_vb_stretch_m * 1000.0, 1),
    )


def _run_knitted_dr_loop(
    nodes_init: np.ndarray,
    ref_xy: np.ndarray,
    triangles: np.ndarray,
    dN0_dx: np.ndarray,
    dN0_dy: np.ndarray,
    dN1_dx: np.ndarray,
    dN1_dy: np.ndarray,
    dN2_dx: np.ndarray,
    dN2_dy: np.ndarray,
    area0: np.ndarray,
    grad_sq_sum: np.ndarray,
    fixed_map: Dict[int, np.ndarray],
    fixed_mask: np.ndarray,
    b_edges_a: np.ndarray,
    b_edges_b: np.ndarray,
    b_rest: np.ndarray,
    edge_rope_t0: Any,
    edge_rope_ea: Any,
    gutter_nodes: List[int],
    gutter_z_target: float,
    nodal_ext_f: np.ndarray,
    pole_contact_data: List[Tuple[Any, float, float, float, float]],
    obs_floor_z: np.ndarray,
    fabric_model: KnittedFabricModel,
    prestress_scale: float = 1.0,
    max_iterations: int = 340,
    tol: float = 0.02,
    v_bridle_ties: Optional[List[Tuple[int, np.ndarray, float]]] = None,
    vb_tension_scale: float = 1.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    pct_start: int = 18,
    pct_end: int = 58,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, np.ndarray], float, int]:
    """Core vectorized Dynamic Relaxation solver for J-shaped knitted stretch fabrics.

    Features:
      - Exact C1 J-shaped loop-locking constitutive model (soft up to ~18-22%, then 15-25x stiffer).
      - Adaptive Gershgorin nodal mass so 25x lock-up stiffness jumps stay unconditionally stable.
      - Per-edge border hem tensioning + real 3D 3-leg Window V-Bridle (4FS00020) outward stretching
        forces on flanking 500 mm border patches.
      - Unilateral frictional mushroom-cap contact: allows tangential membrane slip across the cap
        whenever lateral shear exceeds Coulomb friction mu_cap * N, and accumulates 3D cap force F_xyz.
      - Unilateral terrain & obstacle draping floor (walls, boulders, low trees/hedges).
    """
    n_nodes = len(nodes_init)
    i0 = triangles[:, 0]
    i1 = triangles[:, 1]
    i2 = triangles[:, 2]

    nodes = nodes_init.copy()
    vel = np.zeros_like(nodes)
    dt = 0.18
    prev_ke = 0.0
    tri_stretch_pct = np.zeros(len(triangles), dtype=np.float64)
    cap_forces_xyz: Dict[str, np.ndarray] = {p.pole_id: np.zeros(3, dtype=np.float64) for p, *_ in pole_contact_data}
    residual_ratio = 1.0
    iters_done = 0

    edge_t0_arr = np.broadcast_to(np.asarray(edge_rope_t0, dtype=np.float64), b_rest.shape)
    edge_ea_arr = np.broadcast_to(np.asarray(edge_rope_ea, dtype=np.float64), b_rest.shape)
    edge_k_base = edge_ea_arr / np.maximum(b_rest, 0.15)
    k_edge_nodal = np.full(n_nodes, 2.0, dtype=np.float64)
    np.add.at(k_edge_nodal, b_edges_a, edge_k_base)
    np.add.at(k_edge_nodal, b_edges_b, edge_k_base)

    # Prepack 3-leg Window V-Bridle spring-cable ties (node_idx -> O-ring outward & downward rope pull!)
    vb_nodes = np.array([t[0] for t in v_bridle_ties], dtype=np.int32) if v_bridle_ties else np.zeros(0, dtype=np.int32)
    vb_orings = np.asarray([t[1] for t in v_bridle_ties], dtype=np.float64) if v_bridle_ties else np.zeros((0, 3), dtype=np.float64)
    vb_lrest = np.array([t[2] for t in v_bridle_ties], dtype=np.float64) if v_bridle_ties else np.zeros(0, dtype=np.float64)
    vb_scale_eff = max(0.0, float(vb_tension_scale))
    if len(vb_nodes) > 0 and vb_scale_eff > 0.0:
        np.add.at(k_edge_nodal, vb_nodes, (34.0 * vb_scale_eff) / np.maximum(vb_lrest, 0.35))

    # Initial nodal mass estimate
    mass = np.full(n_nodes, 8.0, dtype=np.float64)

    for it in range(1, max_iterations + 1):
        iters_done = it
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

        # Principal biaxial stretch (%)
        tr = c11 + c22
        disc = np.sqrt(np.maximum((c11 - c22) ** 2 + 4.0 * c12 * c12, 0.0))
        lam_max = np.sqrt(np.maximum(0.5 * (tr + disc), 1.0e-8))
        tri_stretch_pct = np.maximum(0.0, (lam_max - 1.0) * 100.0)

        # Nonlinear J-shaped knitted loop-locking stress resultants (kN/m)
        s_ww, s_ff, s_wf, e_tan_eff, _ = evaluate_knitted_stress_resultants(
            eps_w, eps_f, gam_wf, lam_w, lam_f, fabric_model, prestress_scale=prestress_scale
        )

        # Adaptive Gershgorin fictitious mass update (1.65x stability margin across 25x knit lock-up!)
        if it == 1 or (it % 10 == 0):
            k_nodal = k_edge_nodal.copy()
            k_tri = np.maximum(0.8, area0 * grad_sq_sum * (e_tan_eff + 3.0) * 1.05)
            np.add.at(k_nodal, i0, k_tri)
            np.add.at(k_nodal, i1, k_tri)
            np.add.at(k_nodal, i2, k_tri)
            mass = np.maximum(k_nodal * (dt * dt * 1.65), 0.30)

        px = s_ww[:, None] * fx + s_wf[:, None] * fy
        py = s_wf[:, None] * fx + s_ff[:, None] * fy

        f_tot = nodal_ext_f.copy()
        f0 = -area0[:, None] * (dN0_dx[:, None] * px + dN0_dy[:, None] * py)
        f1 = -area0[:, None] * (dN1_dx[:, None] * px + dN1_dy[:, None] * py)
        f2 = -area0[:, None] * (dN2_dx[:, None] * px + dN2_dy[:, None] * py)
        np.add.at(f_tot, i0, f0)
        np.add.at(f_tot, i1, f1)
        np.add.at(f_tot, i2, f2)

        # Perimeter catenary boundary rope / reinforced lug hem tension (per-edge!)
        eb_vec = nodes[b_edges_b] - nodes[b_edges_a]
        eb_len = np.linalg.norm(eb_vec, axis=1)
        eb_eps = np.maximum(0.0, (eb_len - b_rest) / np.maximum(b_rest, 0.05))
        t_edge = edge_t0_arr * prestress_scale + edge_ea_arr * eb_eps
        f_edge = eb_vec * (t_edge / np.maximum(eb_len, 1.0e-6))[:, None]
        np.add.at(f_tot, b_edges_a, f_edge)
        np.add.at(f_tot, b_edges_b, -f_edge)

        # Active 3-Leg Window V-Bridle (4FS00020) 3D stretching forces pulling flanking 500 mm border patches
        # directly outward & downward in the direction of the V-bridle ropes toward the stainless steel O-ring!
        if len(vb_nodes) > 0 and vb_scale_eff > 0.0:
            v_vec = vb_orings - nodes[vb_nodes]
            v_len = np.linalg.norm(v_vec, axis=1)
            v_eps = np.maximum(0.0, (v_len - vb_lrest) / np.maximum(vb_lrest, 0.25))
            t_vb = np.minimum(6.5, (1.85 * prestress_scale + 22.0 * v_eps) * vb_scale_eff)
            f_vb = v_vec * (t_vb / np.maximum(v_len, 1.0e-6))[:, None]
            np.add.at(f_tot, vb_nodes, f_vb)

        # Joined twin central waterproof gutter trough hold-down
        if gutter_nodes:
            gut_arr = np.asarray(gutter_nodes, dtype=np.int32)
            dz_g = nodes[gut_arr, 2] - gutter_z_target
            f_tot[gut_arr, 2] -= np.maximum(0.0, dz_g) * 18.0
            f_tot[gut_arr, 0] -= nodes[gut_arr, 0] * 12.0

        f_tot[fixed_mask] = 0.0

        # Frictional Mushroom-Cap Tangential Coulomb Resistance BEFORE position update!
        # Accumulates exact 3D cap reaction force vector F_cap = (Fx, Fy, Fz) on each center pole!
        cur_cap_f: Dict[str, np.ndarray] = {p.pole_id: np.zeros(3, dtype=np.float64) for p, *_ in pole_contact_data}
        f_unbal = f_tot.copy()
        for p, r_phys, r_contact, z_cap_top, mu_cap in pole_contact_data:
            dx = nodes[:, 0] - p.x_m
            dy = nodes[:, 1] - p.y_m
            r = np.hypot(dx, dy)
            in_cap = (r < r_contact) & (~fixed_mask)
            if not np.any(in_cap):
                free_idx = np.where(~fixed_mask)[0]
                if len(free_idx):
                    in_cap[free_idx[int(np.argmin(r[free_idx]))]] = True
            r_in = r[in_cap]
            u_dome = np.minimum(1.0, r_in / max(r_contact, 0.1))
            z_dome = z_cap_top - (0.14 if p.role == "king" else (0.07 if p.role == "soldier" else 0.11)) * (u_dome * u_dome)
            touching = nodes[in_cap, 2] <= z_dome + 0.015
            if np.any(touching):
                idx_t = np.where(in_cap)[0][touching]
                # Downward normal force transmitted by fabric onto mushroom cap
                fz_down = np.maximum(0.0, -f_tot[idx_t, 2])
                # Tangential membrane force at cap nodes; Coulomb friction resists up to mu_cap * N,
                # anything above mu_cap * N lets the fabric SLIDE over the slick mushroom cap!
                f_xy = f_tot[idx_t, :2]
                f_xy_mag = np.linalg.norm(f_xy, axis=1)
                f_fric_lim = mu_cap * fz_down
                # Cap reaction exerted BY membrane ON pole = (tangential friction + downward normal)
                resist_frac = np.where(f_xy_mag > 1e-9, np.minimum(1.0, f_fric_lim / np.maximum(f_xy_mag, 1e-9)), 0.0)
                f_fric_vec = f_xy * resist_frac[:, None]
                # Subtract friction opposing sliding from fabric nodal force
                f_tot[idx_t, :2] -= f_fric_vec
                f_unbal[idx_t, :2] = f_tot[idx_t, :2]
                f_unbal[idx_t, 2] = np.maximum(0.0, f_tot[idx_t, 2])
                # Record total 3D force acting ON the pole cap from the membrane (including full unbalanced lateral pull!)
                cur_cap_f[p.pole_id] = np.array(
                    [float(np.sum(f_xy[:, 0])), float(np.sum(f_xy[:, 1])), -float(np.sum(fz_down))],
                    dtype=np.float64,
                )

        # Explicit Velocity-Verlet + viscous & kinetic damping
        acc = f_tot / mass[:, None]
        vel = 0.93 * vel + acc * dt
        vel[fixed_mask] = 0.0
        nodes = nodes + vel * dt

        # Unilateral Smooth Spherical Mushroom-Dome Vertical Projection
        for p, r_phys, r_contact, z_cap_top, mu_cap in pole_contact_data:
            dx = nodes[:, 0] - p.x_m
            dy = nodes[:, 1] - p.y_m
            r = np.hypot(dx, dy)
            in_cap = (r < r_contact) & (~fixed_mask)
            if not np.any(in_cap):
                free_idx = np.where(~fixed_mask)[0]
                if len(free_idx):
                    in_cap[free_idx[int(np.argmin(r[free_idx]))]] = True
            r_in = r[in_cap]
            u_dome = np.minimum(1.0, r_in / max(r_contact, 0.1))
            z_dome = z_cap_top - (0.14 if p.role == "king" else (0.07 if p.role == "soldier" else 0.11)) * (u_dome * u_dome)
            penetrating = nodes[in_cap, 2] < z_dome
            if np.any(penetrating):
                idx_pen = np.where(in_cap)[0][penetrating]
                nodes[idx_pen, 2] = z_dome[penetrating]
                vel[idx_pen, 2] = np.maximum(0.0, vel[idx_pen, 2])

        # Unilateral Terrain + Wall/Obstacle Draping Contact Floor
        below_floor = (~fixed_mask) & (nodes[:, 2] < obs_floor_z)
        if np.any(below_floor):
            nodes[below_floor, 2] = obs_floor_z[below_floor]
            vel[below_floor, 2] = np.maximum(0.0, vel[below_floor, 2])
            f_unbal[below_floor, 2] = np.maximum(0.0, f_unbal[below_floor, 2])

        cap_forces_xyz = cur_cap_f

        # Keep pinned perimeter anchors exact
        for fi, xyz in fixed_map.items():
            nodes[fi] = xyz

        ke = 0.5 * float(np.sum(mass * np.sum(vel * vel, axis=1)))
        if ke < prev_ke and it > 25:
            vel *= 0.25
        prev_ke = ke

        free_res = np.linalg.norm(f_unbal[~fixed_mask], axis=1)
        f_scale = max(float(np.mean(area0)) * max(fabric_model.prestress_min_kn_m * 3.0, 1.0), 0.5)
        residual_ratio = float(np.mean(free_res) / f_scale) if len(free_res) else 0.0
        if progress_cb is not None and (it == 1 or it % 50 == 0):
            pct = pct_start + int((pct_end - pct_start) * min(1.0, float(it) / float(max(max_iterations, 1))))
            p_eps = float(np.percentile(tri_stretch_pct, 98.5)) if len(tri_stretch_pct) else 0.0
            progress_cb(
                pct,
                f"Knitted DR iter {it}/{max_iterations}: residual={residual_ratio:.2e}, peak strain={p_eps:.1f}%",
            )
        if it > 90 and residual_ratio < tol:
            if progress_cb is not None:
                p_eps = float(np.percentile(tri_stretch_pct, 98.5)) if len(tri_stretch_pct) else 0.0
                progress_cb(
                    pct_end,
                    f"Knitted DR converged at iter {it}: residual={residual_ratio:.2e}, peak strain={p_eps:.1f}%",
                )
            break

    return nodes, tri_stretch_pct, cap_forces_xyz, residual_ratio, iters_done


def _walk_boundary_offset_xyz(
    node_idx: int,
    offset_m: float,
    direction: int,
    nodes: np.ndarray,
    boundary_loop: List[int],
    corner_set: set,
) -> Optional[Tuple[float, float, float]]:
    """Walk along the deformed CCW boundary loop from node_idx by +/- offset_m without crossing corners."""
    if not boundary_loop or node_idx not in boundary_loop:
        return None
    n_b = len(boundary_loop)
    pos = boundary_loop.index(node_idx)
    rem = abs(float(offset_m))
    cur_pos = pos
    cur_pt = nodes[boundary_loop[cur_pos]]
    steps = 0
    while rem > 1.0e-4 and steps < n_b // 2:
        nxt_pos = (cur_pos + direction) % n_b
        nxt_idx = boundary_loop[nxt_pos]
        nxt_pt = nodes[nxt_idx]
        seg = nxt_pt - cur_pt
        seg_len = float(np.linalg.norm(seg[:2]))
        if seg_len < 1.0e-6:
            cur_pos = nxt_pos
            steps += 1
            continue
        if rem <= seg_len or (nxt_idx in corner_set):
            frac = min(1.0, rem / seg_len)
            if nxt_idx in corner_set and frac > 0.72:
                frac = 0.72
            pt = cur_pt + seg * frac
            return (float(pt[0]), float(pt[1]), float(pt[2]))
        rem -= seg_len
        cur_pos = nxt_pos
        cur_pt = nxt_pt
        steps += 1
    return (float(cur_pt[0]), float(cur_pt[1]), float(cur_pt[2]))


def _build_500mm_perimeter_patches(
    nodes: np.ndarray,
    boundary_loop: List[int],
    anchor_checks: List[StretchAnchorLoadCheck],
    side_poles: List[StretchPoleSpec],
    config: StretchTentConfig,
    triangles: Optional[np.ndarray] = None,
) -> List[StretchPerimeterPatch]:
    """Generate physical 500 mm 3-layer HF-welded perimeter webbing patches around the canopy hem.

    Guarantees:
      - Every outer pole and corner sits directly ON a rim patch (0.0 mm offset).
      - Every 3-leg V-bridle flanking leg clips onto the exact patch immediately adjacent to the pole (±500 mm).
      - All intermediate open-bay rim patches are spaced cleanly at ~500 mm intervals along the deformed rim.
      - Each patch captures the exact 3D surface tangent, inward canopy slope, and surface normal from adjacent triangles.
    """
    if len(boundary_loop) < 4:
        return []
    spacing = max(0.35, min(1.0, float(getattr(config, "lug_spacing_m", 0.5) or 0.5)))
    if spacing > 1.2:
        spacing = 0.5  # Always represent 500 mm perimeter lug stations accurately
    b_pts = np.asarray([nodes[i] for i in boundary_loop] + [nodes[boundary_loop[0]]], dtype=np.float64)
    diffs = np.diff(b_pts, axis=0)
    seg_lens = np.linalg.norm(diffs[:, :2], axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg_lens)])
    total_len = float(cum[-1])
    if total_len < 1.0:
        return []

    n_seg = len(seg_lens)
    is_custom_shape = bool(getattr(config, "custom_polygon_pts_m", []) or []) or config.shape in ("octa", "polygon", "manta")
    edge_off_mm = 425.0 if is_custom_shape else 500.0

    # Build exact 3D local canopy surface frame (inward_u, tangent_u, surface_normal_u) for each boundary segment
    tri_edge_opp: Dict[Tuple[int, int], List[int]] = {}
    if triangles is not None and len(triangles) > 0:
        tri_arr = np.asarray(triangles, dtype=np.int64)
        for tri in tri_arr:
            a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
            for u, v, opp in ((a, b, c), (b, c, a), (c, a, b)):
                key = (u, v) if u < v else (v, u)
                tri_edge_opp.setdefault(key, []).append(opp)

    b_set = set(int(idx) for idx in boundary_loop)
    int_indices = np.asarray([idx for idx in range(len(nodes)) if idx not in b_set], dtype=np.int64)
    centroid_3d = np.mean(nodes, axis=0)

    def _orthonormal_frame(inw_v: np.ndarray, tang_v: np.ndarray, surf_n_hint: Optional[np.ndarray] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        t_u = np.asarray(tang_v, dtype=np.float64)
        t_m = float(np.linalg.norm(t_u))
        t_u = t_u / t_m if t_m > 1.0e-8 else np.array([1.0, 0.0, 0.0])
        inw = np.asarray(inw_v, dtype=np.float64)
        inw = inw - float(np.dot(inw, t_u)) * t_u
        inw_m = float(np.linalg.norm(inw))
        if inw_m < 1.0e-7:
            inw = np.array([-t_u[1], t_u[0], 0.0], dtype=np.float64)
            inw_m = max(1.0e-7, float(np.linalg.norm(inw)))
        inw_u = inw / inw_m
        n_surf = np.cross(inw_u, t_u)
        n_m = float(np.linalg.norm(n_surf))
        n_u = n_surf / n_m if n_m > 1.0e-8 else np.array([0.0, 0.0, 1.0])
        if surf_n_hint is not None:
            if float(np.dot(n_u, surf_n_hint)) < 0.0:
                n_u = -n_u
        elif n_u[2] < 0.0:
            n_u = -n_u
        t_u = np.cross(n_u, inw_u)
        t_u = t_u / max(1.0e-8, float(np.linalg.norm(t_u)))
        return inw_u, t_u, n_u

    seg_frames: List[Tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    for seg_i in range(n_seg):
        na = int(boundary_loop[seg_i])
        nb = int(boundary_loop[(seg_i + 1) % n_seg])
        mid_seg = 0.5 * (b_pts[seg_i] + b_pts[seg_i + 1])
        t_raw = b_pts[seg_i + 1] - b_pts[seg_i]
        opp_list = tri_edge_opp.get((na, nb) if na < nb else (nb, na), [])
        if opp_list:
            p_int = np.mean(nodes[np.asarray(opp_list, dtype=np.int64)], axis=0)
        elif len(int_indices) > 0:
            pts_int = nodes[int_indices]
            dists2 = np.sum((pts_int - mid_seg) ** 2, axis=1)
            p_int = pts_int[int(np.argmin(dists2))]
        else:
            p_int = centroid_3d
        v_int = p_int - mid_seg
        seg_frames.append(_orthonormal_frame(v_int, t_raw))

    def _frame_at(seg_i: int, t_loc: float, role_hint: str = "lug") -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]:
        inw0, tan0, nrm0 = seg_frames[seg_i]
        if role_hint == "corner_patch":
            # Blend incoming & outgoing edge frames at the corner vertex along the 3D sloped corner bisector
            if t_loc <= 0.5:
                other_i = (seg_i - 1) % n_seg
            else:
                other_i = (seg_i + 1) % n_seg
            inw1, tan1, nrm1 = seg_frames[other_i]
            inw_mix = inw0 + inw1
            nrm_mix = nrm0 + nrm1
            if float(np.linalg.norm(inw_mix)) > 1.0e-5 and float(np.linalg.norm(nrm_mix)) > 1.0e-5:
                nrm_c = nrm_mix / float(np.linalg.norm(nrm_mix))
                inw_c = inw_mix - float(np.dot(inw_mix, nrm_c)) * nrm_c
                if float(np.linalg.norm(inw_c)) > 1.0e-5:
                    inw_c = inw_c / float(np.linalg.norm(inw_c))
                    tan_c = np.cross(nrm_c, inw_c)
                    tan_c = tan_c / max(1.0e-8, float(np.linalg.norm(tan_c)))
                    return (
                        (float(tan_c[0]), float(tan_c[1]), float(tan_c[2])),
                        (float(inw_c[0]), float(inw_c[1]), float(inw_c[2])),
                        (float(nrm_c[0]), float(nrm_c[1]), float(nrm_c[2])),
                    )
        else:
            # Smoothly interpolate adjacent curve segments across smooth arches (not across sharp corners)
            if t_loc < 0.25:
                nbr_i = (seg_i - 1) % n_seg
                w_nbr = (0.25 - t_loc) / 0.5
            elif t_loc > 0.75:
                nbr_i = (seg_i + 1) % n_seg
                w_nbr = (t_loc - 0.75) / 0.5
            else:
                nbr_i = seg_i
                w_nbr = 0.0
            if nbr_i != seg_i and w_nbr > 0.0:
                inw1, tan1, nrm1 = seg_frames[nbr_i]
                if float(np.dot(inw0, inw1)) > 0.85:
                    nrm_m = (1.0 - w_nbr) * nrm0 + w_nbr * nrm1
                    nrm_m = nrm_m / max(1.0e-8, float(np.linalg.norm(nrm_m)))
                    inw_m = (1.0 - w_nbr) * inw0 + w_nbr * inw1
                    tan_m = (1.0 - w_nbr) * tan0 + w_nbr * tan1
                    inw_f, tan_f, nrm_f = _orthonormal_frame(inw_m, tan_m, surf_n_hint=nrm_m)
                    return (
                        (float(tan_f[0]), float(tan_f[1]), float(tan_f[2])),
                        (float(inw_f[0]), float(inw_f[1]), float(inw_f[2])),
                        (float(nrm_f[0]), float(nrm_f[1]), float(nrm_f[2])),
                    )
        return (
            (float(tan0[0]), float(tan0[1]), float(tan0[2])),
            (float(inw0[0]), float(inw0[1]), float(inw0[2])),
            (float(nrm0[0]), float(nrm0[1]), float(nrm0[2])),
        )

    def _eval_at_s(s_val: float) -> Tuple[np.ndarray, Tuple[float, float], str, int, float]:
        s_mod = s_val % total_len
        seg_i = min(n_seg - 1, int(np.searchsorted(cum, s_mod, side="right")) - 1)
        seg_i = max(0, seg_i)
        ds_seg = float(seg_lens[seg_i])
        t = (s_mod - float(cum[seg_i])) / ds_seg if ds_seg > 1.0e-6 else 0.0
        pt = b_pts[seg_i] + diffs[seg_i] * t
        tx, ty = float(diffs[seg_i, 0]), float(diffs[seg_i, 1])
        tmag = math.hypot(tx, ty)
        nrm = (ty / tmag, -tx / tmag) if tmag > 1.0e-6 else (0.0, 1.0)
        if abs(nrm[0]) >= abs(nrm[1]):
            sname = "east" if nrm[0] > 0 else "west"
        else:
            sname = "north" if nrm[1] > 0 else "south"
        return pt, nrm, sname, seg_i, t

    def _project_xyz_to_s(xyz: Tuple[float, float, float]) -> Tuple[float, Tuple[float, float], str, int, float]:
        q = np.array([float(xyz[0]), float(xyz[1])], dtype=np.float64)
        best_d2 = 1.0e18
        best_s = 0.0
        best_i = 0
        best_t = 0.0
        for i_seg in range(n_seg):
            p0 = b_pts[i_seg, :2]
            dv = diffs[i_seg, :2]
            l2 = float(dv[0] * dv[0] + dv[1] * dv[1])
            t = max(0.0, min(1.0, float(np.dot(q - p0, dv)) / l2)) if l2 > 1.0e-9 else 0.0
            proj = p0 + dv * t
            d2 = float(np.sum((q - proj) ** 2))
            if d2 < best_d2:
                best_d2 = d2
                best_s = float(cum[i_seg]) + t * float(seg_lens[i_seg])
                best_i = i_seg
                best_t = t
        tx, ty = float(diffs[best_i, 0]), float(diffs[best_i, 1])
        tmag = math.hypot(tx, ty)
        nrm = (ty / tmag, -tx / tmag) if tmag > 1.0e-6 else (0.0, 1.0)
        if abs(nrm[0]) >= abs(nrm[1]):
            sname = "east" if nrm[0] > 0 else "west"
        else:
            sname = "north" if nrm[1] > 0 else "south"
        return best_s % total_len, nrm, sname, best_i, best_t

    role_prio = {
        "corner_patch": 5,
        "coupled_seam": 4,
        "pole_patch": 3,
        "bridle_patch": 2,
        "ground_tie": 1,
        "lug": 0,
    }
    raw_pins: List[Tuple[float, Tuple[float, float, float], Tuple[float, float], str, str, int, float]] = []
    for ac in anchor_checks:
        top_xyz = (float(ac.top_xyz_m[0]), float(ac.top_xyz_m[1]), float(ac.top_xyz_m[2]))
        if ac.anchor_kind in ("corner_45", "corner_ortho_x", "corner_ortho_y"):
            s_p, nrm_p, sn_p, si_p, tl_p = _project_xyz_to_s(top_xyz)
            raw_pins.append((s_p, top_xyz, nrm_p, sn_p, "corner_patch", si_p, tl_p))
        elif ac.anchor_kind == "coupled_seam":
            s_p, nrm_p, sn_p, si_p, tl_p = _project_xyz_to_s(top_xyz)
            raw_pins.append((s_p, top_xyz, nrm_p, sn_p, "coupled_seam", si_p, tl_p))
        elif ac.anchor_kind == "ground_tie":
            s_p, nrm_p, sn_p, si_p, tl_p = _project_xyz_to_s(top_xyz)
            raw_pins.append((s_p, top_xyz, nrm_p, sn_p, "ground_tie", si_p, tl_p))
        elif ac.anchor_kind == "side_guy":
            s_p, nrm_p, sn_p, si_p, tl_p = _project_xyz_to_s(top_xyz)
            raw_pins.append((s_p, top_xyz, nrm_p, sn_p, "pole_patch", si_p, tl_p))
        if ac.bridle_left_xyz_m is not None:
            bl = (float(ac.bridle_left_xyz_m[0]), float(ac.bridle_left_xyz_m[1]), float(ac.bridle_left_xyz_m[2]))
            s_b, nrm_b, sn_b, si_b, tl_b = _project_xyz_to_s(bl)
            raw_pins.append((s_b, bl, nrm_b, sn_b, "bridle_patch", si_b, tl_b))
        if ac.bridle_right_xyz_m is not None:
            br = (float(ac.bridle_right_xyz_m[0]), float(ac.bridle_right_xyz_m[1]), float(ac.bridle_right_xyz_m[2]))
            s_b, nrm_b, sn_b, si_b, tl_b = _project_xyz_to_s(br)
            raw_pins.append((s_b, br, nrm_b, sn_b, "bridle_patch", si_b, tl_b))
    for sp in side_poles:
        sp_xyz = (float(sp.x_m), float(sp.y_m), float(sp.height_m))
        s_p, nrm_p, sn_p, si_p, tl_p = _project_xyz_to_s(sp_xyz)
        pt_rim, _, _, si_r, tl_r = _eval_at_s(s_p)
        raw_pins.append((s_p, (float(pt_rim[0]), float(pt_rim[1]), float(pt_rim[2])), nrm_p, sn_p, "pole_patch", si_r, tl_r))

    # Deduplicate overlapping pinned stations (e.g. dual 90° corner guys sharing one corner patch), preserving highest priority role
    raw_pins.sort(key=lambda item: item[0])
    pinned: List[Tuple[float, Tuple[float, float, float], Tuple[float, float], str, str, int, float]] = []
    for item in raw_pins:
        merged = False
        for idx_p, ex in enumerate(pinned):
            d_arc = min(abs(item[0] - ex[0]), total_len - abs(item[0] - ex[0]))
            if d_arc < 0.18:
                if role_prio.get(item[4], 0) > role_prio.get(ex[4], 0):
                    pinned[idx_p] = item
                merged = True
                break
        if not merged:
            pinned.append(item)

    if len(pinned) < 2:
        # Fallback uniform 500 mm loop
        n_lugs = max(8, int(round(total_len / spacing)))
        patches_fb: List[StretchPerimeterPatch] = []
        for k in range(n_lugs):
            pt, nrm, sname, si_k, tl_k = _eval_at_s((k * total_len) / float(n_lugs))
            tan_f, inw_f, snrm_f = _frame_at(si_k, tl_k, "lug")
            patches_fb.append(
                StretchPerimeterPatch(
                    f"L{k+1}",
                    sname,
                    k + 1,
                    float(pt[0]),
                    float(pt[1]),
                    float(pt[2]),
                    nrm,
                    "lug",
                    tangent_xyz=tan_f,
                    inward_xyz=inw_f,
                    surface_normal_xyz=snrm_f,
                    edge_offset_mm=edge_off_mm,
                )
            )
        return patches_fb

    pinned.sort(key=lambda item: item[0])
    # Stretched physical spacing tracks actual sheet pre-stretch (~1.08-1.12× 500 mm)
    eff_spacing = spacing * (1.0 + 0.01 * max(0.0, min(18.0, float(getattr(config, "pre_stretch_pct", 12.0)))))
    patches: List[StretchPerimeterPatch] = []
    lug_num = 0
    n_pins = len(pinned)
    for i_p in range(n_pins):
        s_a, xyz_a, nrm_a, sn_a, role_a, si_a, tl_a = pinned[i_p]
        s_b = pinned[(i_p + 1) % n_pins][0]
        ds_span = (s_b - s_a) if i_p < n_pins - 1 else (total_len - s_a + s_b)
        tan_a, inw_a, snrm_a = _frame_at(si_a, tl_a, role_a)
        lug_num += 1
        patches.append(
            StretchPerimeterPatch(
                patch_id=f"L{lug_num}",
                side=sn_a,
                lug_index=lug_num,
                x_m=float(xyz_a[0]),
                y_m=float(xyz_a[1]),
                z_m=float(xyz_a[2]),
                normal_xy=nrm_a,
                role=role_a,
                tangent_xyz=tan_a,
                inward_xyz=inw_a,
                surface_normal_xyz=snrm_a,
                edge_offset_mm=edge_off_mm,
            )
        )
        # Only insert intermediate 500 mm lug patches when span exceeds ~1.45× patch spacing
        # (so pole_patch <-> adjacent bridle_patch at 500 mm has ZERO patches in between!)
        if ds_span > 1.45 * eff_spacing:
            n_sub = max(2, int(round(ds_span / eff_spacing)))
            for m_i in range(1, n_sub):
                pt_m, nrm_m, sn_m, si_m, tl_m = _eval_at_s(s_a + (m_i * ds_span) / float(n_sub))
                tan_m, inw_m, snrm_m = _frame_at(si_m, tl_m, "lug")
                lug_num += 1
                patches.append(
                    StretchPerimeterPatch(
                        patch_id=f"L{lug_num}",
                        side=sn_m,
                        lug_index=lug_num,
                        x_m=float(pt_m[0]),
                        y_m=float(pt_m[1]),
                        z_m=float(pt_m[2]),
                        normal_xy=nrm_m,
                        role="lug",
                        tangent_xyz=tan_m,
                        inward_xyz=inw_m,
                        surface_normal_xyz=snrm_m,
                        edge_offset_mm=edge_off_mm,
                    )
                )
    return patches


def _build_storm_belts(
    config: StretchTentConfig,
    nodes: np.ndarray,
    terrain: SiteTerrainConfig,
    obstacles: List[SiteObstacleSpec],
) -> List[StretchStormBeltSpec]:
    """Build transverse over-canopy 6000 daN PES safety storm belt paths riding 30 mm above canopy."""
    n_sb = int(getattr(config, "storm_belt_count", 0) or 0)
    if not (n_sb > 0 or config.include_storm_belts or config.shape == "joined_twin") or len(nodes) == 0:
        return []
    w = float(config.width_m)
    l = float(config.length_m)
    g_out = max(1.5, float(config.guy_offset_m))

    # Choose belt X paths aligned with bays / outer pole bays without crossing over king pole domes directly
    if n_sb == 1:
        x_paths = [(0.0, 0.0)]
    elif n_sb > 1:
        x_paths = [(round(float(xv), 2), round(float(xv), 2)) for xv in np.linspace(-0.34 * w, 0.34 * w, n_sb)]
    elif config.shape == "joined_twin":
        if w >= 26.0:
            x_paths = [(-0.24 * w, -0.24 * w), (0.0, 0.0), (0.24 * w, 0.24 * w)]
        else:
            x_paths = [(-0.26 * w, -0.10 * w), (0.26 * w, 0.10 * w)]
    else:
        x_paths = [(-0.16 * w, -0.16 * w), (0.16 * w, 0.16 * w)] if w >= 12.0 else [(0.0, 0.0)]

    n_xy = nodes[:, :2]
    n_z = nodes[:, 2]
    belts: List[StretchStormBeltSpec] = []
    for idx_b, (x0, x1) in enumerate(x_paths, start=1):
        # Match actual canopy Y span at x0..x1 (cleanly handles sloped Žižkov trapezoids & polygons!)
        near_mask0 = np.abs(n_xy[:, 0] - x0) <= max(1.8, 0.14 * w)
        near_mask1 = np.abs(n_xy[:, 0] - x1) <= max(1.8, 0.14 * w)
        y_start = float(np.min(n_xy[near_mask0, 1])) if np.any(near_mask0) else -0.50 * l
        y_end = float(np.max(n_xy[near_mask1, 1])) if np.any(near_mask1) else 0.50 * l
        xs_line = np.linspace(x0, x1, 15)
        ys_line = np.linspace(y_start, y_end, 15)
        arch_pts: List[Tuple[float, float, float]] = []
        for xk, yk in zip(xs_line, ys_line):
            d2 = np.sum((n_xy - np.array([xk, yk])) ** 2, axis=1) + 0.08
            near = np.argsort(d2)[:4]
            weights = 1.0 / d2[near]
            z_surf = float(np.sum(weights * n_z[near]) / np.sum(weights))
            arch_pts.append((float(xk), float(yk), z_surf + 0.032))

        z_g0 = eval_terrain_z(float(x0), y_start - g_out, terrain, obstacles)
        z_g1 = eval_terrain_z(float(x1), y_end + g_out, terrain, obstacles)
        belts.append(
            StretchStormBeltSpec(
                belt_id=f"SB{idx_b}",
                start_anchor_xyz_m=(float(x0), y_start - g_out, z_g0),
                end_anchor_xyz_m=(float(x1), y_end + g_out, z_g1),
                arch_points_xyz_m=arch_pts,
                is_coupled_seam=(config.shape == "joined_twin" and abs(x0) < 0.05 and abs(x1) < 0.05),
                tension_kn=3.2,
            )
        )
    return belts


def _extract_ga_xy(ov: Any) -> Optional[Tuple[float, float]]:
    """Extract (x_m, y_m) from ground_anchor_overrides entry (accepts [x, y] list/tuple or {x_m, y_m} dict)."""
    if isinstance(ov, (list, tuple)) and len(ov) >= 2:
        return float(ov[0]), float(ov[1])
    if isinstance(ov, dict) and "x_m" in ov and "y_m" in ov:
        return float(ov["x_m"]), float(ov["y_m"])
    return None


def _resolve_station_guy_specs(
    sname: str,
    z_val: float,
    is_corner: bool,
    base_nrm: Tuple[float, float],
    config: StretchTentConfig,
    t_guy_kn: float,
) -> List[Tuple[str, Tuple[float, float], float, bool, float]]:
    """Return canonical [(anchor_kind, unit_dir_xy, dist_out_m, force_two_peg, t_kn), ...] for one hem station."""
    guy_out = float(config.guy_offset_m)
    corner_mode = str(getattr(config, "corner_guy_mode", "auto") or "auto")
    pegs_mode = str(getattr(config, "pegs_per_guy", "auto") or "auto")
    specs_to_emit: List[Tuple[str, Tuple[float, float], float, bool, float]] = []
    if sname == "coupled_seam":
        specs_to_emit.append(("coupled_seam", base_nrm, max(1.5, guy_out), pegs_mode != "one_peg", t_guy_kn * 1.15))
    elif is_corner and corner_mode in ("single_rope_1peg", "single_rope_2peg"):
        # User-selected single 45° diagonal corner rope (works for both corners-down and raised corners!)
        if z_val <= 1.0:
            corner_dist = 0.95 if config.shape in ("f_series", "octa") else max(0.85, min(guy_out * 0.72, 2.15))
        else:
            corner_dist = max(1.5, guy_out)
        force_2p = corner_mode == "single_rope_2peg"
        specs_to_emit.append(("corner_45", base_nrm, corner_dist, force_2p, t_guy_kn * 1.05))
    elif is_corner and z_val <= 1.0:
        corner_dist = 0.95 if config.shape in ("f_series", "octa") else max(0.85, min(guy_out * 0.72, 2.15))
        specs_to_emit.append(("corner_45", base_nrm, corner_dist, pegs_mode != "one_peg", t_guy_kn * 1.05))
    elif is_corner and z_val > 1.0:
        if config.shape in ("rect", "joined_twin", "manta", "f_series") and any(k in sname for k in ("north", "south")):
            ux = -1.0 if "west" in sname else 1.0
            uy = -1.0 if "south" in sname else 1.0
            specs_to_emit.append(("corner_ortho_x", (ux, 0.0), max(1.5, guy_out), pegs_mode != "one_peg", t_guy_kn * 0.65))
            specs_to_emit.append(("corner_ortho_y", (0.0, uy), max(1.5, guy_out), pegs_mode != "one_peg", t_guy_kn * 0.65))
        else:
            ang0 = math.atan2(base_nrm[1], base_nrm[0])
            for d_ang, tag in ((-0.39, "corner_ortho_x"), (0.39, "corner_ortho_y")):
                specs_to_emit.append((tag, (math.cos(ang0 + d_ang), math.sin(ang0 + d_ang)), max(1.5, guy_out), pegs_mode != "one_peg", t_guy_kn * 0.65))
    elif z_val <= 0.6:
        specs_to_emit.append(("ground_tie", base_nrm, 0.38, False, max(0.75, t_guy_kn * 0.55)))
    else:
        specs_to_emit.append(("side_guy", base_nrm, max(1.5, guy_out), pegs_mode == "two_pegs", t_guy_kn))
    return specs_to_emit


def solve_stretch_form_finding(
    config: StretchTentConfig,
    max_iterations: int = 340,
    warm_nodes: Optional[np.ndarray] = None,
    live_preview: bool = False,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> StretchFormFindingResult:
    """Realistic semi-elastic 4-way/2-way knitted stretch-tent form-finding & stability simulator.

    Models:
      1. Nonlinear J-shaped knitted loop-locking fabric (~18-22% compliant shaping -> 15-25x stiff lock-up).
      2. 3-stage rigging sequence (Stage 1 Staked -> Stage 2 Poles Lifted -> Stage 3 Ratchet Locked).
      3. Frictional mushroom-cap sliding contact, 360° overflow wrap-angle, field spacing rules (>= 5 m)
         & height-to-border rules (~3.5 m @ 5 m -> 5.0 m @ 7.5 m), and pole lean/slip prediction.
      4. Authentic 500 mm side patches, 3-leg V-bridle window guys, perpendicular side guys, 45° / dual 90°
         corner guys, 1.5 m-inset closed-side Soldier Poles & 6000 daN Safety Storm Belts.
      5. Non-flat site terrain, nonlinear wind-gust pole-unload check & coupled rain ponding FSI check.
    """
    _cb = None if live_preview else progress_cb

    def _emit(pct: int, msg: str) -> None:
        if _cb is not None:
            _cb(pct, msg)

    mat = get_membrane_material(config.fabric_id)
    fmodel = get_knitted_fabric_model(config.fabric_id)
    terrain = config.terrain
    obstacles = config.obstacles or []
    stage = max(1, min(3, int(getattr(config, "rigging_stage", 3))))
    ga_overrides: Dict[str, Any] = dict(getattr(config, "ground_anchor_overrides", None) or {})
    _emit(
        5,
        f"Building Stretch Tent '{config.preset_id}' ({config.width_m:.1f}×{config.length_m:.1f} m, "
        f"{len(config.poles)} center poles, style={config.rigging_style}, stage={stage}/3)...",
    )

    (
        ref_xy,
        triangles,
        boundary_loop,
        gutter_nodes,
        side_poles,
        boundary_anchors,
        extra_fixed_pins,
        soldier_poles,
        station_id_map,
    ) = _build_flat_stretch_sheet(config)

    inset_pct_cfg = max(0.0, min(16.0, float(getattr(config, "border_inset_pct", 7.5))))
    t_border_rope_cfg = max(0.35, float(getattr(config, "border_rope_tension_kn", 2.4)))
    ref_inset_depth_mm = 0.0
    if config.catenary_boundary_rope and inset_pct_cfg > 0.2:
        ref_xy, ref_inset_depth_mm = _apply_border_inset_cut_to_ref_xy(
            ref_xy=ref_xy,
            boundary_loop=boundary_loop,
            boundary_anchors=boundary_anchors,
            inset_pct=inset_pct_cfg,
            shape=config.shape,
        )

    n_nodes = len(ref_xy)
    n_tris = len(triangles)
    eave_h = float(config.eave_height_m)

    # 3-Stage Rigging Sequence scaling
    pole_lift_scale = 0.0 if stage == 1 else 1.0
    ratchet_frac = 0.18 if stage == 1 else (0.45 if stage == 2 else 1.0)
    eff_pre_stretch_pct = float(config.pre_stretch_pct) * ratchet_frac
    pre_scale = 1.0 + 0.01 * max(0.0, min(22.0, eff_pre_stretch_pct))

    # Initial 3D coordinates over terrain
    nodes = np.zeros((n_nodes, 3), dtype=np.float64)
    nodes[:, :2] = ref_xy * pre_scale
    obs_floor_z, _ = compute_obstacle_contact_floor(nodes[:, :2], terrain, obstacles)

    # Anchor elevations ride directly on real 3D ground terrain z_ground(x, y)!
    anchor_xy_list = []
    anchor_z_list = []
    fixed_map: Dict[int, np.ndarray] = {}
    anchor_labels: Dict[int, str] = {}
    anchor_meta_by_ni: Dict[int, Tuple[str, float, bool]] = {
        ni: (sname, z_rel, is_c) for ni, sname, z_rel, is_c in boundary_anchors
    }
    sp_by_station: Dict[str, StretchPoleSpec] = {sp.station_id: sp for sp in side_poles if sp.station_id}
    all_fixed_pins: List[Tuple[int, str, float, bool]] = list(boundary_anchors) + [
        (ni, "arch_hem", zv, False) for ni, zv in extra_fixed_pins
    ]
    n0_w = float(mat.default_prestress_warp_kn_m)
    n0_f = float(mat.default_prestress_weft_kn_m)
    for ni, sname, z_rel, is_c in all_fixed_pins:
        xy0 = ref_xy[ni]
        eff_z_rel = 0.15 if stage == 1 else z_rel
        drop_frac = max(0.0, min(1.0, (eave_h - eff_z_rel) / max(eave_h, 1.0)))
        pull_scale = pre_scale - 0.065 * drop_frac
        ax = float(xy0[0] * pull_scale)
        ay = float(xy0[1] * pull_scale)

        # Subtle elastic edge coupling if the user relocated ground anchors for this station
        if ga_overrides and ni in anchor_meta_by_ni:
            st_id = station_id_map.get(ni, f"{sname}_{ni}")
            base_nrm = _edge_outward_normal_xy(sname, ni, ref_xy, boundary_loop, config.shape)
            sp_pre = sp_by_station.get(st_id)
            if sp_pre is not None and math.hypot(sp_pre.normal_xy[0], sp_pre.normal_xy[1]) > 1e-6:
                base_nrm = (float(sp_pre.normal_xy[0]), float(sp_pre.normal_xy[1]))
            pre_specs = _resolve_station_guy_specs(sname, eff_z_rel, is_c, base_nrm, config, 1.5)
            dx_sum, dy_sum, n_ov = 0.0, 0.0, 0
            for a_kind, u_dir, dist_out, _ftp, _tkn in pre_specs:
                ov_xy = _extract_ga_xy(ga_overrides.get(f"{st_id}:{a_kind}"))
                if ov_xy is not None:
                    def_gx = ax + u_dir[0] * dist_out
                    def_gy = ay + u_dir[1] * dist_out
                    dx_sum += ov_xy[0] - def_gx
                    dy_sum += ov_xy[1] - def_gy
                    n_ov += 1
            if n_ov > 0:
                dx_pull = (dx_sum / n_ov) * 0.055
                dy_pull = (dy_sum / n_ov) * 0.055
                d_mag = math.hypot(dx_pull, dy_pull)
                if d_mag > 0.18:
                    dx_pull *= 0.18 / d_mag
                    dy_pull *= 0.18 / d_mag
                ax += dx_pull
                ay += dy_pull

        zg_anc = eval_terrain_z(ax, ay, terrain, obstacles)
        az = zg_anc + eff_z_rel
        nodes[ni, 0] = ax
        nodes[ni, 1] = ay
        nodes[ni, 2] = az
        fixed_map[ni] = nodes[ni].copy()
        if ni in anchor_meta_by_ni:
            anchor_labels[ni] = f"Lug_{sname}_{ni}"
        anchor_xy_list.append([ax, ay])
        anchor_z_list.append(az)

    anchor_xy = np.asarray(anchor_xy_list, dtype=np.float64)
    anchor_z = np.asarray(anchor_z_list, dtype=np.float64)
    for i in range(n_nodes):
        if i in fixed_map:
            continue
        d2 = np.sum((anchor_xy - nodes[i, :2]) ** 2, axis=1) + 0.25
        w_idw = 1.0 / d2
        nodes[i, 2] = max(obs_floor_z[i], float(np.sum(w_idw * anchor_z) / np.sum(w_idw)))

    # Smooth dome pre-lift over internal King & Queen push-up poles + closed-side Soldier Poles
    internal_poles = [p for p in config.poles if p.role in ("king", "queen")]
    pole_contact_data: List[Tuple[Any, float, float, float, float]] = []
    for p in internal_poles + list(soldier_poles):
        zg_p = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
        z_cap_top = zg_p + float(p.height_m) * pole_lift_scale
        if stage > 1:
            r2 = (nodes[:, 0] - p.x_m) ** 2 + (nodes[:, 1] - p.y_m) ** 2
            if p.role == "soldier":
                sig2 = 1.4
            elif len(internal_poles) >= 3:
                # Spacing-aware dome radius so 6..30+ center poles create crisp individual peaks
                d_edge = max(1.8, min(0.5 * config.width_m - abs(p.x_m), 0.5 * config.length_m - abs(p.y_m)))
                d_peers = [
                    math.hypot(p.x_m - q.x_m, p.y_m - q.y_m)
                    for q in internal_poles
                    if q is not p
                ]
                d_near = min([d_edge] + d_peers) if d_peers else d_edge
                sig2 = max(2.2, min((0.28 * min(config.width_m, config.length_m)) ** 2, (0.62 * max(d_near, 2.2)) ** 2))
            else:
                sig2 = max(3.5, (0.28 * min(config.width_m, config.length_m)) ** 2)
            bell = np.exp(-r2 / sig2)
            target_z = nodes[:, 2] + bell * np.maximum(0.0, z_cap_top - nodes[:, 2])
            nodes[:, 2] = np.maximum(nodes[:, 2], target_z)
            r_phys = p.dome_radius_m
            r_contact = max(0.30 if p.role == "soldier" else 0.38, r_phys * 3.1)
            mu_cap = fmodel.cap_friction_alu if p.top_cap == "alu_mushroom_250" else fmodel.cap_friction_rubber
            pole_contact_data.append((p, r_phys, r_contact, z_cap_top, mu_cap))

    # Gutter valley nodes on twin joined tents stay cleanly aligned over terrain
    gut_z_target = max(2.1, eave_h - 0.12) + (eval_terrain_z(0.0, 0.0, terrain, obstacles) if gutter_nodes else 0.0)
    if gutter_nodes and stage > 1:
        for gi in gutter_nodes:
            nodes[gi, 2] = min(nodes[gi, 2], gut_z_target)

    # Warm-start from previous equilibrated canopy during interactive dragging (<50 ms live updates)
    if (
        warm_nodes is not None
        and isinstance(warm_nodes, np.ndarray)
        and warm_nodes.shape == (n_nodes, 3)
        and np.all(np.isfinite(warm_nodes))
    ):
        nodes_init_dr = warm_nodes.copy()
        d_anchor = np.zeros((n_nodes, 3), dtype=np.float64)
        w_sum = np.zeros(n_nodes, dtype=np.float64) + 1e-6
        pts_all = nodes_init_dr[:, :2]
        for fi, fxyz in fixed_map.items():
            delta = fxyz - nodes_init_dr[fi]
            if float(np.dot(delta, delta)) > 1e-8:
                r2_f = np.sum((pts_all - nodes_init_dr[fi, :2]) ** 2, axis=1)
                w_f = np.exp(-r2_f / (3.4 * 3.4))
                d_anchor += w_f[:, None] * delta[None, :]
                w_sum += w_f
        nodes_init_dr += d_anchor / np.maximum(1.0, w_sum)[:, None]
        for fi, fxyz in fixed_map.items():
            nodes_init_dr[fi] = fxyz.copy()
        nodes_init_dr[:, 2] = np.maximum(nodes_init_dr[:, 2], obs_floor_z)
        if stage > 1:
            for p, _r_p, r_c, z_cap_top, _mu in pole_contact_data:
                r2 = (nodes_init_dr[:, 0] - p.x_m) ** 2 + (nodes_init_dr[:, 1] - p.y_m) ** 2
                near_p = r2 <= max(r_c * r_c, 0.45)
                if np.any(near_p):
                    z_cur = float(np.max(nodes_init_dr[near_p, 2]))
                else:
                    idx_near = int(np.argmin(r2))
                    z_cur = float(nodes_init_dr[idx_near, 2])
                dz_pole = z_cap_top - z_cur
                if abs(dz_pole) > 1.0e-4:
                    sig2 = 1.4 if p.role == "soldier" else max(1.8, (0.19 * min(config.width_m, config.length_m)) ** 2)
                    bell = np.exp(-r2 / sig2)
                    nodes_init_dr[:, 2] += bell * dz_pole
            for fi, fxyz in fixed_map.items():
                nodes_init_dr[fi] = fxyz.copy()
        nodes = nodes_init_dr

    # Precompute Constant Strain Triangle basis in flat unstressed sheet XY
    i0 = triangles[:, 0]
    i1 = triangles[:, 1]
    i2 = triangles[:, 2]
    p0_0 = ref_xy[i0]
    p1_0 = ref_xy[i1]
    p2_0 = ref_xy[i2]
    e1_0 = p1_0 - p0_0
    e2_0 = p2_0 - p0_0
    det_j = e1_0[:, 0] * e2_0[:, 1] - e1_0[:, 1] * e2_0[:, 0]
    area0 = np.maximum(0.5 * np.abs(det_j), 1.0e-8)
    inv_2a = 1.0 / np.where(np.abs(det_j) > 1.0e-10, det_j, 1.0e-10)

    dN0_dx = (p1_0[:, 1] - p2_0[:, 1]) * inv_2a
    dN0_dy = (p2_0[:, 0] - p1_0[:, 0]) * inv_2a
    dN1_dx = (p2_0[:, 1] - p0_0[:, 1]) * inv_2a
    dN1_dy = (p0_0[:, 0] - p2_0[:, 0]) * inv_2a
    dN2_dx = (p0_0[:, 1] - p1_0[:, 1]) * inv_2a
    dN2_dy = (p1_0[:, 0] - p0_0[:, 0]) * inv_2a
    grad_sq_sum = dN0_dx**2 + dN0_dy**2 + dN1_dx**2 + dN1_dy**2 + dN2_dx**2 + dN2_dy**2

    # Exact Fabric Self-Weight (e.g. Freeform® F3 Pro 720 g/m²) + 3-Layer Reinforced Border Hem Mass (-Z, kN)
    eff_gsm = float(config.fabric_weight_g_m2) if float(getattr(config, "fabric_weight_g_m2", 0.0)) > 10.0 else float(mat.weight_g_m2)
    g_kn_m2 = (eff_gsm / 1000.0) * 9.81 / 1000.0
    nodal_self_wt_f = np.zeros((n_nodes, 3), dtype=np.float64)
    np.add.at(nodal_self_wt_f[:, 2], i0, -area0 * g_kn_m2 / 3.0)
    np.add.at(nodal_self_wt_f[:, 2], i1, -area0 * g_kn_m2 / 3.0)
    np.add.at(nodal_self_wt_f[:, 2], i2, -area0 * g_kn_m2 / 3.0)

    # Perimeter catenary rope / reinforced 3-layer lug hem parameters + active 3-leg Window V-Bridle ties!
    b_edges_a = np.array(boundary_loop, dtype=np.int32)
    b_edges_b = np.array(boundary_loop[1:] + boundary_loop[:1], dtype=np.int32)
    b_rest = np.linalg.norm(ref_xy[b_edges_b] - ref_xy[b_edges_a], axis=1)
    # 3-layer folded reinforced hem + 500 mm webbing lugs dead weight (~0.55 kg/m scaled by GSM, +0.115 kg/m internal rope)
    hem_kg_m = 0.55 * (eff_gsm / 720.0) + (0.115 if config.catenary_boundary_rope else 0.0)
    hem_kn_m = hem_kg_m * 9.81 / 1000.0
    np.add.at(nodal_self_wt_f[:, 2], b_edges_a, -0.5 * b_rest * hem_kn_m)
    np.add.at(nodal_self_wt_f[:, 2], b_edges_b, -0.5 * b_rest * hem_kn_m)

    fixed_mask = np.zeros(n_nodes, dtype=bool)
    for fi in fixed_map:
        fixed_mask[fi] = True

    # Build coupled 3D Window V-Bridle (4FS00020) tension ties on straight modular tents (replaced by inset arches + internal rope when enabled)
    use_v_bridles_phys = bool(getattr(config, "use_window_v_bridles", True)) and (not config.catenary_boundary_rope)
    v_bridle_ties: List[Tuple[int, np.ndarray, float]] = []
    v_bridle_node_set: set = set()
    v_bridle_pull_map: Dict[int, np.ndarray] = {}
    v_bridle_station_map: Dict[int, Tuple[Optional[int], Optional[int], np.ndarray]] = {}
    bridled_edge_set: set = set()
    stop_anchor_set = {ni for ni, _sn, _zv, _ic in boundary_anchors}
    vb_tension_scale_cfg = ratchet_frac * max(0.0, min(1.25, (float(config.pre_stretch_pct) - 4.0) / 8.0))
    if use_v_bridles_phys and stage > 1:
        for ni, sname, z_val, is_corner in boundary_anchors:
            if is_corner or z_val <= 1.0 or sname == "coupled_seam":
                continue
            u_nrm = _edge_outward_normal_xy(sname, ni, ref_xy, boundary_loop, config.shape)
            pt_p = np.asarray(fixed_map.get(ni, nodes[ni]), dtype=np.float64)
            g_out = max(1.5, float(config.guy_offset_m))
            gx_v = float(pt_p[0] + u_nrm[0] * g_out)
            gy_v = float(pt_p[1] + u_nrm[1] * g_out)
            st_id_v = station_id_map.get(ni, f"{sname}_{ni}")
            ov_v_xy = _extract_ga_xy(ga_overrides.get(f"{st_id_v}:side_guy"))
            if ov_v_xy is not None:
                gx_v, gy_v = ov_v_xy
            gz_v = eval_terrain_z(gx_v, gy_v, terrain, obstacles)
            # True 3D O-ring junction along the main guy line (38% down from pole shackle to ground anchor,
            # matching Freeform Outer Pole Rigging Manual photo 22a & 3D bridle renderer!)
            oring_pull = np.array(
                [
                    0.62 * float(pt_p[0]) + 0.38 * gx_v,
                    0.62 * float(pt_p[1]) + 0.38 * gy_v,
                    0.62 * float(pt_p[2]) + 0.38 * gz_v,
                ],
                dtype=np.float64,
            )
            # Clip 3-leg V-bridle flanking legs onto the exact 500 mm rim patch JUST NEXT TO the outer pole!
            bridle_patch_offset_m = max(0.35, min(0.55, float(getattr(config, "lug_spacing_m", 0.5) or 0.5)))
            if bridle_patch_offset_m > 0.75:
                bridle_patch_offset_m = 0.50
            nl, nr, e_pos = _find_bridle_flank_nodes(
                ni, bridle_patch_offset_m * 0.90, ref_xy, boundary_loop, stop_anchor_set
            )
            v_bridle_station_map[ni] = (nl, nr, oring_pull)
            for ep in e_pos:
                bridled_edge_set.add(ep)
            for n_flank in (nl, nr):
                if n_flank is not None and not fixed_mask[n_flank]:
                    v_bridle_node_set.add(n_flank)
                    v_bridle_pull_map[n_flank] = oring_pull
                    flank_chord_xyz = np.array(
                        [
                            float(ref_xy[n_flank, 0] * pre_scale),
                            float(ref_xy[n_flank, 1] * pre_scale),
                            float(pt_p[2]),
                        ],
                        dtype=np.float64,
                    )
                    d0_chord = float(np.linalg.norm(oring_pull - flank_chord_xyz))
                    vb_shorten = 0.30 * vb_tension_scale_cfg
                    v_bridle_ties.append((n_flank, oring_pull, max(0.35, d0_chord * (1.0 - vb_shorten))))

    if config.catenary_boundary_rope:
        # Scalloped Inset Arches + Adjustable Internal Border Tension Rope (Ø12 mm braided PES/Dyneema)
        edge_rope_t0: Any = t_border_rope_cfg
        edge_rope_ea: Any = max(12.0, 18.0 * t_border_rope_cfg)
    elif use_v_bridles_phys and bridled_edge_set:
        # 3-ply reinforced modular hem (no internal steel cable): holds rain-rim stiffness along hem
        # while remaining compliant enough for 3-leg V-bridle ropes to stretch border outward & downward!
        edge_rope_t0 = np.full(len(b_rest), 0.72, dtype=np.float64)
        edge_rope_ea = np.full(len(b_rest), 9.5, dtype=np.float64)
        for ep in bridled_edge_set:
            if 0 <= ep < len(b_rest):
                edge_rope_t0[ep] = 1.10
                edge_rope_ea[ep] = 12.5
    else:
        # Un-bridled modular knitted border (NO V-bridle, NO internal border rope): soft border relaxes!
        edge_rope_t0 = 0.24
        edge_rope_ea = 4.2

    # 1. Solve Nonlinear J-Shaped Knitted Equilibrium (with 720 g/m² gravity, V-Bridles or Internal Border Rope!)
    eff_max_iters = (
        min(max_iterations, 28 if warm_nodes is not None else 55)
        if live_preview
        else max_iterations
    )
    _emit(
        14,
        f"Solving 4-Way/2-Way Knitted Fabric DR ({n_nodes} nodes, {n_tris} tris, {eff_gsm:.0f} g/m², "
        f"{'Inset Arches + Ø12 mm Rope' if config.catenary_boundary_rope else ('3-Leg V-Bridles' if use_v_bridles_phys else 'Unbridled Eaves')})...",
    )
    nodes, tri_stretch_pct, cap_forces_xyz, residual_ratio, iters_done = _run_knitted_dr_loop(
        nodes_init=nodes,
        ref_xy=ref_xy,
        triangles=triangles,
        dN0_dx=dN0_dx,
        dN0_dy=dN0_dy,
        dN1_dx=dN1_dx,
        dN1_dy=dN1_dy,
        dN2_dx=dN2_dx,
        dN2_dy=dN2_dy,
        area0=area0,
        grad_sq_sum=grad_sq_sum,
        fixed_map=fixed_map,
        fixed_mask=fixed_mask,
        b_edges_a=b_edges_a,
        b_edges_b=b_edges_b,
        b_rest=b_rest,
        edge_rope_t0=edge_rope_t0,
        edge_rope_ea=edge_rope_ea,
        gutter_nodes=gutter_nodes if stage > 1 else [],
        gutter_z_target=gut_z_target,
        nodal_ext_f=nodal_self_wt_f,
        pole_contact_data=pole_contact_data,
        obs_floor_z=obs_floor_z,
        fabric_model=fmodel,
        prestress_scale=max(0.25, ratchet_frac),
        max_iterations=eff_max_iters,
        tol=0.02,
        v_bridle_ties=v_bridle_ties,
        vb_tension_scale=vb_tension_scale_cfg,
        progress_cb=_cb,
        pct_start=18,
        pct_end=58,
    )

    # 1b. Heavy-Fabric Border Equilibrium (720 g/m² hanging droop vs V-Bridle Rope-Direction Stretch vs Scalloped Inset Arches!)
    border_eave_droop_mm = 0.0
    border_droop_no_bridle_mm = 0.0
    v_bridle_rope_stretch_mm = 0.0
    border_inset_arch_rise_mm = 0.0
    border_inset_depth_mm = ref_inset_depth_mm
    if stage > 1:
        (
            nodes,
            border_eave_droop_mm,
            border_droop_no_bridle_mm,
            border_inset_arch_rise_mm,
            d_inset_3d_mm,
            v_bridle_rope_stretch_mm,
        ) = _apply_border_gravity_droop_equilibrium(
            nodes=nodes,
            boundary_loop=boundary_loop,
            fixed_anchor_set=set(fixed_map.keys()),
            v_bridle_node_set=v_bridle_node_set,
            obs_floor_z=obs_floor_z,
            eff_gsm=eff_gsm,
            ratchet_frac=ratchet_frac,
            has_catenary_rope=bool(config.catenary_boundary_rope),
            use_v_bridles=use_v_bridles_phys,
            terrain=terrain,
            obstacles=obstacles,
            border_inset_pct=inset_pct_cfg,
            border_rope_tension_kn=t_border_rope_cfg,
            v_bridle_pull_map=v_bridle_pull_map,
            pre_stretch_pct=float(config.pre_stretch_pct),
        )
        border_inset_depth_mm = max(ref_inset_depth_mm, d_inset_3d_mm)

    # 2. Knit Lock-Up Regime Classification (Slack / Shaping / Locked Wind-Stable / Over-Stretched)
    tri_knit_zones, knit_summary = classify_knit_lockup_zones(tri_stretch_pct, fmodel)

    # 3. 360° Azimuthal Fabric Overflow Wrap-Angle, >= 5 m Spacing Rules & Cap Slip/Lean Analysis!
    pole_stability = (
        analyze_pole_wrap_and_slip(internal_poles, nodes, boundary_loop, cap_forces_xyz, terrain, obstacles, fmodel)
        if stage > 1
        else {}
    )
    obstacle_warnings = check_obstacle_clearances(nodes, terrain, obstacles)
    _emit(
        64,
        f"Knit Lock-Up: {knit_summary.get('locked_pct', 0.0):.0f}% wind-locked, "
        f"{knit_summary.get('slack_pct', 0.0):.0f}% slack | Eave droop={border_eave_droop_mm:.0f} mm"
        + (f", Inset arch rise=+{border_inset_arch_rise_mm:.0f} mm" if config.catenary_boundary_rope else ""),
    )

    # 4. Nonlinear Wind Gust + Pole-Unload ("Pole Drop") Check!
    wind_gust_res: Optional[StretchWindGustResult] = None
    if (not live_preview) and config.run_wind_gust_check and stage > 1 and float(config.wind_gust_kmh) > 5.0:
        _emit(70, f"Running Nonlinear Wind-Gust Pole-Unload Check ({config.wind_gust_kmh:.0f} km/h)...")
        v_ms = float(config.wind_gust_kmh) / 3.6
        q_pa = 0.5 * 1.225 * v_ms * v_ms
        # Net uplift suction (-0.55*q) + horizontal crosswind drag (+0.18*q) in kN/m^2
        p_uplift_kn_m2 = 0.55 * q_pa / 1000.0
        p_drag_kn_m2 = 0.18 * q_pa / 1000.0
        f_wind = nodal_self_wt_f.copy()
        # Distribute pressure over triangle areas along current outward normals
        v0 = nodes[i0]
        v1 = nodes[i1]
        v2 = nodes[i2]
        nvec = np.cross(v1 - v0, v2 - v0)
        ta = 0.5 * np.linalg.norm(nvec, axis=1)
        n_unit = nvec / np.maximum(2.0 * ta[:, None], 1.0e-8)
        # Ensure normal points upward (+Z) so suction always lifts upward!
        n_unit = np.where(n_unit[:, 2:3] < 0.0, -n_unit, n_unit)
        tri_f_wind = (ta * p_uplift_kn_m2)[:, None] * n_unit
        tri_f_wind[:, 0] += ta * p_drag_kn_m2
        np.add.at(f_wind, i0, tri_f_wind / 3.0)
        np.add.at(f_wind, i1, tri_f_wind / 3.0)
        np.add.at(f_wind, i2, tri_f_wind / 3.0)

        nodes_w, stretch_w, cap_f_w, _, _ = _run_knitted_dr_loop(
            nodes_init=nodes,
            ref_xy=ref_xy,
            triangles=triangles,
            dN0_dx=dN0_dx,
            dN0_dy=dN0_dy,
            dN1_dx=dN1_dx,
            dN1_dy=dN1_dy,
            dN2_dx=dN2_dx,
            dN2_dy=dN2_dy,
            area0=area0,
            grad_sq_sum=grad_sq_sum,
            fixed_map=fixed_map,
            fixed_mask=fixed_mask,
            b_edges_a=b_edges_a,
            b_edges_b=b_edges_b,
            b_rest=b_rest,
            edge_rope_t0=edge_rope_t0,
            edge_rope_ea=edge_rope_ea,
            gutter_nodes=gutter_nodes,
            gutter_z_target=gut_z_target,
            nodal_ext_f=f_wind,
            pole_contact_data=pole_contact_data,
            obs_floor_z=obs_floor_z,
            fabric_model=fmodel,
            prestress_scale=max(0.25, ratchet_frac),
            max_iterations=110,
            tol=0.03,
            v_bridle_ties=v_bridle_ties,
            vb_tension_scale=vb_tension_scale_cfg,
        )
        max_defl_mm = float(np.max(np.linalg.norm(nodes_w - nodes, axis=1))) * 1000.0
        gust_pole_loads: Dict[str, float] = {}
        unload_risks: List[str] = []
        for p in internal_poles:
            nz_static = max(0.1, float(-cap_forces_xyz.get(p.pole_id, np.zeros(3))[2]))
            nz_gust = max(0.0, float(-cap_f_w.get(p.pole_id, np.zeros(3))[2]))
            gust_pole_loads[p.pole_id] = round(nz_gust, 2)
            if nz_gust < 0.35 or (nz_static > 0.6 and nz_gust < 0.22 * nz_static):
                unload_risks.append(f"{p.pole_id} unloads to {nz_gust:.2f} kN under {config.wind_gust_kmh:.0f} km/h gust")
        g_peak = float(np.percentile(stretch_w, 98.5)) if len(stretch_w) else 0.0
        g_safe = (len(unload_risks) == 0) and (max_defl_mm < 420.0)
        wind_gust_res = StretchWindGustResult(
            wind_speed_kmh=float(config.wind_gust_kmh),
            gust_pressure_pa=round(q_pa, 1),
            max_gust_deflection_mm=round(max_defl_mm, 1),
            pole_gust_loads_kn=gust_pole_loads,
            pole_unload_risks=unload_risks,
            gust_peak_stretch_pct=round(g_peak, 1),
            safe=g_safe,
            summary=(
                f"{config.wind_gust_kmh:.0f} km/h gust (q={q_pa:.0f} Pa): max lift {max_defl_mm:.0f} mm, "
                + ("ALL POLES LOADED & STABLE" if g_safe else ("UNLOAD/FLUTTER RISK: " + "; ".join(unload_risks) if unload_risks else f"excess billow ({max_defl_mm:.0f} mm — tighten toward Knit Lock-Up!)"))
            ),
        )
        _emit(78, f"Wind Gust Result: {wind_gust_res.summary}")

    # 5. Coupled Priority-Flood Rainwater Ponding Dynamic Sag Check!
    ponding_res: Optional[StretchPondingResult] = None
    if (not live_preview) and config.run_ponding_check and stage > 1:
        _emit(82, "Running Coupled Priority-Flood Rainwater Ponding FSI Check...")
        b_set = set(boundary_loop)
        # Apply an 18 mm cloudburst wet-sheet initiation load (0.18 kN/m^2):
        # steeply pitched canopies shed it completely (0 L trapped), whereas flat/depressed
        # bowls sag below their eave rim and trap a real hydrostatic water pocket!
        f_wet = nodal_self_wt_f.copy()
        tri_wet_kn = 0.18 * area0
        np.add.at(f_wet[:, 2], i0, -tri_wet_kn / 3.0)
        np.add.at(f_wet[:, 2], i1, -tri_wet_kn / 3.0)
        np.add.at(f_wet[:, 2], i2, -tri_wet_kn / 3.0)
        nodes_wet, _, _, _, _ = _run_knitted_dr_loop(
            nodes_init=nodes.copy(),
            ref_xy=ref_xy,
            triangles=triangles,
            dN0_dx=dN0_dx,
            dN0_dy=dN0_dy,
            dN1_dx=dN1_dx,
            dN1_dy=dN1_dy,
            dN2_dx=dN2_dx,
            dN2_dy=dN2_dy,
            area0=area0,
            grad_sq_sum=grad_sq_sum,
            fixed_map=fixed_map,
            fixed_mask=fixed_mask,
            b_edges_a=b_edges_a,
            b_edges_b=b_edges_b,
            b_rest=b_rest,
            edge_rope_t0=edge_rope_t0,
            edge_rope_ea=edge_rope_ea,
            gutter_nodes=gutter_nodes,
            gutter_z_target=gut_z_target,
            nodal_ext_f=f_wet,
            pole_contact_data=pole_contact_data,
            obs_floor_z=obs_floor_z,
            fabric_model=fmodel,
            prestress_scale=max(0.25, ratchet_frac),
            max_iterations=110,
            tol=0.02,
            v_bridle_ties=v_bridle_ties,
            vb_tension_scale=vb_tension_scale_cfg,
        )
        nodes_p = nodes_wet.copy()
        node_h_m, tri_h_mm, vol_l, max_d_mm = compute_water_ponding_depths_m(nodes_p, triangles, b_set)
        if vol_l > 5.0:
            # Coupled FSI loop: hydrostatic water weight sags soft un-locked knit -> catches even more water!
            for _fsi in range(3):
                f_rain = nodal_self_wt_f.copy()
                # Nodal water load (kN): rho_w * g * h_w * A_trib  (rho*g = 9.81 kN/m^3)
                tri_water_kn = 9.81 * (tri_h_mm / 1000.0) * area0
                np.add.at(f_rain[:, 2], i0, -tri_water_kn / 3.0)
                np.add.at(f_rain[:, 2], i1, -tri_water_kn / 3.0)
                np.add.at(f_rain[:, 2], i2, -tri_water_kn / 3.0)
                nodes_p, _, _, _, _ = _run_knitted_dr_loop(
                    nodes_init=nodes_p,
                    ref_xy=ref_xy,
                    triangles=triangles,
                    dN0_dx=dN0_dx,
                    dN0_dy=dN0_dy,
                    dN1_dx=dN1_dx,
                    dN1_dy=dN1_dy,
                    dN2_dx=dN2_dx,
                    dN2_dy=dN2_dy,
                    area0=area0,
                    grad_sq_sum=grad_sq_sum,
                    fixed_map=fixed_map,
                    fixed_mask=fixed_mask,
                    b_edges_a=b_edges_a,
                    b_edges_b=b_edges_b,
                    b_rest=b_rest,
                    edge_rope_t0=edge_rope_t0,
                    edge_rope_ea=edge_rope_ea,
                    gutter_nodes=gutter_nodes,
                    gutter_z_target=gut_z_target,
                    nodal_ext_f=f_rain,
                    pole_contact_data=pole_contact_data,
                    obs_floor_z=obs_floor_z,
                    fabric_model=fmodel,
                    prestress_scale=max(0.25, ratchet_frac),
                    max_iterations=90,
                    tol=0.02,
                    v_bridle_ties=v_bridle_ties,
                    vb_tension_scale=vb_tension_scale_cfg,
                )
                node_h_m, tri_h_mm, vol_l, max_d_mm = compute_water_ponding_depths_m(nodes_p, triangles, b_set)
        sag_inc_mm = (
            float(np.max(np.maximum(0.0, nodes[:, 2] - nodes_p[:, 2]))) * 1000.0
            if vol_l > 5.0
            else 0.0
        )
        p_collapse = (vol_l > 120.0) or (max_d_mm > 55.0)
        p_safe = (vol_l < 25.0) and (max_d_mm < 22.0)
        ponding_res = StretchPondingResult(
            pond_volume_liters=round(vol_l, 1),
            pond_mass_kg=round(vol_l, 1),
            max_pond_depth_mm=round(max_d_mm, 1),
            sag_increase_mm=round(sag_inc_mm, 1),
            tri_pond_depth_mm=tri_h_mm,
            collapse_risk=p_collapse,
            safe=p_safe,
            summary=(
                "Drainage clean — 0 L water trapped"
                if vol_l < 1.0
                else f"Ponding pocket: {vol_l:.0f} L ({vol_l:.0f} kg), max depth {max_d_mm:.0f} mm (+{sag_inc_mm:.0f} mm knit sag)"
            ),
        )

    # 6. Build Canonical TensileMesh + Terrain-Following Poles, Cables & Ground Anchors
    psys = STRETCH_POLE_SYSTEMS.get(config.pole_system, STRETCH_POLE_SYSTEMS["alu_6005_t6"])
    gsys = STRETCH_GUY_SYSTEMS.get(config.guy_system, STRETCH_GUY_SYSTEMS["webbing_ratchet_4t"])
    king_pid = str(psys["king_pole_id"])
    side_pid = str(psys["side_pole_id"])
    guy_cid = str(gsys["cable_id"])

    n0_w = float(mat.default_prestress_warp_kn_m)
    n0_f = float(mat.default_prestress_weft_kn_m)

    mesh_poles: List[PoleChain] = []
    if stage > 1:
        for p in internal_poles:
            zg_p = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
            ps = pole_stability.get(p.pole_id)
            dx_slip, dy_slip = (0.0, 0.0)
            if config.simulate_pole_slip and ps is not None and ps.status == "SLIP RISK":
                dx_slip, dy_slip = ps.slip_vec_xy_m
            dz_top = math.sqrt(max(0.25, p.height_m**2 - dx_slip**2 - dy_slip**2))
            mesh_poles.append(
                PoleChain(
                    name=f"StretchPole_{p.pole_id}",
                    extra_coords_m=[(p.x_m, p.y_m, zg_p), (p.x_m + dx_slip, p.y_m + dy_slip, zg_p + dz_top)],
                    role="mast",
                    pole_id=king_pid if p.role == "king" else side_pid,
                    is_rigid_support=True,
                )
            )
        for sol in soldier_poles:
            zg_s = eval_terrain_z(sol.x_m, sol.y_m, terrain, obstacles)
            mesh_poles.append(
                PoleChain(
                    name=f"SoldierPole_{sol.pole_id}",
                    extra_coords_m=[(sol.x_m, sol.y_m, zg_s), (sol.x_m, sol.y_m, zg_s + sol.height_m)],
                    role="mast",
                    pole_id="alu6061_50x1_6" if config.pole_system == "alu_6005_t6" else side_pid,
                    is_rigid_support=True,
                )
            )

    cx_all = float(np.mean(nodes[:, 0]))
    cy_all = float(np.mean(nodes[:, 1]))
    # Snap side_poles onto deformed perimeter side-patch node coordinates and record matched node index
    sp_node_map: Dict[str, int] = {}
    node_sp_map: Dict[int, StretchPoleSpec] = {}
    anchor_node_ids = [b[0] for b in boundary_anchors]
    for sp in side_poles:
        if anchor_node_ids:
            best_ni = min(
                anchor_node_ids,
                key=lambda ni_cand: math.hypot(float(ref_xy[ni_cand, 0]) - sp.x_m, float(ref_xy[ni_cand, 1]) - sp.y_m),
            )
            sp_node_map[sp.pole_id] = best_ni
            node_sp_map[best_ni] = sp
            sp.x_m = float(nodes[best_ni, 0])
            sp.y_m = float(nodes[best_ni, 1])

    if stage > 1:
        for sp in side_poles:
            zg_sp = eval_terrain_z(sp.x_m, sp.y_m, terrain, obstacles)
            nx_u, ny_u = float(sp.normal_xy[0]), float(sp.normal_xy[1])
            n_mag = math.hypot(nx_u, ny_u)
            if n_mag < 1.0e-6:
                vx, vy = sp.x_m - cx_all, sp.y_m - cy_all
                n_mag = math.hypot(vx, vy)
                u_out = (vx / n_mag, vy / n_mag) if n_mag > 1e-6 else (1.0, 0.0)
            else:
                u_out = (nx_u / n_mag, ny_u / n_mag)
            # Top attaches to side patch; base rubber foot sits closer inward -> pole leans outward 10-15 deg!
            lean_m = sp.height_m * math.sin(math.radians(sp.tilt_out_deg))
            bx = sp.x_m - u_out[0] * lean_m
            by = sp.y_m - u_out[1] * lean_m
            zg_b = eval_terrain_z(bx, by, terrain, obstacles)
            ni_sp = sp_node_map.get(sp.pole_id)
            z_top = float(nodes[ni_sp, 2]) if ni_sp is not None else (zg_sp + sp.height_m)
            mesh_poles.append(
                PoleChain(
                    name=f"SidePole_{sp.pole_id}",
                    extra_coords_m=[(bx, by, zg_b), (sp.x_m, sp.y_m, z_top)],
                    role="mast",
                    pole_id=side_pid,
                    is_rigid_support=True,
                )
            )

    edge_cables = [
        CableChain(
            name="StretchPerimeterHem",
            node_indices=boundary_loop + [boundary_loop[0]],
            role="edge",
            cable_id=guy_cid,
            target_tension_kn=float(np.mean(edge_rope_t0)) if np.ndim(edge_rope_t0) > 0 else float(edge_rope_t0),
            target_sag_pct=6.0 if config.catenary_boundary_rope else 3.0,
        )
    ]

    # Authentic perimeter guy ropes:
    #  - Open side poles -> 3-leg Guy Rope Window V-bridle + O-ring + perpendicular (90 deg) main guy
    #  - Low corners -> 45 deg diagonal corner tie / 2-peg corner strap
    #  - Raised corner poles -> TWO orthogonal (90 deg) corner guy lines (anti-rotation!)
    #  - Closed ('down') sides -> short perpendicular 0.38 m ground ties every ~1.5 m
    #  - Coupled seams -> perpendicular seam tensioning ratchet guy
    guy_cables: List[GuyCable] = []
    anchor_checks: List[StretchAnchorLoadCheck] = []
    max_pullout_kgf = 0.0
    guy_out = float(config.guy_offset_m)
    mean_lock_mult = 1.0 + 0.65 * (knit_summary.get("locked_pct", 0.0) / 100.0) + 1.4 * (knit_summary.get("overstretch_pct", 0.0) / 100.0)
    corner_node_set = {ni for ni, _sn, _zv, is_c in boundary_anchors if is_c}

    idx_a = 0
    for ni, sname, z_val, is_corner in boundary_anchors:
        pt = nodes[ni]
        pt_xyz = (float(pt[0]), float(pt[1]), float(pt[2]))
        sp_match = node_sp_map.get(ni)
        st_id = station_id_map.get(ni, f"{sname}_{ni}")
        base_nrm = _edge_outward_normal_xy(sname, ni, ref_xy, boundary_loop, config.shape)
        if sp_match is not None and math.hypot(sp_match.normal_xy[0], sp_match.normal_xy[1]) > 1e-6:
            base_nrm = (float(sp_match.normal_xy[0]), float(sp_match.normal_xy[1]))

        t_trib_m = max(1.5, (2.0 * (config.width_m + config.length_m)) / max(len(boundary_anchors), 4))
        t_guy_kn = max(1.15, (0.16 * (n0_w + n0_f) * t_trib_m + 0.06 * z_val * t_trib_m) * ratchet_frac * mean_lock_mult)
        if z_val <= 0.4:
            t_guy_kn *= 0.85

        specs_to_emit = _resolve_station_guy_specs(sname, z_val, is_corner, base_nrm, config, t_guy_kn)

        use_window_bridle = use_v_bridles_phys
        for a_kind, u_dir, dist_out, force_two_peg, t_kn in specs_to_emit:
            idx_a += 1
            override_key = f"{st_id}:{a_kind}"
            gx = float(pt[0] + u_dir[0] * dist_out)
            gy = float(pt[1] + u_dir[1] * dist_out)
            ga_ov_xy = _extract_ga_xy(ga_overrides.get(override_key))
            if ga_ov_xy is not None:
                gx, gy = ga_ov_xy
                d_new = math.hypot(gx - float(pt[0]), gy - float(pt[1]))
                lever_mult = max(0.85, min(1.45, dist_out / max(d_new, 0.35)))
                t_kn = t_kn * (0.6 + 0.4 * lever_mult)
            gz = eval_terrain_z(gx, gy, terrain, obstacles)
            g_xyz = (gx, gy, gz)

            # 3-Leg Window V-Bridle (4FS00020) stretches the heavy 720 g/m² border taut and transfers that
            # extra border tension + fabric self-weight into the main guy line & twin-peg anchor!
            o_ring_xyz = None
            b_left_xyz = None
            b_right_xyz = None
            is_active_vbridle = use_window_bridle and a_kind == "side_guy" and sp_match is not None and z_val > 1.0
            if is_active_vbridle:
                t_kn = t_kn * 1.12 + 0.14 * (eff_gsm / 720.0)
                o_ring_xyz = (
                    0.62 * float(pt[0]) + 0.38 * gx,
                    0.62 * float(pt[1]) + 0.38 * gy,
                    0.62 * float(pt[2]) + 0.38 * gz,
                )
                st_vb = v_bridle_station_map.get(ni)
                if st_vb is not None and st_vb[0] is not None:
                    pl = nodes[st_vb[0]]
                    b_left_xyz = (float(pl[0]), float(pl[1]), float(pl[2]))
                else:
                    b_left_xyz = _walk_boundary_offset_xyz(ni, 0.50, -1, nodes, boundary_loop, corner_node_set)
                if st_vb is not None and st_vb[1] is not None:
                    pr = nodes[st_vb[1]]
                    b_right_xyz = (float(pr[0]), float(pr[1]), float(pr[2]))
                else:
                    b_right_xyz = _walk_boundary_offset_xyz(ni, 0.50, +1, nodes, boundary_loop, corner_node_set)
            elif config.catenary_boundary_rope and a_kind != "ground_tie":
                # Tightening the internal border rope around scalloped insets transfers chord tension into outer guys & corners
                rope_share = 0.36 if a_kind.startswith("corner") else 0.24
                t_kn = t_kn + rope_share * t_border_rope_cfg + 0.06 * (eff_gsm / 720.0)
            else:
                t_kn = t_kn + 0.06 * (eff_gsm / 720.0)

            pullout_kgf = t_kn * 101.97
            max_pullout_kgf = max(max_pullout_kgf, pullout_kgf)

            # Resolve exact peg count (1 peg, 2 pegs, or 4-peg base plate) per guy rope/ratchet!
            pegs_mode_cfg = str(getattr(config, "pegs_per_guy", "auto") or "auto")
            corner_mode_cfg = str(getattr(config, "corner_guy_mode", "auto") or "auto")
            use_v_peg_cfg = bool(getattr(config, "use_v_peg_straps", True))
            ov_entry = ga_overrides.get(override_key)
            ov_pegs = int(ov_entry["pegs"]) if isinstance(ov_entry, dict) and "pegs" in ov_entry else 0
            is_f_touch = (a_kind == "corner_45" and config.shape in ("f_series", "octa")) or (
                config.shape in ("f_series", "octa") and z_val <= 0.65
            )
            if config.anchor_system in ("ballast_concrete", "sandbag_holders"):
                pegs_used = 0
            elif a_kind == "ground_tie":
                pegs_used = 1
            elif ov_pegs in (1, 2):
                pegs_used = ov_pegs
            elif a_kind.startswith("corner") and corner_mode_cfg == "single_rope_1peg":
                pegs_used = 1
            elif a_kind.startswith("corner") and corner_mode_cfg == "single_rope_2peg":
                pegs_used = 2
            elif pegs_mode_cfg == "one_peg":
                pegs_used = 1
            elif pegs_mode_cfg == "two_pegs":
                pegs_used = 2
            elif is_f_touch:
                pegs_used = 4
            else:
                pegs_used = 2 if (force_two_peg or use_v_peg_cfg or pullout_kgf > 320.0) else 1

            guy_cables.append(
                GuyCable(
                    name=f"Guy_{idx_a}_{sname}",
                    top_node=ni,
                    anchor_xyz_m=g_xyz,
                    cable_id=guy_cid,
                    prestress_kn=t_kn,
                )
            )
            anchor_checks.append(
                StretchAnchorLoadCheck(
                    anchor_id=f"A{idx_a} ({sname})",
                    top_xyz_m=pt_xyz,
                    ground_xyz_m=g_xyz,
                    guy_tension_kn=t_kn,
                    pullout_kgf=pullout_kgf,
                    recommend_two_peg_plate=(pegs_used >= 2) if pegs_mode_cfg != "auto" or corner_mode_cfg == "single_rope_1peg" else (force_two_peg or (pullout_kgf > 320.0)),
                    side=sname,
                    anchor_kind=a_kind,
                    o_ring_xyz_m=o_ring_xyz,
                    bridle_left_xyz_m=b_left_xyz,
                    bridle_right_xyz_m=b_right_xyz,
                    pole_id=sp_match.pole_id if sp_match is not None else "",
                    erection_order=sp_match.erection_order if sp_match is not None else 0,
                    station_id=st_id,
                    override_key=override_key,
                    pegs_used=pegs_used,
                )
            )

    if wind_gust_res is not None:
        wind_gust_res.gust_max_anchor_kgf = round(max_pullout_kgf * 1.45, 0)

    perimeter_patches = _build_500mm_perimeter_patches(
        nodes,
        boundary_loop,
        anchor_checks,
        side_poles,
        config,
        triangles=triangles,
    )
    storm_belts = _build_storm_belts(config, nodes, terrain, obstacles) if stage > 1 else []

    poly_pts_cfg = list(getattr(config, "custom_polygon_pts_m", []) or [])
    if config.shape == "octa":
        surface_grid: Dict[str, Any] = {
            "kind": "polar_disc",
            "rings": 7,
            "sectors": 32,
            "center_idx": 0,
            "first_ring_idx": 1,
        }
    elif config.shape == "polygon" or len(poly_pts_cfg) >= 5:
        n_sec_poly = len(poly_pts_cfg) * 4 if len(poly_pts_cfg) >= 3 else len(boundary_loop)
        surface_grid = {
            "kind": "polar_disc",
            "rings": 7,
            "sectors": n_sec_poly,
            "center_idx": 0,
            "first_ring_idx": 1,
        }
    else:
        nx_grid, ny_grid = _stretch_grid_dims(config)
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
            "soldier_poles": [sp.to_dict() for sp in soldier_poles],
            "perimeter_patches": [ptch.to_dict() for ptch in perimeter_patches],
            "station_id_map": {str(k): str(v) for k, v in station_id_map.items()},
            "gutter_nodes": gutter_nodes,
            "surface_grid": surface_grid,
        },
    )

    areas_3d, _ = mesh.triangle_areas_and_normals()
    surf_area = float(np.sum(areas_3d))
    border_rope_len_m = (
        round(float(np.sum(np.linalg.norm(nodes[b_edges_b] - nodes[b_edges_a], axis=1))), 1)
        if config.catenary_boundary_rope
        else 0.0
    )
    hem_mass_kg = float(np.sum(b_rest)) * (0.55 * (eff_gsm / 720.0))
    fabric_mass_kg = surf_area * (eff_gsm / 1000.0) + hem_mass_kg
    fabric_weight_kn = fabric_mass_kg * 9.81 / 1000.0
    if live_preview:
        k_g = np.zeros(n_nodes, dtype=np.float64)
        k_h = np.zeros(n_nodes, dtype=np.float64)
        anti_frac, ponding_nodes = 0.75, []
    else:
        k_g, k_h, anti_frac, ponding_nodes = _compute_curvatures_and_ponding(mesh)
    c_lens, c_sags = _measure_cable_geometry(mesh)

    # 7. Pole Structural Compression (including exact 720 g/m² fabric dead-weight share), Euler Buckling & Slip
    pole_checks: List[StretchPoleLoadCheck] = []
    modular_pack: Dict[str, int] = {"3.0m": 0, "2.0m": 0, "1.5m": 0, "connectors": 0}
    max_pole_load = 0.0
    any_slip_risk = False
    all_poles_list = list(internal_poles) + list(side_poles) + list(soldier_poles)
    n_supp_eff = max(1.0, len(internal_poles) * 1.4 + len(side_poles) * 0.65 + len(soldier_poles) * 0.45)
    for p in all_poles_list:
        sol_pid = "alu6061_50x1_6" if config.pole_system == "alu_6005_t6" else side_pid
        pmat = get_pole_material(king_pid if p.role == "king" else (sol_pid if p.role == "soldier" else side_pid))
        e_kn_m2 = pmat.e_gpa * 1.0e6
        i_m4 = pmat.inertia_mm4 * 1.0e-12
        n_cr_kn = (math.pi**2 * e_kn_m2 * i_m4) / max(p.height_m**2, 0.25)
        zg_p = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
        if p.role in ("king", "queen"):
            f_cap = cap_forces_xyz.get(p.pole_id, np.zeros(3))
            base_fz = max(0.8 if stage > 1 else 0.1, float(-f_cap[2]))
            dead_share_kn = (1.4 * fabric_weight_kn / n_supp_eff) if stage > 1 else 0.0
            axial_kn = (1.1 + 0.24 * base_fz + dead_share_kn) if stage > 1 else 0.15
            ps = pole_stability.get(p.pole_id)
            g_load = wind_gust_res.pole_gust_loads_kn.get(p.pole_id, base_fz) if wind_gust_res else base_fz
            st_status = ps.status if ps else "LOCKED"
            st_warn = ps.warning if ps else ""
            if wind_gust_res and any(u.startswith(p.pole_id + " ") for u in wind_gust_res.pole_unload_risks):
                st_status = "UNLOAD RISK"
                st_warn = (st_warn + "; " if st_warn else "") + f"Wind gust unloads cap to {g_load:.2f} kN"
            if st_status in ("SLIP RISK", "UNLOAD RISK"):
                any_slip_risk = True
        elif p.role == "soldier":
            f_cap = cap_forces_xyz.get(p.pole_id, np.zeros(3))
            axial_kn = max(0.45, float(-f_cap[2]) * 1.35 + 0.45 * fabric_weight_kn / n_supp_eff)
            ps = None
            g_load = axial_kn * 0.85
            st_status = "SOLDIER"
            st_warn = ""
        else:
            dead_side_kn = (0.65 * fabric_weight_kn / n_supp_eff) if stage > 1 else 0.0
            axial_kn = max(1.1, 0.78 * (max_pullout_kgf / 101.97) + dead_side_kn)
            ps = None
            g_load = axial_kn * 0.8
            st_status = "ANCHORED"
            st_warn = ""
        max_pole_load = max(max_pole_load, axial_kn)
        fos = n_cr_kn / max(axial_kn, 0.1)
        is_modular_alu = config.pole_system in ("alu_6005_t6", "alu_f_series_hd", "rhi_alu_6061", "alu_truss_290")
        secs = decompose_modular_pole_sections(p.height_m) if is_modular_alu else [round(p.height_m, 2)]
        if is_modular_alu:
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
                nearest_pole_dist_m=ps.nearest_pole_dist_m if ps else 99.0,
                nearest_edge_dist_m=ps.nearest_edge_dist_m if ps else (1.5 if p.role == "soldier" else 0.0),
                max_recommended_height_m=ps.max_recommended_height_m if ps else p.height_m,
                min_overflow_deg=ps.min_overflow_deg if ps else 25.0,
                lateral_force_kn=ps.lateral_force_kn if ps else 0.0,
                slip_ratio=ps.slip_ratio if ps else 0.0,
                predicted_lean_deg=ps.predicted_lean_deg if ps else 0.0,
                slip_vec_xy_m=ps.slip_vec_xy_m if ps else (0.0, 0.0),
                wind_gust_load_kn=g_load,
                stability_status=st_status,
                stability_ok=(st_status in ("LOCKED", "ANCHORED", "SOLDIER")),
                warning=st_warn,
                terrain_base_z_m=round(zg_p, 2),
            )
        )

    elastic_limit = fmodel.overstretch_strain * 100.0
    peak_stretch = float(np.percentile(tri_stretch_pct, 98.5)) if len(tri_stretch_pct) else 0.0
    mean_stretch = float(np.mean(tri_stretch_pct)) if len(tri_stretch_pct) else 0.0
    stretch_ok = peak_stretch <= elastic_limit

    down_sides = sum(1 for m in config.side_modes.values() if m == "down")
    usable_factor = max(0.68, 0.94 - 0.065 * down_sides)
    plan_area = float(np.sum(area0))
    usable_area = plan_area * usable_factor
    seated_dinner = int(round(usable_area / 2.0))
    cocktail = int(round(usable_area / 1.5))
    cinema = int(round(usable_area / 1.5))

    xs_all = [g.anchor_xyz_m[0] for g in guy_cables] + list(nodes[:, 0])
    ys_all = [g.anchor_xyz_m[1] for g in guy_cables] + list(nodes[:, 1])
    for sb in storm_belts:
        xs_all.extend([sb.start_anchor_xyz_m[0], sb.end_anchor_xyz_m[0]])
        ys_all.extend([sb.start_anchor_xyz_m[1], sb.end_anchor_xyz_m[1]])
    plot_w = float(max(xs_all) - min(xs_all))
    plot_l = float(max(ys_all) - min(ys_all))

    has_pond_warn = (ponding_res is not None and not ponding_res.safe) or (
        len(ponding_nodes) > max(6, int(0.08 * n_nodes))
    )
    stage_names = {1: "Stage 1 (Staked)", 2: "Stage 2 (Poles Up)", 3: "Stage 3 (Ratchet Locked)"}
    slip_tag = " | ⚠ POLE SLIP RISK!" if any_slip_risk else " | Poles Locked"
    if config.catenary_boundary_rope:
        droop_tag = (
            f" | {eff_gsm:.0f} g/m² ({fabric_mass_kg:.0f} kg), "
            f"Insets +{border_inset_arch_rise_mm:.0f} mm Arch / Rope {t_border_rope_cfg:.1f} kN (Droop {border_eave_droop_mm:.0f} mm)"
        )
    else:
        droop_tag = (
            f" | {eff_gsm:.0f} g/m² ({fabric_mass_kg:.0f} kg), Eave Droop {border_eave_droop_mm:.0f} mm"
            + (
                f" (V-Bridle Taut, rope stretch {v_bridle_rope_stretch_mm:.0f} mm)"
                if use_v_bridles_phys
                else " (⚠ Un-Bridled Hang!)"
            )
        )
    diag = (
        f"Knitted {fmodel.knit_type.upper()} DR [{stage_names[stage]}, {iters_done} iters]: "
        f"mean {mean_stretch:.1f}% / peak {peak_stretch:.1f}% (lock ~{fmodel.lock_strain_warp*100:.0f}%), "
        f"Locked {knit_summary.get('locked_pct', 0):.0f}% / Slack {knit_summary.get('slack_pct', 0):.0f}%"
        f"{slip_tag}{droop_tag}"
    )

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
        ponding_warning=has_pond_warn,
        diagnostics=diag,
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
        fabric_weight_g_m2=eff_gsm,
        fabric_weight_kn=round(fabric_weight_kn, 3),
        border_eave_droop_mm=border_eave_droop_mm,
        border_droop_no_bridle_mm=border_droop_no_bridle_mm,
        v_bridle_rope_stretch_mm=v_bridle_rope_stretch_mm,
        border_inset_arch_rise_mm=border_inset_arch_rise_mm,
        border_inset_depth_mm=border_inset_depth_mm,
        border_rope_tension_kn=round(t_border_rope_cfg, 2) if config.catenary_boundary_rope else 0.0,
        border_rope_length_m=border_rope_len_m,
        modular_pole_pack=modular_pack,
        diagnostics=diag,
        tri_knit_zones=tri_knit_zones,
        knit_zone_summary=knit_summary,
        pole_stability=pole_stability,
        wind_gust=wind_gust_res,
        ponding=ponding_res,
        obstacle_warnings=obstacle_warnings,
        any_pole_slip_risk=any_slip_risk,
        rigging_stage=stage,
        perimeter_patches=perimeter_patches,
        soldier_poles=soldier_poles,
        storm_belts=storm_belts,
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


def _make_aligned_box_truss_290(p0_m: np.ndarray, p1_m: np.ndarray, width_mm: float = 290.0):
    """Build a 290×290 mm Aluminum Quad Box Truss mast (4× Ø50 mm chords + end plates + bracing rungs)."""
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    L = d.Length
    if L < 20.0:
        return None
    c = 0.5 * (width_mm - 50.0)
    parts: List[Any] = []
    # 4 corner Ø50 mm main chords
    for sx in (-c, c):
        for sy in (-c, c):
            parts.append(Part.makeCylinder(25.0, L, FreeCAD.Vector(sx, sy, 0.0)))
    # Top and bottom end plates
    parts.append(Part.makeBox(width_mm, width_mm, 14.0, FreeCAD.Vector(-0.5 * width_mm, -0.5 * width_mm, 0.0)))
    parts.append(Part.makeBox(width_mm, width_mm, 14.0, FreeCAD.Vector(-0.5 * width_mm, -0.5 * width_mm, max(0.0, L - 14.0))))
    # Cross rungs every ~500 mm along truss height
    n_bays = max(2, int(round(L / 500.0)))
    dz_bay = L / float(n_bays)
    for b_i in range(n_bays):
        z_a = b_i * dz_bay
        z_b = (b_i + 1) * dz_bay
        if b_i > 0:
            for (ax0, ay0), (ax1, ay1) in (((-c, -c), (c, -c)), ((c, -c), (c, c)), ((c, c), (-c, c)), ((-c, c), (-c, -c))):
                p_a = FreeCAD.Vector(ax0, ay0, z_a)
                p_b = FreeCAD.Vector(ax1, ay1, z_a)
                dv = p_b - p_a
                if dv.Length > 5.0:
                    parts.append(Part.makeCylinder(10.0, dv.Length, p_a, dv))
        # Alternating face diagonal braces
        for (ax0, ay0), (ax1, ay1) in (((-c, -c), (c, -c)), ((c, -c), (c, c)), ((c, c), (-c, c)), ((-c, c), (-c, -c))):
            if b_i % 2 == 0:
                p_a, p_b = FreeCAD.Vector(ax0, ay0, z_a), FreeCAD.Vector(ax1, ay1, z_b)
            else:
                p_a, p_b = FreeCAD.Vector(ax1, ay1, z_a), FreeCAD.Vector(ax0, ay0, z_b)
            dv = p_b - p_a
            if dv.Length > 5.0:
                parts.append(Part.makeCylinder(9.5, dv.Length, p_a, dv))
    comp = Part.makeCompound(parts)
    comp.Placement = FreeCAD.Placement(v0, FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), d))
    return comp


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


def _build_outer_cap_apex_pin_shape(top_m: Tuple[float, float, float], axis_dir: Optional[Tuple[float, float, float]] = None):
    """Build Black PVC Pole End Cap + Stainless Apex Pin + 2× 12 mm Bow Shackles."""
    import FreeCAD
    import Part

    tx, ty, tz = top_m[0] * 1000.0, top_m[1] * 1000.0, top_m[2] * 1000.0
    if axis_dir is not None:
        ax = FreeCAD.Vector(float(axis_dir[0]), float(axis_dir[1]), float(axis_dir[2]))
        if ax.Length > 1.0e-6:
            ax.normalize()
        else:
            ax = FreeCAD.Vector(0.0, 0.0, 1.0)
    else:
        ax = FreeCAD.Vector(0.0, 0.0, 1.0)
    top_v = FreeCAD.Vector(tx, ty, tz)
    cap = Part.makeCylinder(36.0, 78.0, top_v - ax * 70.0, ax)
    pin = Part.makeCylinder(10.0, 115.0, top_v - ax * 5.0, ax)
    shackle1 = Part.makeTorus(28.0, 7.0, top_v + ax * 28.0, FreeCAD.Vector(1, 0, 0))
    shackle2 = Part.makeTorus(28.0, 7.0, top_v + ax * 28.0, FreeCAD.Vector(0, 1, 0))
    return Part.makeCompound([cap, pin, shackle1, shackle2])


def _resolve_hf_welded_patch_rgb(
    fab_rgb: Tuple[float, float, float],
    lug_color: str = "black",
) -> Tuple[float, float, float]:
    """Return authentic HF-welded reinforcement patch RGB matching canopy/lug finish (no synthetic blue boxes)."""
    lug_palette: Dict[str, Tuple[float, float, float]] = {
        "black": (0.14, 0.15, 0.17),
        "grey": (0.50, 0.52, 0.55),
        "chino": (0.80, 0.73, 0.61),
        "taupe": (0.58, 0.52, 0.46),
        "white": (0.94, 0.94, 0.93),
    }
    lrgb = lug_palette.get(str(lug_color or "black").strip().lower(), lug_palette["black"])
    # HF-welded patch body blends canopy sheet color with lug reinforcement tonal contrast
    w_fab, w_lug = 0.58, 0.42
    r = w_fab * float(fab_rgb[0]) + w_lug * float(lrgb[0])
    g = w_fab * float(fab_rgb[1]) + w_lug * float(lrgb[1])
    b = w_fab * float(fab_rgb[2]) + w_lug * float(lrgb[2])
    # Slightly contrast-shift when lug color equals fabric color so weld seams read clearly in 3D
    if abs(r - fab_rgb[0]) + abs(g - fab_rgb[1]) + abs(b - fab_rgb[2]) < 0.08:
        shift = -0.09 if (r + g + b) > 1.2 else 0.09
        r = max(0.05, min(0.98, r + shift))
        g = max(0.05, min(0.98, g + shift))
        b = max(0.05, min(0.98, b + shift))
    return (round(r, 3), round(g, 3), round(b, 3))


def _make_surface_placement(
    cx_mm: float,
    cy_mm: float,
    cz_mm: float,
    inw_xyz: Tuple[float, float, float],
    tang_xyz: Tuple[float, float, float],
    nrm_xyz: Tuple[float, float, float],
):
    """Build exact 3D FreeCAD.Placement mapping local (+X=inward, +Y=hem tangent, +Z=canopy normal) onto fabric."""
    import FreeCAD

    ix = FreeCAD.Vector(float(inw_xyz[0]), float(inw_xyz[1]), float(inw_xyz[2]))
    if ix.Length < 1.0e-6:
        ix = FreeCAD.Vector(1.0, 0.0, 0.0)
    else:
        ix.normalize()

    ty = FreeCAD.Vector(float(tang_xyz[0]), float(tang_xyz[1]), float(tang_xyz[2]))
    ty = ty - ix * ty.dot(ix)
    if ty.Length < 1.0e-6:
        ty = FreeCAD.Vector(-ix.y, ix.x, 0.0)
        if ty.Length < 1.0e-6:
            ty = FreeCAD.Vector(0.0, 1.0, 0.0)
    ty.normalize()

    nz = ix.cross(ty)
    if nz.Length < 1.0e-6:
        nz = FreeCAD.Vector(0.0, 0.0, 1.0)
    else:
        nz.normalize()

    n_ref = FreeCAD.Vector(float(nrm_xyz[0]), float(nrm_xyz[1]), float(nrm_xyz[2]))
    if n_ref.Length > 1.0e-6 and nz.dot(n_ref) < 0.0:
        nz = -nz
        ty = nz.cross(ix)
        ty.normalize()

    mat = FreeCAD.Matrix(
        ix.x, ty.x, nz.x, cx_mm,
        ix.y, ty.y, nz.y, cy_mm,
        ix.z, ty.z, nz.z, cz_mm,
        0.0, 0.0, 0.0, 1.0,
    )
    return FreeCAD.Placement(mat)


def _build_perimeter_patches_shapes(
    patches: List[StretchPerimeterPatch],
    has_insets: bool = False,
) -> Tuple[List[Any], List[Any]]:
    """Build 3D HF-welded surface-conforming perimeter patches copying the exact canopy slope, tangent & normal:
      - corner_patch: Quarter-circle embossed HF-welded corner fan [LB115215/LB115750] + 50 mm S/S D-Ring [LA110400]
      - inset cusp pole_patch (has_insets=True): Semicircular HF fan [LB113950] + 12 mm S/S Bow Shackle [FB110850]
      - side patch (lug / pole_patch / bridle_patch / coupled_seam / ground_tie): Tapered rounded-crown
        3.4 mm flush HF-welded pad + box-stitched webbing base + twisted 38 mm webbing lug [LB115580/LB115610].
    """
    import FreeCAD
    import Part

    std_shapes: List[Any] = []
    active_shapes: List[Any] = []
    for ptch in patches:
        cx, cy, cz = ptch.x_m * 1000.0, ptch.y_m * 1000.0, ptch.z_m * 1000.0
        if not ptch.inward_xyz or not ptch.surface_normal_xyz:
            nx, ny = float(ptch.normal_xy[0]), float(ptch.normal_xy[1])
            mag = math.hypot(nx, ny)
            ux, uy = (nx / mag, ny / mag) if mag > 1.0e-6 else (0.0, 1.0)
            inw_xyz = (-ux, -uy, 0.0)
            tan_xyz = (-uy, ux, 0.0)
            nrm_xyz = (0.0, 0.0, 1.0)
        else:
            inw_xyz = ptch.inward_xyz
            tan_xyz = ptch.tangent_xyz
            nrm_xyz = ptch.surface_normal_xyz

        plc = _make_surface_placement(cx, cy, cz, inw_xyz, tan_xyz, nrm_xyz)
        is_active = ptch.role in ("pole_patch", "bridle_patch", "corner_patch", "coupled_seam", "ground_tie")
        parts: List[Any] = []

        if ptch.role == "corner_patch":
            # Quarter-circle embossed HF-welded corner patch (LB115215 / LB115750) flush on corner fabric
            r_fan = 285.0
            pts_fan = [FreeCAD.Vector(-16.0, 0.0, -1.8)]
            for ang in np.linspace(-math.radians(42.0), math.radians(42.0), 9):
                pts_fan.append(FreeCAD.Vector(r_fan * math.cos(float(ang)), r_fan * math.sin(float(ang)), -1.8))
            pts_fan.append(pts_fan[0])
            parts.append(Part.Face(Part.makePolygon(pts_fan)).extrude(FreeCAD.Vector(0.0, 0.0, 3.6)))
            # Concentric embossed RF weld rib arc
            rib_angs = list(np.linspace(-math.radians(38.0), math.radians(38.0), 9))
            pts_rib = [FreeCAD.Vector(215.0 * math.cos(float(a)), 215.0 * math.sin(float(a)), -2.3) for a in rib_angs]
            pts_rib.extend([FreeCAD.Vector(195.0 * math.cos(float(a)), 195.0 * math.sin(float(a)), -2.3) for a in reversed(rib_angs)])
            pts_rib.append(pts_rib[0])
            parts.append(Part.Face(Part.makePolygon(pts_rib)).extrude(FreeCAD.Vector(0.0, 0.0, 4.6)))
            # Box-stitched 44 mm corner webbing strap + 50 mm S/S D-ring (LA110400) in local corner fabric plane
            parts.append(Part.makeBox(210.0, 44.0, 5.0, FreeCAD.Vector(-22.0, -22.0, -2.5)))
            parts.append(Part.makeTorus(25.0, 5.5, FreeCAD.Vector(-26.0, 0.0, 0.0), FreeCAD.Vector(0.0, 0.0, 1.0)))
        elif has_insets and ptch.role == "pole_patch":
            # Scalloped inset cusp semicircular HF-welded fan (LB113950) + 12 mm S/S Bow Shackle (FB110850)
            r_semi = 225.0
            pts_semi = [FreeCAD.Vector(-14.0, 0.0, -1.8)]
            for ang in np.linspace(-math.radians(82.0), math.radians(82.0), 11):
                pts_semi.append(FreeCAD.Vector(r_semi * math.cos(float(ang)), r_semi * math.sin(float(ang)), -1.8))
            pts_semi.append(pts_semi[0])
            parts.append(Part.Face(Part.makePolygon(pts_semi)).extrude(FreeCAD.Vector(0.0, 0.0, 3.6)))
            rib_angs = list(np.linspace(-math.radians(76.0), math.radians(76.0), 9))
            pts_rib = [FreeCAD.Vector(166.0 * math.cos(float(a)), 166.0 * math.sin(float(a)), -2.3) for a in rib_angs]
            pts_rib.extend([FreeCAD.Vector(148.0 * math.cos(float(a)), 148.0 * math.sin(float(a)), -2.3) for a in reversed(rib_angs)])
            pts_rib.append(pts_rib[0])
            parts.append(Part.Face(Part.makePolygon(pts_rib)).extrude(FreeCAD.Vector(0.0, 0.0, 4.6)))
            parts.append(Part.makeBox(135.0, 46.0, 5.0, FreeCAD.Vector(-18.0, -23.0, -2.5)))
            parts.append(Part.makeTorus(24.0, 6.0, FreeCAD.Vector(-28.0, 0.0, 0.0), FreeCAD.Vector(0.0, 0.0, 1.0)))
        else:
            # Standard HF-welded tapered rounded-crown side patch (LB115580 / LB115610)
            hem_hw = 88.0 if is_active else 76.0
            pad_len = 192.0 if is_active else 166.0
            cr_r = 0.56 * hem_hw
            cr_cx = pad_len - cr_r
            pts_pad = [
                FreeCAD.Vector(0.0, -hem_hw, -1.7),
                FreeCAD.Vector(52.0, -0.80 * hem_hw, -1.7),
            ]
            for ang in np.linspace(-math.radians(74.0), math.radians(74.0), 7):
                pts_pad.append(FreeCAD.Vector(cr_cx + cr_r * math.cos(float(ang)), cr_r * math.sin(float(ang)), -1.7))
            pts_pad.extend([
                FreeCAD.Vector(52.0, 0.80 * hem_hw, -1.7),
                FreeCAD.Vector(0.0, hem_hw, -1.7),
                FreeCAD.Vector(0.0, -hem_hw, -1.7),
            ])
            parts.append(Part.Face(Part.makePolygon(pts_pad)).extrude(FreeCAD.Vector(0.0, 0.0, 3.4)))
            # Flush box-stitched webbing pad & Keder hem welt bead
            parts.append(Part.makeBox(56.0, 48.0, 4.8, FreeCAD.Vector(2.0, -24.0, -2.4)))
            parts.append(Part.makeBox(10.0, 2.0 * hem_hw, 5.2, FreeCAD.Vector(-5.0, -hem_hw, -2.6)))
            # Signature Freeform 38 mm Twisted Webbing Lug extending along the canopy slope plane
            parts.append(Part.makeBox(26.0, 38.0, 5.0, FreeCAD.Vector(-22.0, -19.0, -2.5)))
            parts.append(Part.makeTorus(17.0, 4.5, FreeCAD.Vector(-26.0, 0.0, 0.0), FreeCAD.Vector(0.0, 1.0, 0.0)))

        comp = Part.makeCompound(parts)
        comp.Placement = plc
        if is_active:
            active_shapes.append(comp)
        else:
            std_shapes.append(comp)
    return std_shapes, active_shapes


def _build_window_bridle_and_ratchet_shapes(
    ac: StretchAnchorLoadCheck,
    guy_system: str,
    guy_end_m: Optional[Tuple[float, float, float]] = None,
    include_ratchet_cover: bool = True,
) -> Tuple[List[Any], Optional[Any], List[Any]]:
    """Build 3-leg V-bridle ropes (4FS00020), steel O-ring, main ratchet guy (4FS00052), and cover sleeve (4FS00074)."""
    import FreeCAD
    import Part

    top = np.asarray(ac.top_xyz_m, dtype=np.float64)
    gnd = np.asarray(guy_end_m if guy_end_m is not None else ac.ground_xyz_m, dtype=np.float64)
    bridle_parts: List[Any] = []
    main_strap = None
    ratchet_parts: List[Any] = []

    if ac.o_ring_xyz_m is not None:
        oring = np.asarray(ac.o_ring_xyz_m, dtype=np.float64)
        # Main lower guy strap from O-ring down to V-junction / ground anchor
        main_strap = _make_aligned_cylinder(
            oring, gnd, radius_mm=14.0 if guy_system == "webbing_ratchet_4t" else 8.0
        )
        # Steel O-ring connector
        ov = FreeCAD.Vector(float(oring[0]) * 1000.0, float(oring[1]) * 1000.0, float(oring[2]) * 1000.0)
        d_vec = FreeCAD.Vector(float(gnd[0] - oring[0]), float(gnd[1] - oring[1]), float(gnd[2] - oring[2]))
        if d_vec.Length > 1e-6:
            d_vec.normalize()
        else:
            d_vec = FreeCAD.Vector(0.0, 0.0, 1.0)
        bridle_parts.append(Part.makeTorus(38.0, 9.0, ov, d_vec))
        # Center bridle leg (pole top shackle -> O-ring) + left/right flanking patch legs w/ M10 carbine hooks
        for src in (top, ac.bridle_left_xyz_m, ac.bridle_right_xyz_m):
            if src is None:
                continue
            seg = _make_aligned_cylinder(np.asarray(src, dtype=np.float64), oring, radius_mm=6.5)
            if seg is not None:
                bridle_parts.append(seg)
        strap_top = oring
    else:
        main_strap = _make_aligned_cylinder(
            top, gnd, radius_mm=13.5 if guy_system == "webbing_ratchet_4t" else 7.5
        )
        strap_top = top

    # Build ratchet cover sleeve (4FS00074) & ratchet buckle on main guy ropes > 0.75 m long
    guy_len = float(np.linalg.norm(gnd - strap_top))
    if guy_len > 0.75 and ac.anchor_kind != "ground_tie":
        if include_ratchet_cover:
            s_a = strap_top * 0.42 + gnd * 0.58
            s_b = strap_top * 0.22 + gnd * 0.78
            sleeve = _make_aligned_cylinder(s_a, s_b, radius_mm=34.0)
            if sleeve is not None:
                ratchet_parts.append(sleeve)
        r_a = strap_top * 0.20 + gnd * 0.80
        r_b = strap_top * 0.10 + gnd * 0.90
        buckle = _make_aligned_cylinder(r_a, r_b, radius_mm=24.0)
        if buckle is not None:
            ratchet_parts.append(buckle)

    return bridle_parts, main_strap, ratchet_parts


def _build_storm_belt_shapes(belts: List[StretchStormBeltSpec]) -> List[Any]:
    """Build 50 mm 6000 daN Safety Storm Belt segments over canopy and down to ground anchors."""
    shapes: List[Any] = []
    for sb in belts:
        pts = [sb.start_anchor_xyz_m] + list(sb.arch_points_xyz_m) + [sb.end_anchor_xyz_m]
        for k in range(len(pts) - 1):
            seg = _make_aligned_cylinder(
                np.asarray(pts[k], dtype=np.float64),
                np.asarray(pts[k + 1], dtype=np.float64),
                radius_mm=16.0,
            )
            if seg is not None:
                shapes.append(seg)
    return shapes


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


def _build_3d_slip_arrow(start_m: np.ndarray, dir_xy_m: Tuple[float, float]):
    """Build a crisp 3D crimson warning arrow showing mushroom-cap slip direction."""
    import FreeCAD
    import Part

    dx, dy = float(dir_xy_m[0]), float(dir_xy_m[1])
    mag = math.hypot(dx, dy)
    if mag < 0.05:
        return None
    ux, uy = dx / mag, dy / mag
    shaft_len_m = min(1.35, max(0.65, mag * 1.4))
    p0 = start_m + np.array([0.0, 0.0, 0.16])
    p1 = p0 + np.array([ux * shaft_len_m, uy * shaft_len_m, 0.0])
    shaft = _make_aligned_cylinder(p0, p1, radius_mm=34.0)
    # Cone tip
    v1 = FreeCAD.Vector(float(p1[0]) * 1000.0, float(p1[1]) * 1000.0, float(p1[2]) * 1000.0)
    cone_dir = FreeCAD.Vector(ux, uy, 0.0)
    cone = Part.makeCone(95.0, 4.0, 260.0, v1, cone_dir)
    return Part.makeCompound([shaft, cone]) if shaft is not None else cone


def _apply_stretch_viewport_colors(
    study,
    stretch_res: StretchFormFindingResult,
    color_mode: str = "fabric",  # "fabric", "knit_lockup", "stretch_strain", "rain_ponding"
) -> None:
    """Color the 3D stretch membrane in smooth fabric shade, Knit Lock-Up zones, strain %, or rain ponding."""
    import FreeCAD

    if not FreeCAD.GuiUp or study is None:
        return
    shell_obj = study.Document.getObject(f"{study.Name}_MembraneShell")
    surf_obj = study.Document.getObject(f"{study.Name}_MembraneSurface")

    show_mesh = bool(getattr(study, "ShowCalculationMesh", False))
    use_smooth = bool(getattr(study, "SmoothNurbsSurface", True)) and surf_obj is not None and surf_obj.ViewObject is not None

    if color_mode == "fabric" and use_smooth and not show_mesh:
        _, rgb = resolve_stretch_fabric_color(stretch_res.config.fabric_color)
        transp = 12 if stretch_res.config.fabric_color == "white_translucent" else 0
        surf_obj.ViewObject.ShapeColor = rgb
        surf_obj.ViewObject.Transparency = transp
        surf_obj.ViewObject.DisplayMode = "Shaded"
        surf_obj.ViewObject.Visibility = True
        if shell_obj is not None and shell_obj.ViewObject is not None:
            shell_obj.ViewObject.Visibility = False
        return

    if shell_obj is None:
        try:
            from .cad_builder import _build_membrane_shape

            shell_obj = study.Document.addObject("Part::Feature", f"{study.Name}_MembraneShell")
            shell_obj.Label = "Calculation Mesh (FEA / Form-Finding)"
            shell_obj.Shape = _build_membrane_shape(stretch_res.mesh)
            if shell_obj not in study.Group:
                study.addObject(shell_obj)
            shell_obj.purgeTouched()
        except Exception:
            shell_obj = None

    if shell_obj is None or shell_obj.ViewObject is None:
        return

    if color_mode == "knit_lockup" and len(stretch_res.tri_knit_zones) == len(shell_obj.Shape.Faces):
        # 0=Slack/Flutter (Blue), 1=Soft Shaping (Green), 2=Knit-Locked Wind-Stable (Gold), 3=Over-Stretched (Red)
        palette = {
            0: (0.20, 0.54, 0.94, 1.0),
            1: (0.18, 0.78, 0.52, 1.0),
            2: (0.96, 0.75, 0.14, 1.0),
            3: (0.92, 0.18, 0.18, 1.0),
        }
        face_colors = [palette.get(int(z), palette[1]) for z in stretch_res.tri_knit_zones]
        if surf_obj is not None and surf_obj.ViewObject is not None:
            surf_obj.ViewObject.Visibility = False
        shell_obj.ViewObject.Visibility = True
        shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_mesh else "Shaded"
        shell_obj.ViewObject.DiffuseColor = face_colors
        shell_obj.ViewObject.Transparency = 0
    elif color_mode == "rain_ponding" and stretch_res.ponding is not None and len(stretch_res.ponding.tri_pond_depth_mm) == len(shell_obj.Shape.Faces):
        _, base_rgb = resolve_stretch_fabric_color(stretch_res.config.fabric_color)
        face_colors = []
        for d_mm in stretch_res.ponding.tri_pond_depth_mm:
            if float(d_mm) < 2.0:
                face_colors.append((base_rgb[0], base_rgb[1], base_rgb[2], 1.0))
            else:
                u = min(1.0, float(d_mm) / 45.0)
                face_colors.append((0.08 * (1.0 - u), 0.74 - 0.36 * u, 0.96, 1.0))
        if surf_obj is not None and surf_obj.ViewObject is not None:
            surf_obj.ViewObject.Visibility = False
        shell_obj.ViewObject.Visibility = True
        shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_mesh else "Shaded"
        shell_obj.ViewObject.DiffuseColor = face_colors
        shell_obj.ViewObject.Transparency = 0
    elif color_mode == "stretch_strain":
        lim = max(10.0, min(float(stretch_res.elastic_limit_pct), max(float(stretch_res.peak_stretch_pct) * 1.05, 10.0)))
        face_colors = []
        for eps in stretch_res.tri_stretch_pct:
            u = min(1.0, max(0.0, float(eps) / lim))
            if u < 0.35:
                t = u / 0.35
                face_colors.append((0.12, 0.48 + 0.38 * t, 0.92 - 0.28 * t, 1.0))
            elif u < 0.72:
                t = (u - 0.35) / 0.37
                face_colors.append((0.16 + 0.78 * t, 0.86 - 0.08 * t, 0.42 - 0.32 * t, 1.0))
            else:
                t = (u - 0.72) / 0.28
                face_colors.append((0.96, 0.78 - 0.62 * t, 0.12, 1.0))
        if len(face_colors) == len(shell_obj.Shape.Faces):
            if surf_obj is not None and surf_obj.ViewObject is not None:
                surf_obj.ViewObject.Visibility = False
            shell_obj.ViewObject.Visibility = True
            shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_mesh else "Shaded"
            shell_obj.ViewObject.DiffuseColor = face_colors
            shell_obj.ViewObject.Transparency = 0
    else:
        _, rgb = resolve_stretch_fabric_color(stretch_res.config.fabric_color)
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
    pure_parametric: bool = True,
    recompute_doc: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[Any, StretchFormFindingResult, RiggingAssemblyResult]:
    """Build complete 3D FreeCAD stretch tent study, terrain/obstacles, rigging hardware, slip vectors & BOM.

    In default Pure Parametric CAD mode (`pure_parametric=True`), creates ONLY the smooth analytical
    NURBS canopy (`MembraneSurface`) plus 3D Freeform rigging hardware — zero mesh objects are created
    until the user runs the dedicated Tensile Mesher for FEA / Modern FEM / Fluid CFD.
    """
    import FreeCAD
    import Part

    if stretch_res is None:
        solve_cb = (lambda p, m: progress_cb(int(0.84 * max(0, min(100, p))), m)) if progress_cb is not None else None
        stretch_res = solve_stretch_form_finding(config, progress_cb=solve_cb)

    if progress_cb is not None:
        progress_cb(87, "Building smooth analytical NURBS canopy surface (pure parametric CAD)...")

    terrain = config.terrain
    obstacles = config.obstacles or []
    stage = max(1, min(3, int(getattr(config, "rigging_stage", 3))))

    # Remove stale non-stretch architectural CAD hardware from prior studies (only safe outside doc.recompute)
    if recompute_doc:
        for stale in (
            f"{study_name}_MastsAndPoles",
            f"{study_name}_Cables",
            f"{study_name}_Anchors",
            f"{study_name}_AnchorPlates",
            "TensileRiggingAssembly",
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

    eff_pure = bool(pure_parametric) and (not bool(show_calculation_mesh)) and (color_mode == "fabric")
    study = create_or_update_tensile_study(
        doc,
        stretch_res.mesh,
        ff_result=stretch_res.ff_result,
        study_name=study_name,
        build_cad_hardware=False,
        show_calculation_mesh=show_calculation_mesh,
        pure_parametric=eff_pure,
        recompute_doc=False,
    )

    sync_key = (doc.Name, study.Name)
    with _study_sync_guard(sync_key):
        if not hasattr(study, "StretchConfigJSON"):
            study.addProperty("App::PropertyString", "StretchConfigJSON", "Tensile", "Stretch tent parametric config JSON")
        study.StretchConfigJSON = json.dumps(config.to_dict())

    _apply_stretch_viewport_colors(study, stretch_res, color_mode=color_mode)

    if progress_cb is not None:
        progress_cb(92, "Building 3D Freeform poles, mushroom tops, 500 mm patches, V-bridles, pegs & terrain...")

    # Optional 3D Site Terrain & Obstacles (Sloped Hillside, Rough Ground, Trees, Walls, Boulders)
    build_terrain_and_obstacles_3d(
        doc,
        terrain,
        obstacles,
        config.width_m,
        config.length_m,
        guy_offset_m=config.guy_offset_m,
        allow_remove=recompute_doc,
    )

    grp = doc.getObject("StretchRiggingAssembly")
    if grp is None:
        grp = doc.addObject("App::DocumentObjectGroup", "StretchRiggingAssembly")
    grp.Label = f"Stretch Tent Rigging ({STRETCH_POLE_SYSTEMS[config.pole_system]['name'].split('(')[0].strip()})"

    psys = STRETCH_POLE_SYSTEMS.get(config.pole_system, STRETCH_POLE_SYSTEMS["alu_6005_t6"])
    asys = STRETCH_ANCHOR_SYSTEMS.get(config.anchor_system, STRETCH_ANCHOR_SYSTEMS["rebar_pegs_y25"])
    gsys = STRETCH_GUY_SYSTEMS.get(config.guy_system, STRETCH_GUY_SYSTEMS["webbing_ratchet_4t"])
    _, fab_rgb = resolve_stretch_fabric_color(config.fabric_color)
    sock_entry = FREEFORM_POLE_SOCK_COLORS.get(getattr(config, "pole_sock_color", "none"), ("Bare", None))
    pole_rgb = sock_entry[1] if sock_entry[1] is not None else psys["color_rgb"]
    is_sq = bool(psys["is_square"])
    is_truss = bool(psys.get("is_truss", False))
    is_alu = config.pole_system in ("alu_6005_t6", "alu_f_series_hd", "rhi_alu_6061", "alu_truss_290")
    use_v_peg = bool(getattr(config, "use_v_peg_straps", True))
    use_covers = bool(getattr(config, "include_peg_and_ratchet_covers", True))
    use_swivel_cfg = bool(getattr(config, "use_outer_swivel_bases", False))

    pole_shapes = []
    slip_pole_shapes = []
    slip_arrow_shapes = []
    connector_shapes = []
    alu_mush_shapes = []
    mush_cover_shapes = []
    rub_dome_shapes = []
    pvc_cap_shapes = []
    base_plate_shapes = []
    anchor_base_plate_shapes = []
    rub_foot_shapes = []
    patch_std_shapes = []
    patch_act_shapes = []
    bridle_shapes = []
    guy_shapes = []
    v_peg_strap_shapes = []
    peg_cover_shapes = []
    ratchet_shapes = []
    anchor_shapes = []
    storm_belt_shapes = []
    extra_shapes = []
    sidewall_frame_shapes = []
    sidewall_glass_shapes = []
    sidewall_jpeg_shapes = []
    groundsheet_shapes = []
    scale_fig_shapes = []

    internal_poles = [p for p in config.poles if p.role in ("king", "queen")]
    side_pole_dicts = stretch_res.mesh.params.get("side_poles", [])
    side_poles = [StretchPoleSpec.from_dict(d) for d in side_pole_dicts]
    soldier_poles = list(getattr(stretch_res, "soldier_poles", []) or [])
    if not soldier_poles and stretch_res.mesh.params.get("soldier_poles"):
        soldier_poles = [StretchPoleSpec.from_dict(d) for d in stretch_res.mesh.params["soldier_poles"]]

    # 1. Internal King & Queen Push-Up Poles (terrain-following + Slider Base 4FS00250 + Grip Covers GL114800!)
    king_count = 0
    queen_count = 0
    soldier_count = 0
    outer_swivel_count = 0
    outer_rubber_foot_count = 0
    anchor_plate_4fs00260_count = 0
    v_strap_count = 0
    u_peg_count = 0
    total_pole_len_m = 0.0
    connector_count = 0
    if stage > 1:
        for p in internal_poles:
            zg = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
            ps = stretch_res.pole_stability.get(p.pole_id)
            is_slipping = config.simulate_pole_slip and (ps is not None) and (ps.status == "SLIP RISK")
            dx_s, dy_s = ps.slip_vec_xy_m if is_slipping else (0.0, 0.0)
            dz_top = math.sqrt(max(0.25, p.height_m**2 - dx_s**2 - dy_s**2))
            z_vis_top = zg + max(0.5, dz_top - 0.25)
            p0 = np.array([p.x_m, p.y_m, zg])
            p1 = np.array([p.x_m + dx_s, p.y_m + dy_s, z_vis_top])
            p1_arrow = np.array([p.x_m + dx_s, p.y_m + dy_s, zg + dz_top + 0.06])
            total_pole_len_m += p.height_m
            if is_truss and p.role == "king":
                sh = _make_aligned_box_truss_290(p0, p1, width_mm=290.0)
            elif is_sq:
                sh = _make_aligned_square_pole(p0, p1, side_mm=100.0)
            else:
                r_mm = 38.0 if (p.role == "king" or not is_alu) else 32.0
                sh = _make_aligned_cylinder(p0, p1, radius_mm=r_mm)
            if sh is not None:
                if is_slipping:
                    slip_pole_shapes.append(sh)
                    arr = _build_3d_slip_arrow(p1_arrow, (dx_s, dy_s))
                    if arr is not None:
                        slip_arrow_shapes.append(arr)
                else:
                    pole_shapes.append(sh)

            if is_alu and not (is_truss and p.role == "king"):
                secs = decompose_modular_pole_sections(p.height_m)
                z_acc = 0.0
                axis_u = (p1 - p0) / max(float(np.linalg.norm(p1 - p0)), 1e-6)
                for s in secs[:-1]:
                    z_acc += s
                    if 0.3 < z_acc < p.height_m - 0.3:
                        connector_count += 1
                        r_c = 42.0 if p.role == "king" else 36.0
                        c_pt0 = p0 + axis_u * (z_acc - 0.045)
                        c_pt1 = p0 + axis_u * (z_acc + 0.045)
                        csh = _make_aligned_cylinder(c_pt0, c_pt1, radius_mm=r_c)
                        if csh is not None:
                            connector_shapes.append(csh)

            top_tup = (float(p1[0]), float(p1[1]), float(p1[2]))
            ptop_cfg = str(getattr(config, "pole_top_type", "auto") or "auto")
            if p.role == "king":
                king_count += 1
                if ptop_cfg == "rubber_cap_76" or (ptop_cfg == "auto" and p.top_cap == "rubber_cap_76"):
                    rub_dome_shapes.append(_build_mushroom_top_shape(top_tup, diam_mm=76.0))
                else:
                    alu_mush_shapes.append(_build_mushroom_top_shape(top_tup, diam_mm=250.0))
                    if use_covers:
                        mush_cover_shapes.append(build_mushroom_grip_cover_shape(top_tup, diam_mm=258.0))
                base_plate_shapes.append(
                    build_slider_pole_base_assembly((p.x_m, p.y_m, zg), is_swivel=False, is_square_pine=is_sq)
                )
            else:
                queen_count += 1
                rub_dome_shapes.append(_build_mushroom_top_shape(top_tup, diam_mm=150.0))
                rub_foot_shapes.append(_build_rubber_pole_foot_shape((p.x_m, p.y_m, zg), diam_mm=110.0))

        # 1b. Side Wall Soldier Poles (Ø50×1.6 mm inset 1.5 m inside closed 'down' sides!)
        for sol in soldier_poles:
            soldier_count += 1
            zg_s = eval_terrain_z(sol.x_m, sol.y_m, terrain, obstacles)
            p0s = np.array([sol.x_m, sol.y_m, zg_s])
            p1s = np.array([sol.x_m, sol.y_m, zg_s + max(0.5, sol.height_m - 0.09)])
            total_pole_len_m += sol.height_m
            sh_s = _make_aligned_square_pole(p0s, p1s, side_mm=80.0) if is_sq else _make_aligned_cylinder(p0s, p1s, radius_mm=25.0)
            if sh_s is not None:
                pole_shapes.append(sh_s)
            rub_dome_shapes.append(_build_mushroom_top_shape((float(p1s[0]), float(p1s[1]), float(p1s[2])), diam_mm=95.0))
            rub_foot_shapes.append(_build_rubber_pole_foot_shape((sol.x_m, sol.y_m, zg_s), diam_mm=90.0))

    # 2. Protruding Outer Perimeter Poles (+160 mm above canopy hem, 4AR00015 Cap + 4FS00007 Apex Pin + 2x 4FS00155 Bow Shackles)
    cx_all = float(np.mean(stretch_res.mesh.nodes[:, 0]))
    cy_all = float(np.mean(stretch_res.mesh.nodes[:, 1]))
    if stage > 1:
        top_z_lookup = {(round(ac.top_xyz_m[0], 2), round(ac.top_xyz_m[1], 2)): ac.top_xyz_m[2] for ac in stretch_res.anchor_checks}
        for sp in side_poles:
            zg_sp = eval_terrain_z(sp.x_m, sp.y_m, terrain, obstacles)
            nx_u, ny_u = float(sp.normal_xy[0]), float(sp.normal_xy[1])
            n_mag = math.hypot(nx_u, ny_u)
            if n_mag < 1.0e-6:
                vx, vy = sp.x_m - cx_all, sp.y_m - cy_all
                n_mag = math.hypot(vx, vy)
                u_out = (vx / n_mag, vy / n_mag) if n_mag > 1e-6 else (1.0, 0.0)
            else:
                u_out = (nx_u / n_mag, ny_u / n_mag)
            lean_m = sp.height_m * math.sin(math.radians(sp.tilt_out_deg))
            bx = sp.x_m - u_out[0] * lean_m
            by = sp.y_m - u_out[1] * lean_m
            zg_b = eval_terrain_z(bx, by, terrain, obstacles)
            z_top = top_z_lookup.get((round(sp.x_m, 2), round(sp.y_m, 2)), zg_sp + sp.height_m)
            p0 = np.array([bx, by, zg_b])
            p1 = np.array([sp.x_m, sp.y_m, z_top])
            ax_vec = p1 - p0
            ax_len = max(float(np.linalg.norm(ax_vec)), 1.0e-6)
            ax_u = ax_vec / ax_len
            # Authentic Freeform detail: outer perimeter pole extends +160 mm ABOVE canopy hem!
            p1_ext = p1 + ax_u * 0.16
            total_pole_len_m += float(np.linalg.norm(p1_ext - p0))
            if is_sq:
                sh = _make_aligned_square_pole(p0, p1_ext, side_mm=100.0)
            else:
                r_mm = 38.0 if is_alu else 40.0
                sh = _make_aligned_cylinder(p0, p1_ext, radius_mm=r_mm)
            if sh is not None:
                pole_shapes.append(sh)
            pvc_cap_shapes.append(
                build_protruding_outer_pole_apex_shape(
                    hem_pt_m=(float(p1[0]), float(p1[1]), float(p1[2])),
                    axis_dir=(float(ax_u[0]), float(ax_u[1]), float(ax_u[2])),
                    outward_xy=u_out,
                    is_square_pine=is_sq,
                    protrusion_m=0.16,
                )
            )
            wants_swivel = (
                use_swivel_cfg
                or is_sq
                or sp.base_type == "swivel_cup"
                or config.shape == "f_series"
                or config.preset_id == "octa_380"
            )
            if wants_swivel:
                outer_swivel_count += 1
                base_plate_shapes.append(
                    build_slider_pole_base_assembly(
                        (float(p0[0]), float(p0[1]), zg_b),
                        is_swivel=True,
                        is_square_pine=is_sq,
                        tilt_dir_xyz=(float(ax_u[0]), float(ax_u[1]), float(ax_u[2])),
                    )
                )
            else:
                outer_rubber_foot_count += 1
                rub_foot_shapes.append(_build_rubber_pole_foot_shape((float(p0[0]), float(p0[1]), zg_b), diam_mm=95.0))

    # 2b. 500 mm HF-Welded Perimeter Webbing Patches, Quarter-Circle Corners & Inset Cusps
    patches = list(getattr(stretch_res, "perimeter_patches", []) or [])
    if patches:
        patch_std_shapes, patch_act_shapes = _build_perimeter_patches_shapes(
            patches,
            has_insets=bool(config.catenary_boundary_rope),
        )

    # 3. 3-Leg Window V-Bridles + Main Ratchet Guys + Freeform V-Peg Webbing Straps (4FS00043) + Anchor Plates (4FS00260)
    two_peg_count = 0
    vbridle_count = 0
    total_rebar_stakes = 0
    for ac in stretch_res.anchor_checks:
        if ac.o_ring_xyz_m is not None:
            vbridle_count += 1
        strap_top = ac.o_ring_xyz_m if ac.o_ring_xyz_m is not None else ac.top_xyz_m
        dx_a = float(ac.ground_xyz_m[0] - ac.top_xyz_m[0])
        dy_a = float(ac.ground_xyz_m[1] - ac.top_xyz_m[1])
        d_a = math.hypot(dx_a, dy_a)
        u_anc = (dx_a / d_a, dy_a / d_a) if d_a > 1e-5 else (1.0, 0.0)
        zg_top = eval_terrain_z(float(ac.top_xyz_m[0]), float(ac.top_xyz_m[1]), terrain, obstacles)
        is_low_touchdown = (ac.anchor_kind == "corner_45") or (
            config.shape in ("f_series", "octa") and (float(ac.top_xyz_m[2]) - zg_top) <= 0.65
        )
        guy_end_override: Optional[Tuple[float, float, float]] = None

        pegs_n = int(getattr(ac, "pegs_used", 2))
        pegs_mode_sc = str(getattr(config, "pegs_per_guy", "auto") or "auto")
        corner_mode_sc = str(getattr(config, "corner_guy_mode", "auto") or "auto")

        if config.anchor_system == "ballast_concrete":
            anchor_shapes.append(_build_concrete_ballast_shape(ac.ground_xyz_m))
        elif config.anchor_system == "sandbag_holders":
            anchor_shapes.append(_build_sandbag_holder_shape(ac.ground_xyz_m))
        elif ac.anchor_kind == "ground_tie":
            u_peg_count += 1
            anchor_shapes.append(build_u_peg_shape(ac.ground_xyz_m))
        elif pegs_n >= 4:
            # Authentic Freeform Next-Gen 4-peg Anchor Base Plate (4FS00260) at low touchdown corners!
            anchor_plate_4fs00260_count += 1
            total_rebar_stakes += 4
            anchor_base_plate_shapes.append(build_anchor_base_plate_4fs00260(ac.ground_xyz_m, outward_xy=u_anc))
            guy_end_override = (float(ac.ground_xyz_m[0]), float(ac.ground_xyz_m[1]), float(ac.ground_xyz_m[2]) + 0.07)
        elif pegs_n == 1:
            # Single Y25 rebar peg directly on guy rope/ratchet or single-peg corner!
            v_comp, stakes, p_covs, v_junc = build_freeform_v_peg_strap_and_stakes(
                guy_top_m=strap_top,
                ground_m=ac.ground_xyz_m,
                use_v_strap=False,
                two_peg=False,
                use_peg_covers=use_covers,
            )
            total_rebar_stakes += 1
            anchor_shapes.extend(stakes)
            peg_cover_shapes.extend(p_covs)
            guy_end_override = v_junc
        else:
            v_comp, stakes, p_covs, v_junc = build_freeform_v_peg_strap_and_stakes(
                guy_top_m=strap_top,
                ground_m=ac.ground_xyz_m,
                use_v_strap=use_v_peg,
                two_peg=True,
                use_peg_covers=use_covers,
            )
            if v_comp is not None:
                v_strap_count += 1
                two_peg_count += 1
                v_peg_strap_shapes.append(v_comp)
                total_rebar_stakes += 2
            else:
                two_peg_count += 1
                total_rebar_stakes += 2
            anchor_shapes.extend(stakes)
            peg_cover_shapes.extend(p_covs)
            guy_end_override = v_junc

        b_parts, m_strap, r_parts = _build_window_bridle_and_ratchet_shapes(
            ac,
            config.guy_system,
            guy_end_m=guy_end_override,
            include_ratchet_cover=use_covers,
        )
        bridle_shapes.extend(b_parts)
        if m_strap is not None:
            guy_shapes.append(m_strap)
        ratchet_shapes.extend(r_parts)

    # 3b. Over-Canopy 6000 daN Safety Storm Belts + Ground Anchors
    storm_belts = list(getattr(stretch_res, "storm_belts", []) or [])
    if storm_belts:
        storm_belt_shapes = _build_storm_belt_shapes(storm_belts)
        for sb in storm_belts:
            for g_end, g_ref in (
                (sb.start_anchor_xyz_m, sb.arch_points_xyz_m[0]),
                (sb.end_anchor_xyz_m, sb.arch_points_xyz_m[-1]),
            ):
                if config.anchor_system == "ballast_concrete":
                    anchor_shapes.append(_build_concrete_ballast_shape(g_end))
                elif config.anchor_system == "sandbag_holders":
                    anchor_shapes.append(_build_sandbag_holder_shape(g_end))
                else:
                    two_peg_count += 1
                    total_rebar_stakes += 2
                    v_comp, stakes, p_covs, _ = build_freeform_v_peg_strap_and_stakes(
                        guy_top_m=g_ref,
                        ground_m=g_end,
                        use_v_strap=use_v_peg,
                        two_peg=True,
                        use_peg_covers=use_covers,
                    )
                    if v_comp is not None:
                        v_strap_count += 1
                        v_peg_strap_shapes.append(v_comp)
                    anchor_shapes.extend(stakes)
                    peg_cover_shapes.extend(p_covs)

    # 4. Curved Half-Pipe Waterproof Joining Gutter V3, Keder Wall Rails (LC116000), Coupled Units & Framed Clear PVC / V3 Side Panels
    gutter_nodes = stretch_res.mesh.params.get("gutter_nodes", [])
    if gutter_nodes and len(gutter_nodes) >= 2 and stage > 1:
        gut_pts = [
            (float(stretch_res.mesh.nodes[i, 0]), float(stretch_res.mesh.nodes[i, 1]), float(stretch_res.mesh.nodes[i, 2]))
            for i in gutter_nodes
        ]
        extra_shapes.extend(build_halfpipe_joining_gutter_v3(gut_pts))

    b_loop = stretch_res.mesh.edge_cables[0].node_indices if stretch_res.mesh.edge_cables else []
    keder_edges_cfg = list(getattr(config, "keder_edges", []) or [])
    keder_rail_shapes: List[Any] = []
    if keder_edges_cfg and b_loop and stage > 1:
        keder_rail_shapes = build_keder_rail_shapes(stretch_res.mesh.nodes, b_loop, keder_edges_cfg)

    coupled_canopy_shapes: List[Any] = []
    coupled_pole_shapes: List[Any] = []
    for c_spec in (getattr(config, "coupled_tents", []) or []):
        try:
            c_pid = str(c_spec.get("preset_id", config.preset_id))
            c_side = str(c_spec.get("side", "east")).lower()
            c_cfg = create_stretch_preset_config(
                c_pid,
                rigging_style=config.rigging_style,
                pole_system=config.pole_system,
                anchor_system=config.anchor_system,
                fabric_color=config.fabric_color,
            )
            c_res = solve_stretch_form_finding(c_cfg, live_preview=True)
            dx_off, dy_off = 0.0, 0.0
            if c_side == "east":
                dx_off = 0.5 * (float(config.width_m) + float(c_cfg.width_m)) + 0.35
            elif c_side == "west":
                dx_off = -(0.5 * (float(config.width_m) + float(c_cfg.width_m)) + 0.35)
            elif c_side == "north":
                dy_off = 0.5 * (float(config.length_m) + float(c_cfg.length_m)) + 0.35
            else:
                dy_off = -(0.5 * (float(config.length_m) + float(c_cfg.length_m)) + 0.35)
            c_nodes = c_res.mesh.nodes.copy()
            c_nodes[:, 0] += dx_off
            c_nodes[:, 1] += dy_off
            for tri in c_res.mesh.triangles:
                p0 = FreeCAD.Vector(*(c_nodes[int(tri[0])] * 1000.0))
                p1 = FreeCAD.Vector(*(c_nodes[int(tri[1])] * 1000.0))
                p2 = FreeCAD.Vector(*(c_nodes[int(tri[2])] * 1000.0))
                if (p1 - p0).cross(p2 - p0).Length > 1.0:
                    coupled_canopy_shapes.append(Part.Face(Part.makePolygon([p0, p1, p2, p0])))
            for cp in c_cfg.poles:
                zgc = eval_terrain_z(cp.x_m + dx_off, cp.y_m + dy_off, terrain, obstacles)
                p0c = np.array([cp.x_m + dx_off, cp.y_m + dy_off, zgc])
                p1c = np.array([cp.x_m + dx_off, cp.y_m + dy_off, zgc + max(0.5, cp.height_m - 0.1)])
                sh_cp = _make_aligned_cylinder(p0c, p1c, radius_mm=42.0)
                if sh_cp is not None:
                    coupled_pole_shapes.append(sh_cp)
            # Half-pipe Waterproof Joining Gutter V3 along the joining seam
            if c_side in ("east", "west"):
                gx = 0.5 * float(config.width_m) + 0.175 if c_side == "east" else -0.5 * float(config.width_m) - 0.175
                g_span = min(float(config.length_m), float(c_cfg.length_m))
                gz = float(config.eave_height_m) - 0.08
                gut_pts_c = [(gx, float(gy), gz) for gy in np.linspace(-0.48 * g_span, 0.48 * g_span, 11)]
            else:
                gy = 0.5 * float(config.length_m) + 0.175 if c_side == "north" else -0.5 * float(config.length_m) - 0.175
                g_span = min(float(config.width_m), float(c_cfg.width_m))
                gz = float(config.eave_height_m) - 0.08
                gut_pts_c = [(float(gx), gy, gz) for gx in np.linspace(-0.48 * g_span, 0.48 * g_span, 11)]
            extra_shapes.extend(build_halfpipe_joining_gutter_v3(gut_pts_c))
        except Exception:
            pass

    sidewall_sides = {k for k, m in config.side_modes.items() if m == "sidewall"}
    if stage > 1 and sidewall_sides:
        sp_xy = [(float(sp.x_m), float(sp.y_m)) for sp in side_poles]
        terrain_fn = lambda x, y: eval_terrain_z(x, y, terrain, obstacles)
        sw_style = str(getattr(config, "sidewall_style", "clear_pvc") or "clear_pvc")
        allow = None if (config.shape in ("octa", "polygon") or len(sidewall_sides) >= 4) else sidewall_sides
        sidewall_frame_shapes, sidewall_glass_shapes, sidewall_jpeg_shapes = build_framed_clear_sidewall_shapes(
            nodes=stretch_res.mesh.nodes,
            boundary_loop=b_loop,
            terrain_z_fn=terrain_fn,
            side_pole_xy=sp_xy,
            sidewall_style=sw_style,
            allowed_sides=allow,
        )

    # 4b. Internal Perimeter Border Tension Rope (BORDER_ROPE_12MM) inside Scalloped Inset Hem Sleeve
    border_inset_rope_shapes: List[Any] = []
    if config.catenary_boundary_rope and stretch_res.mesh.edge_cables:
        b_loop_raw = stretch_res.mesh.edge_cables[0].node_indices
        b_loop_clean = b_loop_raw[:-1] if (len(b_loop_raw) > 2 and b_loop_raw[0] == b_loop_raw[-1]) else list(b_loop_raw)
        border_inset_rope_shapes = build_internal_border_inset_rope_shapes(
            nodes_m=stretch_res.mesh.nodes,
            boundary_loop=b_loop_clean,
            anchor_node_set=set(stretch_res.mesh.fixed_nodes),
        )

    # 4c. Protective Ground Sheet (FR100285) / Timber Event Flooring Deck
    floor_mode = str(getattr(config, "include_groundsheet_deck", "none") or "none")
    if floor_mode in ("groundsheet", "timber_deck"):
        terrain_fn = lambda x, y: eval_terrain_z(x, y, terrain, obstacles)
        groundsheet_shapes.append(
            build_groundsheet_or_deck_shape(
                width_m=float(config.width_m),
                length_m=float(config.length_m),
                terrain_z_fn=terrain_fn,
                shape=config.shape,
                mode=floor_mode,
            )
        )

    # 4d. 1.78 m Human Scale Reference Figure (positioned cleanly in front of main entrance!)
    if bool(getattr(config, "show_scale_figure", True)):
        fx = min(0.28 * float(config.width_m), 4.2)
        fy = -0.50 * float(config.length_m) - 0.85
        fz = eval_terrain_z(fx, fy, terrain, obstacles)
        scale_fig_shapes.append(build_human_scale_figure_shape((fx, fy, fz)))

    used_rig_names = set()

    def _add_comp(name: str, label: str, shapes: List[Any], rgb: Tuple[float, float, float], transp: int = 0) -> int:
        if not shapes:
            return 0
        obj = doc.getObject(name)
        if obj is None:
            obj = doc.addObject("Part::Feature", name)
        obj.Label = label
        obj.Shape = Part.makeCompound(shapes)
        if obj not in grp.Group:
            grp.addObject(obj)
        used_rig_names.add(obj.Name)
        if FreeCAD.GuiUp and obj.ViewObject:
            obj.ViewObject.ShapeColor = rgb
            obj.ViewObject.Transparency = transp
            obj.ViewObject.Visibility = True
        return len(shapes)

    created = 0
    created += _add_comp("Stretch_Poles", f"Stretch Poles ({len(pole_shapes)}x)", pole_shapes, pole_rgb)
    if slip_pole_shapes:
        created += _add_comp("Stretch_SlippingPoles", f"Unstable / Slipping Poles ({len(slip_pole_shapes)}x)", slip_pole_shapes, (0.94, 0.22, 0.18))
    if slip_arrow_shapes:
        created += _add_comp("Stretch_PoleSlipVectors", "Pole Cap Slip Direction Vectors", slip_arrow_shapes, (0.98, 0.16, 0.16))
    created += _add_comp("Stretch_Connectors", f"Pole O-Ring Connectors [4AP40004] ({len(connector_shapes)}x)", connector_shapes, (0.35, 0.38, 0.42))
    created += _add_comp("Stretch_AluMushroomTops", f"250mm Aluminum Mushroom Tops [FB110590] ({len(alu_mush_shapes)}x)", alu_mush_shapes, (0.86, 0.88, 0.90))
    if mush_cover_shapes:
        created += _add_comp("Stretch_MushroomCovers", f"Mushroom Anti-Slip Grip Covers [GL114800] ({len(mush_cover_shapes)}x)", mush_cover_shapes, fab_rgb)
    created += _add_comp("Stretch_RubberDomeTops", f"150mm/76mm Rubber Pole Tops [FB110580] ({len(rub_dome_shapes)}x)", rub_dome_shapes, (0.94, 0.94, 0.92))
    created += _add_comp("Stretch_OuterCapsApex", f"Protruding Outer Caps, Apex Pins & Shackles [4AR00015/FB110850] ({len(pvc_cap_shapes)}x)", pvc_cap_shapes, (0.14, 0.15, 0.17))
    created += _add_comp("Stretch_BasePlatesCups", f"Universal Base Plates, Slider & Swivel Cups [4FS00242/250/265] ({len(base_plate_shapes)}x)", base_plate_shapes, (0.50, 0.54, 0.58))
    if anchor_base_plate_shapes:
        created += _add_comp("Stretch_AnchorBasePlates", f"4-Peg Corner Anchor Base Plates [4FS00260] ({len(anchor_base_plate_shapes)}x)", anchor_base_plate_shapes, (0.42, 0.46, 0.50))
    created += _add_comp("Stretch_RubberFeet", f"Non-Marking Rubber Pole Feet [4AR00080] ({len(rub_foot_shapes)}x)", rub_foot_shapes, (0.92, 0.92, 0.90))
    if border_inset_rope_shapes:
        created += _add_comp(
            "Stretch_BorderInsetRope",
            f"Internal Border Tension Rope [LB115900] ({stretch_res.border_rope_length_m:.1f} m @ {stretch_res.border_rope_tension_kn:.1f} kN)",
            border_inset_rope_shapes,
            (0.95, 0.76, 0.22),
        )
    if keder_rail_shapes:
        created += _add_comp(
            "Stretch_KederRails",
            f"30×6 mm Keder Wall Track Rails [LC116000] ({', '.join(keder_edges_cfg)})",
            keder_rail_shapes,
            (0.14, 0.16, 0.18),
        )
    if patch_std_shapes or patch_act_shapes:
        patch_rgb = _resolve_hf_welded_patch_rgb(fab_rgb, getattr(config, "lug_color", "black"))
        lug_sku_lbl = "LB115610" if str(getattr(config, "lug_color", "black")).lower() == "grey" else "LB115580"
        created += _add_comp(
            "Stretch_PerimeterPatches",
            f"500 mm HF-Welded Perimeter Patches [{lug_sku_lbl}] ({len(patch_std_shapes) + len(patch_act_shapes)}x)",
            patch_act_shapes + patch_std_shapes,
            patch_rgb,
        )
    if bridle_shapes:
        created += _add_comp("Stretch_WindowBridles", f"3-Leg Window V-Bridles & O-Rings [4FS00020] ({vbridle_count}x)", bridle_shapes, (0.85, 0.65, 0.18))
    created += _add_comp("Stretch_GuyWebbing", f"Perpendicular & Corner Guy Straps [4FS00052] ({len(guy_shapes)}x)", guy_shapes, (0.16, 0.18, 0.22))
    if v_peg_strap_shapes:
        created += _add_comp("Stretch_VPegStraps", f"V-Shaped Twin-Peg Webbing Straps [4FS00043] ({len(v_peg_strap_shapes)}x)", v_peg_strap_shapes, (0.15, 0.17, 0.20))
    if ratchet_shapes:
        created += _add_comp("Stretch_RatchetCovers", f"Guy Ratchets & Protective Sleeves [FB110840/FD110290] ({max(1, len(ratchet_shapes) // 2)}x)", ratchet_shapes, fab_rgb)
    anc_rgb = (0.58, 0.60, 0.62) if config.anchor_system == "ballast_concrete" else ((0.22, 0.24, 0.28) if config.anchor_system == "sandbag_holders" else (0.78, 0.45, 0.15))
    created += _add_comp("Stretch_GroundAnchors", f"Ground Anchors / Y25 Pegs / Ballast [4FS00207] ({len(anchor_shapes)}x)", anchor_shapes, anc_rgb)
    if peg_cover_shapes:
        created += _add_comp("Stretch_PegCovers", f"Protective Fabric Peg Covers [PEGC0001] ({len(peg_cover_shapes)}x)", peg_cover_shapes, fab_rgb)
    if storm_belt_shapes:
        created += _add_comp("Stretch_StormBelts", f"Over-Canopy 6000 daN Storm Belts [FC110160] ({len(storm_belts)}x)", storm_belt_shapes, (0.94, 0.34, 0.12))
    if extra_shapes:
        created += _add_comp("Stretch_JoiningGutter", "Waterproof Half-Pipe Joining Gutter V3 [GUTTER_V3]", extra_shapes, (0.20, 0.55, 0.80))
    if coupled_canopy_shapes:
        created += _add_comp("Stretch_CoupledCanopy", f"Coupled Companion Stretch Unit ({len(config.coupled_tents)}x)", coupled_canopy_shapes, fab_rgb)
        obj_cc = doc.getObject("Stretch_CoupledCanopy")
        if FreeCAD.GuiUp and obj_cc is not None and obj_cc.ViewObject is not None:
            obj_cc.ViewObject.DisplayMode = "Shaded"
    if coupled_pole_shapes:
        created += _add_comp("Stretch_CoupledPoles", f"Coupled Unit Centre Poles ({len(coupled_pole_shapes)}x)", coupled_pole_shapes, pole_rgb)
    if sidewall_frame_shapes and sidewall_glass_shapes:
        created += _add_comp("Stretch_SidewallFrames", "Drop-Down Side V3 Fabric Valance, Skirt & Mullions", sidewall_frame_shapes, fab_rgb)
        created += _add_comp("Stretch_Sidewalls", "Drop-Down Side V3 Clear PVC Window Panels [SIDEWALL_V3_CLEAR]", sidewall_glass_shapes, (0.78, 0.90, 0.96), transp=72)
    elif sidewall_frame_shapes:
        created += _add_comp("Stretch_Sidewalls", "Drop-Down Side V3 Solid Fabric Panels / Doors", sidewall_frame_shapes, fab_rgb, transp=0)
    if sidewall_jpeg_shapes:
        created += _add_comp("Stretch_SidewallJPegs", f"40 cm Side Wall 'J' Pegs [4FS00225] ({len(sidewall_jpeg_shapes)}x)", sidewall_jpeg_shapes, (0.72, 0.74, 0.78))
    if groundsheet_shapes:
        gs_rgb = (0.58, 0.42, 0.26) if floor_mode == "timber_deck" else (0.34, 0.37, 0.41)
        gs_lbl = "Timber Event Flooring Deck" if floor_mode == "timber_deck" else "Protective Ground Sheet [FR100285]"
        created += _add_comp("Stretch_GroundSheet", gs_lbl, groundsheet_shapes, gs_rgb)
    if scale_fig_shapes:
        created += _add_comp("Stretch_ScaleFigure", "1.78 m Human Scale Reference Figure", scale_fig_shapes, (0.26, 0.46, 0.68))

    # Remove (outside recompute) or clear & hide (inside recompute) obsolete rigging layers
    for ch in list(getattr(grp, "Group", []) or []):
        if ch.Name not in used_rig_names:
            if recompute_doc:
                try:
                    doc.removeObject(ch.Name)
                except Exception:
                    pass
            else:
                try:
                    ch.Shape = Part.Shape()
                    if FreeCAD.GuiUp and ch.ViewObject is not None:
                        ch.ViewObject.Visibility = False
                except Exception:
                    pass

    # Assemble Complete Authentic Freeform® SKU Rigging BOM (including Canopy Fabric & 3-Ply Hem Self-Weight)!
    bom: List[RiggingBOMItem] = []
    n_anchors = len(stretch_res.anchor_checks) + 2 * len(storm_belts)
    pmat_king = get_pole_material(str(psys["king_pole_id"]))
    pole_mass_kg = total_pole_len_m * pmat_king.weight_kg_m
    mat_fab = get_membrane_material(config.fabric_id)
    eff_gsm = float(stretch_res.fabric_weight_g_m2 or mat_fab.weight_g_m2)
    fab_sku = "F3PRO_720" if (config.fabric_id == "stretch_v3_720" and abs(eff_gsm - 720.0) < 1.0) else f"FAB_{int(round(eff_gsm))}"
    inset_tag = f", {config.border_inset_pct:.0f}% Insets" if config.catenary_boundary_rope else ""
    bom.append(
        RiggingBOMItem(
            part_id=fab_sku,
            name=(
                f"[{fab_sku}] Freeform® F3 Pro Stretch Canopy + 3-Ply Hem "
                f"({eff_gsm:.0f} g/m², {stretch_res.ff_result.surface_area_m2:.0f} m²{inset_tag})"
                if config.fabric_id == "stretch_v3_720"
                else f"[{fab_sku}] {mat_fab.name.split('—')[0].strip()} Canopy + 3-Ply Hem "
                f"({eff_gsm:.0f} g/m², {stretch_res.ff_result.surface_area_m2:.0f} m²{inset_tag})"
            ),
            category="membrane",
            standard="EN 13782 / DIN 4102 B1",
            quantity=1,
            unit_length_m=config.length_m,
            total_mass_kg=round(stretch_res.fabric_mass_kg, 1),
            unit_wll_kn=round(mat_fab.tensile_strength_warp_kn_m / max(mat_fab.safety_factor_uls, 1.0), 1),
        )
    )
    if config.catenary_boundary_rope and stretch_res.border_rope_length_m > 0.5:
        rope_len = float(stretch_res.border_rope_length_m)
        bom.append(
            RiggingBOMItem(
                part_id="BORDER_ROPE_12MM",
                name=(
                    f"[BORDER_ROPE_12MM] Internal Perimeter Hem Tension Rope "
                    f"(Ø12 mm Braided PES, {rope_len:.1f} m @ {stretch_res.border_rope_tension_kn:.1f} kN)"
                ),
                category="tensioning",
                standard="EN 13782",
                quantity=1,
                unit_length_m=rope_len,
                total_mass_kg=round(rope_len * 0.115 + 0.8, 1),
                unit_wll_kn=12.0,
            )
        )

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
        if config.pole_system == "rhi_alu_6061":
            c_sku = "PC76009"
        elif config.shape == "f_series" or config.pole_system == "alu_f_series_hd":
            c_sku = "4AP40011"
        else:
            c_sku = "4AP40004"
        c_item = FREEFORM_RIGGING_CATALOG[c_sku]
        bom.append(
            RiggingBOMItem(
                c_sku,
                f"[{c_sku}] {c_item.name}",
                "stretch_poles",
                "6005-T6 / EN 13782",
                connector_count,
                0.28,
                connector_count * c_item.unit_mass_kg,
                c_item.wll_kn,
            )
        )
    if king_count:
        bom.append(
            RiggingBOMItem(
                "4AR00065",
                "[4AR00065] 250 mm Aluminum Mushroom Pole Top" + (" + [GL114800] Grip Cover" if use_covers else ""),
                "pole_tops",
                "EN 13782",
                king_count,
                0.0,
                king_count * (1.62 if use_covers else 1.40),
                40.0,
            )
        )
    if queen_count:
        bom.append(
            RiggingBOMItem(
                "4AR00045",
                "[4AR00045] 150 mm Non-Marking White Rubber Pole Top",
                "pole_tops",
                "EN 13782",
                queen_count,
                0.0,
                queen_count * 0.92,
                25.0,
            )
        )
    if soldier_count:
        bom.append(
            RiggingBOMItem(
                "4AR00025",
                "[4AR00025] Side Wall Soldier Poles Ø50×1.6 mm (1.5 m Inset) + 50 mm Cap",
                "stretch_poles",
                "EN 1999-1-1",
                soldier_count,
                soldier_poles[0].height_m if soldier_poles else 2.4,
                soldier_count * 2.1,
                6.6,
            )
        )
    if side_poles:
        bom.append(
            RiggingBOMItem(
                "4AR00015",
                "[4AR00015 / 4FS00007 / 4FS00155] Protruding Outer Cap + Apex Pin + 2× 12 mm Bow Shackles",
                "hardware",
                "EN 13889",
                len(side_poles),
                0.16,
                len(side_poles) * 0.95,
                15.0,
            )
        )
    if vbridle_count:
        bom.append(
            RiggingBOMItem(
                "4FS00020",
                "[4FS00020 / 4FS00195] 3-Leg Window V-Bridle + SS O-Ring + 2× M10 Carbine Hooks",
                "tensioning",
                "EN 13782",
                vbridle_count,
                2.5,
                vbridle_count * 1.13,
                6.5,
            )
        )
    if king_count:
        if is_truss:
            tb = FREEFORM_RIGGING_CATALOG["TRUSS_BASE_290"]
            bom.append(
                RiggingBOMItem(
                    "TRUSS_BASE_290",
                    f"[TRUSS_BASE_290] {tb.name}",
                    "bases",
                    "EN 1999-1-1",
                    king_count,
                    0.0,
                    king_count * tb.unit_mass_kg,
                    tb.wll_kn,
                )
            )
        else:
            bom.append(
                RiggingBOMItem(
                    "4FS00242_250",
                    "[4FS00242 / 4FS00250] Universal Base Plate + Slider Pole Base (4-Pegged)",
                    "bases",
                    "EN 13782",
                    king_count,
                    0.0,
                    king_count * 7.5,
                    40.0,
                )
            )
    if outer_swivel_count:
        bom.append(
            RiggingBOMItem(
                "4FS00242_265",
                "[4FS00242 / 4FS00265] Universal Base Plate + Swivel Base Cup (Outer Poles)",
                "bases",
                "EN 13782",
                outer_swivel_count,
                0.0,
                outer_swivel_count * 8.25,
                34.0,
            )
        )
    if anchor_plate_4fs00260_count:
        bom.append(
            RiggingBOMItem(
                "4FS00260",
                "[4FS00260] 4-Peg Corner Anchor Base Plate (300×300 mm + D-Ring)",
                "bases",
                "EN 13782",
                anchor_plate_4fs00260_count,
                0.0,
                anchor_plate_4fs00260_count * 4.6,
                28.0,
            )
        )
    n_rubber_feet = queen_count + outer_rubber_foot_count + soldier_count
    if n_rubber_feet:
        bom.append(
            RiggingBOMItem(
                "4AR00080",
                "[4AR00080 / 4AR00070] Non-Marking Rubber Pole Foot (Outer, Queen & Soldier Poles)",
                "bases",
                "EN 13782",
                n_rubber_feet,
                0.0,
                n_rubber_feet * 0.55,
                22.0,
            )
        )
    if getattr(config, "pole_sock_color", "none") != "none" and len(pole_shapes) > 0:
        bom.append(
            RiggingBOMItem(
                "POLE_SOCK_76",
                f"[POLE_SOCK_76] {sock_entry[0]}",
                "accessories",
                "Freeform®",
                len(pole_shapes),
                total_pole_len_m / max(len(pole_shapes), 1),
                len(pole_shapes) * 0.35,
                0.0,
            )
        )
    if patches:
        bom.append(
            RiggingBOMItem(
                "perimeter_patch_500mm",
                "Reinforced 500 mm 3-Layer Perimeter Webbing Patch Tabs",
                "membrane",
                "EN 13782",
                len(patches),
                0.5,
                len(patches) * 0.12,
                5.0,
            )
        )
    n_guy_straps = len([ac for ac in stretch_res.anchor_checks if ac.anchor_kind != "ground_tie"])
    bom.append(
        RiggingBOMItem(
            "4FS00052" if config.guy_system == "webbing_ratchet_4t" else "4FS00022",
            ("[4FS00052] " if config.guy_system == "webbing_ratchet_4t" else "[4FS00022] ")
            + gsys["name"]
            + (" + [4FS00074] Ratchet Covers" if use_covers else ""),
            "tensioning",
            "EN 12195-2",
            max(n_guy_straps, 1),
            config.guy_offset_m * 1.4,
            max(n_guy_straps, 1) * (2.03 if use_covers else 1.85),
            float(gsys["wll_kn"]),
        )
    )
    if v_strap_count > 0:
        bom.append(
            RiggingBOMItem(
                "4FS00043",
                "[4FS00043] V-Shaped Twin-Peg Webbing Strap (Signature Dual-Stake Fork)",
                "tensioning",
                "EN 12195-2",
                v_strap_count,
                1.4,
                v_strap_count * 0.48,
                16.0,
            )
        )
    n_pegs_total = max(total_rebar_stakes, n_anchors + two_peg_count) + (king_count + outer_swivel_count) * 4
    if config.anchor_system == "rebar_pegs_y25":
        bom.append(
            RiggingBOMItem(
                "4FS00207",
                "[4FS00207 / 4FS00205] Y25 Rebar Steel Pegs (1.0–1.2 m)" + (" + [PEGC0001] Peg Covers" if use_covers else ""),
                "anchoring",
                "EN 13782",
                n_pegs_total,
                1.2,
                n_pegs_total * 4.8,
                7.8,
            )
        )
        if u_peg_count > 0:
            bom.append(
                RiggingBOMItem(
                    "4FS00227",
                    "[4FS00227] Galvanised Ground Hem 'U' Pegs (Closed Sides)",
                    "anchoring",
                    "EN 13782",
                    u_peg_count,
                    0.3,
                    u_peg_count * 0.35,
                    1.8,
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
    if sidewall_frame_shapes or sidewall_glass_shapes:
        bom.append(
            RiggingBOMItem(
                "SIDEWALL_V3_CLEAR",
                "[SIDEWALL_V3_CLEAR] Drop-Down Side V3 Framed "
                + ("Clear PVC Panels" if getattr(config, "sidewall_style", "clear_pvc") == "clear_pvc" else "Solid Panels"),
                "accessories",
                "EN 13782",
                max(1, len(sidewall_sides)),
                max(config.width_m, config.length_m),
                max(1, len(sidewall_sides)) * 12.5,
                4.0,
            )
        )
    if sidewall_jpeg_shapes:
        bom.append(
            RiggingBOMItem(
                "4FS00225",
                "[4FS00225] 40 cm Side Wall 'J' Pegs",
                "anchoring",
                "EN 13782",
                len(sidewall_jpeg_shapes),
                0.4,
                len(sidewall_jpeg_shapes) * 0.45,
                2.2,
            )
        )
    if config.joined_units >= 2:
        bom.append(
            RiggingBOMItem(
                "GUTTER_V3",
                f"[GUTTER_V3] Waterproof Half-Pipe Joining Gutter V3 + Double Keder ({config.length_m:.1f} m)",
                "accessories",
                "EN 13782",
                1,
                config.length_m,
                config.length_m * 1.25,
                15.0,
            )
        )
    if storm_belts:
        bom.append(
            RiggingBOMItem(
                "FR101055",
                "[FR101055] Over-Canopy Safety Storm Belt Set (50 mm 6000 daN PES)",
                "accessories",
                "EN 12195-2",
                len(storm_belts),
                config.length_m + 2.0 * config.guy_offset_m,
                len(storm_belts) * 4.8,
                30.0,
            )
        )
    if floor_mode == "groundsheet":
        bom.append(
            RiggingBOMItem(
                "FR100285",
                f"[FR100285] Protective Ground Sheet / Rigging Mat ({config.width_m:.0f}×{config.length_m:.0f} m)",
                "accessories",
                "Freeform®",
                1,
                config.length_m,
                round(config.width_m * config.length_m * 0.24, 1),
                0.0,
            )
        )
    # Crew Rigging Tool & PVC Transport Bag Kit (per Freeform® official equipment schedule)
    use_hyd_lifter = (config.shape == "f_series") or (max((p.height_m for p in internal_poles), default=0.0) >= 6.0)
    bom.append(
        RiggingBOMItem(
            "4FS00223" if use_hyd_lifter else "4FS00221",
            "[4FS00223 / 4FS00224 / 4FS00219] Hydraulic Pole Lifter + Guiding Tool + Peg Popper Kit"
            if use_hyd_lifter
            else "[4FS00221 / 4FS00224 / 4FS00219] Manual Pole Lifter + Guiding Tool + Peg Popper Kit",
            "tools",
            "Freeform®",
            1,
            0.0,
            23.1 if use_hyd_lifter else 13.1,
            0.0,
        )
    )
    n_pole_bags = max(1, int(math.ceil(len(pole_shapes) / 10.0)))
    bom.append(
        RiggingBOMItem(
            "TENT_BAG_BOX",
            f"[TENT_BAG_BOX / POLE_BAG_3400 / ACCESSORY_BAG] PVC Tent Box Bag + {n_pole_bags}× Pole Bags + Accessory Bag",
            "bags",
            "Freeform®",
            1 + n_pole_bags + 1,
            3.4,
            5.8 + n_pole_bags * 3.2 + 0.9,
            0.0,
        )
    )

    total_ballast_kg = sum(item.ballast_mass_kg for item in bom)
    total_hw_kg = sum(item.total_mass_kg for item in bom) - total_ballast_kg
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

    with _study_sync_guard(sync_key):
        if not hasattr(study, "RiggingPlanJSON"):
            study.addProperty("App::PropertyString", "RiggingPlanJSON", "Tensile", "Rigging BOM & ballast JSON")
        study.RiggingPlanJSON = json.dumps(rig_res.to_dict())
        if recompute_doc:
            doc.recompute()
        else:
            for gname in ("StretchRiggingAssembly", "StretchSiteTerrain"):
                gobj = doc.getObject(gname)
                if gobj is not None:
                    for ch in list(getattr(gobj, "Group", []) or []):
                        try:
                            ch.purgeTouched()
                        except Exception:
                            pass
                    try:
                        gobj.purgeTouched()
                    except Exception:
                        pass
    if progress_cb is not None:
        progress_cb(
            100,
            f"3D Stretch Tent ready: {created} rigging parts, Area={stretch_res.ff_result.surface_area_m2:.1f} m², "
            f"Peak Strain={stretch_res.peak_stretch_pct:.1f}%",
        )
    return study, stretch_res, rig_res
