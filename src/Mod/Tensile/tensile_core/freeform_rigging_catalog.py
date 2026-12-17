# SPDX-License-Identifier: LGPL-2.1-or-later

"""Authentic Freeform® Stretch Tent Rigging Catalog & 3D OCCT Hardware Builders.

Deciphered directly from official Freeform® rigging specifications, installation manuals,
and 3D rigging models (Modular 7.5×10 / 10.5×15 / 12×15 / 15×20, Manta 110, Octa 286/380,
F-450 / F-600 / F-1000, Aluminum 6005-T6, Eucalyptus, and 100×100 Square Laminated Pine):
  - Protruding outer perimeter poles (+150 mm above canopy hem) with Black PVC End Caps
    (4AR00015), horizontal through-pole Stainless Apex Pins (4FS00007), and dual 12 mm
    Stainless Bow Shackles (4FS00155) — or galvanized steel caps on 100×100 Square Pine.
  - Signature V-shaped Peg Webbing Straps (4FS00043 / 4FS00042) splitting each outer guy
    into twin angled Y25 rebar pegs (4FS00205 / 4FS00207) driven outward at ~32°.
  - Universal Base Plates (4FS00242) with Slider Pole Bases (4FS00250) on center King
    poles, Swivel Base Cups (4FS00265) on Square Pine & Next-Gen F-Series/Octa outer poles,
    and 4-peg Anchor Base Plates (4FS00260) at low ground touchdown corners.
  - Framed Clear PVC / Solid Drop-Down Side V3 Panels (matching fabric top valance,
    240 mm bottom mud-flap skirt, vertical bay mullions, crystal-clear PVC panes, and
    40 cm Side Wall 'J' Pegs 4FS00225) + curved half-pipe Joining Gutter V3 + Keder.
  - Matching fabric Pole Socks, Ratchet Covers (4FS00074), Peg Covers (PEGC0001),
    Mushroom Top Grip Covers (GL114800), Ground Sheet (FR100285) / Timber Event Deck,
    and 1.78 m Human Scale Reference Figure.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np


@dataclass(frozen=True)
class FreeformRiggingItem:
    """Single authentic Freeform® rigging component specification."""

    sku: str
    name: str
    category: str  # "poles", "connectors", "pole_tops", "pole_feet", "bases", "tensioning", "pegs", "hardware", "accessories", "tools", "bags"
    unit_mass_kg: float
    wll_kn: float
    standard: str = "EN 13782"
    notes: str = ""


# Complete official Freeform® Rigging Equipment Catalog (SKUs from freeformtents.com & rigging price lists)
FREEFORM_RIGGING_CATALOG: Dict[str, FreeformRiggingItem] = {
    # Pole Connectors (Machined 6005-T6 internal spigot + rubber O-ring)
    "4AP40001": FreeformRiggingItem("4AP40001", "Pole Connector Ø50×1.6 mm w/ O-Ring", "connectors", 0.45, 18.0, "EN 1999-1-1"),
    "4AP40003": FreeformRiggingItem("4AP40003", "Pole Connector Ø50×3.18 mm w/ O-Ring", "connectors", 0.62, 26.0, "EN 1999-1-1"),
    "4AP40002": FreeformRiggingItem("4AP40002", "Pole Connector Ø76×1.6 mm w/ O-Ring", "connectors", 0.68, 28.0, "EN 1999-1-1"),
    "4AP40004": FreeformRiggingItem("4AP40004", "Pole Connector Ø76×3.18 mm w/ O-Ring", "connectors", 0.85, 38.0, "EN 1999-1-1"),
    "4AP40011": FreeformRiggingItem("4AP40011", "HD Pole Connector Ø76×6.0 mm (F-Series King)", "connectors", 1.35, 55.0, "EN 1999-1-1"),
    # Pole Tops & Feet
    "4AR00065": FreeformRiggingItem("4AR00065", "250 mm Aluminum Mushroom Pole Top", "pole_tops", 1.40, 40.0),
    "4AR00045": FreeformRiggingItem("4AR00045", "150 mm Rubber Pole Top (Ø76 mm Pole)", "pole_tops", 0.92, 25.0),
    "4AR00025": FreeformRiggingItem("4AR00025", "150/50 mm Rubber Pole Top (Ø50 mm Pole)", "pole_tops", 0.58, 16.0),
    "4AR00015": FreeformRiggingItem("4AR00015", "Black PVC Outer Pole End Cap", "pole_tops", 0.14, 15.0),
    "4AR00051": FreeformRiggingItem("4AR00051", "Heavy-Duty Rubber Pole Foot (Ø76 mm)", "pole_feet", 0.72, 28.0),
    "4AR00070": FreeformRiggingItem("4AR00070", "Non-Marking Rubber Pole Foot (Ø50 mm)", "pole_feet", 0.42, 16.0),
    "4AR00080": FreeformRiggingItem("4AR00080", "Non-Marking Rubber Pole Foot (Ø76 mm)", "pole_feet", 0.55, 22.0),
    # Anchoring Base Systems
    "4FS00242": FreeformRiggingItem("4FS00242", "Universal Base Plate (380×380 mm, 4-Peg)", "bases", 5.40, 42.0),
    "4FS00250": FreeformRiggingItem("4FS00250", "Slider Pole Base Sleeve w/ Locking Bolts", "bases", 2.10, 40.0),
    "4FS00265": FreeformRiggingItem("4FS00265", "Galvanised Swivel Base Cup (Floor/Outer)", "bases", 2.85, 34.0),
    "4FS00260": FreeformRiggingItem("4FS00260", "Anchor Base Plate (300×300 mm, 4-Peg + D-Ring)", "bases", 4.60, 28.0),
    "4FS00202": FreeformRiggingItem("4FS00202", "2-Peg Guy Rope Pegging Plate", "bases", 2.40, 14.8),
    # Guy Ropes, V-Peg Straps & Tensioning
    "4FS00020": FreeformRiggingItem("4FS00020", "3-Leg Guy Rope Window Bridle + SS O-Ring (Black)", "tensioning", 0.85, 6.5),
    "4FS00025": FreeformRiggingItem("4FS00025", "3-Leg Guy Rope Window Bridle + SS O-Ring (White)", "tensioning", 0.85, 6.5),
    "4FS00022": FreeformRiggingItem("4FS00022", "8 mm Marine Braided Guy Rope (Black)", "tensioning", 0.75, 6.5),
    "4FS00027": FreeformRiggingItem("4FS00027", "8 mm Marine Braided Guy Rope (White)", "tensioning", 0.75, 6.5),
    "4FS00052": FreeformRiggingItem("4FS00052", "50 mm 4-Ton Polyester Webbing Ratchet Guy (Black)", "tensioning", 1.85, 16.0, "EN 12195-2"),
    "4FS00051": FreeformRiggingItem("4FS00051", "50 mm 4-Ton Polyester Webbing Ratchet Guy (White)", "tensioning", 1.85, 16.0, "EN 12195-2"),
    "4FS00043": FreeformRiggingItem("4FS00043", "V-Shaped Twin-Peg Webbing Strap (Black)", "tensioning", 0.48, 16.0, "EN 12195-2"),
    "4FS00042": FreeformRiggingItem("4FS00042", "V-Shaped Twin-Peg Webbing Strap (White)", "tensioning", 0.48, 16.0, "EN 12195-2"),
    "FR101055": FreeformRiggingItem("FR101055", "Over-Canopy 6000 daN Storm Belt Set", "tensioning", 4.80, 30.0, "EN 12195-2"),
    # Pegs & Safety Caps
    "4FS00205": FreeformRiggingItem("4FS00205", "Y25 Rebar Steel Peg w/ Eyelet (1.0 m)", "pegs", 3.90, 6.8),
    "4FS00207": FreeformRiggingItem("4FS00207", "Y25 Rebar Steel Peg w/ Eyelet (1.2 m)", "pegs", 4.80, 7.8),
    "4FS00209": FreeformRiggingItem("4FS00209", "Y25 Rebar Steel Peg w/ Collar (1.0 m)", "pegs", 3.95, 6.8),
    "4FS00208": FreeformRiggingItem("4FS00208", "Y25 Rebar Steel Peg w/ Collar (1.2 m)", "pegs", 4.85, 7.8),
    "9RM00005": FreeformRiggingItem("9RM00005", "Rebar Peg Safety Mushroom Cap", "pegs", 0.08, 0.0),
    "4FS00225": FreeformRiggingItem("4FS00225", "40 cm Side Wall 'J' Peg", "pegs", 0.45, 2.2),
    "4FS00227": FreeformRiggingItem("4FS00227", "Galvanised Ground Hem 'U' Peg", "pegs", 0.35, 1.8),
    # Stainless Steel Hardware
    "4FS00007": FreeformRiggingItem("4FS00007", "Stainless Steel Outer Pole Apex Pin", "hardware", 0.24, 18.0, "EN 13889"),
    "4FS00155": FreeformRiggingItem("4FS00155", "12 mm Stainless Steel Bow Shackle", "hardware", 0.28, 15.0, "EN 13889"),
    "4FS00175": FreeformRiggingItem("4FS00175", "Stainless Steel D-Shackle", "hardware", 0.22, 12.0, "EN 13889"),
    "4FS00171": FreeformRiggingItem("4FS00171", "Stainless Steel Twisted Shackle", "hardware", 0.24, 12.0, "EN 13889"),
    "4FS00195": FreeformRiggingItem("4FS00195", "M10 Stainless Steel Carbine Hook (Bridle Clip)", "hardware", 0.14, 6.0, "DIN 5299"),
    "4FS00185": FreeformRiggingItem("4FS00185", "M8 Stainless Steel Carbine Hook", "hardware", 0.09, 4.0, "DIN 5299"),
    # Fabric Accessories, Sidewalls & Gutters
    "4FS00074": FreeformRiggingItem("4FS00074", "Matching Fabric Ratchet Cover Sleeve", "accessories", 0.18, 0.0),
    "PEGC0001": FreeformRiggingItem("PEGC0001", "Matching Fabric Protective Peg Cover", "accessories", 0.12, 0.0),
    "GL114800": FreeformRiggingItem("GL114800", "250 mm Mushroom Top Anti-Slip Grip Cover", "accessories", 0.22, 0.0),
    "POLE_SOCK_76": FreeformRiggingItem("POLE_SOCK_76", "Stretch Fabric Pole Sock (Ø76/50 mm)", "accessories", 0.35, 0.0),
    "FR100285": FreeformRiggingItem("FR100285", "Protective Ground Sheet / Rigging Mat", "accessories", 0.24, 0.0),
    "GUTTER_V3": FreeformRiggingItem("GUTTER_V3", "Waterproof Joining Gutter V3 + Double Keder", "accessories", 1.25, 15.0),
    "SIDEWALL_V3_CLEAR": FreeformRiggingItem("SIDEWALL_V3_CLEAR", "Drop-Down Side V3 Clear PVC Framed Panel", "accessories", 12.5, 4.0),
    "BORDER_ROPE_12MM": FreeformRiggingItem("BORDER_ROPE_12MM", "Internal Perimeter Hem Tension Rope (Ø12 mm Braided PES/Dyneema Sleeve Cable + Cleats)", "tensioning", 0.115, 12.0),
    # Rigging Tools & Transport Bags
    "4FS00221": FreeformRiggingItem("4FS00221", "Manual Pole Lifter Lever Tool", "tools", 4.50, 0.0),
    "4FS00224": FreeformRiggingItem("4FS00224", "Telescopic Pole Guiding Tool", "tools", 2.20, 0.0),
    "4FS00219": FreeformRiggingItem("4FS00219", "Steel Peg Remover / Popper Lever", "tools", 6.40, 0.0),
    "4FS00223": FreeformRiggingItem("4FS00223", "Hydraulic Pole Lifter Jack (Heavy / F-Series)", "tools", 14.50, 0.0),
    "TENT_BAG_BOX": FreeformRiggingItem("TENT_BAG_BOX", "Heavy PVC Box Tent Transport Bag", "bags", 5.80, 0.0),
    "POLE_BAG_3400": FreeformRiggingItem("POLE_BAG_3400", "Roll-Top PVC Pole Carry Bag (100×3400 mm)", "bags", 3.20, 0.0),
    "ACCESSORY_BAG": FreeformRiggingItem("ACCESSORY_BAG", "See-Thru PVC Rigging Accessory Bag", "bags", 0.90, 0.0),
    # Freeform® 2024-2026 Invoice/CMT & Box Truss SKUs
    "LB115580": FreeformRiggingItem("LB115580", "Standard HF-Welded Patch (Twisted Lug Keder/D-Ring) — Black", "hardware", 0.14, 8.0),
    "LB115610": FreeformRiggingItem("LB115610", "Standard HF-Welded Patch (Twisted Lug Keder/D-Ring) — Grey", "hardware", 0.14, 8.0),
    "LB115215": FreeformRiggingItem("LB115215", "Medium Embossed Corner Patch w/ 50 mm S/S D-Ring", "hardware", 0.38, 18.0),
    "LB115750": FreeformRiggingItem("LB115750", "Reinforced Corner Patch w/ 50 mm S/S D-Ring", "hardware", 0.35, 16.0),
    "LB113950": FreeformRiggingItem("LB113950", "Custom Fit Semicircular Inset Patch w/ Rigger's Lug", "hardware", 0.32, 15.0),
    "LA110400": FreeformRiggingItem("LA110400", "50 mm Stainless Steel Corner D-Ring", "hardware", 0.16, 18.0, "EN 13889"),
    "AB110050": FreeformRiggingItem("AB110050", "Gutter/Decor/Twisted Lug Attachment on All Patches — Black", "accessories", 0.06, 5.0),
    "AB110060": FreeformRiggingItem("AB110060", "Gutter/Decor/Twisted Lug Attachment on All Patches — White", "accessories", 0.06, 5.0),
    "LC116000": FreeformRiggingItem("LC116000", "30×6 mm Black Keder Welded Wall Rail Edge", "accessories", 0.18, 12.0),
    "LC115900": FreeformRiggingItem("LC115900", "5 mm Sidewall / Hem Rope Sleeve", "accessories", 0.09, 6.0),
    "LC116090": FreeformRiggingItem("LC116090", "5 mm Sidewall / Hem Rope Sleeve — White", "accessories", 0.09, 6.0),
    "LB115900": FreeformRiggingItem("LB115900", "8 mm Internal Catenary Boundary Rope", "tensioning", 0.085, 10.0),
    "AD110140": FreeformRiggingItem("AD110140", "10 m Waterproof Joining Gutter (V3) for Rope System", "accessories", 12.5, 15.0),
    "AD110410": FreeformRiggingItem("AD110410", "20 m Waterproof Joining Gutter (V3) for Rope System", "accessories", 25.0, 15.0),
    "FB110580": FreeformRiggingItem("FB110580", "Large Rubber Pole Cap (Ø76 mm Dia.)", "pole_tops", 0.92, 25.0),
    "FB110590": FreeformRiggingItem("FB110590", "250 mm Aluminium Mushroom Dome (Ø76 mm Pole)", "pole_tops", 1.40, 40.0),
    "PLASTIC_TOP_76F": FreeformRiggingItem("PLASTIC_TOP_76F", "Female Plastic Outer Pole Top (Ø76 mm)", "pole_tops", 0.12, 15.0),
    "FD113030": FreeformRiggingItem("FD113030", "Ø76×3.18 mm Aluminium Pole Connector", "connectors", 0.85, 38.0, "EN 1999-1-1"),
    "FB110840": FreeformRiggingItem("FB110840", "45 mm Heavy-Duty Guy Ratchet", "tensioning", 1.45, 16.0, "EN 12195-2"),
    "FB110850": FreeformRiggingItem("FB110850", "12 mm Stainless Steel Bow Shackle", "hardware", 0.28, 15.0, "EN 13889"),
    "FC110160": FreeformRiggingItem("FC110160", "Over-Canopy 33 m / 40 m Storm Belt Webbing (6000 daN)", "tensioning", 4.80, 30.0, "EN 12195-2"),
    "FC110190": FreeformRiggingItem("FC110190", "30 m Matching Fabric Storm Belt Cover Sleeve", "accessories", 2.40, 0.0),
    "FD110260": FreeformRiggingItem("FD110260", "Matching Fabric Ratchet Cover — Chino", "accessories", 0.18, 0.0),
    "FD110290": FreeformRiggingItem("FD110290", "Matching Fabric Ratchet Cover — Taupe", "accessories", 0.18, 0.0),
    "DA110010": FreeformRiggingItem("DA110010", "FreeformFlex V3 Repair Kit", "accessories", 0.65, 0.0),
    "DA110025": FreeformRiggingItem("DA110025", "FreeformFlex V3 Repair Kit — Clear", "accessories", 0.65, 0.0),
    "DA110060": FreeformRiggingItem("DA110060", "Medium 1 Box Tent Bag (145×230 cm)", "bags", 3.80, 0.0),
    "DA110080": FreeformRiggingItem("DA110080", "Large Box Tent Bag (160×300 cm)", "bags", 4.60, 0.0),
    "DA110090": FreeformRiggingItem("DA110090", "X-Large Box Tent Bag (180×400 cm)", "bags", 5.40, 0.0),
    "DA110110": FreeformRiggingItem("DA110110", "XXX-Large Box Tent Bag (200×500 cm)", "bags", 6.80, 0.0),
    "DA110130": FreeformRiggingItem("DA110130", "See-Thru PVC Rigging Accessory Bag (100×100 cm)", "bags", 0.90, 0.0),
    "TRUSS_BASE_290": FreeformRiggingItem("TRUSS_BASE_290", "Heavy Galvanised Steel Base Plate for 290×290 mm Box Truss (4-Peg + Spigots)", "bases", 8.40, 65.0, "EN 1999-1-1"),
    # RHI Stretch Tents Complete Rigging Catalog (RHI 11629)
    "ALUAN50803/2": FreeformRiggingItem("ALUAN50803/2", "RHI Ø50.8×3.18 mm Anodised 6061 Alu Pole (2.0 m)", "poles", 2.58, 18.0, "EN 1999-1-1"),
    "ALUAN50803/3": FreeformRiggingItem("ALUAN50803/3", "RHI Ø50.8×3.18 mm Anodised 6061 Alu Pole (3.0 m)", "poles", 3.87, 14.0, "EN 1999-1-1"),
    "ALUAN76003/2": FreeformRiggingItem("ALUAN76003/2", "RHI Ø76.2×3.18 mm Anodised 6061 Alu Pole (2.0 m)", "poles", 3.94, 34.0, "EN 1999-1-1"),
    "ALUAN76003/4": FreeformRiggingItem("ALUAN76003/4", "RHI Ø76.2×3.18 mm Anodised 6061 Alu Pole (4.0 m)", "poles", 7.88, 22.0, "EN 1999-1-1"),
    "P00S001": FreeformRiggingItem("P00S001", "RHI Pole Straps", "hardware", 0.32, 12.0),
    "PTS0010": FreeformRiggingItem("PTS0010", "RHI Ø50.8 mm S/S Pole Attachment (2× M10 Eye Nuts + 7 cm Threaded Bar)", "hardware", 0.26, 14.0, "EN 13889"),
    "PC76009": FreeformRiggingItem("PC76009", "RHI Large Ø76 mm Pole Connector", "connectors", 0.88, 36.0, "EN 1999-1-1"),
    "PT0044": FreeformRiggingItem("PT0044", "RHI Small Ø50.8 mm Engineered Pole Top", "pole_tops", 0.48, 16.0),
    "PT0076": FreeformRiggingItem("PT0076", "RHI Large Ø76.2 mm Engineered Pole Top", "pole_tops", 0.96, 28.0),
    "WPB0050": FreeformRiggingItem("WPB0050", "RHI Ø50.8 mm Rubber Pole Bottom", "pole_feet", 0.42, 16.0),
    "WPB0076": FreeformRiggingItem("WPB0076", "RHI Ø76.2 mm Rubber Pole Bottom", "pole_feet", 0.58, 24.0),
    "STY25": FreeformRiggingItem("STY25", "RHI Ø25 mm × 1 m Rebar Steel Peg + Bolt", "pegs", 3.95, 6.8),
    "EF3200": FreeformRiggingItem("EF3200", "RHI Ø32 mm Peg Protectors", "pegs", 0.10, 0.0),
    "PBC001": FreeformRiggingItem("PBC001", "RHI Ø10 mm Peg Collars", "hardware", 0.08, 6.0),
    "C0010": FreeformRiggingItem("C0010", "RHI Ø10 mm Stainless Steel Carabiners", "hardware", 0.14, 6.0, "DIN 5299"),
    "RSB80013": FreeformRiggingItem("RSB80013", "RHI Complete 17 m 8 mm Black Rope Set + SS Ring + 4× 10 mm SS Carabiners", "tensioning", 1.25, 8.0),
    "RAT500": FreeformRiggingItem("RAT500", "RHI Large Guy Ratchet", "tensioning", 1.65, 16.0, "EN 12195-2"),
    "RAC002": FreeformRiggingItem("RAC002", "RHI Matching Ratchet Cover", "accessories", 0.18, 0.0),
    "RB8002": FreeformRiggingItem("RB8002", "RHI 8 mm Black Braided Guy Rope", "tensioning", 0.68, 6.5),
    "RL007": FreeformRiggingItem("RL007", "RHI Large PVC Rigging Bag", "bags", 2.80, 0.0),
    "RM008": FreeformRiggingItem("RM008", "RHI Medium PVC Rigging Bag", "bags", 1.90, 0.0),
}


FREEFORM_POLE_SOCK_COLORS: Dict[str, Tuple[str, Optional[Tuple[float, float, float]]]] = {
    "none": ("Bare Alu / Wood", None),
    "black": ("Black Pole Socks", (0.14, 0.15, 0.17)),
    "chino_sand": ("Chino Sand Socks", (0.82, 0.75, 0.63)),
    "white": ("White Pole Socks", (0.94, 0.94, 0.93)),
    "navy": ("Navy Pole Socks", (0.14, 0.21, 0.34)),
}


def _aligned_cyl_mm(p0_m: np.ndarray, p1_m: np.ndarray, radius_mm: float):
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    L = d.Length
    if L < 5.0:
        return None
    d.normalize()
    return Part.makeCylinder(float(radius_mm), float(L), v0, d)


def _aligned_strap_mm(p0_m: np.ndarray, p1_m: np.ndarray, width_mm: float = 48.0, thick_mm: float = 8.0):
    """Build a crisp flat polyester webbing strap aligned from p0_m to p1_m."""
    import FreeCAD
    import Part

    v0 = FreeCAD.Vector(float(p0_m[0]) * 1000.0, float(p0_m[1]) * 1000.0, float(p0_m[2]) * 1000.0)
    v1 = FreeCAD.Vector(float(p1_m[0]) * 1000.0, float(p1_m[1]) * 1000.0, float(p1_m[2]) * 1000.0)
    d = v1 - v0
    L = d.Length
    if L < 8.0:
        return None
    d.normalize()
    box = Part.makeBox(float(width_mm), float(thick_mm), float(L), FreeCAD.Vector(-0.5 * width_mm, -0.5 * thick_mm, 0.0))
    rot = FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), d)
    box.Placement = FreeCAD.Placement(v0, rot)
    return box


# ---------------------------------------------------------------------------
# 1. Protruding Outer Pole Top (+150 mm) + Black PVC Cap / Pine Cap + Apex Pin + Dual Bow Shackles
# ---------------------------------------------------------------------------

def build_protruding_outer_pole_apex_shape(
    hem_pt_m: Tuple[float, float, float],
    axis_dir: Tuple[float, float, float],
    outward_xy: Tuple[float, float],
    is_square_pine: bool = False,
    protrusion_m: float = 0.16,
):
    """Build Freeform outer pole top projecting ~160 mm above the tent hem:
    - 4AR00015 Black PVC End Cap (or galvanized 106×106 mm steel protector cap on Square Pine)
    - 4FS00007 Stainless Apex Pin running horizontally through the pole perpendicular to the hem
    - 2× 4FS00155 12 mm Stainless Bow Shackles (inner clips canopy lug, outer clips guy/bridle)
    """
    import FreeCAD
    import Part

    ax = FreeCAD.Vector(float(axis_dir[0]), float(axis_dir[1]), float(axis_dir[2]))
    if ax.Length > 1.0e-6:
        ax.normalize()
    else:
        ax = FreeCAD.Vector(0.0, 0.0, 1.0)

    ox, oy = float(outward_xy[0]), float(outward_xy[1])
    omag = math.hypot(ox, oy)
    out_v = FreeCAD.Vector(ox / omag, oy / omag, 0.0) if omag > 1.0e-6 else FreeCAD.Vector(1.0, 0.0, 0.0)
    # Orthogonalize pin axis perpendicular to pole axis, pointing outward
    pin_dir = out_v - ax * out_v.dot(ax)
    if pin_dir.Length < 1.0e-5:
        pin_dir = FreeCAD.Vector(1.0, 0.0, 0.0)
    else:
        pin_dir.normalize()
    tang_dir = ax.cross(pin_dir)
    if tang_dir.Length < 1.0e-5:
        tang_dir = FreeCAD.Vector(0.0, 1.0, 0.0)
    else:
        tang_dir.normalize()

    hem_v = FreeCAD.Vector(float(hem_pt_m[0]) * 1000.0, float(hem_pt_m[1]) * 1000.0, float(hem_pt_m[2]) * 1000.0)
    top_v = hem_v + ax * (protrusion_m * 1000.0)
    pin_center = top_v - ax * 75.0

    parts = []
    if is_square_pine:
        # Galvanized steel square protector sleeve cap (108×108×145 mm)
        cap_box = Part.makeBox(108.0, 108.0, 145.0, FreeCAD.Vector(-54.0, -54.0, -135.0))
        cap_box.Placement = FreeCAD.Placement(top_v, FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), ax))
        parts.append(cap_box)
        pin_half = 92.0
    else:
        # 4AR00015 Black PVC Pole End Cap (domed top + tight collar)
        cap_cyl = Part.makeCylinder(41.0, 62.0, top_v - ax * 52.0, ax)
        cap_lip = Part.makeCylinder(44.0, 14.0, top_v - ax * 4.0, ax)
        parts.extend([cap_cyl, cap_lip])
        pin_half = 74.0

    # 4FS00007 Horizontal Stainless Apex Pin running cleanly through both sides of the pole
    pin = Part.makeCylinder(10.0, 2.0 * pin_half, pin_center - pin_dir * pin_half, pin_dir)
    parts.append(pin)

    # 2× 4FS00155 12 mm Bow Shackles on inner (tent lug) & outer (guy/bridle) sides of Apex Pin
    sh_in = Part.makeTorus(28.0, 7.5, pin_center - pin_dir * (pin_half + 14.0), tang_dir)
    sh_out = Part.makeTorus(28.0, 7.5, pin_center + pin_dir * (pin_half + 14.0), tang_dir)
    parts.extend([sh_in, sh_out])
    return Part.makeCompound(parts)


# ---------------------------------------------------------------------------
# 2. Universal Base Plate (4FS00242) + Slider Pole Base (4FS00250) / Swivel Cup (4FS00265)
# ---------------------------------------------------------------------------

def build_slider_pole_base_assembly(
    base_m: Tuple[float, float, float],
    is_swivel: bool = False,
    is_square_pine: bool = False,
    tilt_dir_xyz: Optional[Tuple[float, float, float]] = None,
):
    """Build Freeform Universal Base Plate (4FS00242, 380×380 mm, 4 corner Y25 pegs)
    paired with either:
      - Slider Pole Base (4FS00250): tubular spigot + sliding square flange + locking thumb-bolts
      - Swivel Base Cup (4FS00265): galvanized forked hinge clevis + tilting pole socket
    """
    import FreeCAD
    import Part

    bx, by, bz = float(base_m[0]) * 1000.0, float(base_m[1]) * 1000.0, float(base_m[2]) * 1000.0
    plate = Part.makeBox(380.0, 380.0, 14.0, FreeCAD.Vector(bx - 190.0, by - 190.0, bz))
    parts = [plate]

    if is_swivel:
        # 4FS00265 Swivel Base Cup: forked hinge brackets + pivot bolt + tilting socket
        clevis_l = Part.makeBox(120.0, 18.0, 68.0, FreeCAD.Vector(bx - 60.0, by - 54.0, bz + 14.0))
        clevis_r = Part.makeBox(120.0, 18.0, 68.0, FreeCAD.Vector(bx - 60.0, by + 36.0, bz + 14.0))
        hinge_pin = Part.makeCylinder(12.0, 130.0, FreeCAD.Vector(bx, by - 65.0, bz + 54.0), FreeCAD.Vector(0, 1, 0))
        parts.extend([clevis_l, clevis_r, hinge_pin])
        ax = FreeCAD.Vector(0.0, 0.0, 1.0)
        if tilt_dir_xyz is not None:
            v_t = FreeCAD.Vector(float(tilt_dir_xyz[0]), float(tilt_dir_xyz[1]), float(tilt_dir_xyz[2]))
            if v_t.Length > 1.0e-6:
                v_t.normalize()
                ax = v_t
        piv = FreeCAD.Vector(bx, by, bz + 54.0)
        if is_square_pine:
            sock = Part.makeBox(110.0, 110.0, 195.0, FreeCAD.Vector(-55.0, -55.0, 0.0))
            sock.Placement = FreeCAD.Placement(piv, FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), ax))
        else:
            sock = Part.makeCylinder(44.0, 185.0, piv, ax)
        parts.append(sock)
    else:
        # 4FS00250 Slider Pole Base: lower spigot + sliding flange plate + 2 locking bolts
        spigot = Part.makeCylinder(46.0, 290.0, FreeCAD.Vector(bx, by, bz + 14.0))
        flange = Part.makeBox(175.0, 175.0, 12.0, FreeCAD.Vector(bx - 87.5, by - 87.5, bz + 210.0))
        collar = Part.makeCylinder(52.0, 110.0, FreeCAD.Vector(bx, by, bz + 222.0))
        bolt_a = Part.makeCylinder(9.0, 56.0, FreeCAD.Vector(bx + 42.0, by, bz + 275.0), FreeCAD.Vector(1, 0, 0))
        bolt_b = Part.makeCylinder(9.0, 56.0, FreeCAD.Vector(bx - 98.0, by, bz + 275.0), FreeCAD.Vector(1, 0, 0))
        parts.extend([spigot, flange, collar, bolt_a, bolt_b])

    # 4 corner peg heads anchoring the Universal Base Plate
    for sx in (-145.0, 145.0):
        for sy in (-145.0, 145.0):
            parts.append(Part.makeCylinder(14.0, 95.0, FreeCAD.Vector(bx + sx, by + sy, bz - 40.0)))
    return Part.makeCompound(parts)


# ---------------------------------------------------------------------------
# 3. Anchor Base Plate (4FS00260) for Low Touchdown Corners (Next-Gen & Corners Down)
# ---------------------------------------------------------------------------

def build_anchor_base_plate_4fs00260(
    ground_m: Tuple[float, float, float],
    outward_xy: Tuple[float, float] = (1.0, 0.0),
):
    """Build Freeform 4FS00260 Anchor Base Plate (300×300×12 mm 4-peg steel plate + welded D-ring eye)."""
    import FreeCAD
    import Part

    gx, gy, gz = float(ground_m[0]) * 1000.0, float(ground_m[1]) * 1000.0, float(ground_m[2]) * 1000.0
    ang = math.degrees(math.atan2(float(outward_xy[1]), float(outward_xy[0])))
    plate = Part.makeBox(300.0, 300.0, 12.0, FreeCAD.Vector(-150.0, -150.0, 0.0))
    lug = Part.makeBox(68.0, 22.0, 56.0, FreeCAD.Vector(-34.0, -11.0, 12.0))
    eye = Part.makeTorus(34.0, 9.0, FreeCAD.Vector(0.0, 0.0, 62.0), FreeCAD.Vector(0, 1, 0))
    parts = [plate, lug, eye]
    for sx in (-112.0, 112.0):
        for sy in (-112.0, 112.0):
            parts.append(Part.makeCylinder(13.0, 88.0, FreeCAD.Vector(sx, sy, -38.0)))
    comp = Part.makeCompound(parts)
    comp.Placement = FreeCAD.Placement(FreeCAD.Vector(gx, gy, gz), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), ang))
    return comp


# ---------------------------------------------------------------------------
# 4. Signature Freeform Sketchfab V-Shaped Peg Webbing Strap (4FS00043) + Twin Angled Y25 Pegs
# ---------------------------------------------------------------------------

def build_freeform_v_peg_strap_and_stakes(
    guy_top_m: Tuple[float, float, float],
    ground_m: Tuple[float, float, float],
    use_v_strap: bool = True,
    two_peg: bool = True,
    use_peg_covers: bool = True,
) -> Tuple[Optional[Any], List[Any], List[Any], Tuple[float, float, float]]:
    """Build Freeform's signature V-shaped Peg Webbing Strap (4FS00043) splitting into
    twin angled Y25 rebar pegs (4FS00205/4FS00207) with optional fabric Peg Covers (PEGC0001).

    Returns:
      (v_strap_compound, stake_shapes, peg_cover_shapes, v_junction_xyz_m)
    where v_junction_xyz_m is the elevated junction where the main guy rope terminates.
    """
    import FreeCAD
    import Part

    top = np.asarray(guy_top_m, dtype=np.float64)
    gnd = np.asarray(ground_m, dtype=np.float64)
    vec = gnd - top
    horiz = np.array([vec[0], vec[1], 0.0], dtype=np.float64)
    h_len = float(np.linalg.norm(horiz))
    total_len = float(np.linalg.norm(vec))
    u_out = (horiz / h_len) if h_len > 1.0e-5 else np.array([1.0, 0.0, 0.0])
    u_lat = np.array([-u_out[1], u_out[0], 0.0], dtype=np.float64)

    stake_shapes: List[Any] = []
    cover_shapes: List[Any] = []

    if (not use_v_strap) or total_len < 0.75:
        # Compact single or 2-peg ground anchor without elevated V-strap fork
        gx, gy, gz = float(gnd[0]) * 1000.0, float(gnd[1]) * 1000.0, float(gnd[2]) * 1000.0
        tilt_dir = FreeCAD.Vector(float(u_out[0]) * 0.42, float(u_out[1]) * 0.42, 0.90)
        tilt_dir.normalize()
        if two_peg:
            ang = math.degrees(math.atan2(float(u_out[1]), float(u_out[0])))
            plate = Part.makeBox(115.0, 260.0, 12.0, FreeCAD.Vector(-57.5, -130.0, 0.0))
            plate.Placement = FreeCAD.Placement(FreeCAD.Vector(gx, gy, gz), FreeCAD.Rotation(FreeCAD.Vector(0, 0, 1), ang))
            stake_shapes.append(plate)
            for sgn in (-0.085, 0.085):
                pg = gnd + u_lat * sgn
                p_bot = pg - np.array([u_out[0] * 0.16, u_out[1] * 0.16, 0.36])
                p_top = pg + np.array([u_out[0] * 0.11, u_out[1] * 0.11, 0.24])
                sh = _aligned_cyl_mm(p_bot, p_top, 14.0)
                if sh is not None:
                    stake_shapes.append(sh)
                if use_peg_covers:
                    cov = _aligned_cyl_mm(pg + np.array([u_out[0] * 0.04, u_out[1] * 0.04, 0.09]), p_top + np.array([u_out[0] * 0.02, u_out[1] * 0.02, 0.04]), 24.0)
                    if cov is not None:
                        cover_shapes.append(cov)
        else:
            p_bot = gnd - np.array([u_out[0] * 0.16, u_out[1] * 0.16, 0.36])
            p_top = gnd + np.array([u_out[0] * 0.11, u_out[1] * 0.11, 0.24])
            sh = _aligned_cyl_mm(p_bot, p_top, 14.0)
            if sh is not None:
                stake_shapes.append(sh)
            if use_peg_covers:
                cov = _aligned_cyl_mm(gnd + np.array([u_out[0] * 0.04, u_out[1] * 0.04, 0.09]), p_top + np.array([u_out[0] * 0.02, u_out[1] * 0.02, 0.04]), 24.0)
                if cov is not None:
                    cover_shapes.append(cov)
        return None, stake_shapes, cover_shapes, (float(gnd[0]), float(gnd[1]), float(gnd[2]) + 0.06)

    # Signature Freeform Sketchfab V-Strap Fork: splits ~0.62 m back along guy line into 2 pegs ±0.42 m apart!
    frac_j = min(0.28, max(0.14, 0.65 / max(total_len, 1.0)))
    junc = gnd * (1.0 - frac_j) + top * frac_j
    junc[2] = max(float(gnd[2]) + 0.34, float(junc[2]))
    spread_m = 0.42 if two_peg else 0.32
    peg_l = gnd - u_lat * spread_m + u_out * 0.08
    peg_r = gnd + u_lat * spread_m + u_out * 0.08

    strap_parts = []
    # Connecting D-ring / shackle at V-junction
    jv = FreeCAD.Vector(float(junc[0]) * 1000.0, float(junc[1]) * 1000.0, float(junc[2]) * 1000.0)
    d_nrm = FreeCAD.Vector(float(u_lat[0]), float(u_lat[1]), 0.0)
    strap_parts.append(Part.makeTorus(30.0, 8.0, jv, d_nrm))

    for peg_pt in (peg_l, peg_r):
        tie_pt = peg_pt + np.array([0.0, 0.0, 0.08])
        leg = _aligned_strap_mm(junc, tie_pt, width_mm=46.0, thick_mm=9.0)
        if leg is not None:
            strap_parts.append(leg)
        # Angled Y25 Rebar Steel Peg driven outward at ~32 deg (authentic rigger lean away from tent!)
        p_bot = peg_pt - np.array([u_out[0] * 0.22, u_out[1] * 0.22, 0.42])
        p_top = peg_pt + np.array([u_out[0] * 0.16, u_out[1] * 0.16, 0.28])
        st = _aligned_cyl_mm(p_bot, p_top, 14.5)
        if st is not None:
            stake_shapes.append(st)
        # Collar eyelet at top of Y25 peg
        pv_eye = FreeCAD.Vector(float(p_top[0]) * 1000.0, float(p_top[1]) * 1000.0, float(p_top[2]) * 1000.0)
        stake_shapes.append(Part.makeTorus(24.0, 7.0, pv_eye, d_nrm))
        if use_peg_covers:
            cov = _aligned_cyl_mm(
                peg_pt + np.array([u_out[0] * 0.06, u_out[1] * 0.06, 0.10]),
                p_top + np.array([u_out[0] * 0.03, u_out[1] * 0.03, 0.06]),
                26.0,
            )
            if cov is not None:
                cover_shapes.append(cov)

    v_comp = Part.makeCompound(strap_parts) if strap_parts else None
    return v_comp, stake_shapes, cover_shapes, (float(junc[0]), float(junc[1]), float(junc[2]))


# ---------------------------------------------------------------------------
# 5. Framed Clear PVC / Solid Drop-Down Side V3 Panels + 40 cm Side Wall "J" Pegs (4FS00225)
# ---------------------------------------------------------------------------

def build_side_wall_j_peg_shape(ground_m: Tuple[float, float, float]):
    """Build Freeform 40 cm Side Wall 'J' Peg (4FS00225)."""
    import FreeCAD
    import Part

    gx, gy, gz = float(ground_m[0]) * 1000.0, float(ground_m[1]) * 1000.0, float(ground_m[2]) * 1000.0
    shaft = Part.makeCylinder(8.0, 260.0, FreeCAD.Vector(gx, gy, gz - 180.0))
    hook = Part.makeTorus(22.0, 7.5, FreeCAD.Vector(gx + 22.0, gy, gz + 80.0), FreeCAD.Vector(0, 1, 0))
    return Part.makeCompound([shaft, hook])


def build_u_peg_shape(ground_m: Tuple[float, float, float]):
    """Build Freeform Galvanised 'U' Peg (4FS00227)."""
    import FreeCAD
    import Part

    gx, gy, gz = float(ground_m[0]) * 1000.0, float(ground_m[1]) * 1000.0, float(ground_m[2]) * 1000.0
    l1 = Part.makeCylinder(6.5, 220.0, FreeCAD.Vector(gx - 24.0, gy, gz - 165.0))
    l2 = Part.makeCylinder(6.5, 220.0, FreeCAD.Vector(gx + 24.0, gy, gz - 165.0))
    bar = Part.makeCylinder(6.5, 48.0, FreeCAD.Vector(gx - 24.0, gy, gz + 55.0), FreeCAD.Vector(1, 0, 0))
    return Part.makeCompound([l1, l2, bar])


def build_framed_clear_sidewall_shapes(
    nodes: np.ndarray,
    boundary_loop: List[int],
    terrain_z_fn: Callable[[float, float], float],
    side_pole_xy: List[Tuple[float, float]],
    sidewall_style: str = "clear_pvc",
    allowed_sides: Optional[set] = None,
) -> Tuple[List[Any], List[Any], List[Any]]:
    """Build authentic Freeform Drop-Down Side V3 Panels (Standard Sidewall Breakdown A/B/C/D & Arch Walls):
      - frame_shapes: Matching fabric border strips (top eave valance + 240 mm bottom mud-flap skirt
                      + vertical mullions at bay/pole boundaries)
      - glass_shapes: Crystal-clear inset PVC vinyl window panes (or solid fabric infill)
      - jpeg_shapes:  40 cm Side Wall 'J' Pegs (4FS00225) pinned every ~1.2 m along the bottom skirt
    """
    import FreeCAD
    import Part

    frame_shapes: List[Any] = []
    glass_shapes: List[Any] = []
    jpeg_shapes: List[Any] = []

    if len(boundary_loop) < 4:
        return frame_shapes, glass_shapes, jpeg_shapes

    loop_clean = list(boundary_loop[:-1]) if boundary_loop[0] == boundary_loop[-1] else list(boundary_loop)
    loop_closed = loop_clean + [loop_clean[0]]
    skirt_h_m = 0.24
    valance_h_m = 0.20
    mullion_w_mm = 110.0

    # Identify zippered doorway segments when v3_canopy_door_1 or v3_canopy_door_2 is selected
    door_segs = set()
    if sidewall_style in ("v3_canopy_door_1", "v3_canopy_door_2"):
        # Group south/east/front candidate bays ordered around loop
        side_bins: Dict[str, List[int]] = {"south": [], "east": [], "north": [], "west": []}
        for k in range(len(loop_closed) - 1):
            a_p = nodes[loop_closed[k]]
            b_p = nodes[loop_closed[k + 1]]
            tx_p, ty_p = float(b_p[0] - a_p[0]), float(b_p[1] - a_p[1])
            nx_p, ny_p = ty_p, -tx_p
            if abs(nx_p) >= abs(ny_p):
                s_p = "east" if nx_p > 0.0 else "west"
            else:
                s_p = "north" if ny_p > 0.0 else "south"
            if allowed_sides is None or len(allowed_sides) >= 4 or s_p in allowed_sides:
                zga_p = float(terrain_z_fn(float(a_p[0]), float(a_p[1])))
                if (float(a_p[2]) - zga_p) > 0.65:
                    side_bins[s_p].append(k)
        cand_sides = [s for s in ("south", "east", "north", "west") if side_bins[s]]
        if cand_sides:
            s1 = side_bins[cand_sides[0]]
            door_segs.add(s1[len(s1) // 2])
            if sidewall_style == "v3_canopy_door_2" and len(cand_sides) >= 2:
                s2 = side_bins[cand_sides[1]]
                door_segs.add(s2[len(s2) // 2])

    is_solid_wall = sidewall_style in ("solid_fabric", "v3_canopy", "v3_canopy_door_1", "v3_canopy_door_2")

    # Walk around boundary loop segment-by-segment
    for k in range(len(loop_closed) - 1):
        a = nodes[loop_closed[k]]
        b = nodes[loop_closed[k + 1]]
        if allowed_sides is not None and len(allowed_sides) < 4:
            tx = float(b[0] - a[0])
            ty = float(b[1] - a[1])
            nx_o, ny_o = ty, -tx
            if abs(nx_o) >= abs(ny_o):
                seg_side = "east" if nx_o > 0.0 else "west"
            else:
                seg_side = "north" if ny_o > 0.0 else "south"
            if seg_side not in allowed_sides:
                continue
        zga = float(terrain_z_fn(float(a[0]), float(a[1])))
        zgb = float(terrain_z_fn(float(b[0]), float(b[1])))
        ha = float(a[2]) - zga
        hb = float(b[2]) - zgb
        if ha < 0.35 and hb < 0.35:
            continue

        # 1. Bottom 240 mm matching-fabric mud-flap skirt
        za_sk = zga + min(skirt_h_m, max(0.05, ha * 0.45))
        zb_sk = zgb + min(skirt_h_m, max(0.05, hb * 0.45))
        va_bot = FreeCAD.Vector(a[0] * 1000.0, a[1] * 1000.0, zga * 1000.0)
        vb_bot = FreeCAD.Vector(b[0] * 1000.0, b[1] * 1000.0, zgb * 1000.0)
        vb_sk = FreeCAD.Vector(b[0] * 1000.0, b[1] * 1000.0, zb_sk * 1000.0)
        va_sk = FreeCAD.Vector(a[0] * 1000.0, a[1] * 1000.0, za_sk * 1000.0)
        if k not in door_segs:
            try:
                frame_shapes.append(Part.Face(Part.makePolygon([va_bot, vb_bot, vb_sk, va_sk, va_bot])))
            except Exception:
                pass

        # 2. Top 200 mm matching-fabric laced eave valance
        za_val = max(za_sk, float(a[2]) - min(valance_h_m, max(0.05, ha * 0.22)))
        zb_val = max(zb_sk, float(b[2]) - min(valance_h_m, max(0.05, hb * 0.22)))
        va_top = FreeCAD.Vector(a[0] * 1000.0, a[1] * 1000.0, a[2] * 1000.0)
        vb_top = FreeCAD.Vector(b[0] * 1000.0, b[1] * 1000.0, b[2] * 1000.0)
        vb_vl = FreeCAD.Vector(b[0] * 1000.0, b[1] * 1000.0, zb_val * 1000.0)
        va_vl = FreeCAD.Vector(a[0] * 1000.0, a[1] * 1000.0, za_val * 1000.0)
        try:
            frame_shapes.append(Part.Face(Part.makePolygon([va_vl, vb_vl, vb_top, va_top, va_vl])))
        except Exception:
            pass

        # 3. Crystal-clear PVC vinyl window pane, V3 solid fabric panel, or zippered doorway entrance
        if k in door_segs:
            # Zippered roll-up doorway rails left/right (mud-flap + panel omitted inside doorway opening!)
            p0a = np.array([float(a[0]), float(a[1]), zga])
            p1a = np.array([float(a[0]), float(a[1]), float(a[2])])
            p0b = np.array([float(b[0]), float(b[1]), zgb])
            p1b = np.array([float(b[0]), float(b[1]), float(b[2])])
            for zp0, zp1 in ((p0a, p1a), (p0b, p1b)):
                zrim = _aligned_cyl_mm(zp0, zp1, radius_mm=16.0)
                if zrim is not None:
                    frame_shapes.append(zrim)
        elif (za_val - za_sk) > 0.08 or (zb_val - zb_sk) > 0.08:
            try:
                pane = Part.Face(Part.makePolygon([va_sk, vb_sk, vb_vl, va_vl, va_sk]))
                if is_solid_wall:
                    frame_shapes.append(pane)
                else:
                    glass_shapes.append(pane)
            except Exception:
                pass

        # 4. Vertical bay mullion strip wherever a perimeter outer pole or seam joins the sidewall
        near_pole = any(math.hypot(float(a[0]) - sx, float(a[1]) - sy) < 0.45 for sx, sy in side_pole_xy)
        if near_pole and ha > 0.65:
            p0m = np.array([float(a[0]), float(a[1]), zga])
            p1m = np.array([float(a[0]), float(a[1]), float(a[2])])
            mul = _aligned_strap_mm(p0m, p1m, width_mm=mullion_w_mm, thick_mm=14.0)
            if mul is not None:
                frame_shapes.append(mul)

        # 5. 40 cm Side Wall 'J' Peg (4FS00225) pinned at each open sidewall ground station
        if k % 2 == 0:
            mx = 0.5 * (float(a[0]) + float(b[0]))
            my = 0.5 * (float(a[1]) + float(b[1]))
            mz = float(terrain_z_fn(mx, my))
            jpeg_shapes.append(build_side_wall_j_peg_shape((mx, my, mz)))

    return frame_shapes, glass_shapes, jpeg_shapes


# ---------------------------------------------------------------------------
# 6. Waterproof Half-Pipe Joining Gutter V3 + Keder Channel
# ---------------------------------------------------------------------------

def build_halfpipe_joining_gutter_v3(gutter_pts_m: List[Tuple[float, float, float]]) -> List[Any]:
    """Build Freeform curved half-pipe U-trough Joining Gutter V3 + side keder flanges."""
    import FreeCAD
    import Part

    if len(gutter_pts_m) < 2:
        return []

    shapes: List[Any] = []
    r_gut = 165.0  # 330 mm wide drainage half-pipe channel
    n_arc = 6
    prev_ring = None
    for idx, pt in enumerate(gutter_pts_m):
        cx, cy, cz = float(pt[0]) * 1000.0, float(pt[1]) * 1000.0, float(pt[2]) * 1000.0 - 55.0
        # Tangent along gutter axis (default Y)
        if idx < len(gutter_pts_m) - 1:
            nxt = gutter_pts_m[idx + 1]
            tx, ty = float(nxt[0] - pt[0]), float(nxt[1] - pt[1])
        else:
            prv = gutter_pts_m[idx - 1]
            tx, ty = float(pt[0] - prv[0]), float(pt[1] - prv[1])
        tmag = math.hypot(tx, ty)
        ux, uy = (-ty / tmag, tx / tmag) if tmag > 1.0e-6 else (1.0, 0.0)
        ring = []
        for s in range(n_arc + 1):
            ang = math.pi + (math.pi * s / float(n_arc))  # bottom semicircular trough from -X to +X
            rx = r_gut * math.cos(ang)
            rz = r_gut * 0.58 * math.sin(ang)
            ring.append(FreeCAD.Vector(cx + ux * rx, cy + uy * rx, cz + rz))
        if prev_ring is not None:
            for s in range(n_arc):
                p00, p01 = prev_ring[s], prev_ring[s + 1]
                p10, p11 = ring[s], ring[s + 1]
                for tri in ((p00, p01, p11, p00), (p00, p11, p10, p00)):
                    try:
                        shapes.append(Part.Face(Part.makePolygon(list(tri))))
                    except Exception:
                        pass
        prev_ring = ring
    return shapes


# ---------------------------------------------------------------------------
# 7. Mushroom Top Grip Cover (GL114800), Ground Sheet (FR100285) / Deck & 1.78 m Human Scale Figure
# ---------------------------------------------------------------------------

def build_mushroom_grip_cover_shape(center_m: Tuple[float, float, float], diam_mm: float = 258.0):
    """Build Freeform GL114800 fabric anti-slip Mushroom Top Grip Cover collar."""
    import FreeCAD
    import Part

    r = 0.5 * diam_mm
    cx, cy, cz = float(center_m[0]) * 1000.0, float(center_m[1]) * 1000.0, float(center_m[2]) * 1000.0
    return Part.makeTorus(r * 0.86, 18.0, FreeCAD.Vector(cx, cy, cz - r * 0.42), FreeCAD.Vector(0, 0, 1))


def build_groundsheet_or_deck_shape(
    width_m: float,
    length_m: float,
    terrain_z_fn: Callable[[float, float], float],
    shape: str = "rect",
    mode: str = "groundsheet",  # "groundsheet" or "timber_deck"
):
    """Build Freeform FR100285 Protective Ground Sheet or Wooden Event Flooring Deck under canopy."""
    import FreeCAD
    import Part

    z0 = float(terrain_z_fn(0.0, 0.0)) * 1000.0
    thick = 85.0 if mode == "timber_deck" else 16.0
    pad_scale = 0.94 if mode == "timber_deck" else 1.06

    if shape == "octa":
        r = 0.5 * width_m * pad_scale * 1000.0
        pts = [
            FreeCAD.Vector(r * math.cos(2.0 * math.pi * k / 8.0), r * math.sin(2.0 * math.pi * k / 8.0), z0)
            for k in range(8)
        ]
        pts.append(pts[0])
        face = Part.Face(Part.makePolygon(pts))
        return face.extrude(FreeCAD.Vector(0.0, 0.0, thick))

    w_mm = width_m * pad_scale * 1000.0
    l_mm = length_m * pad_scale * 1000.0
    return Part.makeBox(w_mm, l_mm, thick, FreeCAD.Vector(-0.5 * w_mm, -0.5 * l_mm, z0))


def build_human_scale_figure_shape(pos_xyz_m: Tuple[float, float, float]):
    """Build a crisp 1.78 m stylized standing rigger scale reference figure (matching Freeform Sketchfab models)."""
    import FreeCAD
    import Part

    x, y, z = float(pos_xyz_m[0]) * 1000.0, float(pos_xyz_m[1]) * 1000.0, float(pos_xyz_m[2]) * 1000.0
    parts = [
        # Left & right legs
        Part.makeCylinder(68.0, 860.0, FreeCAD.Vector(x - 105.0, y, z)),
        Part.makeCylinder(68.0, 860.0, FreeCAD.Vector(x + 105.0, y, z)),
        # Torso
        Part.makeBox(360.0, 190.0, 560.0, FreeCAD.Vector(x - 180.0, y - 95.0, z + 860.0)),
        # Left & right arms
        Part.makeCylinder(50.0, 560.0, FreeCAD.Vector(x - 225.0, y, z + 840.0)),
        Part.makeCylinder(50.0, 560.0, FreeCAD.Vector(x + 225.0, y, z + 840.0)),
        # Neck + head (total height = 1780 mm)
        Part.makeCylinder(48.0, 90.0, FreeCAD.Vector(x, y, z + 1420.0)),
        Part.makeSphere(115.0, FreeCAD.Vector(x, y, z + 1635.0)),
    ]
    return Part.makeCompound(parts)


def build_internal_border_inset_rope_shapes(
    nodes_m: np.ndarray,
    boundary_loop: List[int],
    anchor_node_set: set,
) -> List[Any]:
    """Build 3D Ø12 mm braided internal border tension rope tracing inside the scalloped inset hem sleeve,
    plus stainless exit thimbles / tension cleats at outer pole and corner attachment stations.
    """
    import FreeCAD
    import Part

    if len(boundary_loop) < 3 or len(nodes_m) == 0:
        return []

    shapes: List[Any] = []
    n_b = len(boundary_loop)
    # Continuous braided border rope tucked cleanly along the inset hem lip (-10 mm Z for visibility)
    for k in range(n_b):
        na = boundary_loop[k]
        nb = boundary_loop[(k + 1) % n_b]
        pa = np.array([nodes_m[na, 0], nodes_m[na, 1], nodes_m[na, 2] - 0.010], dtype=np.float64)
        pb = np.array([nodes_m[nb, 0], nodes_m[nb, 1], nodes_m[nb, 2] - 0.010], dtype=np.float64)
        seg = _aligned_cyl_mm(pa, pb, radius_mm=8.5)
        if seg is not None:
            shapes.append(seg)

        # Stainless rope exit thimble / tensioning cleat ring at each outer pole & corner station
        if na in anchor_node_set:
            p_prev = nodes_m[boundary_loop[(k - 1) % n_b]]
            p_next = nodes_m[nb]
            tvec = FreeCAD.Vector(
                float(p_next[0] - p_prev[0]),
                float(p_next[1] - p_prev[1]),
                float(p_next[2] - p_prev[2]),
            )
            if tvec.Length > 1.0e-5:
                tvec.normalize()
            else:
                tvec = FreeCAD.Vector(1.0, 0.0, 0.0)
            c_v = FreeCAD.Vector(float(pa[0]) * 1000.0, float(pa[1]) * 1000.0, float(pa[2]) * 1000.0 - 14.0)
            shapes.append(Part.makeTorus(26.0, 6.5, c_v, tvec))
    return shapes


def build_keder_rail_shapes(
    nodes_m: np.ndarray,
    boundary_loop: List[int],
    keder_edges: List[str],
) -> List[Any]:
    """Build 30×6 mm welded Black Keder (LC116000) & extruded Aluminium wall rail along specified edges."""
    if not keder_edges or len(boundary_loop) < 3 or len(nodes_m) == 0:
        return []

    edge_set = {str(e).strip().lower() for e in keder_edges}
    loop_clean = list(boundary_loop[:-1]) if boundary_loop[0] == boundary_loop[-1] else list(boundary_loop)
    loop_closed = loop_clean + [loop_clean[0]]
    cx = float(np.mean(nodes_m[:, 0]))
    cy = float(np.mean(nodes_m[:, 1]))

    shapes: List[Any] = []
    for k in range(len(loop_closed) - 1):
        a = nodes_m[loop_closed[k]]
        b = nodes_m[loop_closed[k + 1]]
        mx = 0.5 * (float(a[0]) + float(b[0])) - cx
        my = 0.5 * (float(a[1]) + float(b[1])) - cy
        tx, ty = float(b[0] - a[0]), float(b[1] - a[1])
        nx_o, ny_o = ty, -tx
        if abs(nx_o) < 1e-6 and abs(ny_o) < 1e-6:
            nx_o, ny_o = mx, my
        if abs(nx_o) >= abs(ny_o):
            seg_side = "east" if nx_o > 0.0 else "west"
        else:
            seg_side = "north" if ny_o > 0.0 else "south"
        if seg_side not in edge_set and "all" not in edge_set:
            continue

        pa = np.array([float(a[0]), float(a[1]), float(a[2])], dtype=np.float64)
        pb = np.array([float(b[0]), float(b[1]), float(b[2])], dtype=np.float64)
        # Welded 30 mm flat black keder welt flange + 14 mm aluminum rail channel
        k_flap = _aligned_strap_mm(pa, pb, width_mm=34.0, thick_mm=8.0)
        if k_flap is not None:
            shapes.append(k_flap)
        k_rail = _aligned_cyl_mm(pa, pb, radius_mm=16.0)
        if k_rail is not None:
            shapes.append(k_rail)
    return shapes


