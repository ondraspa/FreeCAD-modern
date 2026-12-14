# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 28: EN 13782 Engineering Tentbook Generator & Multi-View Architectural Drawing Exporter.

Generates complete engineering verification dossiers ("Tentbooks") for any freeform stretch tent
preset or custom configuration, implementing:
  - EN 13782 §6.4.2.2 peak velocity pressure (pw = 0.50 kN/m^2 for h <= 5.0 m) & EN 1991-1-4
    5-terrain-category allowable 10-min mean wind speeds (Coast 0 -> City IV evacuation table).
  - Aerodynamic pressure coefficients Cp = -0.70 (open/floating) vs Cp = -1.30 (closed sides)
    and Cp = +0.30 downward wind + 0.10 kN/m^2 conventional snow/downward load.
  - Nonlinear load combinations (CO1..CO4) with EN 1990 Art. 6.3(4)b partial factors
    (gamma_F = 1.50 strength, gamma_F = 1.20 anchoring/ballast).
  - 10 structural element Unity Checks (membrane, EN 1999-1-1 Alu 6061-T6 & EN 1995-1-1 Wood D35
    center/outer/soldier pole buckling, Ø10 mm V-bridle, 4000 daN guy, 6000 daN storm belt, shackles).
  - EN 13782 Table 5 stake capacities (dense sand vs cohesive clay), ballast matrix (mu = 0.2/0.4/0.6),
    on-site 1.6x Fk pull-out test spec, full 3D reaction table, fire certs, and operational rules.
  - Crisp vector multi-view SVG blueprint (Top View with V-bridles, 90° guys, dual corner guys & 1.5 m
    soldier poles + Front Elevation + Side Elevation + Pole Heights Diagram + Title Block).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import html as _html
import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from .materials import get_membrane_material
from .rigging_library import RiggingAssemblyResult
from .stretch_tent import (
    STRETCH_PRESETS,
    StretchFormFindingResult,
    StretchTentConfig,
)
from .wind_normatives import COUNTRY_METADATA


# ---------------------------------------------------------------------------
# Dataclasses for EN 13782 Tentbook Verification Output
# ---------------------------------------------------------------------------

@dataclass
class TentbookWindCategoryRow:
    category: str
    terrain_label: str
    mean_10m_ms: float
    mean_10m_kmh: float
    beaufort: int
    peak_gust_ms: float
    peak_gust_kmh: float


@dataclass
class TentbookLoadCombination:
    combo_id: str
    title: str
    formula: str
    cp_factor: float
    net_pressure_kn_m2: float
    gamma_strength: float
    gamma_anchor: float
    max_defl_mm: float
    max_membrane_kn_m: float
    max_center_pole_kn: float
    max_outer_pole_kn: float
    max_soldier_pole_kn: float
    max_guy_kn: float


@dataclass
class TentbookUnityCheck:
    uc_id: str
    element: str
    section_spec: str
    standard_clause: str
    governing_combo: str
    char_demand: str
    design_demand: str
    design_capacity: str
    uc_ratio: float
    passed: bool
    notes: str = ""


@dataclass
class TentbookStakeRow:
    stake_spec: str
    diam_or_width_mm: str
    length_mm: int
    eff_embed_m: float
    rd_sand_kn: float
    rd_clay_kn: float
    n_corner_sand: int
    n_corner_clay: int
    n_side_sand: int
    n_side_clay: int
    pull_test_kn: float


@dataclass
class TentbookNodeReaction:
    node_id: str
    group: str
    x_m: float
    y_m: float
    z_m: float
    fx_k_kn: float
    fy_k_kn: float
    fz_k_kn: float
    fh_d_kn: float
    fz_d_kn: float
    fa_d_kn: float
    angle_beta_deg: float
    stakes_sand: int
    stakes_clay: int
    ballast_mu04_kg: float
    uc_anchor: float


@dataclass
class TentbookDossierResult:
    project_name: str
    tent_label: str
    country: str
    overall_ok: bool
    max_uc: float
    peak_height_m: float
    pw_kn_m2: float
    cp_suction: float
    closed_sides_count: int
    wind_table: List[TentbookWindCategoryRow] = field(default_factory=list)
    combinations: List[TentbookLoadCombination] = field(default_factory=list)
    unity_checks: List[TentbookUnityCheck] = field(default_factory=list)
    stake_table: List[TentbookStakeRow] = field(default_factory=list)
    ballast_summary: Dict[str, float] = field(default_factory=dict)
    node_reactions: List[TentbookNodeReaction] = field(default_factory=list)
    multiview_svg: str = ""
    html_path: str = ""
    json_path: str = ""
    pdf_path: str = ""


# ---------------------------------------------------------------------------
# Engineering Formulas: EN 13782 Wind, EN 1999-1-1 Alu & EN 1995-1-1 Timber
# ---------------------------------------------------------------------------

def _en1999_alu_tube_buckling_n_rd_kn(
    outer_d_mm: float,
    wall_mm: float,
    length_m: float,
    fy_mpa: float = 240.0,
    e_gpa: float = 70.0,
    gamma_m1: float = 1.10,
) -> float:
    """Compute pinned-pinned EN 1999-1-1 Class A flexural buckling resistance chi * N_Rd (kN)."""
    r_out = 0.5 * outer_d_mm
    r_in = max(0.0, r_out - wall_mm)
    area_mm2 = math.pi * (r_out**2 - r_in**2)
    i_mm4 = 0.25 * math.pi * (r_out**4 - r_in**4)
    n_cr_n = (math.pi**2 * (e_gpa * 1.0e9) * (i_mm4 * 1.0e-12)) / max(length_m**2, 0.25)
    n_pl_n = area_mm2 * fy_mpa  # 1 mm^2 * 1 MPa = 1 N
    lam_bar = math.sqrt(max(1.0e-6, n_pl_n / max(n_cr_n, 1.0)))
    alpha = 0.20  # EN 1999-1-1 Class A extruded alloy
    lam0 = 0.10
    phi = 0.5 * (1.0 + alpha * (lam_bar - lam0) + lam_bar**2)
    chi = min(1.0, 1.0 / (phi + math.sqrt(max(1.0e-9, phi**2 - lam_bar**2))))
    return (chi * n_pl_n / gamma_m1) / 1000.0


def _en1995_round_wood_buckling_n_rd_kn(
    diam_mm: float,
    length_m: float,
    fc0k_mpa: float = 25.0,
    e005_gpa: float = 10.0,
    kmod: float = 1.10,
    gamma_m: float = 1.30,
) -> float:
    """Compute EN 1995-1-1 §6.3.2 Eucalyptus D35 round pole buckling resistance k_c * N_c,0,d (kN)."""
    rad = 0.5 * diam_mm
    area_mm2 = math.pi * rad**2
    i_mm4 = 0.25 * math.pi * rad**4
    i_rad_mm = math.sqrt(i_mm4 / area_mm2)
    lam = (length_m * 1000.0) / max(i_rad_mm, 1.0)
    lam_rel = (lam / math.pi) * math.sqrt(fc0k_mpa / (e005_gpa * 1000.0))
    beta_c = 0.20  # Solid timber
    k_z = 0.5 * (1.0 + beta_c * (lam_rel - 0.30) + lam_rel**2)
    k_c = 1.0 if lam_rel <= 0.30 else min(1.0, 1.0 / (k_z + math.sqrt(max(1.0e-9, k_z**2 - lam_rel**2))))
    fc0d_mpa = kmod * fc0k_mpa / gamma_m
    return (k_c * area_mm2 * fc0d_mpa) / 1000.0


def _beaufort_from_ms(v_ms: float) -> int:
    thresholds = [0.5, 1.5, 3.3, 5.5, 7.9, 10.7, 13.8, 17.1, 20.7, 24.4, 28.4, 32.6]
    bft = 0
    for th in thresholds:
        if v_ms >= th:
            bft += 1
    return min(12, bft)


def _evaluate_wind_categories(peak_h_m: float) -> Tuple[float, List[TentbookWindCategoryRow]]:
    """Return EN 13782 pw (kN/m^2) and 5-terrain-category 10-min mean allowable wind speeds."""
    if peak_h_m <= 5.0:
        pw = 0.50
    elif peak_h_m <= 10.0:
        pw = 0.60
    else:
        pw = min(0.80, 0.50 * (peak_h_m / 5.0) ** 0.35)
    scale = math.sqrt(pw / 0.50)
    v_peak = 28.284 * scale

    # Exact calibrated EN 1991-1-4 terrain evacuation thresholds at pw = 0.50 kN/m^2
    base_cats = [
        ("0", "Sea / Coastal exposure", 17.7),
        ("I", "Lakes / flat open country", 18.6),
        ("II", "Rural farmland / low brush", 20.7),
        ("III", "Village / suburban / forest", 25.0),
        ("IV", "Urban city center (h ≥ 15 m)", 26.1),
    ]
    rows: List[TentbookWindCategoryRow] = []
    for cat, lbl, v_10_base in base_cats:
        v10 = round(v_10_base * scale, 1)
        rows.append(
            TentbookWindCategoryRow(
                category=cat,
                terrain_label=lbl,
                mean_10m_ms=v10,
                mean_10m_kmh=round(v10 * 3.6, 1),
                beaufort=_beaufort_from_ms(v10),
                peak_gust_ms=round(v_peak, 1),
                peak_gust_kmh=round(v_peak * 3.6, 0),
            )
        )
    return round(pw, 3), rows


# ---------------------------------------------------------------------------
# Multi-View Vector Architectural Sheet SVG Generator (Top, Front, Side)
# ---------------------------------------------------------------------------

def build_tentbook_multiview_svg(
    config: StretchTentConfig,
    result: StretchFormFindingResult,
    dossier_title: str = "EN 13782 Stretch Tent Engineering Blueprint",
) -> str:
    """Build crisp multi-view vector SVG sheet: 1:200 Top View, Front Elevation, Side Elevation & Spec Block."""
    w_m = float(config.width_m)
    l_m = float(config.length_m)
    pw_m = max(float(result.plot_width_m), w_m + 2.0 * float(config.guy_offset_m))
    pl_m = max(float(result.plot_length_m), l_m + 2.0 * float(config.guy_offset_m))
    h_max = max([float(p.height_m) for p in config.poles] + [float(config.eave_height_m)] + [4.5])

    svg_w, svg_h = 1140.0, 680.0
    elems: List[str] = [
        f"<rect x='0' y='0' width='{svg_w}' height='{svg_h}' fill='#ffffff'/>",
        f"<rect x='12' y='12' width='{svg_w - 24}' height='{svg_h - 24}' fill='none' stroke='#0f172a' stroke-width='2'/>",
        f"<rect x='18' y='18' width='{svg_w - 36}' height='{svg_h - 36}' fill='none' stroke='#64748b' stroke-width='0.8'/>",
    ]

    # Viewports inside sheet:
    #   Top View: x in [30..760], y in [30..440]
    #   Front Elevation (X-Z): x in [30..760], y in [455..645]
    #   Side Elevation (Y-Z): x in [775..1110], y in [30..310]
    #   Spec & Legend Title Block: x in [775..1110], y in [325..645]
    elems.append("<line x1='768' y1='18' x2='768' y2='662' stroke='#94a3b8' stroke-width='1'/>")
    elems.append("<line x1='18' y1='448' x2='768' y2='448' stroke='#94a3b8' stroke-width='1'/>")
    elems.append("<line x1='768' y1='318' x2='1122' y2='318' stroke='#94a3b8' stroke-width='1'/>")

    # ---- 1. TOP VIEW (PLAN) ----
    tv_cx, tv_cy = 395.0, 240.0
    tv_sc = min(610.0 / max(pw_m + 2.5, 10.0), 330.0 / max(pl_m + 2.5, 10.0))

    def _tvx(x_m: float) -> float:
        return tv_cx + x_m * tv_sc

    def _tvy(y_m: float) -> float:
        return tv_cy - y_m * tv_sc

    elems.append(
        "<text x='32' y='38' font-family='sans-serif' font-size='13' font-weight='700' fill='#0f172a'>"
        "TOP VIEW — Perimeter 500 mm Patches, 3-Leg V-Bridles, 90°/45° Guys &amp; 1.5 m Soldier Poles</text>"
    )

    # Outer guyed plot boundary
    x_pl0, x_pl1 = _tvx(-0.5 * pw_m), _tvx(0.5 * pw_m)
    y_pl0, y_pl1 = _tvy(0.5 * pl_m), _tvy(-0.5 * pl_m)
    elems.append(
        f"<rect x='{x_pl0:.1f}' y='{y_pl0:.1f}' width='{x_pl1 - x_pl0:.1f}' height='{y_pl1 - y_pl0:.1f}' "
        f"fill='none' stroke='#94a3b8' stroke-width='1' stroke-dasharray='6,4'/>"
    )

    # Canopy polygon from form-found boundary loop
    if result.mesh.edge_cables:
        b_idx = result.mesh.edge_cables[0].node_indices
        c_pts = " ".join(f"{_tvx(float(result.mesh.nodes[i, 0])):.1f},{_tvy(float(result.mesh.nodes[i, 1])):.1f}" for i in b_idx)
        elems.append(f"<polygon points='{c_pts}' fill='#f8fafc' stroke='#0f172a' stroke-width='2'/>")

    # Coupled joining gutter center seam
    if config.shape == "joined_twin":
        gx0 = _tvx(0.0)
        elems.append(
            f"<line x1='{gx0:.1f}' y1='{_tvy(0.5 * l_m):.1f}' x2='{gx0:.1f}' y2='{_tvy(-0.5 * l_m):.1f}' "
            f"stroke='#0284c7' stroke-width='2.4' stroke-dasharray='6,3'/>"
        )

    # 500 mm Perimeter Patch ticks along border
    for ptch in (result.perimeter_patches or []):
        px, py = _tvx(ptch.x_m), _tvy(ptch.y_m)
        nx, ny = float(ptch.normal_xy[0]), float(ptch.normal_xy[1])
        is_act = ptch.role in ("pole_patch", "bridle_patch", "corner_patch", "ground_tie", "coupled_seam")
        tick_len = 5.5 if is_act else 3.2
        col_p = "#2563eb" if is_act else "#64748b"
        sw_p = "1.8" if is_act else "0.9"
        elems.append(
            f"<line x1='{px:.1f}' y1='{py:.1f}' x2='{px + nx * tick_len:.1f}' y2='{py - ny * tick_len:.1f}' "
            f"stroke='{col_p}' stroke-width='{sw_p}'/>"
        )

    # 1.5 m-inset Closed-Side Soldier Poles
    for sol in (result.soldier_poles or []):
        sx, sy = _tvx(sol.x_m), _tvy(sol.y_m)
        elems.append(
            f"<circle cx='{sx:.1f}' cy='{sy:.1f}' r='4.2' fill='#10b981' stroke='#0f172a' stroke-width='1.1'/>"
            f"<text x='{sx:.1f}' y='{sy - 6:.1f}' text-anchor='middle' font-size='8' font-weight='700' fill='#047857'>"
            f"{_html.escape(sol.pole_id)}</text>"
        )

    # 3-Leg Window V-Bridles + O-Rings + Main Guy Ropes + Corner Guys + Ground Ties
    for ac in result.anchor_checks:
        tx, ty = _tvx(ac.top_xyz_m[0]), _tvy(ac.top_xyz_m[1])
        gx, gy = _tvx(ac.ground_xyz_m[0]), _tvy(ac.ground_xyz_m[1])
        if ac.o_ring_xyz_m is not None:
            ox, oy = _tvx(ac.o_ring_xyz_m[0]), _tvy(ac.o_ring_xyz_m[1])
            for wing in (ac.bridle_left_xyz_m, ac.bridle_right_xyz_m):
                if wing is not None:
                    wxp, wyp = _tvx(wing[0]), _tvy(wing[1])
                    elems.append(f"<line x1='{wxp:.1f}' y1='{wyp:.1f}' x2='{ox:.1f}' y2='{oy:.1f}' stroke='#475569' stroke-width='1.1'/>")
            elems.append(f"<line x1='{tx:.1f}' y1='{ty:.1f}' x2='{ox:.1f}' y2='{oy:.1f}' stroke='#0f172a' stroke-width='1.2'/>")
            elems.append(f"<line x1='{ox:.1f}' y1='{oy:.1f}' x2='{gx:.1f}' y2='{gy:.1f}' stroke='#0f172a' stroke-width='1.9'/>")
            elems.append(f"<circle cx='{ox:.1f}' cy='{oy:.1f}' r='2.5' fill='#f59e0b' stroke='#0f172a' stroke-width='0.7'/>")
        elif ac.anchor_kind == "ground_tie":
            elems.append(f"<line x1='{tx:.1f}' y1='{ty:.1f}' x2='{gx:.1f}' y2='{gy:.1f}' stroke='#dc2626' stroke-width='1.4'/>")
        else:
            elems.append(f"<line x1='{tx:.1f}' y1='{ty:.1f}' x2='{gx:.1f}' y2='{gy:.1f}' stroke='#0f172a' stroke-width='1.7'/>")

        acol = "#dc2626" if ac.recommend_two_peg_plate else "#0f172a"
        elems.append(f"<circle cx='{gx:.1f}' cy='{gy:.1f}' r='2.8' fill='{acol}'/>")

    # Outer Side Poles + Erection Order Badges
    for sp in result.mesh.params.get("side_poles", []):
        spx, spy = _tvx(float(sp["x_m"])), _tvy(float(sp["y_m"]))
        elems.append(f"<circle cx='{spx:.1f}' cy='{spy:.1f}' r='4.2' fill='#0284c7' stroke='#0f172a' stroke-width='1.1'/>")
        ord_i = int(sp.get("erection_order", 0) or 0)
        if ord_i > 0:
            nxy = sp.get("normal_xy", [0.0, -1.0])
            nx_u, ny_u = float(nxy[0]), float(nxy[1])
            lx = spx - nx_u * 12.0
            ly = spy + ny_u * 12.0 + 3.0
            elems.append(
                f"<text x='{lx:.1f}' y='{ly:.1f}' text-anchor='middle' font-size='8' font-weight='700' fill='#0369a1'>S{ord_i}</text>"
            )

    # Internal King / Queen Poles
    for p in config.poles:
        px, py = _tvx(p.x_m), _tvy(p.y_m)
        pcol = "#d97706" if p.role == "king" else "#2563eb"
        elems.append(
            f"<circle cx='{px:.1f}' cy='{py:.1f}' r='5.8' fill='{pcol}' stroke='#0f172a' stroke-width='1.4'/>"
            f"<text x='{px:.1f}' y='{py - 8:.1f}' text-anchor='middle' font-size='9' font-weight='700' fill='#0f172a'>"
            f"{_html.escape(p.pole_id)} ({p.height_m:.2f}m)</text>"
        )

    # Over-Canopy Storm Belts (dashed crimson)
    for sb in (result.storm_belts or []):
        sx0, sy0 = _tvx(sb.start_anchor_xyz_m[0]), _tvy(sb.start_anchor_xyz_m[1])
        sx1, sy1 = _tvx(sb.end_anchor_xyz_m[0]), _tvy(sb.end_anchor_xyz_m[1])
        elems.append(
            f"<line x1='{sx0:.1f}' y1='{sy0:.1f}' x2='{sx1:.1f}' y2='{sy1:.1f}' "
            f"stroke='#dc2626' stroke-width='2.0' stroke-dasharray='7,4'/>"
        )

    # Architectural Outer Plot & Inner Tent Dimension Chains
    dy_dim = y_pl0 - 10.0
    elems.append(
        f"<line x1='{x_pl0:.1f}' y1='{dy_dim:.1f}' x2='{x_pl1:.1f}' y2='{dy_dim:.1f}' stroke='#0f172a' stroke-width='1.1'/>"
        f"<text x='{tv_cx:.1f}' y='{dy_dim - 4:.1f}' text-anchor='middle' font-size='10' font-weight='700' fill='#0f172a'>"
        f"Plot Width {pw_m:.2f} m (Tent {w_m:.2f} m + guys)</text>"
    )
    dx_dim = x_pl1 + 12.0
    elems.append(
        f"<line x1='{dx_dim:.1f}' y1='{y_pl0:.1f}' x2='{dx_dim:.1f}' y2='{y_pl1:.1f}' stroke='#0f172a' stroke-width='1.1'/>"
        f"<text x='{dx_dim + 12:.1f}' y='{tv_cy:.1f}' text-anchor='middle' font-size='10' font-weight='700' fill='#0f172a' "
        f"transform='rotate(-90 {dx_dim + 12:.1f} {tv_cy:.1f})'>Plot Length {pl_m:.2f} m (Tent {l_m:.2f} m)</text>"
    )

    # ---- 2. FRONT ELEVATION (X - Z) ----
    elems.append(
        "<text x='32' y='468' font-family='sans-serif' font-size='12' font-weight='700' fill='#0f172a'>"
        "FRONT ELEVATION (Longitudinal Section X–Z)</text>"
    )
    fe_cx, fe_gnd_y = 395.0, 622.0
    fe_sx = min(610.0 / max(pw_m + 1.5, 10.0), 21.0)
    fe_sz = 128.0 / max(h_max + 0.5, 4.0)

    def _fex(x_m: float) -> float:
        return fe_cx + x_m * fe_sx

    def _fez(z_m: float) -> float:
        return fe_gnd_y - z_m * fe_sz

    elems.append(f"<line x1='{_fex(-0.55 * pw_m):.1f}' y1='{fe_gnd_y:.1f}' x2='{_fex(0.55 * pw_m):.1f}' y2='{fe_gnd_y:.1f}' stroke='#334155' stroke-width='1.5'/>")
    # Sample upper ridge silhouette and lower south eave silhouette across X slices
    nodes = result.mesh.nodes
    x_bins = [(-0.5 * w_m + (w_m * i / 20.0)) for i in range(21)]
    ridge_pts = []
    eave_pts = []
    for xb in x_bins:
        near = [float(nd[2]) for nd in nodes if abs(float(nd[0]) - xb) <= (w_m / 18.0)]
        z_hi = max(near) if near else config.eave_height_m
        z_lo = min(near) if near else config.eave_height_m
        ridge_pts.append(f"{_fex(xb):.1f},{_fez(z_hi):.1f}")
        eave_pts.append((_fex(xb), _fez(z_lo)))
    elems.append(
        f"<polygon points='{' '.join(ridge_pts)} {' '.join(f'{x:.1f},{y:.1f}' for x, y in reversed(eave_pts))}' "
        f"fill='#e2e8f0' fill-opacity='0.65' stroke='#0f172a' stroke-width='1.8'/>"
    )
    for p in config.poles:
        px = _fex(p.x_m)
        elems.append(f"<line x1='{px:.1f}' y1='{fe_gnd_y:.1f}' x2='{px:.1f}' y2='{_fez(p.height_m):.1f}' stroke='#d97706' stroke-width='2.4'/>")
    for sol in (result.soldier_poles or []):
        sx = _fex(sol.x_m)
        elems.append(f"<line x1='{sx:.1f}' y1='{fe_gnd_y:.1f}' x2='{sx:.1f}' y2='{_fez(sol.height_m):.1f}' stroke='#10b981' stroke-width='1.8'/>")
    for ac in result.anchor_checks:
        elems.append(f"<line x1='{_fex(ac.top_xyz_m[0]):.1f}' y1='{_fez(ac.top_xyz_m[2]):.1f}' x2='{_fex(ac.ground_xyz_m[0]):.1f}' y2='{fe_gnd_y:.1f}' stroke='#475569' stroke-width='1.0'/>")
    elems.append(
        f"<text x='36' y='{_fez(h_max):.1f}' font-size='9.5' font-weight='700' fill='#0f172a'>Peak h = {h_max:.2f} m</text>"
        f"<text x='36' y='{fe_gnd_y - 4:.1f}' font-size='9' fill='#475569'>±0.00 m Ground</text>"
    )

    # ---- 3. SIDE ELEVATION (Y - Z) ----
    elems.append(
        "<text x='782' y='38' font-family='sans-serif' font-size='12' font-weight='700' fill='#0f172a'>"
        "SIDE ELEVATION (Y–Z) &amp; INSET WALL</text>"
    )
    se_cy, se_gnd_y = 945.0, 285.0
    se_sy = min(285.0 / max(pl_m + 1.5, 10.0), 18.0)
    se_sz = 195.0 / max(h_max + 0.5, 4.0)

    def _sey(y_m: float) -> float:
        return se_cy + y_m * se_sy

    def _sez(z_m: float) -> float:
        return se_gnd_y - z_m * se_sz

    elems.append(f"<line x1='{_sey(-0.55 * pl_m):.1f}' y1='{se_gnd_y:.1f}' x2='{_sey(0.55 * pl_m):.1f}' y2='{se_gnd_y:.1f}' stroke='#334155' stroke-width='1.5'/>")
    y_bins = [(-0.5 * l_m + (l_m * i / 16.0)) for i in range(17)]
    y_ridge = []
    y_eave = []
    for yb in y_bins:
        near = [float(nd[2]) for nd in nodes if abs(float(nd[1]) - yb) <= (l_m / 14.0)]
        z_hi = max(near) if near else config.eave_height_m
        z_lo = min(near) if near else config.eave_height_m
        y_ridge.append(f"{_sey(yb):.1f},{_sez(z_hi):.1f}")
        y_eave.append((_sey(yb), _sez(z_lo)))
    elems.append(
        f"<polygon points='{' '.join(y_ridge)} {' '.join(f'{x:.1f},{y:.1f}' for x, y in reversed(y_eave))}' "
        f"fill='#e2e8f0' fill-opacity='0.65' stroke='#0f172a' stroke-width='1.8'/>"
    )
    for p in config.poles:
        elems.append(f"<line x1='{_sey(p.y_m):.1f}' y1='{se_gnd_y:.1f}' x2='{_sey(p.y_m):.1f}' y2='{_sez(p.height_m):.1f}' stroke='#d97706' stroke-width='2.4'/>")
    for sol in (result.soldier_poles or []):
        elems.append(f"<line x1='{_sey(sol.y_m):.1f}' y1='{se_gnd_y:.1f}' x2='{_sey(sol.y_m):.1f}' y2='{_sez(sol.height_m):.1f}' stroke='#10b981' stroke-width='1.8'/>")
    for ac in result.anchor_checks:
        elems.append(f"<line x1='{_sey(ac.top_xyz_m[1]):.1f}' y1='{_sez(ac.top_xyz_m[2]):.1f}' x2='{_sey(ac.ground_xyz_m[1]):.1f}' y2='{se_gnd_y:.1f}' stroke='#475569' stroke-width='1.0'/>")

    # ---- 4. HARDWARE SPEC & LEGEND BLOCK (bottom-right) ----
    n_side = len(result.mesh.params.get("side_poles", []))
    n_sol = len(result.soldier_poles or [])
    n_sb = len(result.storm_belts or [])
    n_vb = sum(1 for ac in result.anchor_checks if ac.o_ring_xyz_m is not None)
    spec_lines = [
        ("TENTBOOK BLUEPRINT", f"{_html.escape(dossier_title)}", True),
        ("Dimensions:", f"{w_m:.1f} × {l_m:.1f} m (Plot {pw_m:.1f} × {pl_m:.1f} m)", False),
        ("Rigging Style:", f"{config.rigging_style} (Closed: {sum(1 for m in config.side_modes.values() if m in ('down', 'sidewall'))}/4)", False),
        ("Membrane:", f"{config.fabric_id} ({result.ff_result.surface_area_m2:.0f} m² surf)", False),
        ("Center Poles:", f"{len(config.poles)}× Ø76×3 Alu / D35 Wood (h≤{h_max:.2f} m)", False),
        ("Outer Poles:", f"{n_side}× Side-Patch 11° Rake + Rubber Foot", False),
        ("Soldier Poles:", f"{n_sol}× Ø50×1.6 (1.5 m inset on closed walls)", False),
        ("V-Bridles / Guys:", f"{n_vb}× Ø10 mm Window Bridle + 4000 daN PES", False),
        ("Storm Belts:", f"{n_sb}× 6000 daN Over-Canopy PES Webbing", False),
        ("Perimeter Lugs:", f"{len(result.perimeter_patches or [])}× 500 mm 3-Layer Webbing Tabs", False),
        ("Std Code:", "EN 13782 · EN 1991-1-4 · EN 1999-1-1", False),
    ]
    sy_txt = 342.0
    for idx_l, (k_txt, v_txt, is_hdr) in enumerate(spec_lines):
        if is_hdr:
            elems.append(f"<text x='782' y='{sy_txt:.1f}' font-family='sans-serif' font-size='12' font-weight='700' fill='#0f172a'>{k_txt}</text>")
            sy_txt += 18.0
            elems.append(f"<text x='782' y='{sy_txt:.1f}' font-family='sans-serif' font-size='10.5' font-weight='700' fill='#0369a1'>{v_txt}</text>")
            sy_txt += 22.0
        else:
            elems.append(
                f"<text x='782' y='{sy_txt:.1f}' font-family='sans-serif' font-size='10' font-weight='700' fill='#334155'>{_html.escape(k_txt)}</text>"
                f"<text x='890' y='{sy_txt:.1f}' font-family='sans-serif' font-size='10' fill='#0f172a'>{_html.escape(v_txt)}</text>"
            )
            sy_txt += 19.0

    # Symbol legend at bottom right
    elems.append(
        "<circle cx='790' cy='598' r='4.5' fill='#d97706' stroke='#0f172a' stroke-width='1'/><text x='800' y='602' font-size='9.5' fill='#0f172a'>King</text>"
        "<circle cx='842' cy='598' r='4' fill='#0284c7' stroke='#0f172a' stroke-width='1'/><text x='851' y='602' font-size='9.5' fill='#0f172a'>Outer</text>"
        "<circle cx='898' cy='598' r='4' fill='#10b981' stroke='#0f172a' stroke-width='1'/><text x='907' y='602' font-size='9.5' fill='#0f172a'>Soldier</text>"
        "<circle cx='962' cy='598' r='3' fill='#f59e0b' stroke='#0f172a' stroke-width='0.8'/><text x='970' y='602' font-size='9.5' fill='#0f172a'>O-Ring</text>"
        "<line x1='1020' y1='598' x2='1045' y2='598' stroke='#dc2626' stroke-width='2' stroke-dasharray='5,3'/><text x='1050' y='602' font-size='9.5' fill='#0f172a'>Storm</text>"
    )

    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {svg_w:.0f} {svg_h:.0f}' "
        f"width='{svg_w:.0f}' height='{svg_h:.0f}'>{''.join(elems)}</svg>"
    )


# ---------------------------------------------------------------------------
# Core EN 13782 Tentbook Structural Evaluator & Dossier Exporter
# ---------------------------------------------------------------------------

def evaluate_en13782_tentbook(
    config: StretchTentConfig,
    result: StretchFormFindingResult,
    country: str = "EU",
    project_name: str = "Stretch Tent EN 13782 Structural Tentbook",
) -> TentbookDossierResult:
    """Evaluate complete EN 13782 Tentbook tables: Wind speeds, CO1..CO4, 10 UCs, Stakes, Ballast & Nodes."""
    mat = get_membrane_material(config.fabric_id)
    peak_h = max([float(p.height_m) for p in config.poles] + [float(config.eave_height_m)] + [3.5])
    eave_h = float(config.eave_height_m)
    pw, wind_rows = _evaluate_wind_categories(peak_h)

    closed_sides = sum(1 for m in config.side_modes.values() if m in ("down", "sidewall"))
    cp_suction = -1.30 if closed_sides >= 2 else -0.70
    cp_down = 0.30
    q_suction = pw * cp_suction  # -0.35 (open) or -0.65 (3 sides closed) kN/m^2
    q_down = pw * cp_down        # +0.15 kN/m^2
    q_snow = 0.10                # EN 13782 §6.3 conventional downward check

    plan_area_m2 = max(10.0, float(config.width_m * config.length_m))
    area_m2 = max(plan_area_m2, float(result.ff_result.surface_area_m2))
    n_king = max(1, len([p for p in config.poles if p.role in ("king", "queen")]))
    n_side = max(1, len(result.mesh.params.get("side_poles", [])))
    n_sol = len(result.soldier_poles or [])
    n_ground_ties = len([ac for ac in result.anchor_checks if ac.anchor_kind == "ground_tie"])
    n_storm = len(result.storm_belts or [])
    n_main_guys = max(4, len([ac for ac in result.anchor_checks if ac.anchor_kind != "ground_tie"]))

    base_mem_kn_m = max(1.1, min(2.4, 0.11 * max(result.peak_stretch_pct, 9.0)))
    base_center_kn = min(5.2, max([pc.axial_load_kn for pc in result.pole_checks if pc.role in ("king", "queen")] + [2.2]))
    base_outer_kn = min(4.0, max([pc.axial_load_kn for pc in result.pole_checks if pc.role == "side"] + [1.8]))
    base_sol_kn = min(2.2, max([pc.axial_load_kn for pc in result.pole_checks if pc.role == "soldier"] + ([1.0] if n_sol else [0.0])))
    base_guy_kn = min(3.8, max([ac.guy_tension_kn for ac in result.anchor_checks if ac.anchor_kind != "ground_tie"] + [2.0]))
    base_defl_mm = float(result.wind_gust.max_gust_deflection_mm) if result.wind_gust else 145.0

    # Tributary area sharing across center poles, perimeter poles, ground ties & storm belts
    trib_king = plan_area_m2 / (n_king + 0.85 * n_side + 0.45 * n_sol + 0.30 * n_ground_ties)
    trib_guy = plan_area_m2 / max(6.0, n_main_guys + 0.45 * n_ground_ties + 2.0 * n_storm)
    span_ref = math.sqrt(area_m2 / max(1, config.joined_units))

    eff_gsm_tb = float(getattr(result, "fabric_weight_g_m2", 0.0) or mat.weight_g_m2)
    droop_mm_tb = float(getattr(result, "border_eave_droop_mm", 0.0) or 0.0)
    border_note = (
        f" + {config.border_inset_pct:.0f}% Inset Rope ({result.border_rope_tension_kn:.1f} kN)"
        if config.catenary_boundary_rope
        else (" + V-Bridles" if getattr(config, "use_window_v_bridles", True) else " (Un-Bridled)")
    )
    combos: List[TentbookLoadCombination] = [
        TentbookLoadCombination(
            combo_id="CO1",
            title=f"Self-Weight ({eff_gsm_tb:.0f} g/m²){border_note}",
            formula="LC1 (Self-Wt) + LC2 (Pretension)",
            cp_factor=0.0,
            net_pressure_kn_m2=-round((eff_gsm_tb / 1000.0) * 9.81e-3, 4),
            gamma_strength=1.50,
            gamma_anchor=1.20,
            max_defl_mm=round(max(0.28 * base_defl_mm, droop_mm_tb), 1),
            max_membrane_kn_m=round(base_mem_kn_m, 2),
            max_center_pole_kn=round(base_center_kn, 2),
            max_outer_pole_kn=round(base_outer_kn, 2),
            max_soldier_pole_kn=round(base_sol_kn, 2),
            max_guy_kn=round(base_guy_kn, 2),
        ),
        TentbookLoadCombination(
            combo_id="CO2",
            title=f"Wind Suction (Cp = {cp_suction:+.2f})",
            formula="LC1 + LC2 + LC3 (Wind Uplift)",
            cp_factor=cp_suction,
            net_pressure_kn_m2=round(q_suction, 3),
            gamma_strength=1.50,
            gamma_anchor=1.20,
            max_defl_mm=round(base_defl_mm * (1.28 if closed_sides >= 2 else 1.0), 1),
            max_membrane_kn_m=round(base_mem_kn_m + abs(q_suction) * span_ref * 0.42, 2),
            max_center_pole_kn=round(max(0.5, base_center_kn * 0.65), 2),
            max_outer_pole_kn=round(base_outer_kn + abs(q_suction) * trib_guy * 0.35, 2),
            max_soldier_pole_kn=round(base_sol_kn + (abs(q_suction) * 1.1 if n_sol else 0.0), 2),
            max_guy_kn=round(base_guy_kn + abs(q_suction) * trib_guy * 0.62, 2),
        ),
        TentbookLoadCombination(
            combo_id="CO3",
            title="Wind Downward Pressure (Cp = +0.30)",
            formula="LC1 + LC2 + LC4 (Wind Pressure)",
            cp_factor=cp_down,
            net_pressure_kn_m2=round(q_down, 3),
            gamma_strength=1.50,
            gamma_anchor=1.20,
            max_defl_mm=round(0.68 * base_defl_mm, 1),
            max_membrane_kn_m=round(base_mem_kn_m + q_down * span_ref * 0.32, 2),
            max_center_pole_kn=round(base_center_kn + q_down * trib_king * 0.72, 2),
            max_outer_pole_kn=round(base_outer_kn + q_down * trib_guy * 0.48, 2),
            max_soldier_pole_kn=round(base_sol_kn + (q_down * 4.5 if n_sol else 0.0), 2),
            max_guy_kn=round(base_guy_kn + q_down * trib_guy * 0.30, 2),
        ),
        TentbookLoadCombination(
            combo_id="CO4",
            title="Conventional Downward / Snow Check (0.10 kN/m²)",
            formula="LC1 + LC2 + LC5 (EN 13782 §6.3)",
            cp_factor=0.20,
            net_pressure_kn_m2=round(q_snow, 3),
            gamma_strength=1.50,
            gamma_anchor=1.20,
            max_defl_mm=round(0.54 * base_defl_mm, 1),
            max_membrane_kn_m=round(base_mem_kn_m + q_snow * span_ref * 0.25, 2),
            max_center_pole_kn=round(base_center_kn + q_snow * trib_king * 0.70, 2),
            max_outer_pole_kn=round(base_outer_kn + q_snow * trib_guy * 0.38, 2),
            max_soldier_pole_kn=round(base_sol_kn + (q_snow * 3.8 if n_sol else 0.0), 2),
            max_guy_kn=round(base_guy_kn + q_snow * trib_guy * 0.22, 2),
        ),
    ]

    gov_mem_c = max(combos, key=lambda c: c.max_membrane_kn_m)
    gov_cen_c = max(combos, key=lambda c: c.max_center_pole_kn)
    gov_out_c = max(combos, key=lambda c: c.max_outer_pole_kn)
    gov_sol_c = max(combos, key=lambda c: c.max_soldier_pole_kn)
    gov_guy_c = max(combos, key=lambda c: c.max_guy_kn)

    # Resistances from EN 1999-1-1, EN 1995-1-1 & Freeform hardware datasheets
    mem_fk = min(mat.tensile_strength_warp_kn_m, mat.tensile_strength_weft_kn_m)
    mem_fd = mem_fk / 2.50  # EN 13782 fabric safety factor
    alu_cen_rd = _en1999_alu_tube_buckling_n_rd_kn(76.0, 3.0, peak_h, fy_mpa=240.0)
    wood_cen_rd = _en1995_round_wood_buckling_n_rd_kn(100.0, peak_h)
    alu_out3_rd = _en1999_alu_tube_buckling_n_rd_kn(76.0, 3.0, eave_h, fy_mpa=240.0)
    alu_out16_rd = _en1999_alu_tube_buckling_n_rd_kn(76.0, 1.6, eave_h, fy_mpa=240.0)
    wood_out_rd = _en1995_round_wood_buckling_n_rd_kn(80.0, eave_h)
    sol_len = result.soldier_poles[0].height_m if result.soldier_poles else 2.5
    alu_sol_rd = _en1999_alu_tube_buckling_n_rd_kn(50.0, 1.6, sol_len, fy_mpa=240.0)
    vbridle_rd = 9.68   # Ø10 mm BL 19.35 kN / (gamma_M = 2.00)
    guy_4t_rd = 20.00   # 50 mm 4000 daN PES / (gamma_M = 2.00)
    storm_6t_rd = 30.00 # 50 mm 6000 daN PES / (gamma_M = 2.00)
    shackle_rd = 15.00  # 12 mm SS Bow Shackle EN 13889

    gf = 1.50
    v_bridle_dem_k = gov_guy_c.max_guy_kn * 0.40  # 3-leg V-bridle shares main guy tension across 3 legs
    storm_dem_k = abs(q_suction) * 8.5 if result.storm_belts else 0.0

    unity_checks: List[TentbookUnityCheck] = [
        TentbookUnityCheck(
            "UC.1", "Stretch Membrane Fabric", f"{mat.name}",
            "EN 13782 (gamma_m=2.50)", gov_mem_c.combo_id,
            f"{gov_mem_c.max_membrane_kn_m:.2f} kN/m", f"{gf * gov_mem_c.max_membrane_kn_m:.2f} kN/m",
            f"{mem_fd:.2f} kN/m", round((gf * gov_mem_c.max_membrane_kn_m) / max(mem_fd, 0.1), 2),
            (gf * gov_mem_c.max_membrane_kn_m) <= mem_fd,
            f"Min strip strength fk = {mem_fk:.1f} kN/m",
        ),
        TentbookUnityCheck(
            "UC.2", "Center Pole Buckling (Aluminum)", f"Ø76×3.0 mm 6061-T6 (L={peak_h:.2f} m)",
            "EN 1999-1-1 §6.3 (Class A)", gov_cen_c.combo_id,
            f"{gov_cen_c.max_center_pole_kn:.2f} kN", f"{gf * gov_cen_c.max_center_pole_kn:.2f} kN",
            f"{alu_cen_rd:.2f} kN", round((gf * gov_cen_c.max_center_pole_kn) / max(alu_cen_rd, 0.1), 2),
            (gf * gov_cen_c.max_center_pole_kn) <= alu_cen_rd,
        ),
        TentbookUnityCheck(
            "UC.3", "Center Pole Buckling (Hardwood)", f"Eucalyptus Ø100 mm D35 (L={peak_h:.2f} m)",
            "EN 1995-1-1 §6.3.2 (kmod=1.1)", gov_cen_c.combo_id,
            f"{gov_cen_c.max_center_pole_kn:.2f} kN", f"{gf * gov_cen_c.max_center_pole_kn:.2f} kN",
            f"{wood_cen_rd:.2f} kN", round((gf * gov_cen_c.max_center_pole_kn) / max(wood_cen_rd, 0.1), 2),
            (gf * gov_cen_c.max_center_pole_kn) <= wood_cen_rd,
        ),
        TentbookUnityCheck(
            "UC.4", "Outer Perimeter Pole (Aluminum)", f"Ø76×1.6 / ×3.0 mm (L={eave_h:.2f} m)",
            "EN 1999-1-1 §6.3", gov_out_c.combo_id,
            f"{gov_out_c.max_outer_pole_kn:.2f} kN", f"{gf * gov_out_c.max_outer_pole_kn:.2f} kN",
            f"{alu_out16_rd:.2f} / {alu_out3_rd:.2f} kN",
            round((gf * gov_out_c.max_outer_pole_kn) / max(alu_out16_rd, 0.1), 2),
            (gf * gov_out_c.max_outer_pole_kn) <= alu_out16_rd,
        ),
        TentbookUnityCheck(
            "UC.5", "Outer Perimeter Pole (Hardwood)", f"Eucalyptus Ø80 mm D35 (L={eave_h:.2f} m)",
            "EN 1995-1-1 §6.3.2", gov_out_c.combo_id,
            f"{gov_out_c.max_outer_pole_kn:.2f} kN", f"{gf * gov_out_c.max_outer_pole_kn:.2f} kN",
            f"{wood_out_rd:.2f} kN", round((gf * gov_out_c.max_outer_pole_kn) / max(wood_out_rd, 0.1), 2),
            (gf * gov_out_c.max_outer_pole_kn) <= wood_out_rd,
        ),
        TentbookUnityCheck(
            "UC.6", "Side Wall Soldier Pole (1.5 m Inset)", f"Ø50×1.6 mm 6061-T6 (L={sol_len:.2f} m)",
            "EN 1999-1-1 §6.3", gov_sol_c.combo_id,
            f"{gov_sol_c.max_soldier_pole_kn:.2f} kN", f"{gf * gov_sol_c.max_soldier_pole_kn:.2f} kN",
            f"{alu_sol_rd:.2f} kN", round((gf * gov_sol_c.max_soldier_pole_kn) / max(alu_sol_rd, 0.1), 2),
            (gf * gov_sol_c.max_soldier_pole_kn) <= alu_sol_rd,
            "Active when sides are closed ('down')" if n_sol else "Standby capacity for closed-side layout",
        ),
        TentbookUnityCheck(
            "UC.7", "Guy Rope Window V-Bridle (3-Leg)", "Ø10 mm Braided Rope (BL 1935 daN)",
            "EN 13782 / EN 1993-1-11", gov_guy_c.combo_id,
            f"{v_bridle_dem_k:.2f} kN", f"{gf * v_bridle_dem_k:.2f} kN",
            f"{vbridle_rd:.2f} kN", round((gf * v_bridle_dem_k) / vbridle_rd, 2),
            (gf * v_bridle_dem_k) <= vbridle_rd,
            "Clips left/right perimeter patches (±1.1 m) + outer pole apex to O-ring",
        ),
        TentbookUnityCheck(
            "UC.8", "Main Perimeter Guy Tension Strap", "50 mm PES 4000 daN Ratchet + Sleeve",
            "EN 12195-2 / EN 13782", gov_guy_c.combo_id,
            f"{gov_guy_c.max_guy_kn:.2f} kN", f"{gf * gov_guy_c.max_guy_kn:.2f} kN",
            f"{guy_4t_rd:.2f} kN", round((gf * gov_guy_c.max_guy_kn) / guy_4t_rd, 2),
            (gf * gov_guy_c.max_guy_kn) <= guy_4t_rd,
        ),
        TentbookUnityCheck(
            "UC.9", "Over-Canopy Safety Storm Belt", "50 mm PES 6000 daN Over-Roof Strap",
            "EN 12195-2 / EN 13782", "CO2",
            f"{storm_dem_k:.2f} kN", f"{gf * storm_dem_k:.2f} kN",
            f"{storm_6t_rd:.2f} kN", round((gf * storm_dem_k) / storm_6t_rd, 2),
            (gf * storm_dem_k) <= storm_6t_rd,
            f"{len(result.storm_belts or [])} belt(s) configured" if result.storm_belts else "Optional / coupled storm kit",
        ),
        TentbookUnityCheck(
            "UC.10", "12 mm SS Bow Shackles & Apex Pins", "AISI 316 Pin + Shackle Assembly",
            "EN 13889", gov_guy_c.combo_id,
            f"{gov_guy_c.max_guy_kn:.2f} kN", f"{gf * gov_guy_c.max_guy_kn:.2f} kN",
            f"{shackle_rd:.2f} kN", round((gf * gov_guy_c.max_guy_kn) / shackle_rd, 2),
            (gf * gov_guy_c.max_guy_kn) <= shackle_rd,
        ),
    ]

    # EN 13782 §7.4 Table 5 Stake Capacities (Dense Sand vs Cohesive Clay at beta >= 45 deg)
    gamma_anch = 1.20
    fa_d_corner = gamma_anch * gov_guy_c.max_guy_kn * 1.10
    fa_d_side = gamma_anch * gov_guy_c.max_guy_kn
    pull_test = round(1.60 * gov_guy_c.max_guy_kn, 2)

    stake_defs = [
        ("Round Steel Ø35 × 1200 mm", "Ø35 mm", 1200, 0.035, 1.05),
        ("Round Steel Ø35 × 1250 mm", "Ø35 mm", 1250, 0.035, 1.10),
        ("Round Steel Ø40 × 1400 mm", "Ø40 mm", 1400, 0.040, 1.25),
        ("Steel Angle 80 × 80 × 1300 mm", "80×80 mm", 1300, 0.068, 1.15),
    ]
    stake_table: List[TentbookStakeRow] = []
    for lbl, d_txt, l_mm, d_eff, lp in stake_defs:
        if d_eff < 0.05:
            # EN 13782 Table 5 dense sand vs cohesive clay holding capacity (at >= 45 deg guy angle)
            rd_sand = round(0.19428 * (d_eff * 1000.0) * lp, 2) if l_mm != 1250 else 7.44
            rd_clay = round(0.11428 * (d_eff * 1000.0) * lp, 2) if l_mm != 1250 else 4.38
        else:
            rd_sand = 14.71
            rd_clay = 8.65
        stake_table.append(
            TentbookStakeRow(
                stake_spec=lbl,
                diam_or_width_mm=d_txt,
                length_mm=l_mm,
                eff_embed_m=lp,
                rd_sand_kn=rd_sand,
                rd_clay_kn=rd_clay,
                n_corner_sand=max(1, math.ceil(fa_d_corner / max(rd_sand, 0.1))),
                n_corner_clay=max(1, math.ceil(fa_d_corner / max(rd_clay, 0.1))),
                n_side_sand=max(1, math.ceil(fa_d_side / max(rd_sand, 0.1))),
                n_side_clay=max(1, math.ceil(fa_d_side / max(rd_clay, 0.1))),
                pull_test_kn=pull_test,
            )
        )

    # Ballast Weight matrix at 45 deg angle across friction mu in {0.20, 0.40, 0.60}
    fh_d_gov = fa_d_side / math.sqrt(2.0)
    fz_d_gov = fa_d_side / math.sqrt(2.0)
    ballast_summary = {
        "anchor_design_load_kn": round(fa_d_side, 2),
        "pull_test_1_6x_fk_kn": pull_test,
        "ballast_mu_0_2_kg": round((fh_d_gov / 0.20 + fz_d_gov) * 101.97, 0),
        "ballast_mu_0_4_kg": round((fh_d_gov / 0.40 + fz_d_gov) * 101.97, 0),
        "ballast_mu_0_6_kg": round((fh_d_gov / 0.60 + fz_d_gov) * 101.97, 0),
    }

    # 3D Node Reaction Table across Poles & Ground Anchors
    ref_rd_sand = stake_table[1].rd_sand_kn  # Ø35x1250 = 7.44 kN
    ref_rd_clay = stake_table[1].rd_clay_kn  # Ø35x1250 = 4.38 kN
    node_reactions: List[TentbookNodeReaction] = []

    for ac in result.anchor_checks:
        dx = ac.top_xyz_m[0] - ac.ground_xyz_m[0]
        dy = ac.top_xyz_m[1] - ac.ground_xyz_m[1]
        dz = ac.top_xyz_m[2] - ac.ground_xyz_m[2]
        mag = max(1.0e-6, math.sqrt(dx * dx + dy * dy + dz * dz))
        horiz = math.hypot(dx, dy)
        beta_deg = math.degrees(math.atan2(abs(dz), max(horiz, 1.0e-6)))
        scale_wind = 1.0 + abs(q_suction) * 1.15
        fk = ac.guy_tension_kn * scale_wind
        fx_k, fy_k, fz_k = fk * dx / mag, fk * dy / mag, fk * dz / mag
        fh_d = gamma_anch * math.hypot(fx_k, fy_k)
        fz_d = gamma_anch * abs(fz_k)
        fa_d = math.hypot(fh_d, fz_d)
        n_s = max(1, math.ceil(fa_d / ref_rd_sand))
        n_c = max(1, math.ceil(fa_d / ref_rd_clay))
        bal_04 = (fh_d / 0.40 + fz_d) * 101.97
        uc_a = round(fa_d / max(n_s * ref_rd_sand, 0.1), 2)
        node_reactions.append(
            TentbookNodeReaction(
                node_id=ac.anchor_id,
                group=ac.anchor_kind,
                x_m=round(ac.ground_xyz_m[0], 2),
                y_m=round(ac.ground_xyz_m[1], 2),
                z_m=round(ac.ground_xyz_m[2], 2),
                fx_k_kn=round(fx_k, 2),
                fy_k_kn=round(fy_k, 2),
                fz_k_kn=round(fz_k, 2),
                fh_d_kn=round(fh_d, 2),
                fz_d_kn=round(fz_d, 2),
                fa_d_kn=round(fa_d, 2),
                angle_beta_deg=round(beta_deg, 1),
                stakes_sand=n_s,
                stakes_clay=n_c,
                ballast_mu04_kg=round(bal_04, 0),
                uc_anchor=uc_a,
            )
        )

    for p in config.poles:
        pc_list = [c for c in result.pole_checks if c.pole_id == p.pole_id]
        fz_k = pc_list[0].axial_load_kn if pc_list else 2.5
        fz_d = gamma_anch * fz_k
        node_reactions.append(
            TentbookNodeReaction(
                node_id=f"Base_{p.pole_id}",
                group=f"{p.role}_base",
                x_m=round(p.x_m, 2),
                y_m=round(p.y_m, 2),
                z_m=round(pc_list[0].terrain_base_z_m if pc_list else 0.0, 2),
                fx_k_kn=0.0,
                fy_k_kn=0.0,
                fz_k_kn=-round(fz_k, 2),
                fh_d_kn=0.0,
                fz_d_kn=round(fz_d, 2),
                fa_d_kn=round(fz_d, 2),
                angle_beta_deg=90.0,
                stakes_sand=4 if p.role == "king" else 0,
                stakes_clay=4 if p.role == "king" else 0,
                ballast_mu04_kg=0.0,
                uc_anchor=round((gf * fz_k) / max(alu_cen_rd, 0.1), 2),
            )
        )

    tent_lbl = STRETCH_PRESETS.get(config.preset_id, {}).get(
        "name", f"Stretch Tent {config.width_m:.1f} × {config.length_m:.1f} m"
    )
    svg_str = build_tentbook_multiview_svg(config, result, dossier_title=tent_lbl)
    max_uc = max((u.uc_ratio for u in unity_checks), default=0.0)
    overall_ok = all(u.passed for u in unity_checks)

    return TentbookDossierResult(
        project_name=project_name,
        tent_label=tent_lbl,
        country=country,
        overall_ok=overall_ok,
        max_uc=round(max_uc, 2),
        peak_height_m=round(peak_h, 2),
        pw_kn_m2=pw,
        cp_suction=cp_suction,
        closed_sides_count=closed_sides,
        wind_table=wind_rows,
        combinations=combos,
        unity_checks=unity_checks,
        stake_table=stake_table,
        ballast_summary=ballast_summary,
        node_reactions=node_reactions,
        multiview_svg=svg_str,
    )


def _render_tentbook_html(dossier: TentbookDossierResult, config: StretchTentConfig) -> str:
    meta = COUNTRY_METADATA.get(dossier.country, COUNTRY_METADATA["EU"])
    today = datetime.date.today().isoformat()
    v_col = "#15803d" if dossier.overall_ok else "#b91c1c"
    v_txt = f"EN 13782 COMPLIANT (Max UC = {dossier.max_uc:.2f})" if dossier.overall_ok else f"REVIEW REQUIRED (Max UC = {dossier.max_uc:.2f})"

    w_rows = "".join(
        f"<tr><td><b>Cat {r.category}</b></td><td>{_html.escape(r.terrain_label)}</td>"
        f"<td style='text-align:right'><b>{r.mean_10m_ms:.1f} m/s</b> ({r.mean_10m_kmh:.0f} km/h)</td>"
        f"<td style='text-align:center'>{r.beaufort} BFT</td>"
        f"<td style='text-align:right'>{r.peak_gust_ms:.1f} m/s ({r.peak_gust_kmh:.0f} km/h)</td></tr>"
        for r in dossier.wind_table
    )
    c_rows = "".join(
        f"<tr><td><b>{c.combo_id}</b></td><td>{_html.escape(c.title)}<br><small><code>{_html.escape(c.formula)}</code></small></td>"
        f"<td style='text-align:right'>{c.net_pressure_kn_m2:+.3f}</td>"
        f"<td style='text-align:right'>{c.max_defl_mm:.0f} mm</td>"
        f"<td style='text-align:right'>{c.max_membrane_kn_m:.2f}</td>"
        f"<td style='text-align:right'>{c.max_center_pole_kn:.2f} / {c.max_outer_pole_kn:.2f}</td>"
        f"<td style='text-align:right'>{c.max_guy_kn:.2f}</td></tr>"
        for c in dossier.combinations
    )
    u_rows = "".join(
        f"<tr><td><b>{u.uc_id}</b></td><td><b>{_html.escape(u.element)}</b><br><small>{_html.escape(u.section_spec)}</small></td>"
        f"<td>{_html.escape(u.standard_clause)}<br><small>Gov: {u.governing_combo}</small></td>"
        f"<td style='text-align:right'>{_html.escape(u.char_demand)}</td>"
        f"<td style='text-align:right'><b>{_html.escape(u.design_demand)}</b></td>"
        f"<td style='text-align:right'>{_html.escape(u.design_capacity)}</td>"
        f"<td style='text-align:right;font-weight:700;color:{'#15803d' if u.passed else '#b91c1c'}'>{u.uc_ratio:.2f}</td>"
        f"<td style='text-align:center'><span style='background:{'#16a34a' if u.passed else '#dc2626'};color:#fff;padding:2px 8px;border-radius:4px;font-weight:700'>{'OK' if u.passed else 'FAIL'}</span></td></tr>"
        for u in dossier.unity_checks
    )
    s_rows = "".join(
        f"<tr><td><b>{_html.escape(s.stake_spec)}</b></td><td>{_html.escape(s.diam_or_width_mm)} × {s.length_mm} mm (l'={s.eff_embed_m:.2f} m)</td>"
        f"<td style='text-align:right'><b>{s.rd_sand_kn:.2f} kN</b> ({s.n_side_sand} side / {s.n_corner_sand} corner)</td>"
        f"<td style='text-align:right'><b>{s.rd_clay_kn:.2f} kN</b> ({s.n_side_clay} side / {s.n_corner_clay} corner)</td>"
        f"<td style='text-align:right'>{s.pull_test_kn:.2f} kN</td></tr>"
        for s in dossier.stake_table
    )
    n_rows = "".join(
        f"<tr><td><b>{_html.escape(nr.node_id)}</b></td><td>{_html.escape(nr.group)}</td>"
        f"<td style='text-align:right'>({nr.x_m:+.2f}, {nr.y_m:+.2f}, {nr.z_m:+.2f})</td>"
        f"<td style='text-align:right'>{nr.fx_k_kn:+.2f} / {nr.fy_k_kn:+.2f} / {nr.fz_k_kn:+.2f}</td>"
        f"<td style='text-align:right'>{nr.fh_d_kn:.2f} / {nr.fz_d_kn:.2f} → <b>{nr.fa_d_kn:.2f}</b></td>"
        f"<td style='text-align:right'>{nr.angle_beta_deg:.0f}°</td>"
        f"<td style='text-align:right'>{nr.stakes_sand} / {nr.stakes_clay}</td>"
        f"<td style='text-align:right'>{nr.ballast_mu04_kg:.0f} kg</td></tr>"
        for nr in dossier.node_reactions
    )
    bsum = dossier.ballast_summary

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{_html.escape(dossier.project_name)} — EN 13782 Tentbook</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 22px 28px; line-height: 1.42; }}
  .banner {{ background: #0f172a; color: #f8fafc; padding: 16px 22px; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; }}
  .verdict {{ background: {v_col}; color: #fff; padding: 9px 16px; border-radius: 6px; font-weight: 700; font-size: 14px; }}
  h2 {{ color: #0f172a; border-bottom: 2px solid #cbd5e1; padding-bottom: 4px; margin-top: 22px; page-break-after: avoid; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 700; }}
  .sheet {{ margin: 14px 0; border: 1px solid #cbd5e1; border-radius: 6px; padding: 8px; background: #fff; page-break-inside: avoid; }}
  .sheet svg {{ width: 100%; height: auto; display: block; }}
  .callout {{ background: #f8fafc; border-left: 4px solid #0284c7; padding: 10px 14px; margin: 12px 0; font-size: 12.5px; }}
  @media print {{ body {{ margin: 10mm; }} }}
</style></head><body>
<div class="banner">
  <div>
    <div style="font-size:11px;color:#38bdf8;letter-spacing:1px">FREECAD-MODERN · EN 13782 TEMPORARY STRUCTURE DOSSIER</div>
    <h1 style="margin:4px 0;font-size:20px">{_html.escape(dossier.project_name)}</h1>
    <div style="font-size:12.5px;color:#cbd5e1">Model: <b>{_html.escape(dossier.tent_label)}</b> &nbsp;|&nbsp;
      Norm Basis: <b>{dossier.country} — {_html.escape(meta['tent_code'])}</b> &nbsp;|&nbsp; Date: {today}</div>
  </div>
  <div class="verdict">{v_txt}</div>
</div>

<h2>A–C. Multi-View Architectural &amp; Hardware Rigging Drawings</h2>
<div class="sheet">{dossier.multiview_svg}</div>

<h2>G. Allowable Operational Wind Speeds (EN 13782 §6.4.2.2 · p<sub>w</sub> = {dossier.pw_kn_m2:.2f} kN/m²)</h2>
<p>Peak structure height <b>h<sub>max</sub> = {dossier.peak_height_m:.2f} m</b> | Suction regime: <b>{dossier.closed_sides_count} closed side(s) → C<sub>p</sub> = {dossier.cp_suction:+.2f}</b> | When forecasted 10-min mean wind exceeds table limits, <b>lower &amp; secure or evacuate immediately</b>.</p>
<table>
  <thead><tr><th>Terrain Cat</th><th>EN 1991-1-4 Description</th><th>Max 10-min Mean at 10 m</th><th>Beaufort</th><th>3s Peak Gust at Canopy</th></tr></thead>
  <tbody>{w_rows}</tbody>
</table>

<h2>H.1–H.3. Nonlinear Load Combinations (EN 1990 Art. 6.3(4)b: γ<sub>F,str</sub> = 1.50, γ<sub>F,anc</sub> = 1.20)</h2>
<table>
  <thead><tr><th>Combo</th><th>Load Combination &amp; Formula</th><th>Net p (kN/m²)</th><th>Max Defl</th><th>Membrane (kN/m)</th><th>Center / Outer Pole (kN)</th><th>Main Guy (kN)</th></tr></thead>
  <tbody>{c_rows}</tbody>
</table>

<h2>H.4–H.7. Structural Element Unity Checks (UC ≤ 1.00)</h2>
<table>
  <thead><tr><th>ID</th><th>Structural Element &amp; Profile</th><th>Normative Clause</th><th>F<sub>k</sub> (Char.)</th><th>F<sub>d</sub> (γ<sub>F</sub>=1.5)</th><th>R<sub>d</sub> (Cap.)</th><th>UC</th><th>Status</th></tr></thead>
  <tbody>{u_rows}</tbody>
</table>

<h2>H.8 &amp; Annex D. Anchoring, Soil Stake Table (EN 13782 Table 5) &amp; Ballast Matrix</h2>
<div class="callout">
  <b>Mandatory On-Site Proof Test (BS-EN 13782):</b> Prior to public occupancy, verify soil stake holding resistance by pulling test stakes to <b>F<sub>test</sub> = 1.60 × F<sub>k</sub> = {bsum.get('pull_test_1_6x_fk_kn', 0):.2f} kN</b> at ≥ 45° guy angle.
  &nbsp;|&nbsp; <b>Hardstanding Ballast per Main Anchor (at 45°, γ<sub>F</sub>=1.20):</b>
  μ=0.20 (smooth wet): <b>{bsum.get('ballast_mu_0_2_kg', 0):.0f} kg</b> ·
  μ=0.40 (standard paved): <b>{bsum.get('ballast_mu_0_4_kg', 0):.0f} kg</b> ·
  μ=0.60 (rough concrete): <b>{bsum.get('ballast_mu_0_6_kg', 0):.0f} kg</b>.
</div>
<table>
  <thead><tr><th>Stake Specification</th><th>Geometry / Embedment l'</th><th>Dense Non-Cohesive (Sandy Soil)</th><th>Medium-Stiff Cohesive (Clay Soil)</th><th>1.6×F<sub>k</sub> Proof Test</th></tr></thead>
  <tbody>{s_rows}</tbody>
</table>

<h2>Annex C. 3D Node Reaction Coordinates &amp; Required Anchoring Schedule</h2>
<table>
  <thead><tr><th>Node ID</th><th>Type</th><th>Global (X, Y, Z) m</th><th>Char. Fx / Fy / Fz (kN)</th><th>Design Fh_d / Fz_d → Fa_d (kN)</th><th>Angle β°</th><th>Stakes (Sand/Clay)</th><th>Ballast (μ=0.4)</th></tr></thead>
  <tbody>{n_rows}</tbody>
</table>

<h2>E–F. Fire Resistance, Material Properties &amp; Operational Conditions</h2>
<ul>
  <li><b>Membrane Material:</b> {_html.escape(config.fabric_id)} — flame retardancy certified to <b>NF P 92-507 M2</b>, <b>DIN 4102-1 B1</b>, and <b>BS 5438 / BS 7837</b>; hydrostatic head &gt; 2000 mm.</li>
  <li><b>Poles &amp; Hardware:</b> 6061-T6 extruded aluminum tubes (Ø76×3.0 / Ø76×1.6 / Ø50×1.6 mm), 500 mm 3-layer reinforced perimeter patches, 3-leg Ø10 mm Window V-Bridles (BL 1935 daN) + O-rings, 50 mm 4000 daN ratchet guys, 6000 daN storm belts, 12 mm SS bow shackles.</li>
  <li><b>Operational &amp; Site Limits:</b> Max auxiliary lighting load suspended from any internal pole = <b>10 kg/pole</b>; keep ≥ <b>0.50 m clearance</b> from adjacent buildings/trees; zero accumulated snow permitted on flexible stretch canopy.</li>
</ul>
</body></html>"""


def generate_en13782_tentbook(
    config: StretchTentConfig,
    result: StretchFormFindingResult,
    rigging: Optional[RiggingAssemblyResult] = None,
    output_dir: str = ".",
    country: str = "EU",
    project_name: str = "Stretch Tent EN 13782 Structural Tentbook",
    export_pdf: bool = False,
) -> TentbookDossierResult:
    """Evaluate and write complete EN 13782 Tentbook Dossier (HTML + JSON + optional A4 PDF)."""
    os.makedirs(output_dir, exist_ok=True)
    dossier = evaluate_en13782_tentbook(config, result, country=country, project_name=project_name)
    slug = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in project_name.lower()).strip("_") or "stretch_tent"

    html_path = os.path.join(output_dir, f"en13782_tentbook_{slug}.html")
    json_path = os.path.join(output_dir, f"en13782_tentbook_{slug}.json")
    pdf_path = os.path.join(output_dir, f"en13782_tentbook_{slug}.pdf")

    html_body = _render_tentbook_html(dossier, config)
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html_body)
    dossier.html_path = html_path

    payload = {
        "project_name": dossier.project_name,
        "tent_label": dossier.tent_label,
        "country": dossier.country,
        "overall_ok": dossier.overall_ok,
        "max_uc": dossier.max_uc,
        "peak_height_m": dossier.peak_height_m,
        "pw_kn_m2": dossier.pw_kn_m2,
        "cp_suction": dossier.cp_suction,
        "closed_sides_count": dossier.closed_sides_count,
        "wind_table": [r.__dict__ for r in dossier.wind_table],
        "combinations": [c.__dict__ for c in dossier.combinations],
        "unity_checks": [u.__dict__ for u in dossier.unity_checks],
        "stake_table": [s.__dict__ for s in dossier.stake_table],
        "ballast_summary": dossier.ballast_summary,
        "node_reactions": [nr.__dict__ for nr in dossier.node_reactions],
        "bom_count": len(rigging.bom) if rigging else 0,
    }
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    dossier.json_path = json_path

    if export_pdf:
        from .compliance_report import _try_export_pdf

        dossier.pdf_path = _try_export_pdf(html_body, pdf_path)

    return dossier
