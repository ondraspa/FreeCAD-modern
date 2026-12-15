# SPDX-License-Identifier: LGPL-2.1-or-later

"""Realistic semi-elastic knitted stretch-tent physics engine:

1. J-shaped 4-way / 2-way knitted fabric constitutive law (soft loop uncurling up to ~18-22%,
   then rapid 15x-25x stitch-jamming knit lock-up for wind stability).
2. Frictional unilateral mushroom-cap contact, 360-degree azimuthal "overflow" wrap-angle checks,
   field rigging rules (>= 5.0 m spacing, 3.5 m height @ 5 m edge -> 5.0 m @ 7.5 m), and coupled
   pole lean/slip prediction when center poles are too close or unbalanced.
3. Nonlinear wind-gust pole-unload ("pole drop") simulation.
4. Coupled priority-flood rainwater ponding FSI dynamic sag simulation.
5. Non-flat site terrain (sloped hillside, terraced patio, rough ground) & obstacles (trees, walls, boulders).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import heapq
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


# ---------------------------------------------------------------------------
# 1. Nonlinear J-Shaped Knitted Semi-Elastic Fabric Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class KnittedFabricModel:
    """Biaxial J-shaped stitch-locking constitutive parameters for PU/TPU-coated knitted stretch fabric."""

    fabric_id: str
    knit_type: str  # "4-way" or "2-way"
    e_soft_warp_kn_m: float  # Compliant loop-uncurling stiffness (kN/m) below lock-up
    e_soft_weft_kn_m: float
    e_lock_warp_kn_m: float  # Jammed stitch-locked yarn stiffness (kN/m) above lock-up
    e_lock_weft_kn_m: float
    lock_strain_warp: float  # Lock-up knee strain (e.g. 0.19 = 19%)
    lock_strain_weft: float  # Lock-up knee strain (e.g. 0.21 = 21%)
    knee_width: float  # Smooth J-curve transition width (strain units, e.g. 0.032)
    g_soft_kn_m: float  # Low-strain in-plane shear stiffness (kN/m)
    g_lock_kn_m: float  # High-strain locked shear stiffness (kN/m)
    nu_wf: float  # Effective biaxial Poisson coupling (lower in knits than woven PVC)
    prestress_min_kn_m: float  # Nominal taut cloth tension floor at zero strain (kN/m)
    overstretch_strain: float  # Permanent creep / coating micro-crack warning strain
    ultimate_kn_m: float  # Breaking membrane tension (kN/m)
    cap_friction_alu: float = 0.22  # Coulomb friction on smooth aluminum mushroom cap
    cap_friction_rubber: float = 0.36  # Coulomb friction on rubber dome cap


KNITTED_FABRIC_MODELS: Dict[str, KnittedFabricModel] = {
    "stretch_v3_720": KnittedFabricModel(
        fabric_id="stretch_v3_720",
        knit_type="4-way",
        e_soft_warp_kn_m=15.0,
        e_soft_weft_kn_m=13.5,
        e_lock_warp_kn_m=340.0,
        e_lock_weft_kn_m=310.0,
        lock_strain_warp=0.19,
        lock_strain_weft=0.21,
        knee_width=0.032,
        g_soft_kn_m=4.5,
        g_lock_kn_m=42.0,
        nu_wf=0.22,
        prestress_min_kn_m=0.35,
        overstretch_strain=0.25,
        ultimate_kn_m=36.0,
        cap_friction_alu=0.22,
        cap_friction_rubber=0.36,
    ),
    "stretch_m2pro_730": KnittedFabricModel(
        fabric_id="stretch_m2pro_730",
        knit_type="4-way",
        e_soft_warp_kn_m=21.0,
        e_soft_weft_kn_m=17.5,
        e_lock_warp_kn_m=440.0,
        e_lock_weft_kn_m=390.0,
        lock_strain_warp=0.17,
        lock_strain_weft=0.195,
        knee_width=0.030,
        g_soft_kn_m=6.0,
        g_lock_kn_m=54.0,
        nu_wf=0.24,
        prestress_min_kn_m=0.45,
        overstretch_strain=0.23,
        ultimate_kn_m=44.0,
        cap_friction_alu=0.24,
        cap_friction_rubber=0.38,
    ),
    "stretch_light_560": KnittedFabricModel(
        fabric_id="stretch_light_560",
        knit_type="4-way",
        e_soft_warp_kn_m=10.5,
        e_soft_weft_kn_m=9.5,
        e_lock_warp_kn_m=240.0,
        e_lock_weft_kn_m=225.0,
        lock_strain_warp=0.21,
        lock_strain_weft=0.23,
        knee_width=0.035,
        g_soft_kn_m=3.2,
        g_lock_kn_m=30.0,
        nu_wf=0.20,
        prestress_min_kn_m=0.25,
        overstretch_strain=0.28,
        ultimate_kn_m=28.0,
        cap_friction_alu=0.20,
        cap_friction_rubber=0.34,
    ),
    "stretch_2way_740": KnittedFabricModel(
        fabric_id="stretch_2way_740",
        knit_type="2-way",
        e_soft_warp_kn_m=26.0,
        e_soft_weft_kn_m=11.0,
        e_lock_warp_kn_m=480.0,
        e_lock_weft_kn_m=300.0,
        lock_strain_warp=0.135,
        lock_strain_weft=0.225,
        knee_width=0.028,
        g_soft_kn_m=5.0,
        g_lock_kn_m=46.0,
        nu_wf=0.20,
        prestress_min_kn_m=0.40,
        overstretch_strain=0.24,
        ultimate_kn_m=42.0,
        cap_friction_alu=0.22,
        cap_friction_rubber=0.36,
    ),
}


def get_knitted_fabric_model(fabric_id: str) -> KnittedFabricModel:
    return KNITTED_FABRIC_MODELS.get(fabric_id, KNITTED_FABRIC_MODELS["stretch_v3_720"])


def _softplus(x: np.ndarray) -> np.ndarray:
    """Numerically stable log(1 + exp(x))."""
    return np.where(x > 30.0, x, np.log1p(np.exp(np.clip(x, -40.0, 30.0))))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    """Numerically stable logistic sigmoid 1 / (1 + exp(-x))."""
    xc = np.clip(x, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-xc))


def evaluate_knitted_1d_curve(
    eps: np.ndarray,
    e_soft: float,
    e_lock: float,
    eps_lock: float,
    knee_width: float,
    n0: float = 0.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Evaluate C1 J-shaped knitted loop-locking tension N(eps) [kN/m] and tangent modulus E_tan(eps) [kN/m].

    Tension-only: compression (eps < 0) wrinkles smoothly with near-zero tension.
    """
    ep = np.maximum(np.asarray(eps, dtype=np.float64), 0.0)
    dw = max(0.008, float(knee_width))
    de = max(0.0, float(e_lock) - float(e_soft))
    sp0 = float(_softplus(np.array([-eps_lock / dw]))[0])
    sp = _softplus((ep - eps_lock) / dw) - sp0
    sig = _sigmoid((ep - eps_lock) / dw)

    # Smooth tension-only ramp so slack fabric drops toward zero instead of resisting compression
    t_mask = _sigmoid(np.asarray(eps, dtype=np.float64) / 0.006)
    tension = t_mask * (n0 + e_soft * ep + de * dw * sp)
    e_tan = e_soft + de * sig
    return tension, e_tan


def evaluate_knitted_stress_resultants(
    eps_w: np.ndarray,
    eps_f: np.ndarray,
    gam_wf: np.ndarray,
    lam_w: np.ndarray,
    lam_f: np.ndarray,
    model: KnittedFabricModel,
    prestress_scale: float = 1.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute biaxial 2nd Piola-Kirchhoff stress resultants (s_ww, s_ff, s_wf), tangent stiffness, and lock-up fraction.

    Returns ``(s_ww, s_ff, s_wf, e_tan_eff, lock_fraction)`` where ``lock_fraction`` in [0, 1]
    measures how tightly the knitted stitches are jammed (0 = soft compliant, ~0.5 = lock knee, ~1.0 = locked stiff).
    """
    n0 = model.prestress_min_kn_m * max(0.05, float(prestress_scale))
    nw_raw, et_w = evaluate_knitted_1d_curve(
        eps_w, model.e_soft_warp_kn_m, model.e_lock_warp_kn_m, model.lock_strain_warp, model.knee_width, n0
    )
    nf_raw, et_f = evaluate_knitted_1d_curve(
        eps_f, model.e_soft_weft_kn_m, model.e_lock_weft_kn_m, model.lock_strain_weft, model.knee_width, n0
    )

    # Biaxial knit coupling: stretching along one axis partially pulls yarn from orthogonal loops!
    nu = float(model.nu_wf)
    ew_pos = np.maximum(eps_w, 0.0)
    ef_pos = np.maximum(eps_f, 0.0)
    n_ww = np.maximum(0.0, nw_raw + nu * model.e_soft_weft_kn_m * ef_pos)
    n_ff = np.maximum(0.0, nf_raw + nu * model.e_soft_warp_kn_m * ew_pos)

    # Shear stiffness also increases markedly once knitted loops lock up
    lock_w = _sigmoid((ew_pos - model.lock_strain_warp) / max(0.008, model.knee_width))
    lock_f = _sigmoid((ef_pos - model.lock_strain_weft) / max(0.008, model.knee_width))
    lock_frac = np.maximum(lock_w, lock_f)
    g_eff = model.g_soft_kn_m + (model.g_lock_kn_m - model.g_soft_kn_m) * lock_frac

    s_ww = n_ww / np.maximum(lam_w, 0.5)
    s_ff = n_ff / np.maximum(lam_f, 0.5)
    s_wf = (g_eff * gam_wf) / np.maximum(0.5 * (lam_w + lam_f), 0.5)
    e_tan_eff = np.maximum(et_w, et_f)
    return s_ww, s_ff, s_wf, e_tan_eff, lock_frac


def classify_knit_lockup_zones(
    tri_stretch_pct: np.ndarray,
    model: KnittedFabricModel,
) -> Tuple[np.ndarray, Dict[str, float]]:
    """Classify every triangle into practical stretch-tent rigging regimes:
      0 = Slack / Wind-Flutter Risk (< 6%)
      1 = Soft Compliant Shaping (6% .. lock_knee - 5%)
      2 = Knit-Locked & Wind-Stable (lock_knee - 5% .. overstretch)
      3 = Over-Stretched / Creep & Seam Risk (> overstretch)
    """
    lock_lo_pct = min(model.lock_strain_warp, model.lock_strain_weft) * 100.0 - 5.0
    over_pct = model.overstretch_strain * 100.0
    zones = np.zeros(len(tri_stretch_pct), dtype=np.int32)
    zones[(tri_stretch_pct >= 6.0) & (tri_stretch_pct < lock_lo_pct)] = 1
    zones[(tri_stretch_pct >= lock_lo_pct) & (tri_stretch_pct <= over_pct)] = 2
    zones[tri_stretch_pct > over_pct] = 3

    n = max(1, len(zones))
    summary = {
        "slack_pct": 100.0 * float(np.sum(zones == 0)) / n,
        "shaping_pct": 100.0 * float(np.sum(zones == 1)) / n,
        "locked_pct": 100.0 * float(np.sum(zones == 2)) / n,
        "overstretch_pct": 100.0 * float(np.sum(zones == 3)) / n,
    }
    return zones, summary


# ---------------------------------------------------------------------------
# 2. Non-Flat Terrain, Rough Ground, Trees & Building Wall Obstacles
# ---------------------------------------------------------------------------

SITE_TERRAIN_MODES: Dict[str, str] = {
    "flat": "Flat Ground (0% Grade)",
    "sloped_hill": "Sloped Hillside (Configurable X/Y Grade)",
    "terraced_patio": "Terraced Patio / Retaining Wall Step",
    "rough_ground": "Rough Undulating Ground & Boulders",
    "scanned": "Scanned 3D Terrain (OBJ / STL / PLY / XYZ)",
}


@dataclass
class SiteTerrainConfig:
    """Parametric or scanned 3D ground elevation model for rigging stretch tents on uneven / sloped sites."""

    mode: str = "flat"  # "flat", "sloped_hill", "terraced_patio", "rough_ground", "scanned"
    slope_x_pct: float = 0.0  # -20% .. +20%
    slope_y_pct: float = 0.0  # -20% .. +20%
    step_height_m: float = 0.0  # Retaining terrace drop (m)
    step_x_m: float = 0.0  # X coordinate of terrace step
    roughness_m: float = 0.0  # Undulating rough-ground amplitude (m)
    scanned_terrain: Optional[Dict[str, Any]] = None  # Serialized ScannedTerrainData heightfield

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "mode": self.mode,
            "slope_x_pct": round(float(self.slope_x_pct), 2),
            "slope_y_pct": round(float(self.slope_y_pct), 2),
            "step_height_m": round(float(self.step_height_m), 2),
            "step_x_m": round(float(self.step_x_m), 2),
            "roughness_m": round(float(self.roughness_m), 2),
        }
        if self.scanned_terrain:
            if hasattr(self.scanned_terrain, "to_dict"):
                out["scanned_terrain"] = self.scanned_terrain.to_dict()
            elif isinstance(self.scanned_terrain, dict):
                out["scanned_terrain"] = dict(self.scanned_terrain)
        return out

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "SiteTerrainConfig":
        if not isinstance(d, dict):
            return cls()
        raw_scan = d.get("scanned_terrain")
        scan_dict = dict(raw_scan) if isinstance(raw_scan, dict) else None
        return cls(
            mode=str(d.get("mode", "flat")),
            slope_x_pct=float(d.get("slope_x_pct", 0.0)),
            slope_y_pct=float(d.get("slope_y_pct", 0.0)),
            step_height_m=float(d.get("step_height_m", 0.0)),
            step_x_m=float(d.get("step_x_m", 0.0)),
            roughness_m=float(d.get("roughness_m", 0.0)),
            scanned_terrain=scan_dict,
        )


@dataclass
class SiteObstacleSpec:
    """Site obstacle such as a tree (trunk + crown), garden/house wall, or boulder."""

    obs_id: str
    kind: str  # "tree", "wall", "boulder"
    x_m: float
    y_m: float
    radius_m: float = 0.45  # Trunk radius (tree), half-length (wall), or boulder radius
    height_m: float = 4.5  # Overall height (tree crown top, wall top, or boulder height)
    width_m: float = 0.40  # Wall thickness (m) or tree crown radius (m)
    crown_base_z_m: float = 2.6  # Branch clearance under tree crown (m)
    wall_axis: str = "x"  # "x" (runs along X) or "y" (runs along Y)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "obs_id": self.obs_id,
            "kind": self.kind,
            "x_m": round(float(self.x_m), 2),
            "y_m": round(float(self.y_m), 2),
            "radius_m": round(float(self.radius_m), 2),
            "height_m": round(float(self.height_m), 2),
            "width_m": round(float(self.width_m), 2),
            "crown_base_z_m": round(float(self.crown_base_z_m), 2),
            "wall_axis": self.wall_axis,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SiteObstacleSpec":
        return cls(
            obs_id=str(d.get("obs_id", "Obs1")),
            kind=str(d.get("kind", "tree")),
            x_m=float(d.get("x_m", 0.0)),
            y_m=float(d.get("y_m", 0.0)),
            radius_m=float(d.get("radius_m", 0.45)),
            height_m=float(d.get("height_m", 4.5)),
            width_m=float(d.get("width_m", 0.40)),
            crown_base_z_m=float(d.get("crown_base_z_m", 2.6)),
            wall_axis=str(d.get("wall_axis", "x")),
        )


def eval_terrain_z_array(
    xy: np.ndarray,
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]] = None,
) -> np.ndarray:
    """Evaluate continuous 3D ground elevation z_ground(x, y) in meters for an array of (N, 2) XY points."""
    x = np.asarray(xy[:, 0], dtype=np.float64)
    y = np.asarray(xy[:, 1], dtype=np.float64)
    z = np.zeros_like(x)

    if terrain is not None and terrain.mode != "flat":
        sx = float(terrain.slope_x_pct) / 100.0
        sy = float(terrain.slope_y_pct) / 100.0
        if terrain.mode == "scanned" and terrain.scanned_terrain:
            from .terrain_scan import eval_scanned_z_array

            z += eval_scanned_z_array(xy, terrain.scanned_terrain)
        elif terrain.mode == "sloped_hill":
            z += sx * x + sy * y
        elif terrain.mode == "terraced_patio":
            z += sx * x + sy * y
            # Smooth retaining-wall step around x = step_x_m
            sh = float(terrain.step_height_m)
            if abs(sh) > 1e-4:
                z += sh * (0.5 + 0.5 * np.tanh((x - float(terrain.step_x_m)) / 0.25))
        elif terrain.mode == "rough_ground":
            z += sx * x + sy * y
            amp = max(0.0, float(terrain.roughness_m))
            if amp > 1e-4:
                z += amp * (
                    0.55 * np.sin(0.42 * x + 0.31 * y)
                    + 0.30 * np.cos(0.75 * x - 0.58 * y + 0.7)
                    + 0.15 * np.sin(1.25 * x + 1.15 * y)
                )

    if obstacles:
        for ob in obstacles:
            if ob.kind == "boulder":
                r = np.hypot(x - ob.x_m, y - ob.y_m)
                r0 = max(0.3, float(ob.radius_m))
                dome = np.maximum(0.0, 1.0 - (r / r0) ** 2)
                z = np.maximum(z, z + float(ob.height_m) * np.sqrt(dome))
    return z


def eval_terrain_z(
    x_m: float,
    y_m: float,
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]] = None,
) -> float:
    return float(eval_terrain_z_array(np.array([[x_m, y_m]], dtype=np.float64), terrain, obstacles)[0])


def compute_obstacle_contact_floor(
    xy: np.ndarray,
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]],
) -> Tuple[np.ndarray, List[str]]:
    """Compute minimum unilateral canopy elevation over terrain + solid walls/boulders/low crowns."""
    z_gnd = eval_terrain_z_array(xy, terrain, obstacles)
    z_min = z_gnd + 0.08  # Always stay slightly above raw dirt/grass
    notes: List[str] = []
    if not obstacles:
        return z_min, notes

    x = xy[:, 0]
    y = xy[:, 1]
    for ob in obstacles:
        zg_ob = eval_terrain_z(ob.x_m, ob.y_m, terrain, None)
        if ob.kind == "wall":
            if ob.wall_axis == "y":
                hx = max(0.25, 0.5 * ob.width_m + 0.15)
                hy = max(0.5, ob.radius_m)
            else:
                hx = max(0.5, ob.radius_m)
                hy = max(0.25, 0.5 * ob.width_m + 0.15)
            inside = (np.abs(x - ob.x_m) <= hx) & (np.abs(y - ob.y_m) <= hy)
            if np.any(inside):
                z_wall_top = zg_ob + ob.height_m + 0.06
                z_min[inside] = np.maximum(z_min[inside], z_wall_top)
                notes.append(f"Drape contact over wall {ob.obs_id} (H={ob.height_m:.1f}m)")
        elif ob.kind == "tree":
            # Soft dome drape clearance over low shrubs/small trees (height <= 3.4m);
            # tall trees are checked separately for trunk/crown clash clearance!
            r = np.hypot(x - ob.x_m, y - ob.y_m)
            crown_r = max(0.8, float(ob.width_m))
            if ob.height_m <= 3.5:
                in_crown = r < crown_r
                if np.any(in_crown):
                    dome = np.sqrt(np.maximum(0.0, 1.0 - (r[in_crown] / crown_r) ** 2))
                    z_crown = zg_ob + ob.crown_base_z_m + (ob.height_m - ob.crown_base_z_m) * dome
                    z_min[in_crown] = np.maximum(z_min[in_crown], z_crown)
                    notes.append(f"Canopy shaped over tree/hedge {ob.obs_id}")
    return z_min, notes


def check_obstacle_clearances(
    nodes: np.ndarray,
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]],
) -> List[str]:
    """Detect tree trunk / overhead branch clashes against the converged canopy mesh."""
    warnings: List[str] = []
    if not obstacles:
        return warnings
    for ob in obstacles:
        if ob.kind != "tree":
            continue
        zg = eval_terrain_z(ob.x_m, ob.y_m, terrain, None)
        r = np.hypot(nodes[:, 0] - ob.x_m, nodes[:, 1] - ob.y_m)
        trunk_r = max(0.22, float(ob.radius_m))
        crown_r = max(1.0, float(ob.width_m))
        # Check if canopy passes right through a tall tree trunk!
        hit_trunk = (r < trunk_r + 0.25) & (nodes[:, 2] < zg + ob.height_m)
        if np.any(hit_trunk):
            z_at = float(np.mean(nodes[hit_trunk, 2])) - zg
            warnings.append(
                f"Tree {ob.obs_id} trunk penetrates canopy at ({ob.x_m:.1f}, {ob.y_m:.1f}) "
                f"(canopy H={z_at:.1f}m < tree {ob.height_m:.1f}m) — add tree collar/cutout or shift tent!"
            )
        else:
            hit_branch = (r < crown_r) & (nodes[:, 2] > zg + ob.crown_base_z_m) & (nodes[:, 2] < zg + ob.height_m)
            if np.any(hit_branch):
                warnings.append(
                    f"Tree {ob.obs_id} lower branches touch canopy underside (crown {ob.crown_base_z_m:.1f}-{ob.height_m:.1f}m) — verify branch trim/padding."
                )
    return warnings


# ---------------------------------------------------------------------------
# 3. Pole 360° "Overflow" Wrap-Angle, Field Spacing Rules & Slip/Lean Physics
# ---------------------------------------------------------------------------

@dataclass
class PoleStabilityAnalysis:
    """Detailed frictional wrap-angle, field rule, and slip/lean stability report for one center pole."""

    pole_id: str
    nearest_pole_id: str
    nearest_pole_dist_m: float
    nearest_edge_dist_m: float
    max_recommended_height_m: float
    min_overflow_deg: float  # Minimum downward fabric slope around 8 compass sectors of the cap
    mean_overflow_deg: float  # Average downward slope around the cap
    overflow_deficit_azimuth_deg: float  # Direction (deg) with least wrap/overflow
    normal_load_kn: float
    lateral_force_kn: float
    friction_coeff: float
    slip_ratio: float  # F_lat / (mu * N)  (> 1.0 => pole physically slips!)
    predicted_lean_deg: float  # Computed pole tilt angle when slipping/leaning
    slip_vec_xy_m: Tuple[float, float]  # Top cap displacement vector (dx, dy) in meters
    spacing_ok: bool  # >= 5.0 m from other center poles AND >= 5.0 m from outer border
    height_ratio_ok: bool  # Respects ~3.5 m @ 5 m edge -> 5.0 m @ 7.5 m+ rule
    overflow_ok: bool  # >= 10 deg downward wrap on all sides
    status: str  # "LOCKED", "MARGINAL", "SLIP RISK"
    warning: str = ""


def recommended_max_pole_height_m(edge_dist_m: float) -> float:
    """Field-calibrated stretch tent max pole height rule vs distance to nearest outer border.

    Matches real rigger guidance:
      - ~3.5 m max height at 5.0 m distance from the outer border
      - scales smoothly to ~5.0 m at 7.5 m distance (e.g. center of a 15 x 20 m canopy)
    """
    d = max(0.5, float(edge_dist_m))
    if d <= 5.0:
        return round(0.70 * d, 2)
    return round(min(5.6, 3.5 + 0.60 * (d - 5.0)), 2)


def analyze_pole_wrap_and_slip(
    poles: List[Any],
    nodes: np.ndarray,
    boundary_loop: List[int],
    cap_forces_xyz: Dict[str, np.ndarray],
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]],
    fabric_model: KnittedFabricModel,
) -> Dict[str, PoleStabilityAnalysis]:
    """Compute exact 360° fabric overflow angles, field spacing/height rules, and cap slip/lean vectors."""
    b_xy = nodes[np.asarray(boundary_loop, dtype=np.int32), :2] if boundary_loop else nodes[:, :2]
    results: Dict[str, PoleStabilityAnalysis] = {}

    for i, p in enumerate(poles):
        zg = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
        cap_z = zg + float(p.height_m)

        # 1. Nearest center pole distance & direction
        min_p_dist = 999.0
        nearest_pid = ""
        nearest_dir = np.array([1.0, 0.0], dtype=np.float64)
        for j, q in enumerate(poles):
            if i == j:
                continue
            d_pq = math.hypot(q.x_m - p.x_m, q.y_m - p.y_m)
            if d_pq < min_p_dist:
                min_p_dist = d_pq
                nearest_pid = q.pole_id
                if d_pq > 1e-6:
                    nearest_dir = np.array([(q.x_m - p.x_m) / d_pq, (q.y_m - p.y_m) / d_pq], dtype=np.float64)

        # 2. Nearest outer border distance
        d_edge = float(np.min(np.hypot(b_xy[:, 0] - p.x_m, b_xy[:, 1] - p.y_m))) if len(b_xy) else 5.0
        h_rec = recommended_max_pole_height_m(d_edge)

        # 3. 360-degree 8-sector fabric "overflow" wrap-angle around the mushroom cap
        dx = nodes[:, 0] - p.x_m
        dy = nodes[:, 1] - p.y_m
        r = np.hypot(dx, dy)
        ang = np.arctan2(dy, dx)
        # Measure slope in the immediate cap-wrap zone [0.55 m .. 1.75 m] around the mushroom dome
        # (fallback to 2.40 m only if empty on very coarse meshes so neighboring taller peaks 2+ m away never bias wrap!)
        ring_near = (r >= 0.55) & (r <= 1.75)
        ring_far = (r >= 0.55) & (r <= 2.40)
        sector_slopes: List[float] = []
        sector_az: List[float] = []
        for s_idx in range(8):
            az_c = -math.pi + (s_idx + 0.5) * (2.0 * math.pi / 8.0)
            da = np.abs(np.arctan2(np.sin(ang - az_c), np.cos(ang - az_c)))
            in_sec = ring_near & (da <= math.pi / 6.0)
            if not np.any(in_sec):
                in_sec = ring_far & (da <= math.pi / 6.0)
            if np.any(in_sec):
                # Downward slope angle (positive = fabric drops/overflows downward off cap!)
                dz_drop = cap_z - nodes[in_sec, 2]
                r_sec = np.maximum(r[in_sec], 0.35)
                slopes_deg = np.degrees(np.arctan2(dz_drop, r_sec))
                sector_slopes.append(float(np.median(slopes_deg)))
            else:
                sector_slopes.append(16.0)
            sector_az.append(math.degrees(az_c))

        min_ov = float(min(sector_slopes))
        mean_ov = float(np.mean(sector_slopes))
        worst_idx = int(np.argmin(sector_slopes))
        worst_az = sector_az[worst_idx]

        # 4. Cap normal vs lateral force & wrapped mushroom-cap friction slip ratio
        f_cap = cap_forces_xyz.get(p.pole_id, np.zeros(3, dtype=np.float64))
        n_kn = max(0.05, float(-f_cap[2]))
        f_xy = np.array([float(f_cap[0]), float(f_cap[1])], dtype=np.float64)
        f_lat = float(np.linalg.norm(f_xy))
        mu_base = fabric_model.cap_friction_alu if p.top_cap == "alu_mushroom_250" else fabric_model.cap_friction_rubber
        # Convex mushroom dome wrap-capture: when fabric overflows >= 10 deg on all 360 deg sides,
        # belt/capstan wrap around the domed cap + slight pole rake multiplies horizontal hold capacity.
        # When two poles are too close (min_ov -> 0 deg), wrap capture vanishes and slick fabric slides!
        wrap_capture = 1.0 + 0.045 * max(0.0, min(min_ov, 24.0))
        mu = mu_base * wrap_capture
        slip_ratio = f_lat / max(mu * n_kn, 0.02)

        # Direct physical coupling: when two poles are too close (< 5.0 m) AND the bridge between
        # them has poor overflow (< 10°), the cap loses inward capture and slides toward its neighbor!
        close_pair = min_p_dist < 4.95
        overflow_poor = min_ov < 10.0
        if close_pair and min_ov < 12.0:
            # Amplify effective slip tendency based on missing inward overflow wrap
            overflow_factor = 1.0 + max(0.0, (12.0 - min_ov) / 9.0) * max(0.0, (5.0 - min_p_dist) / 2.2)
            slip_ratio = max(slip_ratio, 0.88 * overflow_factor)

        # Predict pole lean angle & top-cap slip direction vector when slip_ratio > 0.90
        slip_vec = (0.0, 0.0)
        lean_deg = 0.0
        if slip_ratio > 0.90 or (close_pair and overflow_poor):
            # Direction: combine real unbalanced lateral membrane force with toward-neighbor deficit vector
            u_dir = np.zeros(2, dtype=np.float64)
            if f_lat > 1e-4:
                u_dir += (f_xy / f_lat) * 0.65
            if close_pair and min_ov < 12.0:
                u_dir += nearest_dir * 0.75
            else:
                az_rad = math.radians(worst_az)
                u_dir += np.array([math.cos(az_rad), math.sin(az_rad)]) * 0.35
            un = float(np.linalg.norm(u_dir))
            if un > 1e-6:
                u_dir /= un
            excess = max(0.0, slip_ratio - 0.88)
            lean_deg = min(20.0, 4.5 + 11.5 * excess)
            disp_m = float(p.height_m) * math.sin(math.radians(lean_deg))
            # Never cross past midpoint toward neighbor pole
            if close_pair:
                disp_m = min(disp_m, 0.42 * min_p_dist)
            slip_vec = (float(u_dir[0] * disp_m), float(u_dir[1] * disp_m))

        spacing_ok = (min_p_dist >= 4.95) and (d_edge >= 4.85)
        height_ok = float(p.height_m) <= h_rec + 0.35
        overflow_ok = min_ov >= 9.5

        warns: List[str] = []
        if min_p_dist < 4.95:
            warns.append(f"Too close to {nearest_pid} ({min_p_dist:.1f}m < 5.0m min)")
        if d_edge < 4.85:
            warns.append(f"Too close to border ({d_edge:.1f}m < 5.0m min)")
        if not height_ok:
            warns.append(f"Height {p.height_m:.1f}m exceeds {h_rec:.1f}m max for {d_edge:.1f}m border dist")
        if not overflow_ok:
            warns.append(f"Low fabric overflow ({min_ov:.1f}° < 10°)")
        if slip_ratio >= 1.0:
            warns.append(f"Cap slip ratio {slip_ratio:.2f}× > 1.0 (leans {lean_deg:.1f}°)")

        if slip_ratio >= 1.0 or (min_p_dist < 4.2 and min_ov < 10.0):
            status = "SLIP RISK"
        elif (not spacing_ok) or (not height_ok) or (not overflow_ok) or slip_ratio >= 0.78:
            status = "MARGINAL"
        else:
            status = "LOCKED"

        results[p.pole_id] = PoleStabilityAnalysis(
            pole_id=p.pole_id,
            nearest_pole_id=nearest_pid,
            nearest_pole_dist_m=round(min_p_dist, 2) if min_p_dist < 500.0 else 99.0,
            nearest_edge_dist_m=round(d_edge, 2),
            max_recommended_height_m=h_rec,
            min_overflow_deg=round(min_ov, 1),
            mean_overflow_deg=round(mean_ov, 1),
            overflow_deficit_azimuth_deg=round(worst_az, 1),
            normal_load_kn=round(n_kn, 2),
            lateral_force_kn=round(f_lat, 2),
            friction_coeff=mu,
            slip_ratio=round(slip_ratio, 2),
            predicted_lean_deg=round(lean_deg, 1),
            slip_vec_xy_m=slip_vec,
            spacing_ok=spacing_ok,
            height_ratio_ok=height_ok,
            overflow_ok=overflow_ok,
            status=status,
            warning="; ".join(warns),
        )
    return results


# ---------------------------------------------------------------------------
# 4. Priority-Flood Coupled Rainwater Ponding Basin Detector
# ---------------------------------------------------------------------------

def compute_water_ponding_depths_m(
    nodes: np.ndarray,
    triangles: np.ndarray,
    boundary_set: set,
) -> Tuple[np.ndarray, np.ndarray, float, float]:
    """Exact graph priority-flood (Barnes et al.) depression fill on the 3D tent mesh.

    Returns ``(node_water_depth_m, tri_water_depth_mm, volume_liters, max_depth_mm)``.
    Any interior node whose water surface ``z_fill > z_node`` traps rainwater!
    """
    n_nodes = len(nodes)
    adj: List[List[int]] = [[] for _ in range(n_nodes)]
    for a, b, c in triangles:
        ai, bi, ci = int(a), int(b), int(c)
        adj[ai].extend((bi, ci))
        adj[bi].extend((ai, ci))
        adj[ci].extend((ai, bi))

    visited = np.zeros(n_nodes, dtype=bool)
    z_fill = nodes[:, 2].copy()
    pq: List[Tuple[float, int]] = []
    for bi in boundary_set:
        if 0 <= bi < n_nodes and not visited[bi]:
            visited[bi] = True
            heapq.heappush(pq, (float(nodes[bi, 2]), bi))

    while pq:
        elev, u = heapq.heappop(pq)
        for v in adj[u]:
            if not visited[v]:
                visited[v] = True
                zv = float(nodes[v, 2])
                if zv < elev:
                    z_fill[v] = elev
                    heapq.heappush(pq, (elev, v))
                else:
                    z_fill[v] = zv
                    heapq.heappush(pq, (zv, v))

    node_depth_m = np.maximum(0.0, z_fill - nodes[:, 2])
    # Suppress tiny < 4 mm numerical mesh ripples
    node_depth_m[node_depth_m < 0.004] = 0.0

    # Integrate exact water volume over triangle horizontal plan areas
    p0 = nodes[triangles[:, 0]]
    p1 = nodes[triangles[:, 1]]
    p2 = nodes[triangles[:, 2]]
    e1 = p1[:, :2] - p0[:, :2]
    e2 = p2[:, :2] - p0[:, :2]
    plan_area = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    tri_depth_m = (node_depth_m[triangles[:, 0]] + node_depth_m[triangles[:, 1]] + node_depth_m[triangles[:, 2]]) / 3.0
    vol_m3 = float(np.sum(plan_area * tri_depth_m))
    vol_liters = vol_m3 * 1000.0
    max_depth_mm = float(np.max(node_depth_m)) * 1000.0 if n_nodes else 0.0
    return node_depth_m, tri_depth_m * 1000.0, vol_liters, max_depth_mm


# ---------------------------------------------------------------------------
# 5. Wind Gust & Rain Ponding Result Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class StretchWindGustResult:
    """Outputs of a nonlinear knitted-fabric wind gust & pole-unload check."""

    wind_speed_kmh: float
    gust_pressure_pa: float
    max_gust_deflection_mm: float
    pole_gust_loads_kn: Dict[str, float] = field(default_factory=dict)
    pole_unload_risks: List[str] = field(default_factory=list)
    gust_peak_stretch_pct: float = 0.0
    gust_max_anchor_kgf: float = 0.0
    safe: bool = True
    summary: str = ""


@dataclass
class StretchPondingResult:
    """Outputs of coupled nonlinear rainwater ponding FSI simulation."""

    pond_volume_liters: float
    pond_mass_kg: float
    max_pond_depth_mm: float
    sag_increase_mm: float
    tri_pond_depth_mm: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.float64))
    collapse_risk: bool = False
    safe: bool = True
    summary: str = ""


# ---------------------------------------------------------------------------
# 6. 3D FreeCAD Site Terrain & Obstacle Geometry Builder
# ---------------------------------------------------------------------------

def build_terrain_and_obstacles_3d(
    doc,
    terrain: Optional[SiteTerrainConfig],
    obstacles: Optional[List[SiteObstacleSpec]],
    width_m: float,
    length_m: float,
    guy_offset_m: float = 2.0,
    allow_remove: bool = True,
) -> Optional[Any]:
    """Build realistic 3D FreeCAD ground terrain surface & obstacle solids (trees, walls, boulders)."""
    import FreeCAD
    import Part

    has_terrain = terrain is not None and terrain.mode != "flat"
    has_obs = bool(obstacles)
    grp = doc.getObject("StretchSiteTerrain")
    if not has_terrain and not has_obs:
        if grp is not None:
            for ch in list(getattr(grp, "Group", []) or []):
                if allow_remove:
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
            if allow_remove:
                try:
                    doc.removeObject(grp.Name)
                except Exception:
                    pass
        return None

    if grp is None:
        grp = doc.addObject("App::DocumentObjectGroup", "StretchSiteTerrain")
    grp.Label = f"Site Terrain ({SITE_TERRAIN_MODES.get(terrain.mode if terrain else 'flat', 'Site')})"
    used_names = set()

    # 1. Smooth B-Spline 3D Ground Surface covering the full guy-anchor plot + margin (or scanned extents)
    span_x = max(14.0, width_m + 2.0 * guy_offset_m + 4.0)
    span_y = max(14.0, length_m + 2.0 * guy_offset_m + 4.0)
    x_lo, x_hi = -0.5 * span_x, 0.5 * span_x
    y_lo, y_hi = -0.5 * span_y, 0.5 * span_y
    nx_g, ny_g = 18, 16
    is_scanned = bool(terrain is not None and terrain.mode == "scanned" and terrain.scanned_terrain)
    scan_label = "Site Ground Terrain"
    if is_scanned:
        from .terrain_scan import _as_scan_obj

        sd = _as_scan_obj(terrain.scanned_terrain)
        if sd is not None:
            # Cover the tent plot and scanned terrain (clamped to +-60 m so massive scans stay detailed around tent)
            c_rad = math.radians(float(sd.yaw_deg))
            cc, ss = math.cos(c_rad), math.sin(c_rad)
            corners_loc = [
                (sd.x_min_m, sd.y_min_m),
                (sd.x_max_m, sd.y_min_m),
                (sd.x_max_m, sd.y_max_m),
                (sd.x_min_m, sd.y_max_m),
            ]
            wx_vals = [sd.offset_x_m + cc * cx - ss * cy for cx, cy in corners_loc]
            wy_vals = [sd.offset_y_m + ss * cx + cc * cy for cx, cy in corners_loc]
            max_view = max(45.0, span_x * 1.35, span_y * 1.35)
            x_lo = max(-max_view, min(x_lo, min(wx_vals)))
            x_hi = min(max_view, max(x_hi, max(wx_vals)))
            y_lo = max(-max_view, min(y_lo, min(wy_vals)))
            y_hi = min(max_view, max(y_hi, max(wy_vals)))
            nx_g, ny_g = 34, 34
            scan_label = f"Scanned Terrain: {sd.source_name} ({sd.width_m:.1f}x{sd.length_m:.1f} m)"

    xs = np.linspace(x_lo, x_hi, nx_g)
    ys = np.linspace(y_lo, y_hi, ny_g)
    grid_vecs = []
    for y in ys:
        pts_row = np.column_stack([xs, np.full_like(xs, y)])
        zs = eval_terrain_z_array(pts_row, terrain, obstacles)
        grid_vecs.append(
            [FreeCAD.Vector(float(xs[i]) * 1000.0, float(y) * 1000.0, float(zs[i]) * 1000.0) for i in range(nx_g)]
        )

    du, dv = 2, 2
    ku = [float(i) / (ny_g - du) for i in range(ny_g - du + 1)]
    mu = [du + 1] + [1] * (ny_g - du - 1) + [du + 1]
    kv = [float(i) / (nx_g - dv) for i in range(nx_g - dv + 1)]
    mv = [dv + 1] + [1] * (nx_g - dv - 1) + [dv + 1]
    bs = Part.BSplineSurface()
    bs.buildFromPolesMultsKnots(grid_vecs, mu, mv, ku, kv, False, False, du, dv)

    g_obj = doc.getObject("SiteGroundSurface")
    if g_obj is None:
        g_obj = doc.addObject("Part::Feature", "SiteGroundSurface")
    g_obj.Label = scan_label
    g_obj.Shape = bs.toShape()
    if g_obj not in grp.Group:
        grp.addObject(g_obj)
    used_names.add(g_obj.Name)
    if FreeCAD.GuiUp and g_obj.ViewObject is not None:
        if is_scanned:
            g_obj.ViewObject.ShapeColor = (0.38, 0.48, 0.32)
            g_obj.ViewObject.Transparency = 14
        elif terrain and terrain.mode == "terraced_patio":
            g_obj.ViewObject.ShapeColor = (0.58, 0.56, 0.52)
            g_obj.ViewObject.Transparency = 18
        else:
            g_obj.ViewObject.ShapeColor = (0.34, 0.44, 0.28)
            g_obj.ViewObject.Transparency = 18
        g_obj.ViewObject.DisplayMode = "Shaded"
        g_obj.ViewObject.Visibility = True

    # 2. 3D Obstacles (Trees, Building/Garden Walls, Boulders)
    trunk_shapes = []
    crown_shapes = []
    wall_shapes = []
    boulder_shapes = []

    for ob in (obstacles or []):
        zg = eval_terrain_z(ob.x_m, ob.y_m, terrain, None)
        ox, oy, oz = ob.x_m * 1000.0, ob.y_m * 1000.0, zg * 1000.0
        if ob.kind == "tree":
            tr_r = max(140.0, ob.radius_m * 1000.0)
            tr_h = max(1600.0, (ob.crown_base_z_m + 0.45 * max(0.5, ob.height_m - ob.crown_base_z_m)) * 1000.0)
            trunk_shapes.append(Part.makeCone(tr_r * 1.18, tr_r * 0.72, tr_h, FreeCAD.Vector(ox, oy, oz - 150.0)))
            cr_r = max(750.0, ob.width_m * 1000.0)
            cr_cz = oz + (ob.crown_base_z_m + 0.52 * max(1.0, ob.height_m - ob.crown_base_z_m)) * 1000.0
            # Natural multi-lobe organic foliage crown instead of a single uniform sphere
            crown_shapes.append(Part.makeSphere(cr_r * 0.72, FreeCAD.Vector(ox, oy, cr_cz + cr_r * 0.22)))
            for k_lobe in range(3):
                ang_l = math.radians(30.0 + 120.0 * k_lobe)
                lx = ox + cr_r * 0.36 * math.cos(ang_l)
                ly = oy + cr_r * 0.36 * math.sin(ang_l)
                crown_shapes.append(Part.makeSphere(cr_r * 0.58, FreeCAD.Vector(lx, ly, cr_cz - cr_r * 0.14)))
        elif ob.kind == "wall":
            if ob.wall_axis == "y":
                wx = max(250.0, ob.width_m * 1000.0)
                wy = max(1200.0, 2.0 * ob.radius_m * 1000.0)
            else:
                wx = max(1200.0, 2.0 * ob.radius_m * 1000.0)
                wy = max(250.0, ob.width_m * 1000.0)
            wh = max(600.0, ob.height_m * 1000.0)
            wall_shapes.append(Part.makeBox(wx, wy, wh, FreeCAD.Vector(ox - 0.5 * wx, oy - 0.5 * wy, oz - 200.0)))
        elif ob.kind == "boulder":
            br = max(400.0, ob.radius_m * 1000.0)
            boulder_shapes.append(Part.makeSphere(br, FreeCAD.Vector(ox, oy, oz + 0.25 * ob.height_m * 1000.0)))

    def _add_obs_part(name: str, label: str, shapes: list, rgb: Tuple[float, float, float], transp: int = 0):
        if not shapes:
            return
        o = doc.getObject(name)
        if o is None:
            o = doc.addObject("Part::Feature", name)
        o.Label = label
        o.Shape = Part.makeCompound(shapes)
        if o not in grp.Group:
            grp.addObject(o)
        used_names.add(o.Name)
        if FreeCAD.GuiUp and o.ViewObject is not None:
            o.ViewObject.ShapeColor = rgb
            o.ViewObject.Transparency = transp
            o.ViewObject.Visibility = True

    _add_obs_part("SiteTreeTrunks", "Site Tree Trunks", trunk_shapes, (0.36, 0.24, 0.14))
    _add_obs_part("SiteTreeCrowns", "Site Tree Crowns", crown_shapes, (0.20, 0.46, 0.22), transp=25)
    _add_obs_part("SiteWalls", "Site Walls & Structures", wall_shapes, (0.72, 0.68, 0.62))
    _add_obs_part("SiteBoulders", "Site Boulders & Rocks", boulder_shapes, (0.48, 0.46, 0.44))

    for ch in list(getattr(grp, "Group", []) or []):
        if ch.Name not in used_names:
            if allow_remove:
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

    return grp

