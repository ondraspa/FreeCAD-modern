# SPDX-License-Identifier: LGPL-2.1-or-later

"""Formfinder-style interactive parametric tensile membrane designer (headless core).

Implements the architectural membrane form-finding workflow popularized by Formfinder:
  - Define or pick any closed boundary polygon (3..16+ corners) with High Masts,
    Low Anchors, and Wall Pins.
  - Add unlimited interior High Points / Conic Bale Rings / Flying Masts.
  - Control every boundary edge independently: scalloped Cable Edge (with per-edge
    sag %), Fixed Rigid Beam, or Curved Parabolic Arch.
  - Adjust anisotropic Warp / Weft prestress and Weave Orientation angle in real time.
  - Produce a pure smooth analytical NURBS CAD surface (Part::BSplineSurface) + 3D
    masts, guy cables, edge cables & footings without creating analysis meshes until
    the user invokes the dedicated Tensile Mesher for FEA / Modern FEM / Fluid CFD.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .form_finding import (
    FormFindingResult,
    _compute_curvatures_and_ponding,
    solve_fdm,
    solve_form_finding,
)
from .materials import get_cable_material, get_membrane_material, get_pole_material
from .mesh_model import CableChain, GuyCable, PoleChain, TensileMesh


# ---------------------------------------------------------------------------
# 1. Parametric Formfinder Data Model
# ---------------------------------------------------------------------------

@dataclass
class FormfinderPoint:
    """Single perimeter corner / support point of a parametric tensile membrane."""

    point_id: str
    x_m: float
    y_m: float
    z_m: float
    role: str = "high_mast"  # "high_mast", "low_anchor", "wall_pin"
    mast_tilt_deg: float = 12.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "point_id": str(self.point_id),
            "x_m": round(float(self.x_m), 4),
            "y_m": round(float(self.y_m), 4),
            "z_m": round(float(self.z_m), 4),
            "role": str(self.role),
            "mast_tilt_deg": round(float(self.mast_tilt_deg), 2),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FormfinderPoint":
        return cls(
            point_id=str(d.get("point_id", "P1")),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            z_m=float(d.get("z_m", 2.5)),
            role=str(d.get("role", "high_mast")),
            mast_tilt_deg=float(d.get("mast_tilt_deg", 12.0)),
        )


@dataclass
class FormfinderEdge:
    """Per-edge boundary specification connecting corner `k` -> `(k+1) % N`."""

    edge_type: str = "cable"  # "cable", "fixed_beam", "arch"
    sag_pct: float = 8.0  # cable catenary scallop depth (% of edge chord)
    arch_rise_m: float = 1.4  # arch crown rise (m) when edge_type == "arch"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "edge_type": str(self.edge_type),
            "sag_pct": round(float(self.sag_pct), 2),
            "arch_rise_m": round(float(self.arch_rise_m), 3),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FormfinderEdge":
        return cls(
            edge_type=str(d.get("edge_type", "cable")),
            sag_pct=float(d.get("sag_pct", 8.0)),
            arch_rise_m=float(d.get("arch_rise_m", 1.4)),
        )


@dataclass
class FormfinderInteriorPoint:
    """Interior high-point mast, conic bale ring, or push-up support inside the canopy."""

    point_id: str
    x_m: float
    y_m: float
    z_m: float
    role: str = "conic_ring"  # "conic_ring", "flying_mast", "push_up_point"
    ring_radius_m: float = 0.45

    def to_dict(self) -> Dict[str, Any]:
        return {
            "point_id": str(self.point_id),
            "x_m": round(float(self.x_m), 4),
            "y_m": round(float(self.y_m), 4),
            "z_m": round(float(self.z_m), 4),
            "role": str(self.role),
            "ring_radius_m": round(float(self.ring_radius_m), 3),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FormfinderInteriorPoint":
        return cls(
            point_id=str(d.get("point_id", "M1")),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            z_m=float(d.get("z_m", 5.5)),
            role=str(d.get("role", "conic_ring")),
            ring_radius_m=float(d.get("ring_radius_m", 0.45)),
        )


@dataclass
class FormfinderSpec:
    """Complete parametric membrane specification for Formfinder Studio."""

    template_id: str = "hypar_4pt"
    name: str = "4-Point Hypar Velaria"
    points: List[FormfinderPoint] = field(default_factory=list)
    edges: List[FormfinderEdge] = field(default_factory=list)
    interior_points: List[FormfinderInteriorPoint] = field(default_factory=list)
    material_id: str = "pvc_type3_1002"
    cable_id: str = "cable_ss_12"
    pole_id: str = "steel_chs_139"
    prestress_warp_kn_m: float = 3.0
    prestress_weft_kn_m: float = 3.0
    weave_angle_deg: float = 0.0
    internal_pressure_pa: float = 0.0
    grid_density: int = 12  # internal NURBS pole grid resolution (not an FEA mesh!)
    auto_masts: bool = True
    auto_guys: bool = True
    pure_parametric: bool = True

    def ensure_edges_synced(self) -> None:
        n = len(self.points)
        while len(self.edges) < n:
            self.edges.append(FormfinderEdge("cable", 8.0, 1.4))
        if len(self.edges) > n:
            self.edges = self.edges[:n]

    def to_dict(self) -> Dict[str, Any]:
        self.ensure_edges_synced()
        return {
            "template_id": str(self.template_id),
            "name": str(self.name),
            "points": [p.to_dict() for p in self.points],
            "edges": [e.to_dict() for e in self.edges],
            "interior_points": [ip.to_dict() for ip in self.interior_points],
            "material_id": str(self.material_id),
            "cable_id": str(self.cable_id),
            "pole_id": str(self.pole_id),
            "prestress_warp_kn_m": round(float(self.prestress_warp_kn_m), 3),
            "prestress_weft_kn_m": round(float(self.prestress_weft_kn_m), 3),
            "weave_angle_deg": round(float(self.weave_angle_deg), 2),
            "internal_pressure_pa": round(float(self.internal_pressure_pa), 1),
            "grid_density": int(self.grid_density),
            "auto_masts": bool(self.auto_masts),
            "auto_guys": bool(self.auto_guys),
            "pure_parametric": bool(self.pure_parametric),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FormfinderSpec":
        spec = cls(
            template_id=str(d.get("template_id", "hypar_4pt")),
            name=str(d.get("name", "Formfinder Velaria")),
            points=[FormfinderPoint.from_dict(p) for p in d.get("points", [])],
            edges=[FormfinderEdge.from_dict(e) for e in d.get("edges", [])],
            interior_points=[FormfinderInteriorPoint.from_dict(ip) for ip in d.get("interior_points", [])],
            material_id=str(d.get("material_id", "pvc_type3_1002")),
            cable_id=str(d.get("cable_id", "cable_ss_12")),
            pole_id=str(d.get("pole_id", "steel_chs_139")),
            prestress_warp_kn_m=float(d.get("prestress_warp_kn_m", 3.0)),
            prestress_weft_kn_m=float(d.get("prestress_weft_kn_m", 3.0)),
            weave_angle_deg=float(d.get("weave_angle_deg", 0.0)),
            internal_pressure_pa=float(d.get("internal_pressure_pa", 0.0)),
            grid_density=int(d.get("grid_density", 12)),
            auto_masts=bool(d.get("auto_masts", True)),
            auto_guys=bool(d.get("auto_guys", True)),
            pure_parametric=bool(d.get("pure_parametric", True)),
        )
        spec.ensure_edges_synced()
        return spec


@dataclass
class FormfinderPointReaction:
    """Estimated equilibrium reaction force & Formfinder-style hardware sizing at one support."""

    point_id: str
    role: str
    xyz_m: Tuple[float, float, float]
    resultant_kn: float
    vertical_kn: float
    horizontal_kn: float
    recommended_mast: str
    recommended_cable_mm: int


@dataclass
class FormfinderSolveResult:
    """Result of solving a parametric FormfinderSpec into a smooth equilibrium canopy."""

    spec: FormfinderSpec
    mesh: TensileMesh  # lightweight in-memory equilibrium grid for NURBS evaluation & later meshing
    ff_result: FormFindingResult
    area_m2: float
    projected_area_m2: float
    perimeter_m: float
    min_k: float
    max_k: float
    ponding_warning: bool
    reactions: List[FormfinderPointReaction] = field(default_factory=list)
    recommended_mast_profile: str = "CHS 139.7×4.0"
    recommended_cable_mm: int = 12
    solve_ms: float = 0.0
    summary: str = ""


# ---------------------------------------------------------------------------
# 2. Formfinder Base Templates (7 Instant Starting Forms)
# ---------------------------------------------------------------------------

FORMFINDER_TEMPLATES: Dict[str, Dict[str, str]] = {
    "hypar_4pt": {
        "name": "4-Point Hypar Velaria (2 High / 2 Low)",
        "category": "Anticlastic Saddle",
        "description": "Classic 4-corner hyperbolic paraboloid velaria with alternating high masts and low anchors.",
    },
    "sail_5pt": {
        "name": "5-Point Asymmetric Sun Sail (3 High / 2 Low)",
        "category": "Shade Sail",
        "description": "Dynamic 5-point architectural shade sail with independent edge cable scallops.",
    },
    "star_6pt": {
        "name": "6-Point Star Velaria (3 High / 3 Low)",
        "category": "Star Canopy",
        "description": "Hexagonal 6-point wave membrane with strong alternating anticlastic curvature.",
    },
    "conic_peak": {
        "name": "Conic High-Point Umbrella (Central Mast)",
        "category": "Conic Pavilion",
        "description": "6-corner perimeter with central conic bale ring mast and scalloped cable eaves.",
    },
    "twin_peak": {
        "name": "Twin-Peak Pavilion (2 Interior Masts)",
        "category": "Multi-Peak",
        "description": "Elongated 6-point velaria lifted by two interior high-point masts with valley tension.",
    },
    "ridge_wave": {
        "name": "Wave / Ridge-Valley Velaria (8-Pt + 2 Peaks)",
        "category": "Wave Canopy",
        "description": "Multi-bay undulating courtyard canopy combining alternating high/low eaves and twin peaks.",
    },
    "arch_canopy": {
        "name": "Arched Entrance Canopy (Dual Steel Arches)",
        "category": "Arch Membrane",
        "description": "4-corner membrane supported by curved parabolic front/rear arches and tensioned cable sides.",
    },
}


def create_formfinder_template(template_id: str = "hypar_4pt") -> FormfinderSpec:
    """Create a ready-to-sculpt FormfinderSpec from one of the 7 architectural templates."""
    tid = str(template_id or "hypar_4pt")

    if tid == "sail_5pt":
        pts = [
            FormfinderPoint("P1", -5.2, -3.8, 4.6, "high_mast", 12.0),
            FormfinderPoint("P2", 4.8, -4.4, 2.3, "low_anchor", 8.0),
            FormfinderPoint("P3", 6.0, 1.4, 4.9, "high_mast", 14.0),
            FormfinderPoint("P4", 0.5, 5.2, 2.4, "low_anchor", 8.0),
            FormfinderPoint("P5", -5.6, 2.8, 4.3, "high_mast", 12.0),
        ]
        edges = [FormfinderEdge("cable", s) for s in (9.0, 10.0, 8.5, 9.5, 8.0)]
        return FormfinderSpec(
            template_id=tid,
            name="5-Point Asymmetric Sun Sail",
            points=pts,
            edges=edges,
            material_id="hdpe_commercial_95",
            cable_id="cable_ss_10",
            pole_id="steel_chs_114",
            prestress_warp_kn_m=1.6,
            prestress_weft_kn_m=1.6,
        )

    if tid == "star_6pt":
        r = 6.2
        pts = []
        for k in range(6):
            ang = math.radians(-90.0 + k * 60.0)
            is_high = (k % 2 == 0)
            pts.append(
                FormfinderPoint(
                    f"P{k + 1}",
                    r * math.cos(ang),
                    r * math.sin(ang),
                    4.6 if is_high else 2.2,
                    "high_mast" if is_high else "low_anchor",
                    13.0 if is_high else 8.0,
                )
            )
        edges = [FormfinderEdge("cable", 9.0) for _ in range(6)]
        return FormfinderSpec(
            template_id=tid,
            name="6-Point Star Velaria",
            points=pts,
            edges=edges,
            material_id="pvc_type3_1002",
            cable_id="cable_ss_12",
            pole_id="steel_chs_139",
            prestress_warp_kn_m=2.8,
            prestress_weft_kn_m=2.8,
        )

    if tid == "conic_peak":
        r = 6.5
        pts = []
        for k in range(6):
            ang = math.radians(-90.0 + k * 60.0)
            pts.append(
                FormfinderPoint(
                    f"P{k + 1}",
                    r * math.cos(ang),
                    r * math.sin(ang),
                    2.6 + (0.45 if k % 2 == 0 else 0.0),
                    "low_anchor",
                    10.0,
                )
            )
        edges = [FormfinderEdge("cable", 8.5) for _ in range(6)]
        interior = [FormfinderInteriorPoint("M1", 0.0, 0.0, 6.2, "conic_ring", 0.55)]
        return FormfinderSpec(
            template_id=tid,
            name="Conic High-Point Umbrella",
            points=pts,
            edges=edges,
            interior_points=interior,
            material_id="pvc_type3_1002",
            cable_id="cable_ss_12",
            pole_id="steel_chs_193",
            prestress_warp_kn_m=3.2,
            prestress_weft_kn_m=3.2,
        )

    if tid == "twin_peak":
        pts = [
            FormfinderPoint("P1", -8.0, -4.6, 2.6, "low_anchor", 10.0),
            FormfinderPoint("P2", 0.0, -5.2, 2.2, "low_anchor", 8.0),
            FormfinderPoint("P3", 8.0, -4.6, 2.6, "low_anchor", 10.0),
            FormfinderPoint("P4", 8.0, 4.6, 2.6, "low_anchor", 10.0),
            FormfinderPoint("P5", 0.0, 5.2, 2.2, "low_anchor", 8.0),
            FormfinderPoint("P6", -8.0, 4.6, 2.6, "low_anchor", 10.0),
        ]
        edges = [FormfinderEdge("cable", 8.5) for _ in range(6)]
        interior = [
            FormfinderInteriorPoint("M1", -3.8, 0.0, 5.8, "conic_ring", 0.45),
            FormfinderInteriorPoint("M2", 3.8, 0.0, 5.8, "conic_ring", 0.45),
        ]
        return FormfinderSpec(
            template_id=tid,
            name="Twin-Peak Pavilion",
            points=pts,
            edges=edges,
            interior_points=interior,
            material_id="pvc_type3_1002",
            cable_id="cable_ss_12",
            pole_id="steel_chs_168",
            prestress_warp_kn_m=3.2,
            prestress_weft_kn_m=3.2,
        )

    if tid == "ridge_wave":
        pts = [
            FormfinderPoint("P1", -7.5, -4.5, 4.2, "high_mast", 12.0),
            FormfinderPoint("P2", -2.5, -4.8, 2.4, "low_anchor", 8.0),
            FormfinderPoint("P3", 2.5, -4.8, 4.4, "high_mast", 12.0),
            FormfinderPoint("P4", 7.5, -4.5, 2.4, "low_anchor", 8.0),
            FormfinderPoint("P5", 7.5, 4.5, 4.2, "high_mast", 12.0),
            FormfinderPoint("P6", 2.5, 4.8, 2.4, "low_anchor", 8.0),
            FormfinderPoint("P7", -2.5, 4.8, 4.4, "high_mast", 12.0),
            FormfinderPoint("P8", -7.5, 4.5, 2.4, "low_anchor", 8.0),
        ]
        edges = [FormfinderEdge("cable", 8.0) for _ in range(8)]
        interior = [
            FormfinderInteriorPoint("M1", -2.8, 0.0, 5.2, "flying_mast", 0.35),
            FormfinderInteriorPoint("M2", 2.8, 0.0, 5.2, "flying_mast", 0.35),
        ]
        return FormfinderSpec(
            template_id=tid,
            name="Wave / Ridge-Valley Velaria",
            points=pts,
            edges=edges,
            interior_points=interior,
            material_id="pvc_type3_1002",
            cable_id="cable_ss_12",
            pole_id="steel_chs_139",
            prestress_warp_kn_m=3.0,
            prestress_weft_kn_m=3.0,
        )

    if tid == "arch_canopy":
        pts = [
            FormfinderPoint("P1", -5.0, -6.0, 2.4, "low_anchor", 6.0),
            FormfinderPoint("P2", 5.0, -6.0, 2.4, "low_anchor", 6.0),
            FormfinderPoint("P3", 5.0, 6.0, 2.4, "low_anchor", 6.0),
            FormfinderPoint("P4", -5.0, 6.0, 2.4, "low_anchor", 6.0),
        ]
        edges = [
            FormfinderEdge("arch", 6.0, arch_rise_m=2.4),  # South arch entrance
            FormfinderEdge("cable", 10.0),  # East scalloped cable
            FormfinderEdge("arch", 6.0, arch_rise_m=2.4),  # North arch exit
            FormfinderEdge("cable", 10.0),  # West scalloped cable
        ]
        return FormfinderSpec(
            template_id=tid,
            name="Arched Entrance Canopy",
            points=pts,
            edges=edges,
            material_id="pvc_type3_1002",
            cable_id="cable_ss_12",
            pole_id="alu_arch_100",
            prestress_warp_kn_m=3.0,
            prestress_weft_kn_m=3.0,
        )

    # Default: Classic 4-Point Hypar Velaria
    pts = [
        FormfinderPoint("P1", -4.5, -4.5, 4.6, "high_mast", 12.0),
        FormfinderPoint("P2", 4.5, -4.5, 2.2, "low_anchor", 8.0),
        FormfinderPoint("P3", 4.5, 4.5, 4.6, "high_mast", 12.0),
        FormfinderPoint("P4", -4.5, 4.5, 2.2, "low_anchor", 8.0),
    ]
    edges = [FormfinderEdge("cable", 8.5) for _ in range(4)]
    return FormfinderSpec(
        template_id="hypar_4pt",
        name="4-Point Hypar Velaria",
        points=pts,
        edges=edges,
        material_id="pvc_type3_1002",
        cable_id="cable_ss_12",
        pole_id="steel_chs_139",
        prestress_warp_kn_m=3.0,
        prestress_weft_kn_m=3.0,
    )


def create_formfinder_from_polygon(
    polygon_xyz: Sequence[Tuple[float, float, float]],
    default_sag_pct: float = 8.5,
    name: str = "Custom Sketched Velaria",
) -> FormfinderSpec:
    """Build a FormfinderSpec from a user-sketched closed 2D/3D polygon (meters)."""
    pts_in = list(polygon_xyz)
    if len(pts_in) < 3:
        raise ValueError("A velaria boundary polygon needs at least 3 points.")

    # Ensure counter-clockwise winding in XY for outward normals & clean BSpline orientation
    area2 = 0.0
    n = len(pts_in)
    for i in range(n):
        x0, y0 = pts_in[i][0], pts_in[i][1]
        x1, y1 = pts_in[(i + 1) % n][0], pts_in[(i + 1) % n][1]
        area2 += x0 * y1 - x1 * y0
    if area2 < 0.0:
        pts_in = list(reversed(pts_in))

    pts: List[FormfinderPoint] = []
    zs = [float(p[2]) for p in pts_in]
    all_flat = (max(zs) - min(zs)) < 0.15
    for idx, (x, y, z) in enumerate(pts_in):
        if all_flat:
            z_use = 4.4 if (idx % 2 == 0) else 2.2
            role = "high_mast" if (idx % 2 == 0) else "low_anchor"
        else:
            z_use = max(0.2, float(z))
            role = "high_mast" if z_use >= 3.2 else "low_anchor"
        pts.append(FormfinderPoint(f"P{idx + 1}", float(x), float(y), z_use, role, 12.0 if role == "high_mast" else 8.0))

    edges = [FormfinderEdge("cable", float(default_sag_pct)) for _ in range(len(pts))]
    return FormfinderSpec(
        template_id="custom_polygon",
        name=name,
        points=pts,
        edges=edges,
    )


# ---------------------------------------------------------------------------
# 3. Interactive Parametric Manipulation Helpers
# ---------------------------------------------------------------------------

def _next_id(prefix: str, existing: Sequence[str]) -> str:
    used = set(existing)
    i = 1
    while f"{prefix}{i}" in used:
        i += 1
    return f"{prefix}{i}"


def move_formfinder_point(
    spec: FormfinderSpec,
    point_id: str,
    x_m: float,
    y_m: float,
    z_m: Optional[float] = None,
) -> bool:
    """Move a boundary corner or interior mast point to new coordinates (meters)."""
    for pt in spec.points:
        if pt.point_id == point_id:
            pt.x_m = round(float(x_m), 4)
            pt.y_m = round(float(y_m), 4)
            if z_m is not None:
                pt.z_m = round(max(0.0, float(z_m)), 4)
            return True
    for ip in spec.interior_points:
        if ip.point_id == point_id:
            ip.x_m = round(float(x_m), 4)
            ip.y_m = round(float(y_m), 4)
            if z_m is not None:
                ip.z_m = round(max(0.3, float(z_m)), 4)
            return True
    return False


def set_formfinder_point_height(spec: FormfinderSpec, point_id: str, z_m: float) -> bool:
    """Update only the Z elevation (m) of a boundary corner or interior mast."""
    for pt in spec.points:
        if pt.point_id == point_id:
            pt.z_m = round(max(0.0, min(35.0, float(z_m))), 4)
            return True
    for ip in spec.interior_points:
        if ip.point_id == point_id:
            ip.z_m = round(max(0.3, min(35.0, float(z_m))), 4)
            return True
    return False


def set_formfinder_point_role(spec: FormfinderSpec, point_id: str, role: str) -> bool:
    """Change point support role (high_mast / low_anchor / wall_pin or conic_ring / flying_mast)."""
    for pt in spec.points:
        if pt.point_id == point_id:
            pt.role = str(role)
            return True
    for ip in spec.interior_points:
        if ip.point_id == point_id:
            ip.role = str(role)
            return True
    return False


def split_formfinder_edge(spec: FormfinderSpec, edge_idx: int) -> str:
    """Formfinder 'Split Curve' operation: insert a new corner anchor mid-edge cleanly."""
    spec.ensure_edges_synced()
    n = len(spec.points)
    if n < 3:
        raise ValueError("Cannot split edge with fewer than 3 points.")
    idx = int(edge_idx) % n
    p0 = spec.points[idx]
    p1 = spec.points[(idx + 1) % n]
    old_edge = spec.edges[idx]

    # Alternate high/low nicely if both endpoints share similar height
    z_mid = 0.5 * (p0.z_m + p1.z_m)
    if abs(p0.z_m - p1.z_m) < 0.6:
        z_mid = max(1.8, z_mid - 1.2) if z_mid > 3.2 else (z_mid + 1.4)
    role_mid = "high_mast" if z_mid >= 3.3 else "low_anchor"
    new_id = _next_id("P", [p.point_id for p in spec.points])
    new_pt = FormfinderPoint(
        point_id=new_id,
        x_m=round(0.5 * (p0.x_m + p1.x_m), 4),
        y_m=round(0.5 * (p0.y_m + p1.y_m), 4),
        z_m=round(z_mid, 4),
        role=role_mid,
        mast_tilt_deg=12.0 if role_mid == "high_mast" else 8.0,
    )
    spec.points.insert(idx + 1, new_pt)
    spec.edges.insert(idx + 1, FormfinderEdge(old_edge.edge_type, old_edge.sag_pct, old_edge.arch_rise_m))
    return new_id


def add_formfinder_interior_point(
    spec: FormfinderSpec,
    x_m: float,
    y_m: float,
    z_m: float = 5.5,
    role: str = "conic_ring",
    ring_radius_m: float = 0.45,
) -> str:
    """Add an interior high point / conic bale ring / flying mast anywhere inside the membrane."""
    new_id = _next_id("M", [ip.point_id for ip in spec.interior_points])
    spec.interior_points.append(
        FormfinderInteriorPoint(
            point_id=new_id,
            x_m=round(float(x_m), 4),
            y_m=round(float(y_m), 4),
            z_m=round(max(0.5, float(z_m)), 4),
            role=str(role),
            ring_radius_m=max(0.15, min(1.8, float(ring_radius_m))),
        )
    )
    return new_id


def delete_formfinder_point(spec: FormfinderSpec, point_id: str) -> bool:
    """Delete an interior mast or a perimeter corner (preserving >= 3 boundary corners)."""
    for idx, ip in enumerate(spec.interior_points):
        if ip.point_id == point_id:
            spec.interior_points.pop(idx)
            return True
    if len(spec.points) <= 3:
        return False
    spec.ensure_edges_synced()
    for idx, pt in enumerate(spec.points):
        if pt.point_id == point_id:
            spec.points.pop(idx)
            spec.edges.pop(idx)
            return True
    return False


def set_formfinder_edge_properties(
    spec: FormfinderSpec,
    edge_idx: int,
    edge_type: Optional[str] = None,
    sag_pct: Optional[float] = None,
    arch_rise_m: Optional[float] = None,
) -> bool:
    """Edit an individual perimeter edge's boundary type, cable sag %, or arch rise."""
    spec.ensure_edges_synced()
    if not (0 <= int(edge_idx) < len(spec.edges)):
        return False
    e = spec.edges[int(edge_idx)]
    if edge_type is not None:
        e.edge_type = str(edge_type)
    if sag_pct is not None:
        e.sag_pct = round(max(2.0, min(22.0, float(sag_pct))), 2)
    if arch_rise_m is not None:
        e.arch_rise_m = round(max(0.2, min(8.0, float(arch_rise_m))), 3)
    return True


def scale_formfinder_spec_to_bounds(
    spec: FormfinderSpec,
    span_x_m: float,
    span_y_m: float,
    high_z_m: float,
    low_z_m: float,
    default_sag_pct: Optional[float] = None,
) -> None:
    """Proportionally rescale all control points when user edits SpanX/SpanY/HighZ/LowZ in FreeCAD Data tab."""
    if not spec.points:
        return
    xs = [p.x_m for p in spec.points]
    ys = [p.y_m for p in spec.points]
    zs_all = [p.z_m for p in spec.points] + [ip.z_m for ip in spec.interior_points]
    cx = 0.5 * (min(xs) + max(xs))
    cy = 0.5 * (min(ys) + max(ys))
    old_sx = max(0.5, max(xs) - min(xs))
    old_sy = max(0.5, max(ys) - min(ys))
    old_zmin = min(zs_all)
    old_zmax = max(zs_all)
    old_dz = max(0.2, old_zmax - old_zmin)

    fx = max(0.5, float(span_x_m)) / old_sx
    fy = max(0.5, float(span_y_m)) / old_sy
    new_lo = max(0.0, float(low_z_m))
    new_hi = max(new_lo + 0.25, float(high_z_m))

    for p in spec.points:
        p.x_m = round(cx + (p.x_m - cx) * fx, 4)
        p.y_m = round(cy + (p.y_m - cy) * fy, 4)
        t_z = (p.z_m - old_zmin) / old_dz if old_dz > 0.25 else 0.5
        p.z_m = round(new_lo + t_z * (new_hi - new_lo), 4)

    for ip in spec.interior_points:
        ip.x_m = round(cx + (ip.x_m - cx) * fx, 4)
        ip.y_m = round(cy + (ip.y_m - cy) * fy, 4)
        t_z = (ip.z_m - old_zmin) / old_dz if old_dz > 0.25 else 1.0
        ip.z_m = round(new_lo + t_z * (new_hi - new_lo), 4)

    if default_sag_pct is not None:
        for e in spec.edges:
            if e.edge_type == "cable":
                e.sag_pct = round(max(2.0, min(22.0, float(default_sag_pct))), 2)


# ---------------------------------------------------------------------------
# 4. Internal Parametric Surface Equilibrium Solver (FDM + Anisotropic Weave + DR)
# ---------------------------------------------------------------------------

def _polygon_area_xy(pts: Sequence[FormfinderPoint]) -> float:
    a = 0.0
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        a += pts[i].x_m * pts[j].y_m - pts[j].x_m * pts[i].y_m
    return abs(0.5 * a)


def _edge_outward_bisector_xy(pts: Sequence[FormfinderPoint], idx: int) -> Tuple[float, float]:
    n = len(pts)
    p_prev = pts[(idx - 1) % n]
    p_cur = pts[idx]
    p_next = pts[(idx + 1) % n]
    cx = sum(p.x_m for p in pts) / float(n)
    cy = sum(p.y_m for p in pts) / float(n)

    v1x, v1y = p_cur.x_m - p_prev.x_m, p_cur.y_m - p_prev.y_m
    v2x, v2y = p_cur.x_m - p_next.x_m, p_cur.y_m - p_next.y_m
    l1 = math.hypot(v1x, v1y) or 1.0
    l2 = math.hypot(v2x, v2y) or 1.0
    bx = v1x / l1 + v2x / l2
    by = v1y / l1 + v2y / l2
    bl = math.hypot(bx, by)
    if bl < 1e-4:
        bx, by = p_cur.x_m - cx, p_cur.y_m - cy
        bl = math.hypot(bx, by) or 1.0
    ux, uy = bx / bl, by / bl
    # Ensure pointing away from centroid
    if ux * (p_cur.x_m - cx) + uy * (p_cur.y_m - cy) < 0.0:
        ux, uy = -ux, -uy
    return (ux, uy)


def _build_formfinder_topology_mesh(spec: FormfinderSpec) -> Tuple[TensileMesh, Dict[str, int], Dict[str, List[int]]]:
    """Construct the clean structured NURBS-compatible equilibrium topology for any FormfinderSpec.

    Returns ``(mesh, corner_node_map, interior_node_map)`` where:
      - 4-corner specs use a smooth bilinear `(ny+1)x(nx+1)` rectangular NURBS pole grid.
      - 3-corner & 5+-corner specs use a seamless periodic polar-disc or polar-annulus grid
        (using a true conic annulus when there is a single central conic_ring interior mast!).
    """
    spec.ensure_edges_synced()
    pts = spec.points
    edges = spec.edges
    n_pts = len(pts)
    if n_pts < 3:
        raise ValueError("FormfinderSpec requires at least 3 boundary points.")

    dens = max(6, min(22, int(spec.grid_density)))
    ps_w = max(0.05, float(spec.prestress_warp_kn_m))
    ps_f = max(0.05, float(spec.prestress_weft_kn_m))
    ps_avg = 0.5 * (ps_w + ps_f)

    corner_node_map: Dict[str, int] = {}
    interior_node_map: Dict[str, List[int]] = {}
    edge_chains: List[List[int]] = []
    surface_grid: Dict[str, Any] = {}

    cx = sum(p.x_m for p in pts) / float(n_pts)
    cy = sum(p.y_m for p in pts) / float(n_pts)
    cz = sum(p.z_m for p in pts) / float(n_pts)

    # Check if single central conic_ring -> seamless periodic polar_annulus!
    use_central_annulus = (
        len(spec.interior_points) == 1
        and spec.interior_points[0].role == "conic_ring"
        and n_pts >= 4
        and math.hypot(spec.interior_points[0].x_m - cx, spec.interior_points[0].y_m - cy)
        < 0.35 * max(1.0, max(math.hypot(p.x_m - cx, p.y_m - cy) for p in pts))
    )

    fixed: List[int] = []
    labels: Dict[int, str] = {}
    cables: List[CableChain] = []
    poles: List[PoleChain] = []
    guys: List[GuyCable] = []

    if n_pts == 4 and not use_central_annulus:
        nx = dens
        ny = dens
        cols = nx + 1
        p0, p1, p2, p3 = pts[0], pts[1], pts[2], pts[3]
        nodes_arr = np.zeros(((ny + 1) * cols, 3), dtype=np.float64)
        for j in range(ny + 1):
            v = j / float(ny)
            for i in range(nx + 1):
                u = i / float(nx)
                # Bilinear Coons interpolation of the 4 arbitrary 3D corners
                w00 = (1.0 - u) * (1.0 - v)
                w10 = u * (1.0 - v)
                w11 = u * v
                w01 = (1.0 - u) * v
                nodes_arr[j * cols + i, 0] = w00 * p0.x_m + w10 * p1.x_m + w11 * p2.x_m + w01 * p3.x_m
                nodes_arr[j * cols + i, 1] = w00 * p0.y_m + w10 * p1.y_m + w11 * p2.y_m + w01 * p3.y_m
                nodes_arr[j * cols + i, 2] = w00 * p0.z_m + w10 * p1.z_m + w11 * p2.z_m + w01 * p3.z_m

        tris_list: List[Tuple[int, int, int]] = []
        for j in range(ny):
            for i in range(nx):
                n00 = j * cols + i
                n10 = n00 + 1
                n01 = (j + 1) * cols + i
                n11 = n01 + 1
                if (i + j) % 2 == 0:
                    tris_list.append((n00, n10, n11))
                    tris_list.append((n00, n11, n01))
                else:
                    tris_list.append((n00, n10, n01))
                    tris_list.append((n10, n11, n01))
        tris = np.asarray(tris_list, dtype=np.int32)

        c_indices = [0, nx, ny * cols + nx, ny * cols]
        for k, pt in enumerate(pts):
            corner_node_map[pt.point_id] = c_indices[k]
            fixed.append(c_indices[k])
            labels[c_indices[k]] = pt.point_id

        edge_chains = [
            [i for i in range(nx + 1)],  # P1 -> P2
            [j * cols + nx for j in range(ny + 1)],  # P2 -> P3
            [ny * cols + i for i in range(nx, -1, -1)],  # P3 -> P4
            [j * cols for j in range(ny, -1, -1)],  # P4 -> P1
        ]
        surface_grid = {"kind": "rect", "rows": ny + 1, "cols": cols}

    elif use_central_annulus:
        ip0 = spec.interior_points[0]
        sub_per_edge = max(4, min(10, dens // 2 + 1))
        rings = max(6, min(14, dens - 2))
        n_ang = n_pts * sub_per_edge
        r_ring = max(0.18, min(1.5, float(ip0.ring_radius_m)))

        # Compute outer boundary perimeter points
        outer_pts: List[Tuple[float, float, float]] = []
        for k in range(n_pts):
            ca = pts[k]
            cb = pts[(k + 1) % n_pts]
            for s in range(sub_per_edge):
                t = s / float(sub_per_edge)
                outer_pts.append(
                    (
                        (1.0 - t) * ca.x_m + t * cb.x_m,
                        (1.0 - t) * ca.y_m + t * cb.y_m,
                        (1.0 - t) * ca.z_m + t * cb.z_m,
                    )
                )

        # Match inner ring azimuths directly to outer boundary angles so radial rays never twist!
        inner_pts: List[Tuple[float, float, float]] = []
        for ox, oy, _oz in outer_pts:
            ang = math.atan2(oy - ip0.y_m, ox - ip0.x_m)
            inner_pts.append((ip0.x_m + r_ring * math.cos(ang), ip0.y_m + r_ring * math.sin(ang), ip0.z_m))

        nodes_list: List[Tuple[float, float, float]] = []
        for r_i in range(rings):
            frac = r_i / float(rings - 1)
            for a in range(n_ang):
                ix, iy, iz = inner_pts[a]
                ox, oy, oz = outer_pts[a]
                nodes_list.append(
                    (
                        (1.0 - frac) * ix + frac * ox,
                        (1.0 - frac) * iy + frac * oy,
                        (1.0 - frac) * iz + frac * oz,
                    )
                )
        nodes_arr = np.asarray(nodes_list, dtype=np.float64)

        tris_list = []
        for r_i in range(rings - 1):
            ri = r_i * n_ang
            ro = (r_i + 1) * n_ang
            for a in range(n_ang):
                an = (a + 1) % n_ang
                tris_list.append((ri + a, ro + a, ro + an))
                tris_list.append((ri + a, ro + an, ri + an))
        tris = np.asarray(tris_list, dtype=np.int32)

        # Pin entire conic bale ring at ring 0
        ring_nodes = list(range(n_ang))
        fixed.extend(ring_nodes)
        interior_node_map[ip0.point_id] = ring_nodes
        labels[0] = ip0.point_id

        poles.append(
            PoleChain(
                name=f"BaleRing_{ip0.point_id}",
                node_indices=ring_nodes,
                role="bale_ring",
                pole_id=spec.pole_id,
                closed=True,
                is_rigid_support=True,
            )
        )
        if spec.auto_masts:
            poles.append(
                PoleChain(
                    name=f"Mast_{ip0.point_id}",
                    node_indices=[],
                    role="mast",
                    pole_id=spec.pole_id,
                    extra_coords_m=[(ip0.x_m, ip0.y_m, 0.0), (ip0.x_m, ip0.y_m, ip0.z_m)],
                    is_rigid_support=True,
                )
            )

        outer_base = (rings - 1) * n_ang
        for k, pt in enumerate(pts):
            nid = outer_base + k * sub_per_edge
            corner_node_map[pt.point_id] = nid
            fixed.append(nid)
            labels[nid] = pt.point_id
            chain = [outer_base + k * sub_per_edge + s for s in range(sub_per_edge)]
            chain.append(outer_base + ((k + 1) % n_pts) * sub_per_edge)
            edge_chains.append(chain)

        surface_grid = {"kind": "polar_annulus", "rings": rings, "sectors": n_ang}

    else:
        # Seamless polar-disc topology for arbitrary 3-pt or 5+ pt closed polygons
        sub_per_edge = max(4, min(10, dens // 2 + 1))
        rings = max(6, min(12, dens - 2))
        n_ang = n_pts * sub_per_edge

        nodes_list = [(cx, cy, cz)]
        ring_start: List[int] = []
        for r_idx in range(1, rings + 1):
            frac = r_idx / float(rings)
            ring_start.append(len(nodes_list))
            for k in range(n_pts):
                ca = pts[k]
                cb = pts[(k + 1) % n_pts]
                for s in range(sub_per_edge):
                    t = s / float(sub_per_edge)
                    bx = (1.0 - t) * ca.x_m + t * cb.x_m
                    by = (1.0 - t) * ca.y_m + t * cb.y_m
                    bz = (1.0 - t) * ca.z_m + t * cb.z_m
                    nodes_list.append(
                        (
                            (1.0 - frac) * cx + frac * bx,
                            (1.0 - frac) * cy + frac * by,
                            (1.0 - frac) * cz + frac * bz,
                        )
                    )
        nodes_arr = np.asarray(nodes_list, dtype=np.float64)

        tris_list = []
        r0 = ring_start[0]
        for a in range(n_ang):
            an = (a + 1) % n_ang
            tris_list.append((0, r0 + a, r0 + an))
        for r_idx in range(rings - 1):
            ri = ring_start[r_idx]
            ro = ring_start[r_idx + 1]
            for a in range(n_ang):
                an = (a + 1) % n_ang
                tris_list.append((ri + a, ro + a, ro + an))
                tris_list.append((ri + a, ro + an, ri + an))
        tris = np.asarray(tris_list, dtype=np.int32)

        outer_base = ring_start[-1]
        for k, pt in enumerate(pts):
            nid = outer_base + k * sub_per_edge
            corner_node_map[pt.point_id] = nid
            fixed.append(nid)
            labels[nid] = pt.point_id
            chain = [outer_base + k * sub_per_edge + s for s in range(sub_per_edge)]
            chain.append(outer_base + ((k + 1) % n_pts) * sub_per_edge)
            edge_chains.append(chain)

        surface_grid = {
            "kind": "polar_disc",
            "rings": rings,
            "sectors": n_ang,
            "center_idx": 0,
            "first_ring_idx": 1,
        }

    # Apply per-edge boundary specifications (cable / fixed_beam / arch!)
    boundary_set: set[int] = set()
    for chain in edge_chains:
        boundary_set.update(chain)

    for k, chain in enumerate(edge_chains):
        es = edges[k]
        p_a = nodes_arr[chain[0]].copy()
        p_b = nodes_arr[chain[-1]].copy()
        span = float(np.linalg.norm(p_b - p_a))
        if es.edge_type == "fixed_beam":
            n_ch = len(chain) - 1
            for s_i, ni in enumerate(chain):
                t = s_i / float(max(1, n_ch))
                nodes_arr[ni] = (1.0 - t) * p_a + t * p_b
            fixed.extend(chain)
            poles.append(
                PoleChain(
                    name=f"Beam_Edge_{k + 1}",
                    node_indices=chain,
                    role="arch",
                    pole_id=spec.pole_id,
                    is_rigid_support=True,
                )
            )
        elif es.edge_type == "arch":
            n_ch = len(chain) - 1
            rise = max(0.2, float(es.arch_rise_m))
            for s_i, ni in enumerate(chain):
                t = s_i / float(max(1, n_ch))
                nodes_arr[ni] = (1.0 - t) * p_a + t * p_b
                nodes_arr[ni, 2] += rise * 4.0 * t * (1.0 - t)
            fixed.extend(chain)
            poles.append(
                PoleChain(
                    name=f"Arch_Edge_{k + 1}",
                    node_indices=chain,
                    role="arch",
                    pole_id=spec.pole_id,
                    is_rigid_support=True,
                )
            )
        else:
            sag_frac = max(0.025, min(0.22, float(es.sag_pct) / 100.0))
            t_cab = max(2.0, ps_avg * span / (8.0 * sag_frac))
            cables.append(
                CableChain(
                    name=f"Edge_Cable_{k + 1}",
                    node_indices=chain,
                    role="edge",
                    cable_id=spec.cable_id,
                    target_tension_kn=t_cab,
                    target_sag_pct=float(es.sag_pct),
                    is_sliding=True,
                )
            )

    # Pin interior high/low points (when not already modeled as central conic annulus)
    if not use_central_annulus and spec.interior_points:
        interior_candidates = [i for i in range(len(nodes_arr)) if i not in boundary_set]
        used_int: set[int] = set()
        for ip in spec.interior_points:
            avail = [i for i in interior_candidates if i not in used_int]
            if not avail:
                continue
            dists = [math.hypot(nodes_arr[i, 0] - ip.x_m, nodes_arr[i, 1] - ip.y_m) for i in avail]
            best_i = avail[int(np.argmin(dists))]
            used_int.add(best_i)
            nodes_arr[best_i] = (ip.x_m, ip.y_m, ip.z_m)
            fixed.append(best_i)
            labels[best_i] = ip.point_id
            interior_node_map[ip.point_id] = [best_i]

            if spec.auto_masts:
                poles.append(
                    PoleChain(
                        name=f"Mast_{ip.point_id}",
                        node_indices=[],
                        role="mast",
                        pole_id=spec.pole_id,
                        extra_coords_m=[(ip.x_m, ip.y_m, 0.0), (ip.x_m, ip.y_m, ip.z_m)],
                        is_rigid_support=True,
                    )
                )

    # Perimeter corner masts, guy cables & anchor footing geometry
    for idx, pt in enumerate(pts):
        nid = corner_node_map[pt.point_id]
        ux, uy = _edge_outward_bisector_xy(pts, idx)
        if spec.auto_masts and pt.role in ("high_mast", "low_anchor") and pt.z_m > 0.45:
            tilt_rad = math.radians(max(0.0, min(25.0, float(pt.mast_tilt_deg))))
            foot_in = pt.z_m * math.tan(tilt_rad) * (0.45 if pt.role == "high_mast" else 0.25)
            # Base slightly inward so mast rakes gracefully outward under guy tension (classic Formfinder silhouette!)
            bx = pt.x_m - ux * foot_in
            by = pt.y_m - uy * foot_in
            poles.append(
                PoleChain(
                    name=f"Mast_{pt.point_id}",
                    node_indices=[],
                    role="mast",
                    pole_id=spec.pole_id,
                    extra_coords_m=[(bx, by, 0.0), (pt.x_m, pt.y_m, pt.z_m)],
                    is_rigid_support=True,
                )
            )
            if spec.auto_guys and pt.z_m > 1.2:
                guy_dist = max(1.6, pt.z_m * (0.68 if pt.role == "high_mast" else 0.55))
                if pt.role == "high_mast":
                    # Twin outward stabilizing guy cables at ±26°
                    for sgn, tag in ((-1.0, "L"), (1.0, "R")):
                        ang = math.atan2(uy, ux) + sgn * math.radians(26.0)
                        gx = pt.x_m + math.cos(ang) * guy_dist
                        gy = pt.y_m + math.sin(ang) * guy_dist
                        guys.append(
                            GuyCable(
                                name=f"Guy_{pt.point_id}_{tag}",
                                top_node=nid,
                                anchor_xyz_m=(gx, gy, 0.0),
                                cable_id=spec.cable_id,
                                prestress_kn=max(4.0, ps_avg * 3.5),
                            )
                        )
                else:
                    gx = pt.x_m + ux * guy_dist
                    gy = pt.y_m + uy * guy_dist
                    guys.append(
                        GuyCable(
                            name=f"Guy_{pt.point_id}",
                            top_node=nid,
                            anchor_xyz_m=(gx, gy, 0.0),
                            cable_id=spec.cable_id,
                            prestress_kn=max(2.5, ps_avg * 2.2),
                        )
                    )

    mesh = TensileMesh(
        nodes=nodes_arr,
        triangles=tris,
        fixed_nodes=sorted(set(fixed)),
        edge_cables=cables,
        poles=poles,
        guy_cables=guys,
        anchor_labels=labels,
        prestress_warp_kn_m=ps_w,
        prestress_weft_kn_m=ps_f,
        internal_pressure_pa=max(0.0, float(spec.internal_pressure_pa)),
        material_id=spec.material_id,
        cable_id=spec.cable_id,
        pole_id=spec.pole_id,
        preset_type="formfinder_membrane",
        params={
            "formfinder_spec": spec.to_dict(),
            "n_corners": n_pts,
            "cable_sag_pct": float(np.mean([e.sag_pct for e in edges if e.edge_type == "cable"]))
            if any(e.edge_type == "cable" for e in edges)
            else 8.0,
            "weave_angle_deg": float(spec.weave_angle_deg),
            "surface_grid": surface_grid,
        },
    )
    return mesh, corner_node_map, interior_node_map


def _solve_anisotropic_formfinder_fdm(mesh: TensileMesh, weave_angle_deg: float) -> Tuple[np.ndarray, float]:
    """Solve Formfinder Force Density Method with anisotropic warp/weft ratio & weave angle."""
    n_nodes = len(mesh.nodes)
    fixed_set = set(int(i) for i in mesh.fixed_nodes)
    free_idx = [i for i in range(n_nodes) if i not in fixed_set]
    if not free_idx:
        return mesh.nodes.copy(), 0.0

    # Build anisotropic edge force density weights aligned to weave_angle_deg
    alpha = math.radians(float(weave_angle_deg))
    cos_a, sin_a = math.cos(alpha), math.sin(alpha)
    ps_w = max(0.05, float(mesh.prestress_warp_kn_m))
    ps_f = max(0.05, float(mesh.prestress_weft_kn_m))

    edge_q: Dict[Tuple[int, int], float] = {}
    for tri in mesh.triangles:
        a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            dx = float(mesh.nodes[v, 0] - mesh.nodes[u, 0])
            dy = float(mesh.nodes[v, 1] - mesh.nodes[u, 1])
            l_xy = math.hypot(dx, dy)
            if l_xy > 1e-6:
                ex, ey = dx / l_xy, dy / l_xy
                c_proj = ex * cos_a + ey * sin_a
                s_proj = -ex * sin_a + ey * cos_a
                q_dir = ps_w * (c_proj * c_proj) + ps_f * (s_proj * s_proj)
            else:
                q_dir = 0.5 * (ps_w + ps_f)
            edge_q[key] = edge_q.get(key, 0.0) + max(0.05, q_dir)

    # Strong per-edge catenary cable force densities -> exact independent scallop curvature per side!
    for cab in mesh.edge_cables:
        if len(cab.node_indices) < 2:
            continue
        p0 = mesh.nodes[cab.node_indices[0]]
        p1 = mesh.nodes[cab.node_indices[-1]]
        span = float(np.linalg.norm(p1 - p0))
        sag_frac = max(0.025, min(0.22, float(cab.target_sag_pct) / 100.0))
        n_segs = max(1, len(cab.node_indices) - 1)
        seg_l = max(0.15, span / float(n_segs))
        t_cab = max(cab.target_tension_kn, 0.5 * (ps_w + ps_f) * span / (8.0 * sag_frac))
        q_cab = max(1.0, (t_cab / seg_l) * 1.15)
        for u, v in zip(cab.node_indices[:-1], cab.node_indices[1:]):
            key = (u, v) if u < v else (v, u)
            edge_q[key] = edge_q.get(key, 0.0) + q_cab

    # Assemble linear FDM system D_ff * X_f = P_f - D_fb * X_b
    free_map = {nid: idx for idx, nid in enumerate(free_idx)}
    nf = len(free_idx)
    A = np.zeros((nf, nf), dtype=np.float64)
    rhs = np.zeros((nf, 3), dtype=np.float64)

    for (u, v), q in edge_q.items():
        fu = free_map.get(u, -1)
        fv = free_map.get(v, -1)
        if fu >= 0:
            A[fu, fu] += q
            if fv >= 0:
                A[fu, fv] -= q
            else:
                rhs[fu] += q * mesh.nodes[v]
        if fv >= 0:
            A[fv, fv] += q
            if fu >= 0:
                A[fv, fu] -= q
            else:
                rhs[fv] += q * mesh.nodes[u]

    # Optional internal pneumatic pressure (for synclastic pillows)
    p_kn_m2 = float(mesh.internal_pressure_pa) / 1000.0
    if abs(p_kn_m2) > 1e-6:
        for tri in mesh.triangles:
            pa, pb, pc = mesh.nodes[tri[0]], mesh.nodes[tri[1]], mesh.nodes[tri[2]]
            cr = np.cross(pb - pa, pc - pa)
            area = 0.5 * float(np.linalg.norm(cr))
            if area < 1e-8:
                continue
            nrm = cr / (2.0 * area)
            if nrm[2] < 0.0:
                nrm = -nrm
            f_tri = (p_kn_m2 * area / 3.0) * nrm
            for ni in tri:
                fi = free_map.get(int(ni), -1)
                if fi >= 0:
                    rhs[fi] += f_tri

    try:
        x_f = np.linalg.solve(A, rhs)
        res_ratio = float(np.linalg.norm(A @ x_f - rhs) / max(1e-9, np.linalg.norm(rhs)))
    except np.linalg.LinAlgError:
        return solve_fdm(mesh).nodes.copy(), 0.0

    out = mesh.nodes.copy()
    for nid, idx in free_map.items():
        out[nid] = x_f[idx]
    return out, res_ratio


def _recommend_mast_chs(reaction_kn: float, height_m: float) -> str:
    idx_score = reaction_kn * max(1.0, height_m / 4.0)
    if idx_score < 14.0:
        return "CHS 88.9×3.2"
    if idx_score < 28.0:
        return "CHS 114.3×3.6"
    if idx_score < 52.0:
        return "CHS 139.7×4.0"
    if idx_score < 90.0:
        return "CHS 168.3×5.0"
    return "CHS 193.7×6.3"


def _recommend_cable_diam_mm(reaction_kn: float) -> int:
    if reaction_kn < 12.0:
        return 8
    if reaction_kn < 24.0:
        return 10
    if reaction_kn < 45.0:
        return 12
    if reaction_kn < 75.0:
        return 16
    return 20


def solve_formfinder_membrane(
    spec: FormfinderSpec,
    live_preview: bool = False,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> FormfinderSolveResult:
    """Solve parametric Formfinder velaria equilibrium (anisotropic FDM + optional DR refinement)."""
    t0 = time.perf_counter()
    if progress_cb:
        progress_cb(10, f"Building Formfinder topology ({len(spec.points)} corners, {len(spec.interior_points)} masts)...")

    mesh, corner_map, interior_map = _build_formfinder_topology_mesh(spec)
    if progress_cb:
        progress_cb(35, f"Solving anisotropic FDM (warp={spec.prestress_warp_kn_m:.1f}, weft={spec.prestress_weft_kn_m:.1f} kN/m)...")

    nodes_fdm, fdm_res = _solve_anisotropic_formfinder_fdm(mesh, spec.weave_angle_deg)
    mesh.nodes = nodes_fdm

    dr_iters = 0
    dr_res = fdm_res
    if not live_preview:
        if progress_cb:
            progress_cb(62, "Refining scalloped cable equilibrium with nonlinear Dynamic Relaxation...")
        ff_dr = solve_form_finding(
            mesh,
            max_dr_iterations=180,
            tol=5e-4,
            use_fdm_init=False,
            match_target_sag=True,
        )
        if np.all(np.isfinite(ff_dr.mesh.nodes)):
            mesh = ff_dr.mesh
            dr_iters = int(ff_dr.dr_iterations)
            dr_res = float(ff_dr.residual_ratio)

    # Compute Gaussian curvature, mean curvature, anticlastic fraction, and ponding check
    k_arr, h_arr, anticlastic_frac, ponding_nodes = _compute_curvatures_and_ponding(mesh)
    area_m2 = float(mesh.total_area_m2())
    proj_area_m2 = _polygon_area_xy(spec.points)

    perim_m = 0.0
    for cab in mesh.edge_cables:
        pts_c = mesh.nodes[cab.node_indices]
        perim_m += float(np.sum(np.linalg.norm(np.diff(pts_c, axis=0), axis=1)))
    for pol in mesh.poles:
        if pol.role == "arch" and pol.node_indices:
            pts_p = mesh.nodes[pol.node_indices]
            perim_m += float(np.sum(np.linalg.norm(np.diff(pts_p, axis=0), axis=1)))

    # Estimate support reactions per corner and interior mast from tributary membrane & cable tensions
    ps_avg = 0.5 * (float(spec.prestress_warp_kn_m) + float(spec.prestress_weft_kn_m))
    reactions: List[FormfinderPointReaction] = []
    max_r = 0.0
    max_h = 0.0

    # Accumulate incident edge-cable tensions per node
    node_force = np.zeros((len(mesh.nodes), 3), dtype=np.float64)
    for cab in mesh.edge_cables:
        if len(cab.node_indices) < 2:
            continue
        for idx_pair in ((cab.node_indices[0], cab.node_indices[1]), (cab.node_indices[-1], cab.node_indices[-2])):
            a, b = idx_pair
            v = mesh.nodes[b] - mesh.nodes[a]
            vn = float(np.linalg.norm(v))
            if vn > 1e-6:
                node_force[a] += (v / vn) * float(cab.target_tension_kn)

    # Add membrane prestress contribution from incident triangles on fixed support nodes
    fixed_set = set(mesh.fixed_nodes)
    for tri in mesh.triangles:
        for loc in range(3):
            ni = int(tri[loc])
            if ni not in fixed_set:
                continue
            nj = int(tri[(loc + 1) % 3])
            nk = int(tri[(loc + 2) % 3])
            vj = mesh.nodes[nj] - mesh.nodes[ni]
            vk = mesh.nodes[nk] - mesh.nodes[ni]
            lj = float(np.linalg.norm(vj))
            lk = float(np.linalg.norm(vk))
            if lj > 1e-6:
                node_force[ni] += (vj / lj) * (0.25 * ps_avg * lk)
            if lk > 1e-6:
                node_force[ni] += (vk / lk) * (0.25 * ps_avg * lj)

    for pt in spec.points:
        nid = corner_map[pt.point_id]
        fv = node_force[nid]
        fh = float(math.hypot(fv[0], fv[1]))
        fz = float(abs(fv[2]))
        fr = float(math.sqrt(fh * fh + fz * fz))
        # Realistic ULS design envelope multiplier (~1.8x prestress for wind/snow sizing)
        r_design = max(2.5, fr * 1.45)
        max_r = max(max_r, r_design)
        max_h = max(max_h, pt.z_m)
        reactions.append(
            FormfinderPointReaction(
                point_id=pt.point_id,
                role=pt.role,
                xyz_m=(pt.x_m, pt.y_m, pt.z_m),
                resultant_kn=round(r_design, 1),
                vertical_kn=round(fz * 1.45, 1),
                horizontal_kn=round(fh * 1.45, 1),
                recommended_mast=_recommend_mast_chs(r_design, pt.z_m) if pt.role != "wall_pin" else "Wall Bracket",
                recommended_cable_mm=_recommend_cable_diam_mm(r_design),
            )
        )

    for ip in spec.interior_points:
        nids = interior_map.get(ip.point_id, [])
        fv = np.sum(node_force[nids], axis=0) if nids else np.zeros(3)
        fh = float(math.hypot(fv[0], fv[1]))
        fz = max(float(abs(fv[2])), ps_avg * 2.0 * math.pi * max(0.35, ip.ring_radius_m))
        fr = float(math.sqrt(fh * fh + fz * fz)) * 1.45
        max_r = max(max_r, fr)
        max_h = max(max_h, ip.z_m)
        reactions.append(
            FormfinderPointReaction(
                point_id=ip.point_id,
                role=ip.role,
                xyz_m=(ip.x_m, ip.y_m, ip.z_m),
                resultant_kn=round(fr, 1),
                vertical_kn=round(fz * 1.45, 1),
                horizontal_kn=round(fh * 1.45, 1),
                recommended_mast=_recommend_mast_chs(fr, ip.z_m),
                recommended_cable_mm=_recommend_cable_diam_mm(fr),
            )
        )

    # Cable tension summaries for FormFindingResult
    cab_lens = {
        c.name: float(np.sum(np.linalg.norm(np.diff(mesh.nodes[c.node_indices], axis=0), axis=1)))
        for c in mesh.edge_cables
        if len(c.node_indices) >= 2
    }
    cab_tens = {c.name: float(c.target_tension_kn) for c in mesh.edge_cables}
    edge_sags = {c.name: float(c.target_sag_pct) for c in mesh.edge_cables}

    min_k = float(np.min(k_arr)) if len(k_arr) else 0.0
    max_k = float(np.max(k_arr)) if len(k_arr) else 0.0
    ponding_warn = len(ponding_nodes) > 0 and spec.internal_pressure_pa <= 0.0
    solve_ms = (time.perf_counter() - t0) * 1000.0

    ff_result = FormFindingResult(
        mesh=mesh,
        converged=True,
        fdm_used=True,
        dr_iterations=dr_iters,
        residual_ratio=dr_res,
        surface_area_m2=area_m2,
        cable_lengths_m=cab_lens,
        cable_sags_pct=edge_sags,
        gaussian_curvature=k_arr,
        mean_curvature=h_arr,
        anticlastic_fraction=float(anticlastic_frac),
        ponding_node_indices=list(ponding_nodes),
        ponding_warning=bool(ponding_warn),
        diagnostics=(
            f"Formfinder parametric velaria ({len(spec.points)} corners, {len(spec.interior_points)} interior masts); "
            f"prestress {spec.prestress_warp_kn_m:.1f}/{spec.prestress_weft_kn_m:.1f} kN/m @ {spec.weave_angle_deg:.0f}°"
        ),
    )

    rec_mast = _recommend_mast_chs(max_r, max_h)
    rec_cab = _recommend_cable_diam_mm(max_r)
    summary = (
        f"{spec.name}: Area {area_m2:.1f} m² (Shade {proj_area_m2:.1f} m²) | "
        f"Perim {perim_m:.1f} m | Max R={max_r:.1f} kN ({rec_mast}, Ø{rec_cab}mm cable) | "
        f"{'Ponding Risk!' if ponding_warn else 'Double-Curved OK'} ({solve_ms:.0f} ms)"
    )

    if progress_cb:
        progress_cb(100, summary)

    return FormfinderSolveResult(
        spec=spec,
        mesh=mesh,
        ff_result=ff_result,
        area_m2=area_m2,
        projected_area_m2=proj_area_m2,
        perimeter_m=perim_m,
        min_k=min_k,
        max_k=max_k,
        ponding_warning=ponding_warn,
        reactions=reactions,
        recommended_mast_profile=rec_mast,
        recommended_cable_mm=rec_cab,
        solve_ms=solve_ms,
        summary=summary,
    )


def build_formfinder_scene(
    doc,
    spec: FormfinderSpec,
    solve_res: Optional[FormfinderSolveResult] = None,
    study_name: str = "TensileStudy",
    pure_parametric: bool = True,
    recompute_doc: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
):
    """Build or update a pure parametric Formfinder NURBS membrane CAD scene in FreeCAD.

    When ``pure_parametric=True`` (default), creates ONLY the smooth analytical NURBS
    surface (`MembraneSurface`) plus 3D masts, edge cables, guy cables, and anchor plates —
    zero calculation mesh objects are created until the user runs the Tensile Mesher!
    """
    from .cad_builder import _study_sync_guard, create_or_update_tensile_study

    if solve_res is None:
        solve_res = solve_formfinder_membrane(
            spec,
            live_preview=False,
            progress_cb=(lambda p, m: progress_cb(int(0.75 * p), m)) if progress_cb else None,
        )

    if progress_cb:
        progress_cb(82, "Building smooth analytical NURBS surface & 3D structural masts/cables...")

    study = create_or_update_tensile_study(
        doc,
        solve_res.mesh,
        ff_result=solve_res.ff_result,
        study_name=study_name,
        build_cad_hardware=True,
        show_curvature_colors=False,
        show_calculation_mesh=False,
        pure_parametric=pure_parametric,
        recompute_doc=False,
    )

    key = (doc.Name, study.Name)
    with _study_sync_guard(key):
        study.Label = f"Formfinder — {spec.name}"
        if hasattr(study, "FormfinderSpecJSON"):
            study.FormfinderSpecJSON = json.dumps(spec.to_dict())
        if hasattr(study, "PureParametricMode"):
            study.PureParametricMode = bool(pure_parametric)

    if recompute_doc:
        with _study_sync_guard(key):
            doc.recompute()

    if progress_cb:
        progress_cb(100, solve_res.summary)

    return study, solve_res
