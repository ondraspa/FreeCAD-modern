# SPDX-License-Identifier: LGPL-2.1-or-later

"""Parametric Geodesic Dome Engineering Engine (Temporal Event Domes & Insulated Dome Houses).

Headless App-safe core module (no Qt / FreeCADGui imports).

Supports:
  - Polyhedra: Icosahedron (5-fold) & Octahedron (4-fold)
  - Frequencies: 1V .. 6V
  - Subdivisions: Class I Alternate, Class I Kruschke (flat base), Class II Triacon,
    and Dual Honeycomb / Fullerene (pentagons + hexagons for CNC CLT/timber shells)
  - Truncations: 3/8, 1/2, 7/12, 5/8, 3/4, 1/1 (full sphere) + flat-base alignment
  - 7 Real-world construction approaches across Temporary Event / Glamping domes and
    Permanent / Double-Layered Super-Insulated Geodesic Dome Houses
  - Exact fabrication math: strut center-to-center & cut lengths, end bend angles (steel),
    compound miter/bevel/longitudinal rip angles (GoodKarma / Kruschke / Double-Layer timber),
    hub drilling angles, triangular/polygonal cladding & insulation panel cuts, 6 m stock bar
    and 1220x2440 mm sheet nesting, ISO 6946 thermal U/R-value & condensation check
  - 3D FreeCAD parametric scene builder (color-coded strut groups, double-layer inner/outer
    frames, radial thermal-break webs, hubs, insulation batts, outer cladding, inner liner,
    glazing & skylight oculus, stem wall & foundation, entrance portal, loft mezzanine, and
    90-degree section cutaway mode) + 1-click export to TensileMesh for Wind / FEA / CFD.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .mesh_model import CableChain, PoleChain, TensileMesh


# ---------------------------------------------------------------------------
# Color Palette for Strut Types (matching 3D viewport & 2D Blueprint Drawings)
# ---------------------------------------------------------------------------

STRUT_TYPE_PALETTE: List[Tuple[str, Tuple[float, float, float]]] = [
    ("#dc2626", (0.86, 0.15, 0.15)),  # A — Red
    ("#2563eb", (0.15, 0.39, 0.92)),  # B — Royal Blue
    ("#16a34a", (0.09, 0.64, 0.29)),  # C — Emerald Green
    ("#d97706", (0.85, 0.47, 0.02)),  # D — Amber Orange
    ("#7c3aed", (0.49, 0.23, 0.93)),  # E — Violet
    ("#0891b2", (0.03, 0.57, 0.70)),  # F — Cyan Teal
    ("#db2777", (0.86, 0.15, 0.47)),  # G — Magenta
    ("#65a30d", (0.40, 0.64, 0.05)),  # H — Lime
    ("#0f766e", (0.06, 0.46, 0.43)),  # I — Deep Teal
    ("#b45309", (0.71, 0.33, 0.04)),  # J — Copper
    ("#4f46e5", (0.31, 0.27, 0.90)),  # K — Indigo
    ("#be123c", (0.75, 0.07, 0.24)),  # L — Crimson
    ("#0284c7", (0.01, 0.52, 0.78)),  # M — Sky Blue
    ("#9333ea", (0.58, 0.20, 0.92)),  # N — Purple
]


def _strut_color(index: int, is_inner: bool = False, is_spacer: bool = False) -> Tuple[str, Tuple[float, float, float]]:
    if is_spacer:
        return ("#64748b", (0.40, 0.46, 0.55))
    hex_c, rgb = STRUT_TYPE_PALETTE[index % len(STRUT_TYPE_PALETTE)]
    if is_inner:
        # Lighter pastel tint for inner double-layer chords so outer vs inner reads clearly
        rgb_in = tuple(min(1.0, 0.35 + 0.65 * c) for c in rgb)
        r_i, g_i, b_i = (int(round(c * 255)) for c in rgb_in)
        return (f"#{r_i:02x}{g_i:02x}{b_i:02x}", rgb_in)  # type: ignore[return-value]
    return (hex_c, rgb)


# ---------------------------------------------------------------------------
# Catalogs: Approaches, Insulation, Cladding, Profiles, Glazing & 12 Presets
# ---------------------------------------------------------------------------

DOME_APPROACHES: Dict[str, Dict[str, Any]] = {
    "event_flattened_steel": {
        "name": "Event — Hubless Flattened Steel Tubes (Freedomes / Pacific Domes)",
        "category": "event",
        "connection": "flattened_bolt",
        "material": "Galvanized Steel S235/S355",
        "default_profile": "tube_33_7x2_3",
        "default_cladding": "pvc_850_white",
        "default_insulation": "none",
        "default_insulation_mm": 0.0,
        "default_double_layer": False,
        "default_cavity_mm": 0.0,
        "hub_deduction_mm": 0.0,
        "flat_extension_mm": 38.0,
        "bolt_spec": "M10 × 65 mm Class 8.8 + Fender Washers",
        "thermal_bridge_factor": 0.22,
        "description": (
            "Industry-standard temporary event geodesic dome: galvanized steel pipes with hydraulically "
            "flattened, bent, and drilled ends bolted directly together in 5-way and 6-way vertices. "
            "Fast crew assembly, minimal hub cost, tensioned architectural PVC cover + panoramic bay."
        ),
    },
    "event_star_hub_alu": {
        "name": "Event — Extruded Aluminum + CNC Star Hubs (Rapid Expo)",
        "category": "event",
        "connection": "star_hub",
        "material": "Aluminum 6061-T6 / 6005-T6",
        "default_profile": "alu_45x3_0",
        "default_cladding": "pvc_850_white",
        "default_insulation": "none",
        "default_insulation_mm": 0.0,
        "default_double_layer": False,
        "default_cavity_mm": 0.0,
        "hub_deduction_mm": 42.0,
        "flat_extension_mm": 0.0,
        "bolt_spec": "Ø12 mm Quick-Lock Pin / M12 Stainless Bolt",
        "thermal_bridge_factor": 0.25,
        "description": (
            "Lightweight anodized aluminum event dome using machined star/sleeve connectors with "
            "positive socket stops. Ideal for touring roadshows, trade fairs, and rapid repeated deployment."
        ),
    },
    "glamping_insulated_pvc": {
        "name": "Glamping — Steel Frame + Multi-Layer Thermal Winter Liner",
        "category": "event",
        "connection": "flattened_bolt",
        "material": "Galvanized Steel S235 + Quilted Thermal Liner",
        "default_profile": "tube_33_7x2_3",
        "default_cladding": "pvc_850_sand",
        "default_insulation": "quilted_event_liner",
        "default_insulation_mm": 35.0,
        "default_double_layer": False,
        "default_cavity_mm": 45.0,
        "hub_deduction_mm": 0.0,
        "flat_extension_mm": 38.0,
        "bolt_spec": "M10 × 65 mm Galvanized + Acoustic/Thermal Clips",
        "thermal_bridge_factor": 0.16,
        "description": (
            "4-season eco-glamping dome combining a galvanized steel flattened-tube frame, waterproof "
            "PVC outer skin, reflective multi-layer quilted wool/cotton winter liner, panoramic bay window, "
            "and raised timber deck."
        ),
    },
    "house_double_layer_insulated": {
        "name": "House — Double-Layered Offset Timber Shell (Super-Insulated)",
        "category": "house",
        "connection": "double_layer_offset",
        "material": "C24 Structural Timber (Outer + Inner Offset Shells)",
        "default_profile": "timber_45x145",
        "default_cladding": "cedar_shingles",
        "default_insulation": "wood_fiber",
        "default_insulation_mm": 240.0,
        "default_double_layer": True,
        "default_cavity_mm": 240.0,
        "hub_deduction_mm": 0.0,
        "flat_extension_mm": 0.0,
        "bolt_spec": "Ø8 × 140 mm Structural Wood Screws + 18 mm Birch Gusset Webs",
        "thermal_bridge_factor": 0.04,
        "description": (
            "High-performance permanent geodesic dome house with TWO concentric offset timber shells "
            "(outer structural shell + inner finish shell separated by a 200–320 mm continuous insulation "
            "cavity). Eliminates metal hub thermal bridging and achieves PassivHaus/nZEB U-values (0.13–0.18 W/m²K)."
        ),
    },
    "house_goodkarma_hubless": {
        "name": "House — Hubless GoodKarma Timber (Beveled Triangle Panels)",
        "category": "house",
        "connection": "goodkarma_bevel",
        "material": "C24 Structural Timber (Hubless Compound Miter)",
        "default_profile": "timber_45x195",
        "default_cladding": "standing_seam_metal",
        "default_insulation": "mineral_rockwool",
        "default_insulation_mm": 180.0,
        "default_double_layer": False,
        "default_cavity_mm": 195.0,
        "hub_deduction_mm": 0.0,
        "flat_extension_mm": 0.0,
        "bolt_spec": "Ø6 × 100 mm Counter-Sunk Timber Screws (Zero Metal Hubs)",
        "thermal_bridge_factor": 0.11,
        "description": (
            "Hubless timber construction where compound-mitered struts form self-contained prefabricated "
            "triangular cassettes screwed directly face-to-face. Zero metal connector cost and zero cold hubs."
        ),
    },
    "house_kruschke_hub_timber": {
        "name": "House — Hub-and-Strut Timber (Steel Star / Pipe Hubs)",
        "category": "house",
        "connection": "timber_steel_hub",
        "material": "C24 Timber Struts + Powder-Coated Steel Star Hubs",
        "default_profile": "timber_60x160",
        "default_cladding": "epdm_shingle",
        "default_insulation": "blown_cellulose",
        "default_insulation_mm": 180.0,
        "default_double_layer": False,
        "default_cavity_mm": 160.0,
        "hub_deduction_mm": 55.0,
        "flat_extension_mm": 0.0,
        "bolt_spec": "2× M12 × 90 mm Through-Bolts per Strut End in Steel Hub",
        "thermal_bridge_factor": 0.17,
        "description": (
            "Classic residential timber dome using welded steel star/pipe hubs with simple square/single-miter "
            "strut cuts. Very high structural stiffness and straightforward workshop carpentry."
        ),
    },
    "house_double_layer_honeycomb": {
        "name": "House — Double-Layer Fullerene Hex-Pent Timber Shell (CNC)",
        "category": "house",
        "connection": "double_layer_offset",
        "material": "CNC Birch LVL / CLT Hex-Pent Dual Coffer Shell",
        "default_profile": "timber_45x145",
        "default_cladding": "larch_rainscreen",
        "default_insulation": "wood_fiber",
        "default_insulation_mm": 240.0,
        "default_double_layer": True,
        "default_cavity_mm": 240.0,
        "hub_deduction_mm": 0.0,
        "flat_extension_mm": 0.0,
        "bolt_spec": "CNC Finger-Joints + Ø8 × 120 mm Timber Screws + Plywood Gussets",
        "thermal_bridge_factor": 0.05,
        "description": (
            "Dual-polyhedron (Goldberg fullerene) hexagonal & pentagonal timber dome house with double-layer "
            "insulated coffers. Maximizes unobstructed hex/pent glazing openings and organic interior aesthetics."
        ),
    },
}


STRUT_PROFILES: Dict[str, Dict[str, Any]] = {
    "tube_26_9x2_0": {
        "name": "Steel Tube Ø26.9 × 2.0 mm (DN20 Galv)",
        "shape": "tube",
        "od_mm": 26.9,
        "wall_mm": 2.0,
        "width_mm": 26.9,
        "depth_mm": 26.9,
        "kg_per_m": 1.23,
        "stock_len_m": 6.0,
        "e_gpa": 210.0,
        "fy_mpa": 235.0,
    },
    "tube_33_7x2_3": {
        "name": "Steel Tube Ø33.7 × 2.3 mm (DN25 Galv)",
        "shape": "tube",
        "od_mm": 33.7,
        "wall_mm": 2.3,
        "width_mm": 33.7,
        "depth_mm": 33.7,
        "kg_per_m": 1.78,
        "stock_len_m": 6.0,
        "e_gpa": 210.0,
        "fy_mpa": 235.0,
    },
    "tube_42_4x2_6": {
        "name": "Steel Tube Ø42.4 × 2.6 mm (DN32 Heavy)",
        "shape": "tube",
        "od_mm": 42.4,
        "wall_mm": 2.6,
        "width_mm": 42.4,
        "depth_mm": 42.4,
        "kg_per_m": 2.55,
        "stock_len_m": 6.0,
        "e_gpa": 210.0,
        "fy_mpa": 355.0,
    },
    "tube_48_3x3_0": {
        "name": "Steel Tube Ø48.3 × 3.0 mm (DN40 Expo)",
        "shape": "tube",
        "od_mm": 48.3,
        "wall_mm": 3.0,
        "width_mm": 48.3,
        "depth_mm": 48.3,
        "kg_per_m": 3.35,
        "stock_len_m": 6.0,
        "e_gpa": 210.0,
        "fy_mpa": 355.0,
    },
    "alu_45x3_0": {
        "name": "Alu 6061-T6 Tube Ø45.0 × 3.0 mm",
        "shape": "tube",
        "od_mm": 45.0,
        "wall_mm": 3.0,
        "width_mm": 45.0,
        "depth_mm": 45.0,
        "kg_per_m": 1.07,
        "stock_len_m": 6.0,
        "e_gpa": 69.0,
        "fy_mpa": 240.0,
    },
    "timber_45x95": {
        "name": "C24 Timber 45 × 95 mm (2×4″ Greenhouse/Inner)",
        "shape": "rect",
        "od_mm": 0.0,
        "wall_mm": 0.0,
        "width_mm": 45.0,
        "depth_mm": 95.0,
        "kg_per_m": 2.05,
        "stock_len_m": 4.8,
        "e_gpa": 11.0,
        "fy_mpa": 24.0,
    },
    "timber_45x145": {
        "name": "C24 Timber 45 × 145 mm (2×6″ Standard House)",
        "shape": "rect",
        "od_mm": 0.0,
        "wall_mm": 0.0,
        "width_mm": 45.0,
        "depth_mm": 145.0,
        "kg_per_m": 3.13,
        "stock_len_m": 4.8,
        "e_gpa": 11.0,
        "fy_mpa": 24.0,
    },
    "timber_45x195": {
        "name": "C24 Timber 45 × 195 mm (2×8″ Deep Insulated)",
        "shape": "rect",
        "od_mm": 0.0,
        "wall_mm": 0.0,
        "width_mm": 45.0,
        "depth_mm": 195.0,
        "kg_per_m": 4.21,
        "stock_len_m": 4.8,
        "e_gpa": 11.0,
        "fy_mpa": 24.0,
    },
    "timber_60x160": {
        "name": "C24 / KVH Timber 60 × 160 mm (Hub House)",
        "shape": "rect",
        "od_mm": 0.0,
        "wall_mm": 0.0,
        "width_mm": 60.0,
        "depth_mm": 160.0,
        "kg_per_m": 4.61,
        "stock_len_m": 5.0,
        "e_gpa": 11.0,
        "fy_mpa": 24.0,
    },
}


INSULATION_MATERIALS: Dict[str, Dict[str, Any]] = {
    "none": {
        "name": "None (Uninsulated Summer Event Shell)",
        "lambda_w_mk": 0.180,
        "density_kg_m3": 0.0,
        "mu_vapor": 1.0,
        "color_rgb": (0.85, 0.85, 0.85),
    },
    "quilted_event_liner": {
        "name": "Quilted Reflective Winter Liner (Event / Glamping)",
        "lambda_w_mk": 0.042,
        "density_kg_m3": 28.0,
        "mu_vapor": 5.0,
        "color_rgb": (0.92, 0.88, 0.78),
    },
    "wood_fiber": {
        "name": "Wood-Fiber Flexible Batts (Steico / Gutex — Eco Breathable)",
        "lambda_w_mk": 0.038,
        "density_kg_m3": 50.0,
        "mu_vapor": 3.0,
        "color_rgb": (0.76, 0.56, 0.30),
    },
    "mineral_rockwool": {
        "name": "Mineral Rockwool Batts (Fire Class A1)",
        "lambda_w_mk": 0.035,
        "density_kg_m3": 45.0,
        "mu_vapor": 1.0,
        "color_rgb": (0.84, 0.74, 0.36),
    },
    "blown_cellulose": {
        "name": "Blown Cellulose Fiber (Zero-Gap Cavity Fill)",
        "lambda_w_mk": 0.037,
        "density_kg_m3": 55.0,
        "mu_vapor": 2.0,
        "color_rgb": (0.70, 0.69, 0.66),
    },
    "hemp_wool": {
        "name": "Hemp / Flax Bio-Insulation (Low Carbon)",
        "lambda_w_mk": 0.040,
        "density_kg_m3": 35.0,
        "mu_vapor": 2.0,
        "color_rgb": (0.78, 0.72, 0.48),
    },
    "pir_polyiso": {
        "name": "PIR / Polyiso Rigid Foam Panels (Ultra-Low U)",
        "lambda_w_mk": 0.023,
        "density_kg_m3": 32.0,
        "mu_vapor": 50.0,
        "color_rgb": (0.93, 0.84, 0.44),
    },
    "sheep_wool": {
        "name": "Natural Sheep Wool Batts (Humidity Buffering)",
        "lambda_w_mk": 0.039,
        "density_kg_m3": 25.0,
        "mu_vapor": 2.0,
        "color_rgb": (0.91, 0.89, 0.83),
    },
}


CLADDING_MATERIALS: Dict[str, Dict[str, Any]] = {
    "pvc_850_white": {
        "name": "Architectural PVC 850 g/m² — Alpine White",
        "kind": "membrane",
        "thickness_mm": 0.75,
        "lambda_w_mk": 0.17,
        "kg_per_m2": 0.85,
        "color_rgb": (0.96, 0.96, 0.94),
        "transparency": 18,
    },
    "pvc_850_sand": {
        "name": "Architectural PVC 850 g/m² — Desert Sand",
        "kind": "membrane",
        "thickness_mm": 0.75,
        "lambda_w_mk": 0.17,
        "kg_per_m2": 0.85,
        "color_rgb": (0.86, 0.80, 0.68),
        "transparency": 14,
    },
    "pvc_blackout_pro": {
        "name": "Blackout Projection PVC 950 g/m² — Charcoal / White In",
        "kind": "membrane",
        "thickness_mm": 0.85,
        "lambda_w_mk": 0.17,
        "kg_per_m2": 0.95,
        "color_rgb": (0.24, 0.27, 0.32),
        "transparency": 12,
    },
    "polycarbonate_16mm": {
        "name": "Twin-Wall Polycarbonate 16 mm (Greenhouse / Clear)",
        "kind": "sheet",
        "thickness_mm": 16.0,
        "lambda_w_mk": 0.058,
        "kg_per_m2": 2.7,
        "color_rgb": (0.76, 0.90, 0.96),
        "transparency": 62,
    },
    "cedar_shingles": {
        "name": "Western Red Cedar Wood Shingles + Ventilated Battens",
        "kind": "house_roof",
        "thickness_mm": 22.0,
        "lambda_w_mk": 0.11,
        "kg_per_m2": 14.5,
        "color_rgb": (0.64, 0.43, 0.27),
        "transparency": 10,
    },
    "larch_rainscreen": {
        "name": "Siberian Larch Faceted Rainscreen Cladding",
        "kind": "house_roof",
        "thickness_mm": 24.0,
        "lambda_w_mk": 0.13,
        "kg_per_m2": 16.0,
        "color_rgb": (0.72, 0.54, 0.34),
        "transparency": 10,
    },
    "standing_seam_metal": {
        "name": "Standing-Seam Anthracite Zinc / Aluminum Cladding",
        "kind": "house_roof",
        "thickness_mm": 1.0,
        "lambda_w_mk": 50.0,
        "kg_per_m2": 8.5,
        "color_rgb": (0.33, 0.37, 0.42),
        "transparency": 10,
    },
    "epdm_shingle": {
        "name": "EPDM Membrane + Bituminous Architectural Shingles",
        "kind": "house_roof",
        "thickness_mm": 6.0,
        "lambda_w_mk": 0.20,
        "kg_per_m2": 11.5,
        "color_rgb": (0.38, 0.35, 0.33),
        "transparency": 10,
    },
}


GLAZING_OPTIONS: Dict[str, Dict[str, Any]] = {
    "clear_pvc_window": {
        "name": "Clear Transparent PVC 0.8 mm Bay Window (Event)",
        "u_value": 5.2,
        "kg_per_m2": 1.0,
        "color_rgb": (0.62, 0.84, 0.96),
        "transparency": 72,
    },
    "double_glazed_u12": {
        "name": "Double-Glazed Argon Low-E Glass (U = 1.2 W/m²K)",
        "u_value": 1.2,
        "kg_per_m2": 22.0,
        "color_rgb": (0.45, 0.74, 0.92),
        "transparency": 64,
    },
    "triple_glazed_u07": {
        "name": "Triple-Glazed PassivHaus Low-E Glass (U = 0.7 W/m²K)",
        "u_value": 0.7,
        "kg_per_m2": 32.0,
        "color_rgb": (0.38, 0.68, 0.88),
        "transparency": 60,
    },
}


INTERIOR_FINISHES: Dict[str, Dict[str, Any]] = {
    "exposed_frame": {
        "name": "Exposed Strut Frame (Event Standard)",
        "thickness_mm": 0.0,
        "lambda_w_mk": 0.13,
        "kg_per_m2": 0.0,
        "color_rgb": (0.90, 0.90, 0.90),
    },
    "oxford_acoustic_liner": {
        "name": "White Acoustic / Thermal Oxford Fabric Liner",
        "thickness_mm": 4.0,
        "lambda_w_mk": 0.06,
        "kg_per_m2": 0.65,
        "color_rgb": (0.95, 0.94, 0.90),
    },
    "birch_ply_12mm": {
        "name": "12 mm Birch Plywood Faceted Interior Panels",
        "thickness_mm": 12.0,
        "lambda_w_mk": 0.13,
        "kg_per_m2": 8.2,
        "color_rgb": (0.87, 0.77, 0.60),
    },
    "gypsum_12_5mm": {
        "name": "12.5 mm Fire-Rated Gypsum Board (Plastered Interior)",
        "thickness_mm": 12.5,
        "lambda_w_mk": 0.25,
        "kg_per_m2": 10.5,
        "color_rgb": (0.94, 0.93, 0.91),
    },
}


DOME_PRESETS: Dict[str, Dict[str, Any]] = {
    "house_9m_4v_double_layer": {
        "name": "9 m 4V Double-Layered Insulated Dome House (Flagship)",
        "category": "house",
        "approach": "house_double_layer_insulated",
        "diameter_m": 9.0,
        "frequency": 4,
        "polyhedron": "icosahedron",
        "subdivision": "class1_alternate",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 1.20,
        "profile_id": "timber_45x145",
        "inner_profile_id": "timber_45x95",
        "double_layer": True,
        "cavity_depth_mm": 240.0,
        "insulation_id": "wood_fiber",
        "insulation_thickness_mm": 240.0,
        "cladding_id": "cedar_shingles",
        "interior_finish_id": "birch_ply_12mm",
        "glazing_id": "triple_glazed_u07",
        "panoramic_window_pct": 14.0,
        "skylight_oculus": True,
        "entrance_type": "gable_dormer_porch",
        "foundation_type": "concrete_ring_beam",
        "include_mezzanine": True,
        "mezzanine_height_m": 2.65,
        "cutaway_mode": True,
        "color_code_struts": True,
    },
    "house_12m_5v_double_passive": {
        "name": "12 m 5V PassivHaus Double-Shell Family Dome (300 mm)",
        "category": "house",
        "approach": "house_double_layer_insulated",
        "diameter_m": 12.0,
        "frequency": 5,
        "polyhedron": "icosahedron",
        "subdivision": "class1_kruschke",
        "sphere_fraction": "5/8",
        "align_flat_base": True,
        "stem_wall_height_m": 1.40,
        "profile_id": "timber_45x145",
        "inner_profile_id": "timber_45x95",
        "double_layer": True,
        "cavity_depth_mm": 300.0,
        "insulation_id": "wood_fiber",
        "insulation_thickness_mm": 300.0,
        "cladding_id": "larch_rainscreen",
        "interior_finish_id": "birch_ply_12mm",
        "glazing_id": "triple_glazed_u07",
        "panoramic_window_pct": 16.0,
        "skylight_oculus": True,
        "entrance_type": "gable_dormer_porch",
        "foundation_type": "insulated_slab",
        "include_mezzanine": True,
        "mezzanine_height_m": 2.80,
        "cutaway_mode": True,
        "color_code_struts": True,
    },
    "house_8m_3v_goodkarma": {
        "name": "8 m 3V GoodKarma Hubless Timber Eco-House (5/8)",
        "category": "house",
        "approach": "house_goodkarma_hubless",
        "diameter_m": 8.0,
        "frequency": 3,
        "polyhedron": "icosahedron",
        "subdivision": "class1_kruschke",
        "sphere_fraction": "5/8",
        "align_flat_base": True,
        "stem_wall_height_m": 0.90,
        "profile_id": "timber_45x195",
        "inner_profile_id": "timber_45x95",
        "double_layer": False,
        "cavity_depth_mm": 195.0,
        "insulation_id": "mineral_rockwool",
        "insulation_thickness_mm": 195.0,
        "cladding_id": "standing_seam_metal",
        "interior_finish_id": "birch_ply_12mm",
        "glazing_id": "triple_glazed_u07",
        "panoramic_window_pct": 15.0,
        "skylight_oculus": True,
        "entrance_type": "gable_dormer_porch",
        "foundation_type": "screw_pile_timber_deck",
        "include_mezzanine": True,
        "mezzanine_height_m": 2.55,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "house_10m_4v_kruschke_hub": {
        "name": "10 m 4V Kruschke Star-Hub Timber Dome Home",
        "category": "house",
        "approach": "house_kruschke_hub_timber",
        "diameter_m": 10.0,
        "frequency": 4,
        "polyhedron": "icosahedron",
        "subdivision": "class1_alternate",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 1.25,
        "profile_id": "timber_60x160",
        "inner_profile_id": "timber_45x95",
        "double_layer": False,
        "cavity_depth_mm": 160.0,
        "insulation_id": "blown_cellulose",
        "insulation_thickness_mm": 160.0,
        "cladding_id": "epdm_shingle",
        "interior_finish_id": "gypsum_12_5mm",
        "glazing_id": "double_glazed_u12",
        "panoramic_window_pct": 14.0,
        "skylight_oculus": False,
        "entrance_type": "gable_dormer_porch",
        "foundation_type": "concrete_ring_beam",
        "include_mezzanine": True,
        "mezzanine_height_m": 2.65,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "house_9m_4v_honeycomb_dual": {
        "name": "9 m 4V Double-Layer Fullerene Hex-Pent Timber House",
        "category": "house",
        "approach": "house_double_layer_honeycomb",
        "diameter_m": 9.0,
        "frequency": 3,
        "polyhedron": "icosahedron",
        "subdivision": "dual_honeycomb",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 1.10,
        "profile_id": "timber_45x145",
        "inner_profile_id": "timber_45x95",
        "double_layer": True,
        "cavity_depth_mm": 240.0,
        "insulation_id": "wood_fiber",
        "insulation_thickness_mm": 240.0,
        "cladding_id": "larch_rainscreen",
        "interior_finish_id": "birch_ply_12mm",
        "glazing_id": "triple_glazed_u07",
        "panoramic_window_pct": 18.0,
        "skylight_oculus": True,
        "entrance_type": "arched_door_frame",
        "foundation_type": "concrete_ring_beam",
        "include_mezzanine": True,
        "mezzanine_height_m": 2.60,
        "cutaway_mode": True,
        "color_code_struts": True,
    },
    "event_6m_3v_glamping": {
        "name": "6 m 3V Event / Glamping Dome (Flattened Steel)",
        "category": "event",
        "approach": "event_flattened_steel",
        "diameter_m": 6.0,
        "frequency": 3,
        "polyhedron": "icosahedron",
        "subdivision": "class1_kruschke",
        "sphere_fraction": "5/8",
        "align_flat_base": True,
        "stem_wall_height_m": 0.0,
        "profile_id": "tube_26_9x2_0",
        "inner_profile_id": "tube_26_9x2_0",
        "double_layer": False,
        "cavity_depth_mm": 0.0,
        "insulation_id": "none",
        "insulation_thickness_mm": 0.0,
        "cladding_id": "pvc_850_white",
        "interior_finish_id": "exposed_frame",
        "glazing_id": "clear_pvc_window",
        "panoramic_window_pct": 26.0,
        "skylight_oculus": True,
        "entrance_type": "arched_door_frame",
        "foundation_type": "screw_pile_timber_deck",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.50,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "event_10m_4v_festival": {
        "name": "10 m 4V Festival / Corporate Event Dome (78 m²)",
        "category": "event",
        "approach": "event_flattened_steel",
        "diameter_m": 10.0,
        "frequency": 4,
        "polyhedron": "icosahedron",
        "subdivision": "class1_alternate",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 0.0,
        "profile_id": "tube_33_7x2_3",
        "inner_profile_id": "tube_33_7x2_3",
        "double_layer": False,
        "cavity_depth_mm": 0.0,
        "insulation_id": "none",
        "insulation_thickness_mm": 0.0,
        "cladding_id": "pvc_850_white",
        "interior_finish_id": "exposed_frame",
        "glazing_id": "clear_pvc_window",
        "panoramic_window_pct": 22.0,
        "skylight_oculus": False,
        "entrance_type": "round_event_tunnel",
        "foundation_type": "ballast_base_ring",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.60,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "event_15m_5v_expo": {
        "name": "15 m 5V Expo / 360° Projection Event Dome (176 m²)",
        "category": "event",
        "approach": "event_flattened_steel",
        "diameter_m": 15.0,
        "frequency": 5,
        "polyhedron": "icosahedron",
        "subdivision": "class1_kruschke",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 0.0,
        "profile_id": "tube_48_3x3_0",
        "inner_profile_id": "tube_48_3x3_0",
        "double_layer": False,
        "cavity_depth_mm": 0.0,
        "insulation_id": "none",
        "insulation_thickness_mm": 0.0,
        "cladding_id": "pvc_blackout_pro",
        "interior_finish_id": "oxford_acoustic_liner",
        "glazing_id": "clear_pvc_window",
        "panoramic_window_pct": 0.0,
        "skylight_oculus": False,
        "entrance_type": "round_event_tunnel",
        "foundation_type": "ballast_base_ring",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.80,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "event_8m_3v_alu_hub": {
        "name": "8 m 3V Rapid-Deploy Aluminum Star-Hub Dome",
        "category": "event",
        "approach": "event_star_hub_alu",
        "diameter_m": 8.0,
        "frequency": 3,
        "polyhedron": "icosahedron",
        "subdivision": "class2_triacon",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 0.0,
        "profile_id": "alu_45x3_0",
        "inner_profile_id": "alu_45x3_0",
        "double_layer": False,
        "cavity_depth_mm": 0.0,
        "insulation_id": "none",
        "insulation_thickness_mm": 0.0,
        "cladding_id": "pvc_850_white",
        "interior_finish_id": "exposed_frame",
        "glazing_id": "clear_pvc_window",
        "panoramic_window_pct": 24.0,
        "skylight_oculus": True,
        "entrance_type": "arched_door_frame",
        "foundation_type": "ballast_base_ring",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.50,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "glamping_7m_4v_4season": {
        "name": "7 m 4V 4-Season Insulated Glamping Suite (38 m²)",
        "category": "event",
        "approach": "glamping_insulated_pvc",
        "diameter_m": 7.0,
        "frequency": 4,
        "polyhedron": "icosahedron",
        "subdivision": "class1_alternate",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 0.30,
        "profile_id": "tube_33_7x2_3",
        "inner_profile_id": "tube_26_9x2_0",
        "double_layer": False,
        "cavity_depth_mm": 45.0,
        "insulation_id": "quilted_event_liner",
        "insulation_thickness_mm": 35.0,
        "cladding_id": "pvc_850_sand",
        "interior_finish_id": "oxford_acoustic_liner",
        "glazing_id": "double_glazed_u12",
        "panoramic_window_pct": 25.0,
        "skylight_oculus": True,
        "entrance_type": "double_glass_entry",
        "foundation_type": "screw_pile_timber_deck",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.40,
        "cutaway_mode": True,
        "color_code_struts": True,
    },
    "greenhouse_5m_2v_timber": {
        "name": "5 m 2V Timber / Polycarbonate Geo-Greenhouse",
        "category": "house",
        "approach": "house_goodkarma_hubless",
        "diameter_m": 5.0,
        "frequency": 2,
        "polyhedron": "icosahedron",
        "subdivision": "class1_alternate",
        "sphere_fraction": "1/2",
        "align_flat_base": True,
        "stem_wall_height_m": 0.45,
        "profile_id": "timber_45x95",
        "inner_profile_id": "timber_45x95",
        "double_layer": False,
        "cavity_depth_mm": 95.0,
        "insulation_id": "none",
        "insulation_thickness_mm": 0.0,
        "cladding_id": "polycarbonate_16mm",
        "interior_finish_id": "exposed_frame",
        "glazing_id": "clear_pvc_window",
        "panoramic_window_pct": 0.0,
        "skylight_oculus": False,
        "entrance_type": "arched_door_frame",
        "foundation_type": "screw_pile_timber_deck",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.20,
        "cutaway_mode": False,
        "color_code_struts": True,
    },
    "observatory_6m_3v_3_4": {
        "name": "6 m 3V 3/4-Sphere Studio / Observatory Dome",
        "category": "house",
        "approach": "house_double_layer_insulated",
        "diameter_m": 6.0,
        "frequency": 3,
        "polyhedron": "icosahedron",
        "subdivision": "class1_kruschke",
        "sphere_fraction": "3/4",
        "align_flat_base": True,
        "stem_wall_height_m": 0.0,
        "profile_id": "timber_45x145",
        "inner_profile_id": "timber_45x95",
        "double_layer": True,
        "cavity_depth_mm": 200.0,
        "insulation_id": "pir_polyiso",
        "insulation_thickness_mm": 180.0,
        "cladding_id": "standing_seam_metal",
        "interior_finish_id": "birch_ply_12mm",
        "glazing_id": "triple_glazed_u07",
        "panoramic_window_pct": 12.0,
        "skylight_oculus": True,
        "entrance_type": "arched_door_frame",
        "foundation_type": "concrete_ring_beam",
        "include_mezzanine": False,
        "mezzanine_height_m": 2.50,
        "cutaway_mode": True,
        "color_code_struts": True,
    },
}


# ---------------------------------------------------------------------------
# Configuration & Analysis Result Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class GeodesicDomeConfig:
    """Complete parametric configuration for an event or residential geodesic dome."""

    preset_id: str = "house_9m_4v_double_layer"
    name: str = "9 m 4V Double-Layered Insulated Dome House"
    approach: str = "house_double_layer_insulated"
    diameter_m: float = 9.0
    frequency: int = 4
    polyhedron: str = "icosahedron"  # icosahedron | octahedron
    subdivision: str = "class1_alternate"  # class1_alternate | class1_kruschke | class2_triacon | dual_honeycomb
    sphere_fraction: str = "1/2"  # 3/8 | 1/2 | 7/12 | 5/8 | 3/4 | 1/1
    align_flat_base: bool = True
    stem_wall_height_m: float = 1.20
    profile_id: str = "timber_45x145"
    inner_profile_id: str = "timber_45x95"
    double_layer: bool = True
    cavity_depth_mm: float = 240.0
    insulation_id: str = "wood_fiber"
    insulation_thickness_mm: float = 240.0
    cladding_id: str = "cedar_shingles"
    interior_finish_id: str = "birch_ply_12mm"
    glazing_id: str = "triple_glazed_u07"
    panoramic_window_pct: float = 14.0
    skylight_oculus: bool = True
    entrance_type: str = "gable_dormer_porch"  # gable_dormer_porch | arched_door_frame | round_event_tunnel | double_glass_entry | none
    foundation_type: str = "concrete_ring_beam"  # concrete_ring_beam | insulated_slab | screw_pile_timber_deck | ballast_base_ring
    include_mezzanine: bool = True
    mezzanine_height_m: float = 2.65
    cutaway_mode: bool = True
    color_code_struts: bool = True
    country_code: str = "EU"
    design_delta_t_k: float = 30.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GeodesicDomeConfig":
        valid = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered = {k: v for k, v in d.items() if k in valid}
        return cls(**filtered)


def create_geodesic_preset_config(preset_id: str) -> GeodesicDomeConfig:
    """Instantiate a GeodesicDomeConfig from one of the 12 curated presets."""
    p = DOME_PRESETS.get(preset_id, DOME_PRESETS["house_9m_4v_double_layer"])
    cfg = GeodesicDomeConfig(preset_id=preset_id)
    for k, v in p.items():
        if hasattr(cfg, k):
            setattr(cfg, k, v)
    return cfg


@dataclass
class StrutInstance:
    edge_id: int
    v0: int
    v1: int
    p0_m: Tuple[float, float, float]
    p1_m: Tuple[float, float, float]
    layer: str  # "outer" | "inner" | "spacer"
    is_base: bool
    length_mm: float
    dihedral_end0_deg: float
    dihedral_end1_deg: float
    miter_end0_deg: float
    miter_end1_deg: float
    rip_bevel_deg: float
    type_code: str = "A"


@dataclass
class StrutGroupSpec:
    """Grouped fabrication specification for every distinct strut length & angle type."""

    type_code: str  # A, B, C... (outer), A', B'... (inner), W1 (radial spacer)
    layer: str  # "outer" | "inner" | "spacer"
    is_base: bool
    quantity: int
    color_hex: str
    color_rgb: Tuple[float, float, float]
    profile_name: str
    width_mm: float
    depth_mm: float
    center_to_center_mm: float
    cut_length_mm: float
    inner_face_length_mm: float
    dihedral_end1_deg: float
    dihedral_end2_deg: float
    miter_end1_deg: float
    miter_end2_deg: float
    rip_bevel_deg: float
    flat_zone_mm: float
    bolt_hole_mm: float
    total_length_m: float
    stock_bar_length_m: float
    stock_bars_needed: int
    waste_pct: float
    unit_weight_kg: float
    total_weight_kg: float
    fabrication_note: str


@dataclass
class HubGroupSpec:
    """Grouped connector / vertex specification (H5, H6, Base Anchor Hubs)."""

    hub_code: str  # H5, H6A, H6B, HB4, HB5
    layer: str  # "outer" | "inner"
    valence: int
    is_base: bool
    quantity: int
    mean_axial_bend_deg: float
    spoke_azimuths_deg: List[float]
    connector_style: str
    bolt_spec: str
    hub_diameter_mm: float
    unit_weight_kg: float


@dataclass
class PanelGroupSpec:
    """Grouped 2D cladding / sheathing / insulation / glazing panel cut specification."""

    panel_code: str  # T1, T2... (outer), T1-IN... (inner), W-T1 (window), P5/H6 (dual)
    layer: str  # "outer_shell" | "inner_shell" | "glazing" | "insulation"
    n_sides: int
    quantity: int
    side_lengths_mm: List[float]
    internal_angles_deg: List[float]
    base_mm: float
    altitude_mm: float
    edge_bevel_deg: float
    area_each_m2: float
    total_area_m2: float
    sheet_size_label: str
    sheets_needed: int
    sheet_utilization_pct: float


@dataclass
class WallLayerSpec:
    """Single architectural layer in the wall/roof assembly for ISO 6946 thermal calculation."""

    order: int
    name: str
    thickness_mm: float
    lambda_w_mk: float
    r_value_m2k_w: float
    sd_vapor_m: float
    mass_kg_m2: float
    color_hex: str


@dataclass
class ThermalAnalysisResult:
    wall_layers: List[WallLayerSpec]
    total_wall_thickness_mm: float
    r_wall_clear_m2k_w: float
    r_wall_effective_m2k_w: float
    u_wall_w_m2k: float
    u_glazing_w_m2k: float
    u_average_envelope_w_m2k: float
    glazing_ratio_pct: float
    thermal_bridge_pct: float
    heat_loss_at_dt_w: float
    annual_heating_est_kwh: float
    condensation_risk: str  # "LOW (Vapor-Open Exterior)" | "MODERATE" | "HIGH (Event Single-Skin)"
    energy_rating: str  # "PassivHaus (<=0.15)" | "nZEB / Low-Energy" | "Insulated Glamping" | "Event Shell"


@dataclass
class GeodesicDomeResult:
    """Complete solved geodesic dome topology, fabrication BOM, thermal analysis & engineering summary."""

    config: GeodesicDomeConfig
    sphere_center_z_m: float
    sphere_radius_outer_m: float
    sphere_radius_inner_m: float
    base_radius_m: float
    dome_height_m: float
    total_height_m: float
    floor_area_m2: float
    mezzanine_area_m2: float
    total_usable_area_m2: float
    interior_volume_m3: float
    outer_surface_area_m2: float
    inner_surface_area_m2: float
    surface_to_volume_ratio: float
    # Geometry arrays
    outer_vertices_m: np.ndarray  # (N, 3)
    inner_vertices_m: Optional[np.ndarray]  # (N, 3) if double_layer
    base_vertex_indices: List[int]
    faces: List[List[int]]
    face_roles: List[str]  # "shell" | "window" | "skylight" | "door_opening"
    face_panel_codes: List[str]
    struts: List[StrutInstance]
    # Grouped fabrication specifications
    strut_groups: List[StrutGroupSpec]
    hub_groups: List[HubGroupSpec]
    panel_groups: List[PanelGroupSpec]
    thermal: ThermalAnalysisResult
    # Weights & quick EN 1991 / EN 13782 structural summary
    frame_weight_kg: float
    hubs_and_bolts_weight_kg: float
    cladding_and_sheathing_weight_kg: float
    insulation_weight_kg: float
    glazing_weight_kg: float
    total_shell_weight_kg: float
    est_wind_uplift_kn: float
    est_snow_load_kn: float
    recommended_anchor_per_base_hub_kn: float
    diagnostics: str = ""

    def summary_dict(self) -> Dict[str, Any]:
        return {
            "name": self.config.name,
            "approach": self.config.approach,
            "diameter_m": round(self.config.diameter_m, 3),
            "frequency": self.config.frequency,
            "subdivision": self.config.subdivision,
            "sphere_fraction": self.config.sphere_fraction,
            "double_layer": self.config.double_layer,
            "cavity_depth_mm": round(self.config.cavity_depth_mm, 1),
            "stem_wall_height_m": round(self.config.stem_wall_height_m, 3),
            "total_height_m": round(self.total_height_m, 3),
            "floor_area_m2": round(self.floor_area_m2, 2),
            "mezzanine_area_m2": round(self.mezzanine_area_m2, 2),
            "total_usable_area_m2": round(self.total_usable_area_m2, 2),
            "interior_volume_m3": round(self.interior_volume_m3, 1),
            "outer_surface_area_m2": round(self.outer_surface_area_m2, 2),
            "strut_type_count": len(self.strut_groups),
            "total_struts": sum(g.quantity for g in self.strut_groups),
            "hub_type_count": len(self.hub_groups),
            "total_hubs": sum(h.quantity for h in self.hub_groups),
            "panel_type_count": len(self.panel_groups),
            "total_panels": sum(p.quantity for p in self.panel_groups),
            "u_wall_w_m2k": round(self.thermal.u_wall_w_m2k, 3),
            "u_avg_w_m2k": round(self.thermal.u_average_envelope_w_m2k, 3),
            "energy_rating": self.thermal.energy_rating,
            "total_shell_weight_kg": round(self.total_shell_weight_kg, 1),
            "recommended_anchor_per_base_hub_kn": round(self.recommended_anchor_per_base_hub_kn, 2),
        }


# ---------------------------------------------------------------------------
# Polyhedron & Subdivision Generators
# ---------------------------------------------------------------------------

def _unit_icosahedron() -> Tuple[np.ndarray, List[Tuple[int, int, int]]]:
    """Vertex-up regular icosahedron (5-fold symmetry around +Z axis)."""
    sin_t = 1.0 / math.sqrt(5.0)
    cos_t = 2.0 / math.sqrt(5.0)
    verts: List[List[float]] = [[0.0, 0.0, 1.0]]
    for k in range(5):
        ang = 2.0 * math.pi * k / 5.0
        verts.append([cos_t * math.cos(ang), cos_t * math.sin(ang), sin_t])
    for k in range(5):
        ang = (2.0 * math.pi * k + math.pi) / 5.0
        verts.append([cos_t * math.cos(ang), cos_t * math.sin(ang), -sin_t])
    verts.append([0.0, 0.0, -1.0])

    faces: List[Tuple[int, int, int]] = []
    for k in range(5):
        kn = (k + 1) % 5
        faces.append((0, 1 + k, 1 + kn))
        faces.append((1 + k, 6 + k, 1 + kn))
        faces.append((1 + kn, 6 + k, 6 + kn))
        faces.append((11, 6 + kn, 6 + k))
    return np.asarray(verts, dtype=np.float64), faces


def _unit_octahedron() -> Tuple[np.ndarray, List[Tuple[int, int, int]]]:
    """Vertex-up regular octahedron (4-fold symmetry around +Z axis)."""
    verts = np.asarray(
        [
            [0.0, 0.0, 1.0],
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [-1.0, 0.0, 0.0],
            [0.0, -1.0, 0.0],
            [0.0, 0.0, -1.0],
        ],
        dtype=np.float64,
    )
    faces: List[Tuple[int, int, int]] = []
    for k in range(4):
        kn = (k + 1) % 4
        faces.append((0, 1 + k, 1 + kn))
        faces.append((5, 1 + kn, 1 + k))
    return verts, faces


def _dedup_vertices(pts: List[np.ndarray], tol: float = 1e-5) -> Tuple[np.ndarray, Dict[int, int]]:
    """Deduplicate 3D unit-sphere points deterministically."""
    unique: List[np.ndarray] = []
    buckets: Dict[Tuple[int, int, int], List[int]] = {}
    remap: Dict[int, int] = {}
    scale = 1.0 / max(1e-6, tol * 10.0)

    for idx, pt in enumerate(pts):
        key = (int(round(pt[0] * scale)), int(round(pt[1] * scale)), int(round(pt[2] * scale)))
        found = -1
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    cand_list = buckets.get((key[0] + dx, key[1] + dy, key[2] + dz))
                    if not cand_list:
                        continue
                    for ci in cand_list:
                        if float(np.linalg.norm(unique[ci] - pt)) < tol:
                            found = ci
                            break
                    if found >= 0:
                        break
                if found >= 0:
                    break
            if found >= 0:
                break
        if found < 0:
            found = len(unique)
            unique.append(pt.copy())
            buckets.setdefault(key, []).append(found)
        remap[idx] = found

    return np.asarray(unique, dtype=np.float64), remap


def _subdivide_class1(
    base_v: np.ndarray,
    base_f: List[Tuple[int, int, int]],
    freq: int,
) -> Tuple[np.ndarray, List[List[int]]]:
    """Class I Alternate barycentric subdivision projected onto unit sphere."""
    v = max(1, min(8, int(freq)))
    raw_pts: List[np.ndarray] = []
    raw_faces: List[Tuple[int, int, int]] = []

    for ia, ib, ic in base_f:
        pa, pb, pc = base_v[ia], base_v[ib], base_v[ic]
        grid: Dict[Tuple[int, int], int] = {}
        for i in range(v + 1):
            for j in range(v + 1 - i):
                k = v - i - j
                p = (k * pa + i * pb + j * pc) / float(v)
                nrm = float(np.linalg.norm(p))
                if nrm > 1e-12:
                    p = p / nrm
                grid[(i, j)] = len(raw_pts)
                raw_pts.append(p)
        for i in range(v):
            for j in range(v - i):
                a = grid[(i, j)]
                b = grid[(i + 1, j)]
                c = grid[(i, j + 1)]
                raw_faces.append((a, b, c))
                if i + j + 1 < v:
                    d = grid[(i + 1, j + 1)]
                    raw_faces.append((b, d, c))

    verts, remap = _dedup_vertices(raw_pts)
    faces: List[List[int]] = []
    for a, b, c in raw_faces:
        fa, fb, fc = remap[a], remap[b], remap[c]
        if fa != fb and fb != fc and fc != fa:
            # Ensure outward winding
            n_tri = np.cross(verts[fb] - verts[fa], verts[fc] - verts[fa])
            cent = verts[fa] + verts[fb] + verts[fc]
            if float(np.dot(n_tri, cent)) < 0.0:
                faces.append([fa, fc, fb])
            else:
                faces.append([fa, fb, fc])
    return verts, faces


def _subdivide_class2_triacon(
    base_v: np.ndarray,
    base_f: List[Tuple[int, int, int]],
    freq: int,
) -> Tuple[np.ndarray, List[List[int]]]:
    """Class II Triacon breakdown via rhombic-triacontahedron diamonds (true great-circle symmetry)."""
    # Build edge -> pair of adjacent base faces -> each edge defines a rhombic diamond (v0, c_left, v1, c_right)
    face_centers = []
    for ia, ib, ic in base_f:
        c = base_v[ia] + base_v[ib] + base_v[ic]
        face_centers.append(c / max(1e-12, float(np.linalg.norm(c))))

    edge_to_faces: Dict[Tuple[int, int], List[int]] = {}
    for fi, (ia, ib, ic) in enumerate(base_f):
        for u, w in ((ia, ib), (ib, ic), (ic, ia)):
            ek = (min(u, w), max(u, w))
            edge_to_faces.setdefault(ek, []).append(fi)

    # Number of diamond divisions per half-edge: m = max(1, round(freq / 2))
    m = max(1, int(round(max(2, freq) / 2.0)))
    raw_pts: List[np.ndarray] = []
    raw_faces: List[Tuple[int, int, int]] = []

    for (u, w), f_pair in edge_to_faces.items():
        if len(f_pair) != 2:
            continue
        p_u = base_v[u]
        p_w = base_v[w]
        c0 = face_centers[f_pair[0]]
        c1 = face_centers[f_pair[1]]
        # Order diamond (p_u, c_a, p_w, c_b) counter-clockwise from outside
        mid = p_u + p_w
        if float(np.dot(np.cross(c0 - p_u, p_w - p_u), mid)) < 0.0:
            c0, c1 = c1, c0
        # Subdivide diamond into m x m grid (bilinear interpolation over the 4 corners)
        grid: Dict[Tuple[int, int], int] = {}
        for i in range(m + 1):
            s = i / float(m)
            for j in range(m + 1):
                t = j / float(m)
                # Bilinear map: (0,0)=p_u, (1,0)=c0, (1,1)=p_w, (0,1)=c1
                p = (1.0 - s) * (1.0 - t) * p_u + s * (1.0 - t) * c0 + s * t * p_w + (1.0 - s) * t * c1
                p = p / max(1e-12, float(np.linalg.norm(p)))
                grid[(i, j)] = len(raw_pts)
                raw_pts.append(p)
        for i in range(m):
            for j in range(m):
                a = grid[(i, j)]
                b = grid[(i + 1, j)]
                c = grid[(i + 1, j + 1)]
                d = grid[(i, j + 1)]
                # Split along shorter diagonal for near-equilateral triangles
                d_ac = float(np.linalg.norm(raw_pts[a] - raw_pts[c]))
                d_bd = float(np.linalg.norm(raw_pts[b] - raw_pts[d]))
                if d_ac <= d_bd:
                    raw_faces.append((a, b, c))
                    raw_faces.append((a, c, d))
                else:
                    raw_faces.append((a, b, d))
                    raw_faces.append((b, c, d))

    verts, remap = _dedup_vertices(raw_pts)
    faces: List[List[int]] = []
    for a, b, c in raw_faces:
        fa, fb, fc = remap[a], remap[b], remap[c]
        if fa != fb and fb != fc and fc != fa:
            n_tri = np.cross(verts[fb] - verts[fa], verts[fc] - verts[fa])
            cent = verts[fa] + verts[fb] + verts[fc]
            if float(np.dot(n_tri, cent)) < 0.0:
                faces.append([fa, fc, fb])
            else:
                faces.append([fa, fb, fc])
    return verts, faces


def _build_dual_honeycomb(
    tri_verts: np.ndarray,
    tri_faces: List[List[int]],
) -> Tuple[np.ndarray, List[List[int]]]:
    """Construct the exact Goldberg / Fullerene dual (pentagons + hexagons) from a triangulated sphere."""
    dual_verts_list: List[np.ndarray] = []
    for f in tri_faces:
        c = np.mean(tri_verts[f], axis=0)
        c = c / max(1e-12, float(np.linalg.norm(c)))
        dual_verts_list.append(c)
    dual_verts = np.asarray(dual_verts_list, dtype=np.float64)

    vert_to_faces: Dict[int, List[int]] = {}
    for fi, f in enumerate(tri_faces):
        for vi in f:
            vert_to_faces.setdefault(vi, []).append(fi)

    dual_faces: List[List[int]] = []
    for vi, flist in vert_to_faces.items():
        if len(flist) < 3:
            continue
        normal = tri_verts[vi]
        normal = normal / max(1e-12, float(np.linalg.norm(normal)))
        ref = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.85 else np.array([0.0, 1.0, 0.0])
        tx = np.cross(normal, ref)
        tx = tx / max(1e-12, float(np.linalg.norm(tx)))
        ty = np.cross(normal, tx)

        def _ang(fi: int) -> float:
            dv = dual_verts[fi] - normal
            return math.atan2(float(np.dot(dv, ty)), float(np.dot(dv, tx)))

        ordered = sorted(flist, key=_ang)
        dual_faces.append(ordered)

    return dual_verts, dual_faces


def _truncate_and_align_dome(
    unit_verts: np.ndarray,
    all_faces: List[List[int]],
    radius_m: float,
    sphere_fraction: str,
    align_flat_base: bool,
    stem_wall_height_m: float,
    kruschke_mode: bool,
) -> Tuple[np.ndarray, List[List[int]], List[int], float, float]:
    """Slice sphere to chosen truncation fraction, align flat base if enabled, and lift onto stem wall."""
    frac_map = {
        "3/8": 0.22,
        "1/2": 0.0,
        "7/12": -0.1667,
        "5/8": -0.25,
        "3/4": -0.50,
        "1/1": -1.50,
    }
    z_cut_unit = frac_map.get(sphere_fraction, 0.0)

    if sphere_fraction == "1/1":
        verts_m = unit_verts * radius_m
        z_min = float(np.min(verts_m[:, 2]))
        verts_m[:, 2] += stem_wall_height_m - z_min
        return verts_m, [list(f) for f in all_faces], [], stem_wall_height_m - z_min, radius_m

    # Keep faces whose centroid lies above the cut plane (with clean tier snap tolerance)
    kept_faces_raw: List[List[int]] = []
    tol_z = 0.055 if len(all_faces) <= 100 else 0.035
    for f in all_faces:
        zc = float(np.mean(unit_verts[f, 2]))
        if zc >= z_cut_unit - tol_z:
            kept_faces_raw.append(list(f))

    if not kept_faces_raw:
        kept_faces_raw = [list(f) for f in all_faces if float(np.mean(unit_verts[f, 2])) >= -0.05]

    # Compact vertex indices to only used vertices
    used_old = sorted({vi for f in kept_faces_raw for vi in f})
    old_to_new = {old: new for new, old in enumerate(used_old)}
    verts_unit = unit_verts[used_old].copy()
    faces = [[old_to_new[vi] for vi in f] for f in kept_faces_raw]

    # Identify boundary edges (incident to exactly 1 kept face) -> boundary ring vertices
    edge_counts: Dict[Tuple[int, int], int] = {}
    for f in faces:
        n_f = len(f)
        for i in range(n_f):
            u, w = f[i], f[(i + 1) % n_f]
            ek = (min(u, w), max(u, w))
            edge_counts[ek] = edge_counts.get(ek, 0) + 1

    base_verts = sorted({vi for (u, w), cnt in edge_counts.items() if cnt == 1 for vi in (u, w)})
    verts_m = verts_unit * radius_m

    if base_verts:
        z_vals = verts_m[base_verts, 2]
        z_base = float(np.min(z_vals)) if kruschke_mode else float(np.mean(z_vals))
        if align_flat_base or kruschke_mode:
            target_r_xy = math.sqrt(max(0.15 * radius_m * radius_m, radius_m * radius_m - z_base * z_base))
            for bi in base_verts:
                verts_m[bi, 2] = z_base
                r_xy = math.hypot(verts_m[bi, 0], verts_m[bi, 1])
                if r_xy > 1e-6:
                    # Smoothly project base rim onto exact circular foundation ring
                    scale = target_r_xy / r_xy if kruschke_mode else 1.0
                    verts_m[bi, 0] *= scale
                    verts_m[bi, 1] *= scale
        base_r = float(np.mean(np.hypot(verts_m[base_verts, 0], verts_m[base_verts, 1])))
    else:
        z_base = float(np.min(verts_m[:, 2]))
        base_r = radius_m

    # Shift vertically so base sits at exact Z = stem_wall_height_m
    z_shift = stem_wall_height_m - z_base
    verts_m[:, 2] += z_shift
    sphere_center_z = z_shift
    return verts_m, faces, base_verts, sphere_center_z, base_r


# ---------------------------------------------------------------------------
# Face Role Assignment (Door Opening, Panoramic Glazing, Skylight Oculus)
# ---------------------------------------------------------------------------

def _assign_face_roles(
    verts_m: np.ndarray,
    faces: List[List[int]],
    base_verts: List[int],
    cfg: GeodesicDomeConfig,
    base_radius_m: float,
    dome_height_m: float,
) -> List[str]:
    base_set = set(base_verts)
    n_f = len(faces)
    roles = ["shell"] * n_f
    stem_z = cfg.stem_wall_height_m
    centroids = [np.mean(verts_m[f], axis=0) for f in faces]

    # 1. Entrance Door Opening (south side y < 0 near base ring)
    if cfg.entrance_type != "none" and cfg.sphere_fraction != "1/1":
        door_half_w = 0.72 if cfg.diameter_m < 7.0 else 0.98
        door_h_cap = stem_z + (2.15 if stem_z < 0.8 else 1.45)
        scored_door: List[Tuple[float, int]] = []
        for fi, f in enumerate(faces):
            c = centroids[fi]
            touches_base = any(vi in base_set for vi in f)
            if c[1] < -0.35 * base_radius_m and abs(c[0]) <= door_half_w * 1.45 and c[2] <= door_h_cap + 0.55:
                score = abs(c[0]) * 1.6 + max(0.0, c[2] - stem_z) * 0.9 + (0.0 if touches_base else 0.85)
                scored_door.append((score, fi))
        scored_door.sort(key=lambda t: t[0])
        n_door = 1 if cfg.subdivision == "dual_honeycomb" else (2 if cfg.frequency <= 3 else 3)
        for _, fi in scored_door[:n_door]:
            roles[fi] = "door_opening"

    # 2. Top Skylight Oculus (faces touching apex vertex or highest centroids)
    if cfg.skylight_oculus:
        z_top = float(np.max(verts_m[:, 2]))
        apex_verts = {i for i in range(len(verts_m)) if verts_m[i, 2] >= z_top - 0.08}
        n_sky = 0
        for fi, f in enumerate(faces):
            if roles[fi] == "shell" and any(vi in apex_verts for vi in f):
                roles[fi] = "skylight"
                n_sky += 1
        if n_sky == 0:
            top_order = sorted(range(n_f), key=lambda i: centroids[i][2], reverse=True)
            for fi in top_order[: (1 if cfg.subdivision == "dual_honeycomb" else 5)]:
                if roles[fi] == "shell":
                    roles[fi] = "skylight"

    # 3. Panoramic Bay Windows (front-facing scenic band, avoiding door & top cap)
    win_pct = max(0.0, min(50.0, float(cfg.panoramic_window_pct)))
    if win_pct > 0.5:
        target_win = max(1, int(round(n_f * win_pct / 100.0)))
        # Favor front-east/front-west panoramic arc (y < 0.25 R, mid-height)
        win_cands: List[Tuple[float, int]] = []
        for fi in range(n_f):
            if roles[fi] != "shell":
                continue
            c = centroids[fi]
            rel_h = (c[2] - stem_z) / max(0.5, dome_height_m)
            if rel_h > 0.78:
                continue
            # Prefer South-East / South-West panoramic view band (centered around azimuth -55 deg)
            ang = math.atan2(c[1], c[0])
            # Center panoramic bay at front-right (or front when event dome)
            target_ang = -0.35 * math.pi if cfg.entrance_type != "none" else -0.50 * math.pi
            d_ang = abs(math.atan2(math.sin(ang - target_ang), math.cos(ang - target_ang)))
            score = d_ang + 0.65 * abs(rel_h - 0.36)
            win_cands.append((score, fi))
        win_cands.sort(key=lambda t: t[0])
        for _, fi in win_cands[:target_win]:
            roles[fi] = "window"

    return roles


# ---------------------------------------------------------------------------
# Thermal & Hygrothermal Calculator (ISO 6946)
# ---------------------------------------------------------------------------

def _compute_thermal_analysis(
    cfg: GeodesicDomeConfig,
    outer_area_m2: float,
    glazing_area_m2: float,
    stem_wall_area_m2: float,
) -> ThermalAnalysisResult:
    approach_info = DOME_APPROACHES.get(cfg.approach, DOME_APPROACHES["house_double_layer_insulated"])
    ins_info = INSULATION_MATERIALS.get(cfg.insulation_id, INSULATION_MATERIALS["wood_fiber"])
    clad_info = CLADDING_MATERIALS.get(cfg.cladding_id, CLADDING_MATERIALS["cedar_shingles"])
    fin_info = INTERIOR_FINISHES.get(cfg.interior_finish_id, INTERIOR_FINISHES["birch_ply_12mm"])
    glaz_info = GLAZING_OPTIONS.get(cfg.glazing_id, GLAZING_OPTIONS["triple_glazed_u07"])

    layers: List[WallLayerSpec] = []
    order = 1

    def _add_layer(name: str, thk_mm: float, lam: float, sd: float, mass: float, color_hex: str) -> None:
        nonlocal order
        if thk_mm <= 0.0:
            return
        r_val = (thk_mm / 1000.0) / max(0.005, lam)
        layers.append(
            WallLayerSpec(
                order=order,
                name=name,
                thickness_mm=round(thk_mm, 1),
                lambda_w_mk=round(lam, 3),
                r_value_m2k_w=round(r_val, 3),
                sd_vapor_m=round(sd, 2),
                mass_kg_m2=round(mass, 2),
                color_hex=color_hex,
            )
        )
        order += 1

    is_house = approach_info["category"] == "house" and clad_info["kind"] == "house_roof"

    # 1. Exterior cladding
    _add_layer(
        f"Exterior: {clad_info['name'].split('(')[0].strip()}",
        float(clad_info["thickness_mm"]),
        float(clad_info["lambda_w_mk"]),
        0.5 if clad_info["kind"] == "house_roof" else 25.0,
        float(clad_info["kg_per_m2"]),
        "#92400e" if "cedar" in cfg.cladding_id or "larch" in cfg.cladding_id else "#475569",
    )

    if is_house:
        # 2. Ventilated rainscreen air cavity & battens
        _add_layer("Ventilated Rainscreen Air Gap (Battens)", 30.0, 0.18, 0.01, 2.0, "#e2e8f0")
        # 3. Wind-tight waterproof breather membrane (WRB)
        _add_layer("Breather Waterproof Membrane (WRB)", 1.0, 0.20, 0.03, 0.22, "#0284c7")
        # 4. Outer structural sheathing (18 mm OSB-3 / Birch Ply)
        _add_layer("Outer Structural Sheathing (18 mm OSB-3 / Ply)", 18.0, 0.13, 0.90, 11.7, "#d97706")

    # 5. Primary Insulation Layer (split into Outer + Inner Offset Cavities if double-layered!)
    ins_mm = max(0.0, float(cfg.insulation_thickness_mm))
    if cfg.insulation_id != "none" and ins_mm > 1.0:
        ins_lam = float(ins_info["lambda_w_mk"])
        ins_rho = float(ins_info["density_kg_m3"])
        ins_mu = float(ins_info["mu_vapor"])
        if cfg.double_layer:
            half_mm = 0.5 * ins_mm
            _add_layer(
                f"Outer Frame Insulation: {ins_info['name'].split('(')[0].strip()}",
                half_mm,
                ins_lam,
                (half_mm / 1000.0) * ins_mu,
                (half_mm / 1000.0) * ins_rho,
                "#f59e0b",
            )
            _add_layer(
                "Inner Offset Insulation (Thermal-Break Layer)",
                half_mm,
                ins_lam,
                (half_mm / 1000.0) * ins_mu,
                (half_mm / 1000.0) * ins_rho,
                "#fbbf24",
            )
        else:
            _add_layer(
                f"Insulation: {ins_info['name'].split('(')[0].strip()}",
                ins_mm,
                ins_lam,
                (ins_mm / 1000.0) * ins_mu,
                (ins_mm / 1000.0) * ins_rho,
                "#f59e0b",
            )

    if is_house and ins_mm >= 80.0:
        # 6. Smart vapor retarder / airtightness membrane
        _add_layer("Smart Vapor Retarder / Airtightness Foil", 0.5, 0.20, 12.0, 0.15, "#2563eb")
        # 7. Interior service cavity (MEP routing without piercing vapor barrier)
        _add_layer("Service Cavity Battens (Electrical / HVAC)", 35.0, 0.18, 0.01, 1.8, "#cbd5e1")

    # 8. Interior finish panels
    fin_mm = float(fin_info["thickness_mm"])
    if fin_mm > 0.0:
        _add_layer(
            f"Interior Finish: {fin_info['name'].split('(')[0].strip()}",
            fin_mm,
            float(fin_info["lambda_w_mk"]),
            0.35,
            float(fin_info["kg_per_m2"]),
            "#fde68a" if "birch" in cfg.interior_finish_id else "#f8fafc",
        )

    # ISO 6946 surface resistances (R_si = 0.10 upward dome, R_se = 0.04 exterior)
    r_si = 0.10
    r_se = 0.04
    r_clear = r_si + r_se + sum(l.r_value_m2k_w for l in layers)

    # Thermal bridge penalty (ISO 6946 parallel-path approximation)
    tb_base = float(approach_info["thermal_bridge_factor"])
    if cfg.double_layer:
        tb_factor = min(0.05, tb_base)  # Double-layer offset frames eliminate continuous bridges!
    else:
        tb_factor = tb_base
    # Effective R accounts for frame bridging through insulation
    r_effective = r_clear / (1.0 + tb_factor * max(0.0, (r_clear - 0.5) / 2.0))
    u_wall = 1.0 / max(0.14, r_effective)
    u_glaz = float(glaz_info["u_value"])

    total_env = max(1.0, outer_area_m2 + stem_wall_area_m2)
    opaque_area = max(0.0, total_env - glazing_area_m2)
    u_avg = (opaque_area * u_wall + glazing_area_m2 * u_glaz) / total_env
    glaz_pct = 100.0 * glazing_area_m2 / total_env

    dt = max(5.0, float(cfg.design_delta_t_k))
    heat_loss_w = u_avg * total_env * dt
    # Central European degree-days ~ 3200 Kd -> annual space heating estimate (kWh/yr)
    annual_kwh = u_avg * total_env * 3200.0 * 24.0 / 1000.0

    # Condensation risk assessment
    if is_house and ins_mm >= 120.0:
        condensation = "LOW — Vapor-Open Exterior (Sd=0.03 m) + Smart Interior Retarder (Sd=12 m)"
    elif ins_mm >= 25.0:
        condensation = "MODERATE — Ventilate Interior Air; Add Top Solar Exhaust Fan"
    else:
        condensation = "HIGH — Single-Skin Event Cover (Add Quilted Liner for Winter Use)"

    if u_wall <= 0.16:
        rating = "PassivHaus Standard (U ≤ 0.16 W/m²K)"
    elif u_wall <= 0.24:
        rating = "nZEB / Low-Energy Residential (U ≤ 0.24)"
    elif u_wall <= 0.65:
        rating = "4-Season Insulated Cabin / Glamping"
    else:
        rating = "Temporary Event / Summer Pavilion Shell"

    return ThermalAnalysisResult(
        wall_layers=layers,
        total_wall_thickness_mm=round(sum(l.thickness_mm for l in layers), 1),
        r_wall_clear_m2k_w=round(r_clear, 2),
        r_wall_effective_m2k_w=round(r_effective, 2),
        u_wall_w_m2k=round(u_wall, 3),
        u_glazing_w_m2k=round(u_glaz, 2),
        u_average_envelope_w_m2k=round(u_avg, 3),
        glazing_ratio_pct=round(glaz_pct, 1),
        thermal_bridge_pct=round(tb_factor * 100.0, 1),
        heat_loss_at_dt_w=round(heat_loss_w, 0),
        annual_heating_est_kwh=round(annual_kwh, 0),
        condensation_risk=condensation,
        energy_rating=rating,
    )


# ---------------------------------------------------------------------------
# 1D Bar & 2D Sheet Nesting Helpers
# ---------------------------------------------------------------------------

def _nest_1d_bars(cut_len_mm: float, qty: int, stock_len_m: float, kerf_mm: float = 4.0) -> Tuple[int, float]:
    """Exact 1D cutting-stock calculation for identical strut lengths on standard bars/lumber."""
    if qty <= 0 or cut_len_mm <= 0.0:
        return 0, 0.0
    stock_mm = stock_len_m * 1000.0
    if cut_len_mm > stock_mm:
        return qty, 0.0
    per_bar = max(1, int(math.floor((stock_mm + kerf_mm) / (cut_len_mm + kerf_mm))))
    bars = int(math.ceil(qty / float(per_bar)))
    used_mm = qty * cut_len_mm
    bought_mm = bars * stock_mm
    waste_pct = max(0.0, 100.0 * (1.0 - used_mm / max(1.0, bought_mm)))
    return bars, round(waste_pct, 1)


def _nest_2d_sheets(
    base_mm: float,
    alt_mm: float,
    area_each_m2: float,
    qty: int,
    sheet_w_mm: float = 1220.0,
    sheet_l_mm: float = 2440.0,
) -> Tuple[int, float]:
    """Practical inverted-pair triangular/polygonal sheet-goods nesting on 1220x2440 mm boards."""
    if qty <= 0 or area_each_m2 <= 0.0:
        return 0, 0.0
    sheet_area_m2 = (sheet_w_mm * sheet_l_mm) / 1.0e6
    # Pair two triangles inverted into a parallelogram bounding strip (width = base, height = alt)
    # Try both sheet orientations (horizontal strip & vertical strip)
    best_per_sheet = 0
    for sw, sl in ((sheet_w_mm, sheet_l_mm), (sheet_l_mm, sheet_w_mm)):
        if alt_mm + 12.0 <= sw and base_mm + 12.0 <= sl:
            rows = max(1, int(math.floor((sw - 10.0) / (alt_mm + 8.0))))
            # Inverted triangles pack with effective pitch ~ 0.55 * base + 10 mm
            cols = max(1, int(math.floor((sl - 0.5 * base_mm) / max(100.0, 0.56 * base_mm + 10.0))))
            best_per_sheet = max(best_per_sheet, rows * cols)
    if best_per_sheet <= 0:
        # Fallback by area with 72% packing efficiency
        best_per_sheet = max(1, int(math.floor(0.72 * sheet_area_m2 / max(0.05, area_each_m2))))
    sheets = int(math.ceil(qty / float(best_per_sheet)))
    util = min(98.0, 100.0 * (qty * area_each_m2) / max(0.1, sheets * sheet_area_m2))
    return sheets, round(util, 1)


# ---------------------------------------------------------------------------
# Main Geodesic Dome Solver
# ---------------------------------------------------------------------------

def solve_geodesic_dome(
    cfg: GeodesicDomeConfig,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> GeodesicDomeResult:
    """Compute exact 3D geodesic dome topology, strut/hub/panel fabrication tables, and thermal envelope."""

    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    _emit(5, f"Generating {cfg.frequency}V {cfg.polyhedron} ({cfg.subdivision}) geodesic topology...")
    radius_outer = max(1.2, 0.5 * float(cfg.diameter_m))
    freq = max(1, min(6, int(cfg.frequency)))

    if cfg.polyhedron == "octahedron":
        base_v, base_f = _unit_octahedron()
    else:
        base_v, base_f = _unit_icosahedron()

    if cfg.subdivision == "class2_triacon":
        unit_verts, all_faces = _subdivide_class2_triacon(base_v, base_f, freq)
    else:
        unit_verts, all_faces = _subdivide_class1(base_v, base_f, freq)
        if cfg.subdivision == "dual_honeycomb":
            unit_verts, all_faces = _build_dual_honeycomb(unit_verts, all_faces)

    kruschke = cfg.subdivision == "class1_kruschke"
    outer_verts, faces, base_verts, sphere_center_z, base_radius = _truncate_and_align_dome(
        unit_verts=unit_verts,
        all_faces=all_faces,
        radius_m=radius_outer,
        sphere_fraction=cfg.sphere_fraction,
        align_flat_base=cfg.align_flat_base,
        stem_wall_height_m=max(0.0, float(cfg.stem_wall_height_m)),
        kruschke_mode=kruschke,
    )

    z_max = float(np.max(outer_verts[:, 2]))
    dome_height = max(0.5, z_max - cfg.stem_wall_height_m)
    total_height = z_max

    _emit(20, "Assigning entrance portal, panoramic glazing & skylight openings...")
    face_roles = _assign_face_roles(outer_verts, faces, base_verts, cfg, base_radius, dome_height)

    # Double-layer concentric inner shell vertices (if enabled)
    approach_info = DOME_APPROACHES.get(cfg.approach, DOME_APPROACHES["house_double_layer_insulated"])
    cavity_m = max(0.08, min(0.45, float(cfg.cavity_depth_mm) / 1000.0)) if cfg.double_layer else 0.0
    radius_inner = max(0.6, radius_outer - cavity_m)
    inner_verts: Optional[np.ndarray] = None
    center_pt = np.array([0.0, 0.0, sphere_center_z], dtype=np.float64)
    base_set = set(base_verts)

    if cfg.double_layer:
        inner_verts = np.zeros_like(outer_verts)
        for i, p in enumerate(outer_verts):
            if i in base_set and cfg.sphere_fraction != "1/1":
                r_xy = math.hypot(p[0], p[1])
                scale_xy = max(0.3, (r_xy - cavity_m) / max(1e-6, r_xy))
                inner_verts[i] = np.array([p[0] * scale_xy, p[1] * scale_xy, cfg.stem_wall_height_m])
            else:
                vec = p - center_pt
                nrm = float(np.linalg.norm(vec))
                inner_verts[i] = center_pt + (vec / max(1e-9, nrm)) * max(0.5, nrm - cavity_m)

    # Build edge adjacency map (filtering out struts inside removed multi-triangle door openings)
    _emit(40, "Computing exact strut lengths, compound miter/bevel angles & hub geometry...")
    edge_to_faces: Dict[Tuple[int, int], List[int]] = {}
    for fi, f in enumerate(faces):
        n_f = len(f)
        for k in range(n_f):
            u, w = f[k], f[(k + 1) % n_f]
            ek = (min(u, w), max(u, w))
            edge_to_faces.setdefault(ek, []).append(fi)

    # Face outward unit normals
    face_normals: List[np.ndarray] = []
    for f in faces:
        p0, p1, p2 = outer_verts[f[0]], outer_verts[f[1]], outer_verts[f[2]]
        n = np.cross(p1 - p0, p2 - p0)
        nrm = float(np.linalg.norm(n))
        n = n / max(1e-12, nrm)
        c = np.mean(outer_verts[f], axis=0) - center_pt
        if float(np.dot(n, c)) < 0.0:
            n = -n
        face_normals.append(n)

    def _compute_edge_angles(
        verts: np.ndarray,
        u: int,
        w: int,
        adj_faces: List[int],
    ) -> Tuple[float, float, float, float, float]:
        pu, pw = verts[u], verts[w]
        d_vec = pw - pu
        L = float(np.linalg.norm(d_vec))
        d_hat = d_vec / max(1e-12, L)

        # Outward radial vectors at vertices u and w
        ru = pu - center_pt
        ru = ru / max(1e-12, float(np.linalg.norm(ru)))
        rw = pw - center_pt
        rw = rw / max(1e-12, float(np.linalg.norm(rw)))

        # Axial dihedral / bend angle: angle away from 90 deg perpendicular to vertex radius
        # (For a sphere chord of length L on radius R: arcsin(L / (2R)))
        cos_u = max(-1.0, min(1.0, float(np.dot(d_hat, -ru))))
        cos_w = max(-1.0, min(1.0, float(np.dot(-d_hat, -rw))))
        dih_u = abs(90.0 - math.degrees(math.acos(cos_u)))
        dih_w = abs(90.0 - math.degrees(math.acos(cos_w)))

        # Longitudinal rip bevel angle (half of dihedral between two adjacent faces)
        if len(adj_faces) >= 2:
            dot_n = max(-1.0, min(1.0, float(np.dot(face_normals[adj_faces[0]], face_normals[adj_faces[1]]))))
            rip_deg = 0.5 * math.degrees(math.acos(dot_n))
        else:
            rip_deg = 0.5 * (dih_u + dih_w)

        # In-plane miter angle at each hub (depends on hub valence: 36 deg for 5-way, 30 deg for 6-way)
        return dih_u, dih_w, rip_deg, L * 1000.0, L

    # Vertex valence map for accurate miter cut calculation
    vert_neighbors: Dict[int, List[int]] = {}
    kept_edges: List[Tuple[int, int, List[int]]] = []
    for (u, w), f_list in sorted(edge_to_faces.items()):
        # Omit internal edges that ONLY separate two door_opening faces
        if all(face_roles[fi] == "door_opening" for fi in f_list) and len(f_list) >= 2:
            continue
        kept_edges.append((u, w, f_list))
        vert_neighbors.setdefault(u, []).append(w)
        vert_neighbors.setdefault(w, []).append(u)

    def _inplane_miter_at_vertex(verts: np.ndarray, vi: int, vj: int) -> float:
        nbrs = vert_neighbors.get(vi, [])
        if len(nbrs) < 2:
            return 0.0
        # For hubless GoodKarma/timber bevel cuts, each spoke shares 360 / (2 * valence) around the hub
        r_v = verts[vi] - center_pt
        r_v = r_v / max(1e-12, float(np.linalg.norm(r_v)))
        ref = np.array([1.0, 0.0, 0.0]) if abs(r_v[0]) < 0.85 else np.array([0.0, 1.0, 0.0])
        tx = np.cross(r_v, ref)
        tx = tx / max(1e-12, float(np.linalg.norm(tx)))
        ty = np.cross(r_v, tx)
        angs: List[Tuple[float, int]] = []
        for nb in nbrs:
            dv = verts[nb] - verts[vi]
            angs.append((math.atan2(float(np.dot(dv, ty)), float(np.dot(dv, tx))), nb))
        angs.sort(key=lambda t: t[0])
        idx = [nb for _, nb in angs].index(vj)
        a_cur = angs[idx][0]
        a_prev = angs[(idx - 1) % len(angs)][0]
        a_next = angs[(idx + 1) % len(angs)][0]
        d1 = (a_cur - a_prev) % (2.0 * math.pi)
        d2 = (a_next - a_cur) % (2.0 * math.pi)
        half_sector_deg = math.degrees(0.5 * min(d1, d2))
        return max(0.0, min(45.0, half_sector_deg))

    strut_instances: List[StrutInstance] = []
    eid = 0
    for u, w, f_list in kept_edges:
        is_base_edge = (u in base_set) and (w in base_set)
        dih_u, dih_w, rip_deg, len_mm, _ = _compute_edge_angles(outer_verts, u, w, f_list)
        mit_u = _inplane_miter_at_vertex(outer_verts, u, w)
        mit_w = _inplane_miter_at_vertex(outer_verts, w, u)
        strut_instances.append(
            StrutInstance(
                edge_id=eid,
                v0=u,
                v1=w,
                p0_m=tuple(float(x) for x in outer_verts[u]),  # type: ignore[arg-type]
                p1_m=tuple(float(x) for x in outer_verts[w]),  # type: ignore[arg-type]
                layer="outer",
                is_base=is_base_edge,
                length_mm=len_mm,
                dihedral_end0_deg=dih_u,
                dihedral_end1_deg=dih_w,
                miter_end0_deg=mit_u,
                miter_end1_deg=mit_w,
                rip_bevel_deg=rip_deg,
            )
        )
        eid += 1

        if cfg.double_layer and inner_verts is not None:
            dih_ui, dih_wi, rip_i, len_i_mm, _ = _compute_edge_angles(inner_verts, u, w, f_list)
            strut_instances.append(
                StrutInstance(
                    edge_id=eid,
                    v0=u,
                    v1=w,
                    p0_m=tuple(float(x) for x in inner_verts[u]),  # type: ignore[arg-type]
                    p1_m=tuple(float(x) for x in inner_verts[w]),  # type: ignore[arg-type]
                    layer="inner",
                    is_base=is_base_edge,
                    length_mm=len_i_mm,
                    dihedral_end0_deg=dih_ui,
                    dihedral_end1_deg=dih_wi,
                    miter_end0_deg=mit_u,
                    miter_end1_deg=mit_w,
                    rip_bevel_deg=rip_i,
                )
            )
            eid += 1

    # Add radial thermal-break spacer webs connecting every outer vertex to its inner vertex
    if cfg.double_layer and inner_verts is not None:
        for vi in range(len(outer_verts)):
            p_out = outer_verts[vi]
            p_in = inner_verts[vi]
            w_len_mm = float(np.linalg.norm(p_out - p_in)) * 1000.0
            strut_instances.append(
                StrutInstance(
                    edge_id=eid,
                    v0=vi,
                    v1=vi,
                    p0_m=tuple(float(x) for x in p_in),  # type: ignore[arg-type]
                    p1_m=tuple(float(x) for x in p_out),  # type: ignore[arg-type]
                    layer="spacer",
                    is_base=(vi in base_set),
                    length_mm=w_len_mm,
                    dihedral_end0_deg=0.0,
                    dihedral_end1_deg=0.0,
                    miter_end0_deg=0.0,
                    miter_end1_deg=0.0,
                    rip_bevel_deg=0.0,
                )
            )
            eid += 1

    # Group struts by (layer, is_base_flag_if_distinct, rounded_length_mm)
    outer_prof = STRUT_PROFILES.get(cfg.profile_id, STRUT_PROFILES["timber_45x145"])
    inner_prof = STRUT_PROFILES.get(cfg.inner_profile_id, STRUT_PROFILES["timber_45x95"])
    conn_type = str(approach_info["connection"])
    hub_ded_mm = float(approach_info["hub_deduction_mm"])
    flat_ext_mm = float(approach_info["flat_extension_mm"])

    def _group_layer_struts(layer_name: str, prof: Dict[str, Any], suffix: str) -> List[StrutGroupSpec]:
        layer_insts = [s for s in strut_instances if s.layer == layer_name]
        if not layer_insts:
            return []
        # Cluster by length within 1.5 mm (and separate base-ring struts only if their length/angle differs)
        clusters: List[List[StrutInstance]] = []
        for inst in sorted(layer_insts, key=lambda x: (round(x.length_mm, 1), x.is_base)):
            placed = False
            for cl in clusters:
                ref = cl[0]
                if abs(inst.length_mm - ref.length_mm) <= 1.8 and (
                    layer_name == "spacer" or abs(inst.dihedral_end0_deg - ref.dihedral_end0_deg) <= 1.2
                ):
                    cl.append(inst)
                    placed = True
                    break
            if not placed:
                clusters.append([inst])

        groups: List[StrutGroupSpec] = []
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        for idx, cl in enumerate(clusters):
            if layer_name == "spacer":
                code = f"W{idx + 1}"
            else:
                base_let = letters[idx] if idx < len(letters) else f"S{idx + 1}"
                code = f"{base_let}{suffix}"
            for inst in cl:
                inst.type_code = code

            c2c_mm = float(np.mean([x.length_mm for x in cl]))
            d1 = float(np.mean([min(x.dihedral_end0_deg, x.dihedral_end1_deg) for x in cl]))
            d2 = float(np.mean([max(x.dihedral_end0_deg, x.dihedral_end1_deg) for x in cl]))
            m1 = float(np.mean([min(x.miter_end0_deg, x.miter_end1_deg) for x in cl]))
            m2 = float(np.mean([max(x.miter_end0_deg, x.miter_end1_deg) for x in cl]))
            rip = float(np.mean([x.rip_bevel_deg for x in cl]))
            is_base_grp = all(x.is_base for x in cl)

            if layer_name == "spacer":
                cut_mm = max(30.0, c2c_mm - 0.5 * float(outer_prof["depth_mm"]) - 0.5 * float(inner_prof["depth_mm"]))
                inner_mm = cut_mm
                flat_mm = 0.0
                bolt_mm = 8.0
                prof_name = "18 mm Birch Ply Web / 45×45 Standoff"
                w_mm, dp_mm = 45.0, 90.0
                kg_m = 1.65
                stock_m = 2.44
                note = "Radial thermal-break strut/gusset connecting outer & inner shells"
            elif conn_type == "flattened_bolt":
                cut_mm = c2c_mm + 2.0 * flat_ext_mm
                inner_mm = c2c_mm
                flat_mm = flat_ext_mm + 22.0
                bolt_mm = 11.0 if float(prof["od_mm"]) < 40.0 else 13.0
                prof_name = str(prof["name"])
                w_mm, dp_mm = float(prof["width_mm"]), float(prof["depth_mm"])
                kg_m = float(prof["kg_per_m"])
                stock_m = float(prof["stock_len_m"])
                note = (
                    f"Flatten {flat_mm:.0f} mm both ends, drill Ø{bolt_mm:.0f} mm at {c2c_mm:.1f} mm C-C, "
                    f"bend {d1:.1f}°/{d2:.1f}°"
                )
            elif conn_type in ("star_hub", "timber_steel_hub"):
                cut_mm = max(120.0, c2c_mm - 2.0 * hub_ded_mm)
                inner_mm = max(100.0, cut_mm - float(prof["depth_mm"]) * (math.tan(math.radians(d1)) + math.tan(math.radians(d2))))
                flat_mm = 0.0
                bolt_mm = 12.5
                prof_name = str(prof["name"])
                w_mm, dp_mm = float(prof["width_mm"]), float(prof["depth_mm"])
                kg_m = float(prof["kg_per_m"])
                stock_m = float(prof["stock_len_m"])
                note = f"Deduct {hub_ded_mm:.0f} mm/end for hub socket; axial cut {d1:.1f}°/{d2:.1f}°"
            else:
                # Hubless GoodKarma / Double-Layer Offset Timber compound bevels
                cut_mm = c2c_mm
                depth_mm = float(prof["depth_mm"])
                inner_mm = max(
                    80.0,
                    c2c_mm - depth_mm * (math.tan(math.radians(d1)) + math.tan(math.radians(d2))),
                )
                flat_mm = 0.0
                bolt_mm = 0.0
                prof_name = str(prof["name"])
                w_mm, dp_mm = float(prof["width_mm"]), depth_mm
                kg_m = float(prof["kg_per_m"])
                stock_m = float(prof["stock_len_m"])
                note = (
                    f"Compound saw: Bevel {d1:.1f}°/{d2:.1f}°, Miter {m1:.1f}°/{m2:.1f}°, "
                    f"Outer edge rip {rip:.1f}°"
                )

            qty = len(cl)
            tot_m = (cut_mm * qty) / 1000.0
            bars, waste = _nest_1d_bars(cut_mm, qty, stock_m)
            unit_kg = (cut_mm / 1000.0) * kg_m
            hex_c, rgb_c = _strut_color(idx, is_inner=(layer_name == "inner"), is_spacer=(layer_name == "spacer"))

            groups.append(
                StrutGroupSpec(
                    type_code=code,
                    layer=layer_name,
                    is_base=is_base_grp,
                    quantity=qty,
                    color_hex=hex_c,
                    color_rgb=rgb_c,
                    profile_name=prof_name,
                    width_mm=round(w_mm, 1),
                    depth_mm=round(dp_mm, 1),
                    center_to_center_mm=round(c2c_mm, 1),
                    cut_length_mm=round(cut_mm, 1),
                    inner_face_length_mm=round(inner_mm, 1),
                    dihedral_end1_deg=round(d1, 2),
                    dihedral_end2_deg=round(d2, 2),
                    miter_end1_deg=round(m1, 2),
                    miter_end2_deg=round(m2, 2),
                    rip_bevel_deg=round(rip, 2),
                    flat_zone_mm=round(flat_mm, 1),
                    bolt_hole_mm=round(bolt_mm, 1),
                    total_length_m=round(tot_m, 2),
                    stock_bar_length_m=stock_m,
                    stock_bars_needed=bars,
                    waste_pct=waste,
                    unit_weight_kg=round(unit_kg, 2),
                    total_weight_kg=round(unit_kg * qty, 1),
                    fabrication_note=note,
                )
            )
        return groups

    strut_groups: List[StrutGroupSpec] = []
    strut_groups.extend(_group_layer_struts("outer", outer_prof, ""))
    if cfg.double_layer:
        strut_groups.extend(_group_layer_struts("inner", inner_prof, "'"))
        strut_groups.extend(_group_layer_struts("spacer", inner_prof, ""))

    # Hub / Vertex Classification
    _emit(58, "Classifying 5-way, 6-way & base-ring hub connectors...")
    hub_buckets: Dict[Tuple[int, bool], List[Tuple[float, List[float]]]] = {}
    for vi in range(len(outer_verts)):
        nbrs = vert_neighbors.get(vi, [])
        if not nbrs:
            continue
        is_b = vi in base_set
        r_v = outer_verts[vi] - center_pt
        r_v = r_v / max(1e-12, float(np.linalg.norm(r_v)))
        ref = np.array([1.0, 0.0, 0.0]) if abs(r_v[0]) < 0.85 else np.array([0.0, 1.0, 0.0])
        tx = np.cross(r_v, ref)
        tx = tx / max(1e-12, float(np.linalg.norm(tx)))
        ty = np.cross(r_v, tx)

        az_raw: List[float] = []
        bends: List[float] = []
        for nb in nbrs:
            dv = outer_verts[nb] - outer_verts[vi]
            L = float(np.linalg.norm(dv))
            d_hat = dv / max(1e-12, L)
            az_raw.append(math.degrees(math.atan2(float(np.dot(dv, ty)), float(np.dot(dv, tx)))) % 360.0)
            cos_a = max(-1.0, min(1.0, float(np.dot(d_hat, -r_v))))
            bends.append(abs(90.0 - math.degrees(math.acos(cos_a))))
        az_raw.sort()
        if az_raw:
            a0 = az_raw[0]
            az_norm = [round((a - a0) % 360.0, 1) for a in az_raw]
        else:
            az_norm = []
        hub_buckets.setdefault((len(nbrs), is_b), []).append((float(np.mean(bends)), az_norm))

    hub_groups: List[HubGroupSpec] = []
    hub_diam = 110.0 if conn_type in ("star_hub", "timber_steel_hub") else (52.0 if conn_type == "flattened_bolt" else 0.0)
    hub_unit_kg = 1.65 if conn_type == "timber_steel_hub" else (0.75 if conn_type == "star_hub" else (0.18 if conn_type == "flattened_bolt" else 0.08))
    for (val, is_b), items in sorted(hub_buckets.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        h_code = f"HB{val}" if is_b else f"H{val}"
        mean_bend = float(np.mean([x[0] for x in items]))
        rep_az = items[0][1]
        mult = 2 if cfg.double_layer else 1
        hub_groups.append(
            HubGroupSpec(
                hub_code=h_code,
                layer="outer+inner" if cfg.double_layer else "outer",
                valence=val,
                is_base=is_b,
                quantity=len(items) * mult,
                mean_axial_bend_deg=round(mean_bend, 2),
                spoke_azimuths_deg=rep_az,
                connector_style=str(approach_info["connection"]).replace("_", " ").title(),
                bolt_spec=str(approach_info["bolt_spec"]),
                hub_diameter_mm=hub_diam,
                unit_weight_kg=hub_unit_kg,
            )
        )

    # Panel Classification (Outer Cladding/Sheathing, Glazing, Inner Finish Panels)
    _emit(72, "Computing triangular/polygonal panel cut patterns & sheet nesting...")
    face_panel_codes = [""] * len(faces)
    outer_area_total = 0.0
    inner_area_total = 0.0
    glazing_area_total = 0.0

    def _poly_metrics(pts_3d: np.ndarray) -> Tuple[List[float], List[float], float, float, float]:
        n = len(pts_3d)
        sides = [float(np.linalg.norm(pts_3d[(i + 1) % n] - pts_3d[i])) * 1000.0 for i in range(n)]
        angs = []
        for i in range(n):
            v_prev = pts_3d[(i - 1) % n] - pts_3d[i]
            v_next = pts_3d[(i + 1) % n] - pts_3d[i]
            c = float(np.dot(v_prev, v_next)) / max(1e-12, float(np.linalg.norm(v_prev) * np.linalg.norm(v_next)))
            angs.append(math.degrees(math.acos(max(-1.0, min(1.0, c)))))
        # Fan triangulation area from centroid
        cent = np.mean(pts_3d, axis=0)
        area_m2 = 0.0
        for i in range(n):
            area_m2 += 0.5 * float(np.linalg.norm(np.cross(pts_3d[i] - cent, pts_3d[(i + 1) % n] - cent)))
        base_mm = max(sides)
        if n == 3:
            alt_mm = (2.0 * area_m2 * 1.0e6) / max(1.0, base_mm)
        else:
            # Polygon span height perpendicular to longest edge
            alt_mm = math.sqrt(max(1.0, area_m2 * 1.0e6)) * 1.15
        return sides, angs, base_mm, alt_mm, area_m2

    # Cluster panels separately for outer opaque shell, glazing/skylights, and inner finish shell
    def _classify_panels(
        verts: np.ndarray,
        role_filter: Tuple[str, ...],
        layer_label: str,
        prefix: str,
        assign_face_code: bool,
    ) -> Tuple[List[PanelGroupSpec], float]:
        clusters: List[Tuple[List[float], List[int], List[Tuple[List[float], List[float], float, float, float]]]] = []
        tot_area = 0.0
        for fi, f in enumerate(faces):
            if face_roles[fi] not in role_filter:
                continue
            pts = verts[f]
            sides, angs, base_mm, alt_mm, area_m2 = _poly_metrics(pts)
            tot_area += area_m2
            sig = sorted(sides)
            placed = False
            for c_sig, f_idxs, metrics in clusters:
                if len(c_sig) == len(sig) and all(abs(a - b) <= 3.0 for a, b in zip(c_sig, sig)):
                    f_idxs.append(fi)
                    metrics.append((sides, angs, base_mm, alt_mm, area_m2))
                    placed = True
                    break
            if not placed:
                clusters.append((sig, [fi], [(sides, angs, base_mm, alt_mm, area_m2)]))

        clusters.sort(key=lambda c: (-len(c[1]), c[0][0]))
        out_groups: List[PanelGroupSpec] = []
        clad_kind = str(CLADDING_MATERIALS.get(cfg.cladding_id, {}).get("kind", "house_roof"))
        is_roll = (clad_kind == "membrane") and (layer_label == "outer_shell")
        sheet_label = "1500 mm PVC Roll" if is_roll else "1220×2440 mm Sheet"

        for idx, (c_sig, f_idxs, metrics) in enumerate(clusters):
            n_s = len(c_sig)
            p_base = "P5" if n_s == 5 else ("H6" if n_s == 6 else f"T{idx + 1}")
            p_code = f"{prefix}{p_base}" if (n_s == 3) else f"{prefix}{p_base}-{idx + 1}"
            if assign_face_code:
                for fi in f_idxs:
                    face_panel_codes[fi] = p_code

            rep_sides = [round(float(np.mean([m[0][k] for m in metrics])), 1) for k in range(n_s)]
            rep_angs = [round(float(np.mean([m[1][k] for m in metrics])), 1) for k in range(n_s)]
            base_mm = round(float(np.mean([m[2] for m in metrics])), 1)
            alt_mm = round(float(np.mean([m[3] for m in metrics])), 1)
            area_each = float(np.mean([m[4] for m in metrics]))
            qty = len(f_idxs)
            # Representative edge bevel from adjacent face dihedral
            bevel_vals = []
            for fi in f_idxs[:6]:
                f = faces[fi]
                for k in range(len(f)):
                    ek = (min(f[k], f[(k + 1) % len(f)]), max(f[k], f[(k + 1) % len(f)]))
                    adj = edge_to_faces.get(ek, [])
                    if len(adj) >= 2:
                        dot_n = max(-1.0, min(1.0, float(np.dot(face_normals[adj[0]], face_normals[adj[1]]))))
                        bevel_vals.append(0.5 * math.degrees(math.acos(dot_n)))
            edge_bev = round(float(np.mean(bevel_vals)) if bevel_vals else 7.5, 1)

            sw, sl = (1500.0, 3000.0) if is_roll else (1220.0, 2440.0)
            sheets, util = _nest_2d_sheets(base_mm, alt_mm, area_each, qty, sw, sl)
            out_groups.append(
                PanelGroupSpec(
                    panel_code=p_code,
                    layer=layer_label,
                    n_sides=n_s,
                    quantity=qty,
                    side_lengths_mm=rep_sides,
                    internal_angles_deg=rep_angs,
                    base_mm=base_mm,
                    altitude_mm=alt_mm,
                    edge_bevel_deg=edge_bev,
                    area_each_m2=round(area_each, 3),
                    total_area_m2=round(area_each * qty, 2),
                    sheet_size_label=sheet_label,
                    sheets_needed=sheets,
                    sheet_utilization_pct=util,
                )
            )
        return out_groups, tot_area

    panel_groups: List[PanelGroupSpec] = []
    outer_panels, outer_opaque_area = _classify_panels(outer_verts, ("shell",), "outer_shell", "", True)
    panel_groups.extend(outer_panels)
    glaz_panels, glazing_area_total = _classify_panels(outer_verts, ("window", "skylight"), "glazing", "GL-", True)
    panel_groups.extend(glaz_panels)
    outer_area_total = outer_opaque_area + glazing_area_total

    if cfg.double_layer and inner_verts is not None:
        inner_panels, inner_area_total = _classify_panels(inner_verts, ("shell",), "inner_shell", "IN-", False)
        panel_groups.extend(inner_panels)
    else:
        inner_area_total = outer_opaque_area

    # Areas, Volumes & Structural/Thermal Engineering Summary
    _emit(86, "Running ISO 6946 thermal envelope & structural load summary...")
    floor_area_m2 = math.pi * base_radius * base_radius
    # Spherical cap volume + stem cylinder volume
    cap_vol = (math.pi * dome_height * dome_height / 3.0) * max(0.2, 3.0 * radius_outer - dome_height)
    stem_vol = floor_area_m2 * max(0.0, cfg.stem_wall_height_m)
    interior_volume_m3 = cap_vol + stem_vol
    stem_wall_area_m2 = 2.0 * math.pi * base_radius * max(0.0, cfg.stem_wall_height_m)
    s_to_v = (outer_area_total + stem_wall_area_m2) / max(1.0, interior_volume_m3)

    # Mezzanine loft area (only meaningful if dome height + stem >= mezzanine_height + 1.9 m)
    mezz_area = 0.0
    if cfg.include_mezzanine and total_height >= cfg.mezzanine_height_m + 1.55:
        dz_m = cfg.mezzanine_height_m - sphere_center_z
        r_at_mezz_sq = radius_inner * radius_inner - dz_m * dz_m
        if r_at_mezz_sq > 1.0:
            r_mezz = math.sqrt(r_at_mezz_sq)
            mezz_area = 0.44 * math.pi * r_mezz * r_mezz  # ~44% semicircular loft with stair opening

    thermal = _compute_thermal_analysis(cfg, outer_area_total, glazing_area_total, stem_wall_area_m2)

    # Weight breakdown
    frame_kg = sum(g.total_weight_kg for g in strut_groups)
    hubs_kg = sum(h.quantity * h.unit_weight_kg for h in hub_groups)
    clad_kg_m2 = float(CLADDING_MATERIALS.get(cfg.cladding_id, {}).get("kg_per_m2", 10.0))
    fin_kg_m2 = float(INTERIOR_FINISHES.get(cfg.interior_finish_id, {}).get("kg_per_m2", 0.0))
    osb_kg_m2 = 11.7 if approach_info["category"] == "house" else 0.0
    cladding_kg = outer_opaque_area * (clad_kg_m2 + osb_kg_m2) + inner_area_total * fin_kg_m2
    ins_rho = float(INSULATION_MATERIALS.get(cfg.insulation_id, {}).get("density_kg_m3", 0.0))
    ins_kg = outer_opaque_area * (max(0.0, cfg.insulation_thickness_mm) / 1000.0) * ins_rho
    glaz_kg = glazing_area_total * float(GLAZING_OPTIONS.get(cfg.glazing_id, {}).get("kg_per_m2", 15.0))
    total_kg = frame_kg + hubs_kg + cladding_kg + ins_kg + glaz_kg

    # Quick EN 1991-1-4 (dome spherical pressure coeff cp ~ -0.75 uplift) & EN 1991-1-3 snow
    # Reference q_p = 0.65 kN/m^2 (vb = 26 m/s) for quick design display
    qp_kn_m2 = 0.65
    est_wind_uplift_kn = qp_kn_m2 * 0.72 * floor_area_m2
    est_snow_kn = 0.85 * 0.80 * floor_area_m2  # sk = 0.85 kN/m2 * mu_dome = 0.80
    n_base_hubs = max(5, len(base_verts))
    dead_kn = total_kg * 9.81 / 1000.0
    net_uplift_kn = max(0.0, 1.50 * est_wind_uplift_kn - 0.90 * dead_kn)
    anchor_per_hub_kn = max(1.5, (net_uplift_kn / n_base_hubs) + 0.5 * (est_wind_uplift_kn * 0.35 / n_base_hubs))

    _emit(100, "Geodesic dome geometry, cut-lists & thermal envelope solved.")
    diag = (
        f"{cfg.frequency}V {cfg.subdivision} | D={cfg.diameter_m:.1f} m | "
        f"{sum(g.quantity for g in strut_groups)} struts ({len(strut_groups)} types) | "
        f"{sum(h.quantity for h in hub_groups)} hubs | "
        f"U_wall={thermal.u_wall_w_m2k:.3f} W/m²K ({thermal.energy_rating})"
    )

    return GeodesicDomeResult(
        config=cfg,
        sphere_center_z_m=round(sphere_center_z, 4),
        sphere_radius_outer_m=round(radius_outer, 4),
        sphere_radius_inner_m=round(radius_inner, 4),
        base_radius_m=round(base_radius, 4),
        dome_height_m=round(dome_height, 4),
        total_height_m=round(total_height, 4),
        floor_area_m2=round(floor_area_m2, 2),
        mezzanine_area_m2=round(mezz_area, 2),
        total_usable_area_m2=round(floor_area_m2 + mezz_area, 2),
        interior_volume_m3=round(interior_volume_m3, 1),
        outer_surface_area_m2=round(outer_area_total, 2),
        inner_surface_area_m2=round(inner_area_total, 2),
        surface_to_volume_ratio=round(s_to_v, 3),
        outer_vertices_m=outer_verts,
        inner_vertices_m=inner_verts,
        base_vertex_indices=base_verts,
        faces=faces,
        face_roles=face_roles,
        face_panel_codes=face_panel_codes,
        struts=strut_instances,
        strut_groups=strut_groups,
        hub_groups=hub_groups,
        panel_groups=panel_groups,
        thermal=thermal,
        frame_weight_kg=round(frame_kg, 1),
        hubs_and_bolts_weight_kg=round(hubs_kg, 1),
        cladding_and_sheathing_weight_kg=round(cladding_kg, 1),
        insulation_weight_kg=round(ins_kg, 1),
        glazing_weight_kg=round(glaz_kg, 1),
        total_shell_weight_kg=round(total_kg, 1),
        est_wind_uplift_kn=round(est_wind_uplift_kn, 1),
        est_snow_load_kn=round(est_snow_kn, 1),
        recommended_anchor_per_base_hub_kn=round(anchor_per_hub_kn, 2),
        diagnostics=diag,
    )


# ---------------------------------------------------------------------------
# Convert GeodesicDomeResult -> TensileMesh (for Shared Wind / FEA / CFD)
# ---------------------------------------------------------------------------

def geodesic_result_to_tensile_mesh(res: GeodesicDomeResult) -> TensileMesh:
    """Export the geodesic outer shell as a TensileMesh for Wind/Snow, Mesher, CalculiX FEA & OpenFOAM CFD."""
    nodes = res.outer_vertices_m.copy()
    tris: List[List[int]] = []
    for fi, f in enumerate(res.faces):
        if res.face_roles[fi] == "door_opening":
            continue
        if len(f) == 3:
            tris.append([f[0], f[1], f[2]])
        elif len(f) > 3:
            for k in range(1, len(f) - 1):
                tris.append([f[0], f[k], f[k + 1]])
    if not tris:
        tris = [[0, 1, 2]]
    fixed = sorted(res.base_vertex_indices) if res.base_vertex_indices else [0]
    poles: List[PoleChain] = []
    for s in res.struts:
        if s.layer == "outer":
            poles.append(
                PoleChain(
                    name=f"Strut_{s.type_code}_{s.edge_id}",
                    node_indices=[s.v0, s.v1],
                    extra_coords_m=[s.p0_m, s.p1_m],
                    role="strut",
                    pole_id="steel_chs_60",
                    is_rigid_support=True,
                )
            )
    return TensileMesh(
        nodes=nodes,
        triangles=np.asarray(tris, dtype=np.int32),
        fixed_nodes=fixed,
        edge_cables=[
            CableChain(
                name="Base_Ring",
                node_indices=fixed + [fixed[0]] if len(fixed) >= 3 else fixed,
                cable_id="cable_ss_12",
                target_tension_kn=4.0,
            )
        ],
        poles=poles[:160],
        prestress_warp_kn_m=2.5,
        prestress_weft_kn_m=2.5,
        material_id="pvc_type3_1002",
        preset_type=f"geodesic_dome_{res.config.approach}",
        params={"geodesic_config": res.config.to_dict()},
    )


# ---------------------------------------------------------------------------
# 3D FreeCAD Parametric Scene Builder
# ---------------------------------------------------------------------------

def _make_strut_solid(
    p0_m: Tuple[float, float, float],
    p1_m: Tuple[float, float, float],
    center_m: np.ndarray,
    shape_kind: str,
    width_mm: float,
    depth_mm: float,
    shorten_mm: float = 0.0,
):
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(p0_m[0] * 1000.0, p0_m[1] * 1000.0, p0_m[2] * 1000.0)
    v1 = FreeCAD.Vector(p1_m[0] * 1000.0, p1_m[1] * 1000.0, p1_m[2] * 1000.0)
    dv = v1 - v0
    L = dv.Length
    if L < 20.0:
        return None
    d_hat = FreeCAD.Vector(dv)
    d_hat.normalize()
    if shorten_mm > 1.0 and L > 2.2 * shorten_mm:
        v0 = v0 + d_hat * shorten_mm
        L = L - 2.0 * shorten_mm

    if shape_kind == "tube":
        r = max(8.0, 0.5 * width_mm)
        cyl = Part.makeCylinder(r, L)
        rot = FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), d_hat)
        cyl.Placement = FreeCAD.Placement(v0, rot)
        return cyl

    # Rectangular timber strut oriented radially inward from outer face!
    mid_m = 0.5 * (np.asarray(p0_m) + np.asarray(p1_m))
    r_out = mid_m - center_m
    rn = float(np.linalg.norm(r_out))
    if rn > 1e-6:
        r_out = r_out / rn
    else:
        r_out = np.array([0.0, 0.0, 1.0])
    d_np = np.array([d_hat.x, d_hat.y, d_hat.z], dtype=np.float64)
    # Orthogonalize radial outward vector against strut axis
    r_perp = r_out - float(np.dot(r_out, d_np)) * d_np
    rpn = float(np.linalg.norm(r_perp))
    if rpn < 1e-6:
        r_perp = np.array([0.0, 0.0, 1.0]) if abs(d_np[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        r_perp = r_perp - float(np.dot(r_perp, d_np)) * d_np
        r_perp /= max(1e-9, float(np.linalg.norm(r_perp)))
    else:
        r_perp /= rpn
    side = np.cross(d_np, r_perp)
    side /= max(1e-9, float(np.linalg.norm(side)))

    hw = 0.5 * max(16.0, width_mm)
    dp = max(24.0, depth_mm)
    # Cross-section: top face at r_perp = 0 (flush with dome shell), extending inward to -dp
    c_pts = [
        (-hw, 0.0),
        (hw, 0.0),
        (hw, -dp),
        (-hw, -dp),
        (-hw, 0.0),
    ]
    wire_pts = []
    for sx, sr in c_pts:
        pt = v0 + FreeCAD.Vector(
            float(sx * side[0] + sr * r_perp[0]),
            float(sx * side[1] + sr * r_perp[1]),
            float(sx * side[2] + sr * r_perp[2]),
        )
        wire_pts.append(pt)
    try:
        face = Part.Face(Part.makePolygon(wire_pts))
        return face.extrude(d_hat * L)
    except Exception:
        cyl = Part.makeCylinder(max(12.0, 0.4 * width_mm), L)
        cyl.Placement = FreeCAD.Placement(v0, FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), d_hat))
        return cyl


def _make_panel_face_mm(pts_m: np.ndarray, inset_m: float = 0.0, radial_offset_m: float = 0.0, center_m: Optional[np.ndarray] = None):
    import FreeCAD
    import Part

    pts = pts_m.copy()
    cent = np.mean(pts, axis=0)
    if inset_m > 1e-5:
        for i in range(len(pts)):
            v = pts[i] - cent
            nrm = float(np.linalg.norm(v))
            if nrm > inset_m * 1.5:
                pts[i] = pts[i] - (v / nrm) * inset_m
    if abs(radial_offset_m) > 1e-5 and center_m is not None:
        n_out = cent - center_m
        nn = float(np.linalg.norm(n_out))
        if nn > 1e-6:
            pts = pts + (n_out / nn) * radial_offset_m

    vecs = [FreeCAD.Vector(float(p[0] * 1000.0), float(p[1] * 1000.0), float(p[2] * 1000.0)) for p in pts]
    vecs.append(vecs[0])
    try:
        if len(pts) == 3:
            return Part.Face(Part.makePolygon(vecs))
        # For pentagons/hexagons, fan-triangulate cleanly from centroid (exact coplanarity guaranteed)
        c_vec = FreeCAD.Vector(float(cent[0] * 1000.0), float(cent[1] * 1000.0), float(cent[2] * 1000.0))
        if abs(radial_offset_m) > 1e-5 and center_m is not None:
            n_out = cent - center_m
            nn = float(np.linalg.norm(n_out))
            if nn > 1e-6:
                c_vec = c_vec + FreeCAD.Vector(
                    float(n_out[0] / nn * radial_offset_m * 1000.0),
                    float(n_out[1] / nn * radial_offset_m * 1000.0),
                    float(n_out[2] / nn * radial_offset_m * 1000.0),
                )
        tris = []
        for i in range(len(pts)):
            tris.append(Part.Face(Part.makePolygon([c_vec, vecs[i], vecs[i + 1], c_vec])))
        return Part.makeCompound(tris)
    except Exception:
        return None


def _in_cutaway_quadrant(pt_m: np.ndarray, stem_z: float) -> bool:
    """True if face centroid is inside the front-right inspection cutaway quadrant (x > 0, y < 0)."""
    return (pt_m[0] > 0.05) and (pt_m[1] < -0.05) and (pt_m[2] > stem_z + 0.10)


def build_geodesic_dome_scene(
    doc: Any,
    cfg: GeodesicDomeConfig,
    dome_res: Optional[GeodesicDomeResult] = None,
    study_name: str = "GeodesicDomeStudy",
    recompute_doc: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[Any, GeodesicDomeResult]:
    """Build a complete live parametric 3D FreeCAD Geodesic Dome assembly inside `doc`."""
    import FreeCAD
    import Part

    from .cad_builder import (
        ParametricTensileStudyProxy,
        ParametricTensileStudyViewProvider,
        _ensure_study_properties,
        _study_sync_guard,
    )

    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    if dome_res is None:
        dome_res = solve_geodesic_dome(cfg, progress_cb=lambda p, m: _emit(int(0.35 * p), m))

    _emit(40, "Building 3D parametric geodesic dome study & color-coded strut frames...")
    study = doc.getObject(study_name)
    if study is None:
        study = doc.addObject("App::DocumentObjectGroupPython", study_name)
        study.Proxy = ParametricTensileStudyProxy()
        if FreeCAD.GuiUp and study.ViewObject is not None:
            study.ViewObject.Proxy = ParametricTensileStudyViewProvider()
    elif getattr(study, "Proxy", None) is None and study.TypeId == "App::DocumentObjectGroupPython":
        study.Proxy = ParametricTensileStudyProxy()

    study.Label = f"GeoDome — {cfg.name}"
    _ensure_study_properties(study)

    key = (doc.Name, study.Name)
    center_m = np.array([0.0, 0.0, dome_res.sphere_center_z_m], dtype=np.float64)
    approach_info = DOME_APPROACHES.get(cfg.approach, DOME_APPROACHES["house_double_layer_insulated"])
    outer_prof = STRUT_PROFILES.get(cfg.profile_id, STRUT_PROFILES["timber_45x145"])
    inner_prof = STRUT_PROFILES.get(cfg.inner_profile_id, STRUT_PROFILES["timber_45x95"])
    clad_info = CLADDING_MATERIALS.get(cfg.cladding_id, CLADDING_MATERIALS["cedar_shingles"])
    ins_info = INSULATION_MATERIALS.get(cfg.insulation_id, INSULATION_MATERIALS["wood_fiber"])
    fin_info = INTERIOR_FINISHES.get(cfg.interior_finish_id, INTERIOR_FINISHES["birch_ply_12mm"])
    glaz_info = GLAZING_OPTIONS.get(cfg.glazing_id, GLAZING_OPTIONS["triple_glazed_u07"])

    t_mesh = geodesic_result_to_tensile_mesh(dome_res)
    prefix = study.Name

    def _set_feature(
        suffix: str,
        label: str,
        shapes: List[Any],
        color_rgb: Tuple[float, float, float],
        transparency: int = 0,
        display_mode: str = "Shaded",
        visible: bool = True,
    ):
        obj_name = f"{prefix}_{suffix}"
        existing = doc.getObject(obj_name)
        if not shapes:
            if existing is not None:
                try:
                    doc.removeObject(obj_name)
                except Exception:
                    pass
            return None
        obj = existing if existing is not None else doc.addObject("Part::Feature", obj_name)
        obj.Label = label
        obj.Shape = Part.makeCompound(shapes) if len(shapes) > 1 else shapes[0]
        if obj not in study.Group:
            study.addObject(obj)
        try:
            obj.purgeTouched()
        except Exception:
            pass
        if FreeCAD.GuiUp and obj.ViewObject is not None:
            obj.ViewObject.ShapeColor = color_rgb
            obj.ViewObject.Transparency = int(max(0, min(95, transparency)))
            if hasattr(obj.ViewObject, "DisplayMode"):
                try:
                    obj.ViewObject.DisplayMode = display_mode
                except Exception:
                    pass
            obj.ViewObject.Visibility = bool(visible)
        return obj

    with _study_sync_guard(key):
        if not hasattr(study, "GeodesicDomeConfigJSON"):
            study.addProperty("App::PropertyString", "GeodesicDomeConfigJSON", "Geodesic Dome", "Serialized GeodesicDomeConfig JSON")
        if not hasattr(study, "GeodesicSummaryJSON"):
            study.addProperty("App::PropertyString", "GeodesicSummaryJSON", "Geodesic Dome", "Solved Geodesic Dome BOM & Thermal JSON")

        study.GeodesicDomeConfigJSON = json.dumps(cfg.to_dict())
        study.GeodesicSummaryJSON = json.dumps(dome_res.summary_dict())
        study.TensileStudyType = f"geodesic_dome_{cfg.approach}"
        study.TensileMeshJson = t_mesh.to_json()
        study.SpanX = max(1000.0, cfg.diameter_m * 1000.0)
        study.SpanY = max(1000.0, cfg.diameter_m * 1000.0)
        study.HighPointZ = max(500.0, dome_res.total_height_m * 1000.0)
        study.LowPointZ = max(0.0, cfg.stem_wall_height_m * 1000.0)
        study.PointOrBayCount = int(cfg.frequency)
        study.SurfaceAreaM2 = float(dome_res.outer_surface_area_m2)
        study.CalculationNodes = int(len(dome_res.outer_vertices_m))
        study.CalculationTriangles = int(len(dome_res.faces))
        study.SurfaceRepresentation = f"Geodesic {cfg.frequency}V ({cfg.subdivision}) — {len(dome_res.strut_groups)} Strut Types"

        # 1. Outer & Inner Strut Frames (color-coded by strut type A, B, C... or material color!)
        active_strut_names = set()
        hub_shorten = float(approach_info["hub_deduction_mm"]) * 0.55
        if cfg.color_code_struts:
            for grp in dome_res.strut_groups:
                insts = [s for s in dome_res.struts if s.type_code == grp.type_code]
                if not insts:
                    continue
                if grp.layer == "spacer":
                    shps = [
                        _make_strut_solid(s.p0_m, s.p1_m, center_m, "tube", 24.0, 24.0, 0.0)
                        for s in insts
                    ]
                    shps = [x for x in shps if x is not None]
                    obj_s = _set_feature(
                        f"StrutType_{grp.type_code}",
                        f"Radial Web Spacers {grp.type_code} ({grp.quantity}× {grp.cut_length_mm:.0f} mm)",
                        shps,
                        grp.color_rgb,
                        transparency=0,
                        display_mode="Flat Lines",
                    )
                    if obj_s is not None:
                        active_strut_names.add(obj_s.Name)
                else:
                    prof = outer_prof if grp.layer == "outer" else inner_prof
                    shps = [
                        _make_strut_solid(
                            s.p0_m,
                            s.p1_m,
                            center_m,
                            str(prof["shape"]),
                            float(prof["width_mm"]),
                            float(prof["depth_mm"]),
                            hub_shorten if grp.layer == "outer" else 0.0,
                        )
                        for s in insts
                    ]
                    shps = [x for x in shps if x is not None]
                    safe_code = grp.type_code.replace("'", "_Inner")
                    obj_s = _set_feature(
                        f"StrutType_{safe_code}",
                        f"Strut Type {grp.type_code} ({grp.quantity}× {grp.cut_length_mm:.0f} mm)",
                        shps,
                        grp.color_rgb,
                        transparency=0,
                        display_mode="Flat Lines",
                    )
                    if obj_s is not None:
                        active_strut_names.add(obj_s.Name)
        else:
            outer_shps = []
            inner_shps = []
            web_shps = []
            for s in dome_res.struts:
                if s.layer == "outer":
                    sh = _make_strut_solid(
                        s.p0_m, s.p1_m, center_m, str(outer_prof["shape"]),
                        float(outer_prof["width_mm"]), float(outer_prof["depth_mm"]), hub_shorten,
                    )
                    if sh is not None:
                        outer_shps.append(sh)
                elif s.layer == "inner":
                    sh = _make_strut_solid(
                        s.p0_m, s.p1_m, center_m, str(inner_prof["shape"]),
                        float(inner_prof["width_mm"]), float(inner_prof["depth_mm"]), 0.0,
                    )
                    if sh is not None:
                        inner_shps.append(sh)
                else:
                    sh = _make_strut_solid(s.p0_m, s.p1_m, center_m, "tube", 24.0, 24.0, 0.0)
                    if sh is not None:
                        web_shps.append(sh)
            wood_col = (0.76, 0.58, 0.34) if outer_prof["shape"] == "rect" else (0.74, 0.78, 0.82)
            _set_feature("OuterFrame", "Outer Geodesic Strut Frame", outer_shps, wood_col, display_mode="Flat Lines")
            _set_feature("InnerFrame", "Inner Offset Geodesic Frame", inner_shps, (0.85, 0.72, 0.48), display_mode="Flat Lines")
            _set_feature("WebSpacers", "Radial Thermal-Break Webs", web_shps, (0.45, 0.50, 0.56), display_mode="Flat Lines")

        # Clean up any leftover StrutType_* objects no longer present after frequency/mode change
        for obj in list(study.Group):
            if obj.Name.startswith(f"{prefix}_StrutType_") and obj.Name not in active_strut_names:
                if recompute_doc:
                    try:
                        doc.removeObject(obj.Name)
                    except Exception:
                        pass
                elif FreeCAD.GuiUp and obj.ViewObject is not None:
                    obj.ViewObject.Visibility = False

        # 2. Structural Hubs / Connector Discs
        _emit(60, "Generating 3D vertex hubs, insulation batts & cladding panels...")
        hub_shapes = []
        conn_type = str(approach_info["connection"])
        if conn_type in ("flattened_bolt", "star_hub", "timber_steel_hub"):
            h_rad = 68.0 if conn_type == "timber_steel_hub" else (55.0 if conn_type == "star_hub" else 34.0)
            h_thk = 45.0 if conn_type == "timber_steel_hub" else (32.0 if conn_type == "star_hub" else 22.0)
            for p in dome_res.outer_vertices_m:
                n_out = p - center_m
                n_out = n_out / max(1e-9, float(np.linalg.norm(n_out)))
                cyl = Part.makeCylinder(h_rad, h_thk)
                rot = FreeCAD.Rotation(FreeCAD.Vector(0.0, 0.0, 1.0), FreeCAD.Vector(*[float(x) for x in n_out]))
                base_v = FreeCAD.Vector(
                    float((p[0] - n_out[0] * (0.5 * h_thk / 1000.0)) * 1000.0),
                    float((p[1] - n_out[1] * (0.5 * h_thk / 1000.0)) * 1000.0),
                    float((p[2] - n_out[2] * (0.5 * h_thk / 1000.0)) * 1000.0),
                )
                cyl.Placement = FreeCAD.Placement(base_v, rot)
                hub_shapes.append(cyl)
        _set_feature(
            "Hubs",
            f"Vertex Hubs & Connectors ({len(hub_shapes)}×)",
            hub_shapes,
            (0.22, 0.26, 0.32),
            display_mode="Shaded",
        )

        # 3. Outer Cladding Shell, Glazing/Skylights, Insulation Layer & Inner Finish Liner
        outer_shell_faces = []
        glazing_faces = []
        insulation_solids = []
        inner_liner_faces = []

        cutaway_active = bool(cfg.cutaway_mode)
        ins_thk_m = min(0.24, max(0.0, float(cfg.insulation_thickness_mm) / 1000.0))
        show_ins = (cfg.insulation_id != "none") and (ins_thk_m > 0.015)

        for fi, f in enumerate(dome_res.faces):
            role = dome_res.face_roles[fi]
            if role == "door_opening":
                continue
            pts_out = dome_res.outer_vertices_m[f]
            cent = np.mean(pts_out, axis=0)
            in_cut = cutaway_active and _in_cutaway_quadrant(cent, cfg.stem_wall_height_m)

            if role in ("window", "skylight"):
                if not in_cut:
                    gf = _make_panel_face_mm(pts_out, inset_m=0.025, radial_offset_m=0.008, center_m=center_m)
                    if gf is not None:
                        glazing_faces.append(gf)
                continue

            # Outer Cladding / Sheathing (peeled back in front-right cutaway quadrant to expose structure + insulation!)
            if not in_cut:
                of = _make_panel_face_mm(pts_out, inset_m=0.008, radial_offset_m=0.014, center_m=center_m)
                if of is not None:
                    outer_shell_faces.append(of)

            # Insulation Layer (visible right inside cutaway quadrant and along the cut edge!)
            if show_ins:
                # Show half of the cutaway quadrant with exposed insulation batts so user sees BOTH insulation & bare frames!
                show_this_ins = (not in_cut) or (cent[0] > 0.45 * dome_res.base_radius_m)
                if show_this_ins:
                    ins_pts = dome_res.outer_vertices_m[f]
                    ins_face = _make_panel_face_mm(ins_pts, inset_m=0.055, radial_offset_m=-0.025, center_m=center_m)
                    if ins_face is not None and len(f) == 3:
                        n_in = center_m - cent
                        nn = float(np.linalg.norm(n_in))
                        if nn > 1e-6:
                            n_in = n_in / nn
                            extrude_mm = min(ins_thk_m * 1000.0, 140.0 if cfg.double_layer else 95.0)
                            try:
                                insulation_solids.append(
                                    ins_face.extrude(
                                        FreeCAD.Vector(
                                            float(n_in[0] * extrude_mm),
                                            float(n_in[1] * extrude_mm),
                                            float(n_in[2] * extrude_mm),
                                        )
                                    )
                                )
                            except Exception:
                                insulation_solids.append(ins_face)
                    elif ins_face is not None:
                        insulation_solids.append(ins_face)

            # Inner Finish Shell (birch ply / gypsum / acoustic thermal liner)
            if cfg.interior_finish_id != "exposed_frame":
                pts_in = dome_res.inner_vertices_m[f] if (cfg.double_layer and dome_res.inner_vertices_m is not None) else pts_out
                if not in_cut:
                    inf = _make_panel_face_mm(
                        pts_in,
                        inset_m=0.012,
                        radial_offset_m=-0.010 if cfg.double_layer else -max(0.05, ins_thk_m + 0.02),
                        center_m=center_m,
                    )
                    if inf is not None:
                        inner_liner_faces.append(inf)

        _set_feature(
            "OuterCladding",
            f"Outer Cladding ({clad_info['name'].split('—')[0].strip()})",
            outer_shell_faces,
            tuple(clad_info["color_rgb"]),  # type: ignore[arg-type]
            transparency=int(clad_info["transparency"]) if not cutaway_active else max(12, int(clad_info["transparency"])),
            display_mode="Flat Lines",
        )
        _set_feature(
            "InsulationLayer",
            f"Insulation ({ins_info['name'].split('(')[0].strip()}, {cfg.insulation_thickness_mm:.0f} mm)",
            insulation_solids,
            tuple(ins_info["color_rgb"]),  # type: ignore[arg-type]
            transparency=18,
            display_mode="Shaded",
        )
        _set_feature(
            "InnerLiner",
            f"Interior Finish ({fin_info['name'].split('(')[0].strip()})",
            inner_liner_faces,
            tuple(fin_info["color_rgb"]),  # type: ignore[arg-type]
            transparency=10,
            display_mode="Shaded",
        )
        _set_feature(
            "WindowsAndSkylight",
            f"Panoramic Glazing & Skylight ({glaz_info['name'].split('(')[0].strip()})",
            glazing_faces,
            tuple(glaz_info["color_rgb"]),  # type: ignore[arg-type]
            transparency=int(glaz_info["transparency"]),
            display_mode="Shaded",
        )

        # 4. Stem / Riser Wall & Foundation Ring / Timber Deck
        _emit(78, "Building stem/riser wall, foundation deck, entrance portal & mezzanine...")
        base_shapes = []
        deck_shapes = []
        r_base_mm = dome_res.base_radius_m * 1000.0
        wall_thk_mm = max(180.0, cfg.cavity_depth_mm + 60.0) if approach_info["category"] == "house" else 120.0

        # Order base vertices around Z to build exact polygonal stem wall & foundation!
        if dome_res.base_vertex_indices and cfg.sphere_fraction != "1/1":
            ordered_base = sorted(
                dome_res.base_vertex_indices,
                key=lambda bi: math.atan2(dome_res.outer_vertices_m[bi, 1], dome_res.outer_vertices_m[bi, 0]),
            )
            ring_pts = [dome_res.outer_vertices_m[bi] for bi in ordered_base]
            # Foundation / Deck platform
            deck_r_mm = r_base_mm + (550.0 if cfg.foundation_type == "screw_pile_timber_deck" else 220.0)
            deck_h_mm = 220.0
            deck_cyl = Part.makeCylinder(deck_r_mm, deck_h_mm, FreeCAD.Vector(0.0, 0.0, -deck_h_mm))
            deck_shapes.append(deck_cyl)

            if cfg.stem_wall_height_m > 0.05:
                stem_h_mm = cfg.stem_wall_height_m * 1000.0
                n_b = len(ring_pts)
                for i in range(n_b):
                    p0 = ring_pts[i]
                    p1 = ring_pts[(i + 1) % n_b]
                    mid_xy = 0.5 * (p0[:2] + p1[:2])
                    # Skip entrance doorway bay on south face
                    if cfg.entrance_type != "none" and mid_xy[1] < -0.5 * dome_res.base_radius_m and abs(mid_xy[0]) < 0.85:
                        continue
                    # Skip front-right cutaway section on stem wall when cutaway is on
                    if cutaway_active and mid_xy[0] > 0.3 * dome_res.base_radius_m and mid_xy[1] < -0.3 * dome_res.base_radius_m:
                        continue
                    v0 = FreeCAD.Vector(float(p0[0] * 1000.0), float(p0[1] * 1000.0), 0.0)
                    v1 = FreeCAD.Vector(float(p1[0] * 1000.0), float(p1[1] * 1000.0), 0.0)
                    r_in0 = max(0.2, 1.0 - (wall_thk_mm / 1000.0) / max(0.5, math.hypot(p0[0], p0[1])))
                    r_in1 = max(0.2, 1.0 - (wall_thk_mm / 1000.0) / max(0.5, math.hypot(p1[0], p1[1])))
                    vi0 = FreeCAD.Vector(float(p0[0] * r_in0 * 1000.0), float(p0[1] * r_in0 * 1000.0), 0.0)
                    vi1 = FreeCAD.Vector(float(p1[0] * r_in1 * 1000.0), float(p1[1] * r_in1 * 1000.0), 0.0)
                    try:
                        w_face = Part.Face(Part.makePolygon([v0, v1, vi1, vi0, v0]))
                        base_shapes.append(w_face.extrude(FreeCAD.Vector(0.0, 0.0, stem_h_mm)))
                    except Exception:
                        pass

        deck_col = (0.58, 0.44, 0.28) if cfg.foundation_type == "screw_pile_timber_deck" else (0.52, 0.55, 0.58)
        _set_feature("FoundationAndDeck", f"Foundation ({cfg.foundation_type.replace('_', ' ').title()})", deck_shapes, deck_col)
        _set_feature("StemWall", f"Insulated Stem / Riser Wall ({cfg.stem_wall_height_m:.2f} m)", base_shapes, (0.78, 0.74, 0.67))

        # 5. Entrance Portal / Gable Dormer Porch / Event Tunnel (South face, y = -base_radius)
        entrance_shapes = []
        if cfg.entrance_type != "none" and cfg.sphere_fraction != "1/1":
            door_w_mm = 1150.0 if cfg.diameter_m < 7.0 else 1500.0
            door_h_mm = 2150.0
            proj_mm = 1350.0 if cfg.entrance_type in ("gable_dormer_porch", "round_event_tunnel") else 520.0
            y_front = -r_base_mm
            frame_t = 95.0
            # Left & right vertical portal jambs
            entrance_shapes.append(Part.makeBox(frame_t, proj_mm, door_h_mm, FreeCAD.Vector(-0.5 * door_w_mm - frame_t, y_front - proj_mm * 0.65, 0.0)))
            entrance_shapes.append(Part.makeBox(frame_t, proj_mm, door_h_mm, FreeCAD.Vector(0.5 * door_w_mm, y_front - proj_mm * 0.65, 0.0)))
            # Top lintel / pitched porch roof
            if cfg.entrance_type == "gable_dormer_porch":
                ridge_h = door_h_mm + 520.0
                y0 = y_front - proj_mm * 0.72
                y1 = y_front + proj_mm * 0.55
                for sx_sign in (-1.0, 1.0):
                    p_eave = FreeCAD.Vector(sx_sign * (0.5 * door_w_mm + 220.0), y0, door_h_mm - 40.0)
                    p_peak = FreeCAD.Vector(0.0, y0, ridge_h)
                    p_peak_b = FreeCAD.Vector(0.0, y1, ridge_h)
                    p_eave_b = FreeCAD.Vector(sx_sign * (0.5 * door_w_mm + 220.0), y1, door_h_mm - 40.0)
                    try:
                        rf = Part.Face(Part.makePolygon([p_eave, p_peak, p_peak_b, p_eave_b, p_eave]))
                        entrance_shapes.append(rf.extrude(FreeCAD.Vector(0.0, 0.0, 110.0)))
                    except Exception:
                        pass
            else:
                entrance_shapes.append(
                    Part.makeBox(door_w_mm + 2.0 * frame_t, proj_mm, 120.0, FreeCAD.Vector(-0.5 * door_w_mm - frame_t, y_front - proj_mm * 0.65, door_h_mm))
                )
        _set_feature("EntrancePortal", f"Entrance Portal ({cfg.entrance_type.replace('_', ' ').title()})", entrance_shapes, (0.48, 0.34, 0.22))

        # 6. Interior Mezzanine / Loft Floor (for Residential Dome Houses)
        mezz_shapes = []
        if cfg.include_mezzanine and dome_res.mezzanine_area_m2 > 2.0:
            z_m_mm = cfg.mezzanine_height_m * 1000.0
            dz_m = cfg.mezzanine_height_m - dome_res.sphere_center_z_m
            r_m_mm = math.sqrt(max(1.0, dome_res.sphere_radius_inner_m ** 2 - dz_m ** 2)) * 1000.0 - 80.0
            # Semicircular rear loft slab (y >= 0.05 * r_m_mm)
            n_seg = 20
            pts_slab = []
            for k in range(n_seg + 1):
                ang = math.pi * k / float(n_seg)  # 0 .. pi (rear +Y semicircle)
                pts_slab.append(FreeCAD.Vector(r_m_mm * math.cos(ang), r_m_mm * math.sin(ang), z_m_mm - 160.0))
            pts_slab.append(pts_slab[0])
            try:
                slab = Part.Face(Part.makePolygon(pts_slab)).extrude(FreeCAD.Vector(0.0, 0.0, 160.0))
                mezz_shapes.append(slab)
                # Guardrail beam along front mezzanine balcony edge (y = 0, z = z_m + 1000 mm)
                mezz_shapes.append(Part.makeBox(2.0 * r_m_mm - 120.0, 60.0, 70.0, FreeCAD.Vector(-r_m_mm + 60.0, -30.0, z_m_mm + 980.0)))
                # 4 support posts under mezzanine front beam
                for px in (-0.65 * r_m_mm, -0.22 * r_m_mm, 0.22 * r_m_mm, 0.65 * r_m_mm):
                    mezz_shapes.append(Part.makeBox(110.0, 110.0, z_m_mm - 160.0, FreeCAD.Vector(px - 55.0, -55.0, 0.0)))
                    mezz_shapes.append(Part.makeBox(55.0, 55.0, 980.0, FreeCAD.Vector(px - 27.5, -27.5, z_m_mm)))
            except Exception:
                pass
        _set_feature("MezzanineLoft", f"Interior Mezzanine Loft ({dome_res.mezzanine_area_m2:.1f} m²)", mezz_shapes, (0.78, 0.62, 0.40))

        try:
            study.purgeTouched()
        except Exception:
            pass

        if recompute_doc:
            doc.recompute()

    _emit(100, "3D Geodesic Dome assembly built.")
    return study, dome_res
