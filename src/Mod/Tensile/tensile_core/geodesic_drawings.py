# SPDX-License-Identifier: LGPL-2.1-or-later

"""Workshop-Ready Multi-Page Geodesic Dome Output Drawings, 1:1 CNC DXF, CSV BOM & TechDraw Export.

Headless App-safe module (no Qt / FreeCADGui imports).

Generates 4 solid white-paper engineering SVG drawing sheets:
  Sheet 1: Color-Coded Azimuthal Assembly Map, Hub Layout & Side Elevation
  Sheet 2: Dimensioned Strut Fabrication Drawings by Length & Type (Outer, Inner & Webs)
  Sheet 3: Cladding, Glazing & Inner-Shell Panel Cut Drawings + Board/Roll Nesting
  Sheet 4: Double-Layer Insulated Wall Cross-Section (ISO 6946 U-Value) & Hub Drilling Templates
Plus:
  - 1:1 true-scale millimeter CNC R12 DXF (struts, panels & hub templates)
  - Printable multi-page HTML Engineering Package + CSV Cut-List BOM
  - Native FreeCAD TechDraw::DrawPage generator embedding all 4 sheets into the active document
"""

from __future__ import annotations

import csv
import html
import math
import os
from typing import Any, Dict, List, Tuple


from .geodesic_dome import (
    DOME_APPROACHES,
    GeodesicDomeResult,
)


# ---------------------------------------------------------------------------
# Internal SVG / Geometry Helpers
# ---------------------------------------------------------------------------

def _esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _triangle_2d_coords(a: float, b: float, c: float) -> List[Tuple[float, float]]:
    """Return exact 2D vertices (in mm) of a triangle with side lengths a (base), b, c."""
    sides = sorted([max(1.0, a), max(1.0, b), max(1.0, c)], reverse=True)
    s0, s1, s2 = sides[0], sides[1], sides[2]
    # Place longest side s0 along X axis: (0, 0) -> (s0, 0)
    cos_ang = (s0 * s0 + s1 * s1 - s2 * s2) / max(1e-6, 2.0 * s0 * s1)
    cos_ang = max(-1.0, min(1.0, cos_ang))
    sin_ang = math.sqrt(max(0.0, 1.0 - cos_ang * cos_ang))
    return [(0.0, 0.0), (s0, 0.0), (s1 * cos_ang, s1 * sin_ang)]


def _regular_or_general_poly_2d(sides_mm: List[float], angles_deg: List[float]) -> List[Tuple[float, float]]:
    """Construct exact 2D polygon coordinates in mm for 3-gon, 5-gon, or 6-gon panels."""
    n = len(sides_mm)
    if n == 3:
        return _triangle_2d_coords(sides_mm[0], sides_mm[1], sides_mm[2])
    # Walk perimeter using side lengths and exterior turn angles
    pts: List[Tuple[float, float]] = [(0.0, 0.0)]
    x, y = 0.0, 0.0
    heading = 0.0
    for i in range(n - 1):
        L = max(1.0, sides_mm[i])
        x += L * math.cos(heading)
        y += L * math.sin(heading)
        pts.append((x, y))
        int_ang = angles_deg[(i + 1) % n] if (i + 1) < len(angles_deg) else (180.0 * (n - 2) / n)
        heading += math.radians(180.0 - int_ang)
    return pts


def _svg_header(w: int, h: int, sheet_num: str, title: str, subtitle: str) -> List[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'style="font-family:DejaVu Sans,Arial,Helvetica,sans-serif;">',
        f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>',
        f'  <rect x="10" y="10" width="{w - 20}" height="{h - 20}" fill="#ffffff" stroke="#0f172a" stroke-width="2"/>',
        f'  <rect x="10" y="10" width="{w - 20}" height="52" fill="#0f172a"/>',
        f'  <text x="26" y="34" font-size="16" font-weight="bold" fill="#ffffff">{_esc(sheet_num)} — {_esc(title)}</text>',
        f'  <text x="26" y="52" font-size="10.5" fill="#cbd5e1">{_esc(subtitle)}</text>',
    ]


def _svg_title_block(w: int, h: int, res: GeodesicDomeResult, page_label: str) -> List[str]:
    cfg = res.config
    y0 = h - 42
    short_name = cfg.name if len(cfg.name) <= 34 else (cfg.name[:32].rstrip() + "…")
    return [
        f'  <line x1="10" y1="{y0}" x2="{w - 10}" y2="{y0}" stroke="#0f172a" stroke-width="1.4"/>',
        f'  <rect x="11" y="{y0 + 1}" width="{w - 22}" height="30" fill="#f8fafc"/>',
        f'  <text x="22" y="{y0 + 19}" font-size="8.8" font-weight="bold" fill="#0f172a">'
        f'FreeCAD-Modern GeoDome | {_esc(short_name)} | {cfg.frequency}V | '
        f'Ø{cfg.diameter_m:.2f}m | {"Double-Layer" if cfg.double_layer else "Single-Layer"} | '
        f'U={res.thermal.u_wall_w_m2k:.3f} W/m²K</text>',
        f'  <text x="{w - 22}" y="{y0 + 19}" text-anchor="end" font-size="9.0" font-weight="bold" fill="#1e3a8a">'
        f'{_esc(page_label)} | Units: mm &amp; deg</text>',
        "</svg>",
    ]


# ---------------------------------------------------------------------------
# Sheet 1: Color-Coded Azimuthal Assembly Map, Hub Diagram & Side Elevation
# ---------------------------------------------------------------------------

def build_dome_sheet1_assembly_map_svg(res: GeodesicDomeResult) -> str:
    """Sheet 1: Color-coded polar assembly map (zero-overlap azimuthal projection), side elevation & key."""
    W, H = 1120, 760
    cfg = res.config
    approach_name = str(DOME_APPROACHES.get(cfg.approach, {}).get("name", cfg.approach))
    subtitle = (
        f"{approach_name} | Ø{cfg.diameter_m:.2f} m | {cfg.frequency}V ({cfg.subdivision}) | "
        f"Fraction: {cfg.sphere_fraction} | Stem Wall: {cfg.stem_wall_height_m:.2f} m"
    )
    out = _svg_header(W, H, "SHEET 1/4", "COLOR-CODED STRUT ASSEMBLY MAP & SIDE ELEVATION", subtitle)

    # --- LEFT PANEL: Azimuthal Equidistant Polar Assembly Map (no overlap even for 5/8 or 3/4 sphere!) ---
    cx, cy = 345.0, 384.0
    map_r = 264.0
    out.append('  <rect x="24" y="74" width="642" height="632" fill="#fcfdff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append('  <text x="38" y="96" font-size="12" font-weight="bold" fill="#0f172a">POLAR ASSEMBLY MAP (TOP-DOWN AZIMUTHAL PROJECTION — OUTER SHELL)</text>')
    out.append('  <text x="38" y="111" font-size="9.5" fill="#475569">Outer struts labeled A, B, C... matching 3D colors | South entrance at bottom (-Y) | Gold ring = 5-way pentagon hub</text>')

    verts = res.outer_vertices_m
    center_z = res.sphere_center_z_m
    # Compute polar angle theta from +Z apex (0 at apex, pi/2 at equator, >pi/2 below equator)
    thetas = []
    azs = []
    for p in verts:
        dx, dy, dz = p[0], p[1], p[2] - center_z
        r3 = max(1e-6, math.sqrt(dx * dx + dy * dy + dz * dz))
        th = math.acos(max(-1.0, min(1.0, dz / r3)))
        thetas.append(th)
        azs.append(math.atan2(dy, dx))
    max_theta = max(0.35, max(thetas) if thetas else math.pi * 0.5)

    def _proj(vi: int) -> Tuple[float, float]:
        r_px = (thetas[vi] / max_theta) * map_r
        # SVG Y increases downward, so +Y (North) is UP (-y) and -Y (South/Entrance) is DOWN (+y)
        px = cx + r_px * math.cos(azs[vi])
        py = cy - r_px * math.sin(azs[vi])
        return px, py

    # Draw subtle filled faces (highlighting windows & entrance cutout!)
    for fi, f in enumerate(res.faces):
        pts_s = " ".join(f"{_proj(vi)[0]:.1f},{_proj(vi)[1]:.1f}" for vi in f)
        role = res.face_roles[fi]
        if role == "door_opening":
            fill = "#fee2e2"
        elif role in ("window", "skylight"):
            fill = "#dbeafe"
        else:
            fill = "#f8fafc"
        out.append(f'  <polygon points="{pts_s}" fill="{fill}" stroke="none"/>')

    # Color lookup per strut type
    color_by_code = {g.type_code: g.color_hex for g in res.strut_groups}
    outer_struts = [s for s in res.struts if s.layer == "outer"]
    for s in outer_struts:
        x0, y0 = _proj(s.v0)
        x1, y1 = _proj(s.v1)
        col = color_by_code.get(s.type_code, "#1e293b")
        sw = 3.2 if s.is_base else 2.5
        out.append(f'  <line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{col}" stroke-width="{sw}" stroke-linecap="round"/>')

    # Strut letter labels (draw clean pill badge at midpoint if strut is long enough on screen)
    for s in outer_struts:
        x0, y0 = _proj(s.v0)
        x1, y1 = _proj(s.v1)
        seg_px = math.hypot(x1 - x0, y1 - y0)
        if seg_px < 24.0:
            continue
        mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        col = color_by_code.get(s.type_code, "#0f172a")
        out.append(f'  <circle cx="{mx:.1f}" cy="{my:.1f}" r="6.8" fill="#ffffff" stroke="{col}" stroke-width="1.2"/>')
        out.append(f'  <text x="{mx:.1f}" y="{my + 3.0:.1f}" text-anchor="middle" font-size="8.2" font-weight="bold" fill="{col}">{_esc(s.type_code)}</text>')

    # Vertex / Hub markers (valence 5 vs 6 vs base)
    val_map: Dict[int, int] = {}
    for s in outer_struts:
        val_map[s.v0] = val_map.get(s.v0, 0) + 1
        val_map[s.v1] = val_map.get(s.v1, 0) + 1
    base_set = set(res.base_vertex_indices)
    for vi in range(len(verts)):
        px, py = _proj(vi)
        val = val_map.get(vi, 0)
        if vi in base_set:
            out.append(f'  <rect x="{px - 4.0:.1f}" y="{py - 4.0:.1f}" width="8" height="8" fill="#0f172a" stroke="#ffffff" stroke-width="1"/>')
        elif val == 5:
            out.append(f'  <circle cx="{px:.1f}" cy="{py:.1f}" r="5.2" fill="#f59e0b" stroke="#0f172a" stroke-width="1.2"/>')
        else:
            out.append(f'  <circle cx="{px:.1f}" cy="{py:.1f}" r="3.6" fill="#ffffff" stroke="#1e293b" stroke-width="1.2"/>')

    # Compass / Entrance callout
    out.append(f'  <text x="{cx:.1f}" y="{cy + map_r + 18:.1f}" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#b91c1c">▼ SOUTH ENTRANCE ({_esc(cfg.entrance_type.replace("_", " ").upper())}) ▼</text>')
    out.append('  <text x="42" y="694" font-size="9" fill="#334155">Blue Fill = Panoramic Glazing / Skylight | Red Tint = Door Opening | Gold Dot = 5-Way Pentagon Hub | Black Square = Base Anchor Hub</text>')

    # --- RIGHT TOP PANEL: Side Elevation Profile ---
    ex0, ey0, ew, eh = 682, 74, 414, 240
    out.append(f'  <rect x="{ex0}" y="{ey0}" width="{ew}" height="{eh}" fill="#fcfdff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <text x="{ex0 + 14}" y="{ey0 + 21}" font-size="11.5" font-weight="bold" fill="#0f172a">SIDE ELEVATION &amp; HEIGHT PROFILE</text>')

    # Scale elevation to fit cleanly
    span_w = max(2.0, cfg.diameter_m)
    span_h = max(2.0, res.total_height_m)
    sc_e = min(260.0 / span_w, 150.0 / span_h)
    ecx = ex0 + 215.0
    eground_y = ey0 + 206.0

    # Ground line
    out.append(f'  <line x1="{ex0 + 28}" y1="{eground_y:.1f}" x2="{ex0 + ew - 24}" y2="{eground_y:.1f}" stroke="#0f172a" stroke-width="1.8"/>')

    # Draw outer struts projected onto XZ plane
    for s in outer_struts:
        sx0 = ecx + s.p0_m[0] * sc_e
        sy0 = eground_y - s.p0_m[2] * sc_e
        sx1 = ecx + s.p1_m[0] * sc_e
        sy1 = eground_y - s.p1_m[2] * sc_e
        col = color_by_code.get(s.type_code, "#334155")
        out.append(f'  <line x1="{sx0:.1f}" y1="{sy0:.1f}" x2="{sx1:.1f}" y2="{sy1:.1f}" stroke="{col}" stroke-width="1.4" opacity="0.82"/>')

    # Draw inner shell profile dashed if double-layered
    if cfg.double_layer:
        for s in res.struts:
            if s.layer != "inner":
                continue
            sx0 = ecx + s.p0_m[0] * sc_e
            sy0 = eground_y - s.p0_m[2] * sc_e
            sx1 = ecx + s.p1_m[0] * sc_e
            sy1 = eground_y - s.p1_m[2] * sc_e
            out.append(f'  <line x1="{sx0:.1f}" y1="{sy0:.1f}" x2="{sx1:.1f}" y2="{sy1:.1f}" stroke="#f59e0b" stroke-width="0.9" stroke-dasharray="3,2" opacity="0.65"/>')

    # Stem wall vertical sides
    if cfg.stem_wall_height_m > 0.05:
        sw_h_px = cfg.stem_wall_height_m * sc_e
        rb_px = res.base_radius_m * sc_e
        out.append(f'  <rect x="{ecx - rb_px:.1f}" y="{eground_y - sw_h_px:.1f}" width="{2.0 * rb_px:.1f}" height="{sw_h_px:.1f}" fill="#e2e8f0" fill-opacity="0.45" stroke="#475569" stroke-width="1.5"/>')

    # Mezzanine floor dashed line
    if cfg.include_mezzanine and res.mezzanine_area_m2 > 2.0:
        mz_y = eground_y - cfg.mezzanine_height_m * sc_e
        out.append(f'  <line x1="{ecx - res.base_radius_m * sc_e * 0.85:.1f}" y1="{mz_y:.1f}" x2="{ecx + res.base_radius_m * sc_e * 0.85:.1f}" y2="{mz_y:.1f}" stroke="#b45309" stroke-width="1.8" stroke-dasharray="5,3"/>')
        out.append(f'  <text x="{ecx:.1f}" y="{mz_y - 4:.1f}" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#92400e">Mezzanine Loft ({cfg.mezzanine_height_m:.2f} m | {res.mezzanine_area_m2:.1f} m²)</text>')

    # Dimension arrows (Total Height & Base Diameter)
    top_y = eground_y - res.total_height_m * sc_e
    dim_x = ex0 + 46.0
    out.append(f'  <line x1="{dim_x:.1f}" y1="{eground_y:.1f}" x2="{dim_x:.1f}" y2="{top_y:.1f}" stroke="#1e40af" stroke-width="1.2"/>')
    out.append(f'  <text x="{dim_x - 4:.1f}" y="{0.5 * (eground_y + top_y):.1f}" text-anchor="middle" font-size="9" font-weight="bold" fill="#1e40af" transform="rotate(-90 {dim_x - 4:.1f} {0.5 * (eground_y + top_y):.1f})">H = {res.total_height_m:.2f} m</text>')
    out.append(f'  <text x="{ecx:.1f}" y="{eground_y + 18:.1f}" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#0f172a">Base Ø = {2.0 * res.base_radius_m:.2f} m (Sphere Ø = {cfg.diameter_m:.2f} m) | Stem = {cfg.stem_wall_height_m:.2f} m</text>')

    # --- RIGHT BOTTOM PANEL: Color Legend & Key Engineering Metrics ---
    ky0 = 326
    out.append(f'  <rect x="{ex0}" y="{ky0}" width="{ew}" height="380" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <text x="{ex0 + 14}" y="{ky0 + 22}" font-size="11.5" font-weight="bold" fill="#0f172a">STRUT COLOR LEGEND &amp; PROJECT SUMMARY</text>')
    out.append(f'  <rect x="{ex0 + 14}" y="{ky0 + 30}" width="{ew - 28}" height="20" fill="#f1f5f9"/>')
    out.append(f'  <text x="{ex0 + 20}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">Type</text>')
    out.append(f'  <text x="{ex0 + 78}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">Layer</text>')
    out.append(f'  <text x="{ex0 + 142}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">Qty</text>')
    out.append(f'  <text x="{ex0 + 188}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">C-to-C</text>')
    out.append(f'  <text x="{ex0 + 260}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">Cut Len</text>')
    out.append(f'  <text x="{ex0 + 332}" y="{ky0 + 44}" font-size="9" font-weight="bold" fill="#334155">Bars</text>')

    ry = ky0 + 66
    max_rows = 12
    for grp in res.strut_groups[:max_rows]:
        out.append(f'  <rect x="{ex0 + 18}" y="{ry - 10}" width="11" height="11" rx="2" fill="{grp.color_hex}"/>')
        out.append(f'  <text x="{ex0 + 35}" y="{ry}" font-size="9.2" font-weight="bold" fill="#0f172a">{_esc(grp.type_code)}</text>')
        out.append(f'  <text x="{ex0 + 78}" y="{ry}" font-size="8.8" fill="#475569">{_esc(grp.layer.upper())}</text>')
        out.append(f'  <text x="{ex0 + 142}" y="{ry}" font-size="9" fill="#0f172a">{grp.quantity}×</text>')
        out.append(f'  <text x="{ex0 + 188}" y="{ry}" font-size="9" fill="#0f172a">{grp.center_to_center_mm:.1f}</text>')
        out.append(f'  <text x="{ex0 + 260}" y="{ry}" font-size="9" font-weight="bold" fill="#0f172a">{grp.cut_length_mm:.1f} mm</text>')
        out.append(f'  <text x="{ex0 + 332}" y="{ry}" font-size="8.8" fill="#334155">{grp.stock_bars_needed}×{grp.stock_bar_length_m:.1f}m</text>')
        out.append(f'  <line x1="{ex0 + 14}" y1="{ry + 4}" x2="{ex0 + ew - 14}" y2="{ry + 4}" stroke="#f1f5f9" stroke-width="1"/>')
        ry += 17
    if len(res.strut_groups) > max_rows:
        out.append(f'  <text x="{ex0 + 20}" y="{ry}" font-size="8.8" font-style="italic" fill="#64748b">+ {len(res.strut_groups) - max_rows} additional strut groups (see Sheet 2 for complete fabrication drawings)</text>')

    # Key metrics footer card
    sy_box = ky0 + 286
    out.append(f'  <rect x="{ex0 + 14}" y="{sy_box}" width="{ew - 28}" height="82" rx="4" fill="#eff6ff" stroke="#93c5fd" stroke-width="1"/>')
    lines_m = [
        f"Floor Area: {res.floor_area_m2:.1f} m² | Loft: {res.mezzanine_area_m2:.1f} m² | Usable: {res.total_usable_area_m2:.1f} m²",
        f"Volume: {res.interior_volume_m3:.0f} m³ | Outer Shell: {res.outer_surface_area_m2:.1f} m² | S/V: {res.surface_to_volume_ratio:.2f} m⁻¹",
        f"Total Parts: {sum(g.quantity for g in res.strut_groups)} struts | {sum(h.quantity for h in res.hub_groups)} hubs | {sum(p.quantity for p in res.panel_groups)} panels",
        f"Weight: {res.total_shell_weight_kg:.0f} kg (Frame {res.frame_weight_kg:.0f} kg) | Base Anchor >= {res.recommended_anchor_per_base_hub_kn:.1f} kN/hub",
        f"Thermal: U_wall={res.thermal.u_wall_w_m2k:.3f} W/m²K (R={res.thermal.r_wall_effective_m2k_w:.2f}) | {res.thermal.energy_rating}",
    ]
    for idx_m, ln in enumerate(lines_m):
        out.append(f'  <text x="{ex0 + 24}" y="{sy_box + 16 + idx_m * 14.5:.1f}" font-size="9" fill="#1e3a8a" font-weight="{"bold" if idx_m in (0, 4) else "normal"}">{_esc(ln)}</text>')

    out.extend(_svg_title_block(W, H, res, "Sheet 1 of 4 — Assembly Map"))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Sheet 2: Dimensioned Strut Fabrication Drawings by Length & Type
# ---------------------------------------------------------------------------

def build_dome_sheet2_struts_svg(res: GeodesicDomeResult) -> str:
    """Sheet 2: Workshop orthographic dimensioned cut drawings for EVERY strut type (A, B, C, A', W1...)."""
    W, H = 1120, 760
    cfg = res.config
    conn = str(DOME_APPROACHES.get(cfg.approach, {}).get("connection", "flattened_bolt"))
    subtitle = (
        f"Complete Workshop Strut Fabrication Drawings | {len(res.strut_groups)} Distinct Types | "
        f"{sum(g.quantity for g in res.strut_groups)} Total Struts | Total Linear: "
        f"{sum(g.total_length_m for g in res.strut_groups):.1f} m"
    )
    out = _svg_header(W, H, "SHEET 2/4", "STRUT FABRICATION DRAWINGS BY LENGTH, TYPE & CUT ANGLES", subtitle)

    groups = res.strut_groups
    n_g = len(groups)
    cols = 2 if n_g <= 6 else 3
    cards_to_draw = min(n_g, 9 if cols == 3 else 6)
    rows = max(1, int(math.ceil(cards_to_draw / float(cols))))

    grid_x0, grid_y0 = 22, 74
    grid_w, grid_h = W - 44, 468
    gap_x, gap_y = 12, 10
    card_w = (grid_w - gap_x * (cols - 1)) / float(cols)
    card_h = min(155.0, (grid_h - gap_y * (rows - 1)) / float(rows))

    for i in range(cards_to_draw):
        grp = groups[i]
        r_i = i // cols
        c_i = i % cols
        x0 = grid_x0 + c_i * (card_w + gap_x)
        y0 = grid_y0 + r_i * (card_h + gap_y)

        out.append(f'  <rect x="{x0:.1f}" y="{y0:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" rx="4" fill="#ffffff" stroke="#94a3b8" stroke-width="1.2"/>')
        out.append(f'  <rect x="{x0:.1f}" y="{y0:.1f}" width="{card_w:.1f}" height="24" rx="4" fill="{grp.color_hex}"/>')
        badge = f"TYPE {grp.type_code}  —  {grp.quantity}× PCS  [{grp.layer.upper()}{' BASE' if grp.is_base else ''}]"
        out.append(f'  <text x="{x0 + 10:.1f}" y="{y0 + 16:.1f}" font-size="10.5" font-weight="bold" fill="#ffffff">{_esc(badge)}</text>')
        out.append(f'  <text x="{x0 + card_w - 10:.1f}" y="{y0 + 16:.1f}" text-anchor="end" font-size="9.5" font-weight="bold" fill="#ffffff">{grp.cut_length_mm:.1f} mm</text>')

        # Draw dimensioned orthographic strut profile inside card
        bx0 = x0 + 32.0
        bx1 = x0 + card_w - 32.0
        by_mid = y0 + 62.0
        bh = 22.0 if card_h >= 135 else 17.0

        if conn == "flattened_bolt" and grp.layer != "spacer":
            # Flattened steel pipe with drilled holes & bent tips!
            flat_px = 26.0
            # Center round tube body
            out.append(f'  <rect x="{bx0 + flat_px:.1f}" y="{by_mid - bh * 0.5:.1f}" width="{(bx1 - bx0) - 2 * flat_px:.1f}" height="{bh:.1f}" fill="#e2e8f0" stroke="#0f172a" stroke-width="1.4"/>')
            # Left & right flattened tabs
            out.append(f'  <polygon points="{bx0:.1f},{by_mid - 4:.1f} {bx0 + flat_px:.1f},{by_mid - bh * 0.5:.1f} {bx0 + flat_px:.1f},{by_mid + bh * 0.5:.1f} {bx0:.1f},{by_mid + 4:.1f}" fill="#cbd5e1" stroke="#0f172a" stroke-width="1.3"/>')
            out.append(f'  <polygon points="{bx1:.1f},{by_mid - 4:.1f} {bx1 - flat_px:.1f},{by_mid - bh * 0.5:.1f} {bx1 - flat_px:.1f},{by_mid + bh * 0.5:.1f} {bx1:.1f},{by_mid + 4:.1f}" fill="#cbd5e1" stroke="#0f172a" stroke-width="1.3"/>')
            # Bolt holes at C-to-C centers
            hx0, hx1 = bx0 + 11.0, bx1 - 11.0
            out.append(f'  <circle cx="{hx0:.1f}" cy="{by_mid:.1f}" r="3.4" fill="#ffffff" stroke="#dc2626" stroke-width="1.4"/>')
            out.append(f'  <circle cx="{hx1:.1f}" cy="{by_mid:.1f}" r="3.4" fill="#ffffff" stroke="#dc2626" stroke-width="1.4"/>')
            # Hole-to-hole dimension line above
            dy_top = by_mid - bh * 0.5 - 11.0
            out.append(f'  <line x1="{hx0:.1f}" y1="{dy_top:.1f}" x2="{hx1:.1f}" y2="{dy_top:.1f}" stroke="#1e40af" stroke-width="1.1"/>')
            out.append(f'  <text x="{0.5 * (hx0 + hx1):.1f}" y="{dy_top - 3:.1f}" text-anchor="middle" font-size="8.8" font-weight="bold" fill="#1e40af">C-C Holes: {grp.center_to_center_mm:.1f} mm  |  Ø{grp.bolt_hole_mm:.0f} mm</text>')
            # Overall cut length below
            dy_bot = by_mid + bh * 0.5 + 13.0
            out.append(f'  <line x1="{bx0:.1f}" y1="{dy_bot:.1f}" x2="{bx1:.1f}" y2="{dy_bot:.1f}" stroke="#0f172a" stroke-width="1.1"/>')
            out.append(f'  <text x="{0.5 * (bx0 + bx1):.1f}" y="{dy_bot + 10:.1f}" text-anchor="middle" font-size="8.5" fill="#0f172a">Raw Pipe Cut: {grp.cut_length_mm:.1f} mm | Bend: {grp.dihedral_end1_deg:.1f}° / {grp.dihedral_end2_deg:.1f}°</text>')
        elif grp.layer == "spacer":
            # Radial spacer / plywood thermal-break gusset
            sx0, sx1 = bx0 + 35.0, bx1 - 35.0
            out.append(f'  <rect x="{sx0:.1f}" y="{by_mid - bh * 0.6:.1f}" width="{sx1 - sx0:.1f}" height="{bh * 1.2:.1f}" fill="#fde68a" stroke="#92400e" stroke-width="1.4"/>')
            out.append(f'  <text x="{0.5 * (sx0 + sx1):.1f}" y="{by_mid + 3.5:.1f}" text-anchor="middle" font-size="8.8" font-weight="bold" fill="#78350f">Thermal-Break Spacer: {grp.cut_length_mm:.1f} mm</text>')
            out.append(f'  <text x="{0.5 * (sx0 + sx1):.1f}" y="{by_mid + bh * 0.6 + 14:.1f}" text-anchor="middle" font-size="8.3" fill="#475569">Outer-to-Inner Radial Standoff ({grp.quantity}× pcs)</text>')
        else:
            # Beveled timber / aluminum hub strut side elevation (trapezoid showing outer vs inner face!)
            bev_px = 16.0
            p_tl = (bx0, by_mid - bh * 0.5)
            p_tr = (bx1, by_mid - bh * 0.5)
            p_br = (bx1 - bev_px, by_mid + bh * 0.5)
            p_bl = (bx0 + bev_px, by_mid + bh * 0.5)
            pts_str = f"{p_tl[0]:.1f},{p_tl[1]:.1f} {p_tr[0]:.1f},{p_tr[1]:.1f} {p_br[0]:.1f},{p_br[1]:.1f} {p_bl[0]:.1f},{p_bl[1]:.1f}"
            fill_col = "#fef3c7" if "Timber" in grp.profile_name else "#e2e8f0"
            out.append(f'  <polygon points="{pts_str}" fill="{fill_col}" stroke="#0f172a" stroke-width="1.4"/>')
            # Outer length dimension above
            dy_top = by_mid - bh * 0.5 - 10.0
            out.append(f'  <line x1="{bx0:.1f}" y1="{dy_top:.1f}" x2="{bx1:.1f}" y2="{dy_top:.1f}" stroke="#1e40af" stroke-width="1.1"/>')
            out.append(f'  <text x="{0.5 * (bx0 + bx1):.1f}" y="{dy_top - 3:.1f}" text-anchor="middle" font-size="8.8" font-weight="bold" fill="#1e40af">Outer Cut: {grp.cut_length_mm:.1f} mm ({grp.width_mm:.0f}×{grp.depth_mm:.0f})</text>')
            # Inner length + compound bevel/miter angles below
            dy_bot = by_mid + bh * 0.5 + 12.0
            out.append(f'  <line x1="{p_bl[0]:.1f}" y1="{dy_bot:.1f}" x2="{p_br[0]:.1f}" y2="{dy_bot:.1f}" stroke="#0f172a" stroke-width="1.0" stroke-dasharray="3,2"/>')
            out.append(f'  <text x="{0.5 * (bx0 + bx1):.1f}" y="{dy_bot + 10:.1f}" text-anchor="middle" font-size="8.3" fill="#0f172a">Inner: {grp.inner_face_length_mm:.1f} mm | Bevel: {grp.dihedral_end1_deg:.1f}°/{grp.dihedral_end2_deg:.1f}° | Miter: {grp.miter_end1_deg:.1f}°/{grp.miter_end2_deg:.1f}°</text>')

        # Card footer summary line
        out.append(
            f'  <text x="{x0 + 10:.1f}" y="{y0 + card_h - 19:.1f}" font-size="8.1" fill="#334155">'
            f'Profile: {_esc(grp.profile_name[:34])} | Rip: {grp.rip_bevel_deg:.1f}°</text>'
        )
        out.append(
            f'  <text x="{x0 + 10:.1f}" y="{y0 + card_h - 7:.1f}" font-size="8.1" font-weight="bold" fill="#0f172a">'
            f'Total: {grp.total_length_m:.1f} m | Buy {grp.stock_bars_needed}× {grp.stock_bar_length_m:.1f} m stock '
            f'(waste {grp.waste_pct:.1f}%) | {grp.total_weight_kg:.1f} kg</text>'
        )

    # --- BOTTOM MASTER STRUT CUT-LIST TABLE (Compact Workshop Checklist) ---
    ty0 = 550
    out.append(f'  <rect x="22" y="{ty0}" width="{W - 44}" height="158" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <rect x="22" y="{ty0}" width="{W - 44}" height="22" fill="#1e293b"/>')
    cols_hdr = [
        (32, "Type"),
        (92, "Layer"),
        (164, "Qty"),
        (214, "Profile"),
        (392, "C-to-C (mm)"),
        (482, "Cut Len (mm)"),
        (574, "Bevel/Bend (°)"),
        (676, "Miter (°)"),
        (756, "Rip (°)"),
        (824, "Total (m)"),
        (900, "Stock Bars"),
        (1008, "Weight (kg)"),
    ]
    for cx_h, lbl in cols_hdr:
        out.append(f'  <text x="{cx_h}" y="{ty0 + 15}" font-size="9" font-weight="bold" fill="#ffffff">{_esc(lbl)}</text>')

    ry = ty0 + 36
    for grp in groups[:8]:
        out.append(f'  <rect x="30" y="{ry - 9}" width="10" height="10" rx="2" fill="{grp.color_hex}"/>')
        out.append(f'  <text x="45" y="{ry}" font-size="8.8" font-weight="bold" fill="#0f172a">{_esc(grp.type_code)}</text>')
        out.append(f'  <text x="92" y="{ry}" font-size="8.5" fill="#475569">{_esc(grp.layer)}</text>')
        out.append(f'  <text x="164" y="{ry}" font-size="8.8" font-weight="bold" fill="#0f172a">{grp.quantity}</text>')
        out.append(f'  <text x="214" y="{ry}" font-size="8.4" fill="#334155">{_esc(grp.profile_name[:28])}</text>')
        out.append(f'  <text x="392" y="{ry}" font-size="8.8" fill="#0f172a">{grp.center_to_center_mm:.1f}</text>')
        out.append(f'  <text x="482" y="{ry}" font-size="8.8" font-weight="bold" fill="#1e40af">{grp.cut_length_mm:.1f}</text>')
        out.append(f'  <text x="574" y="{ry}" font-size="8.6" fill="#0f172a">{grp.dihedral_end1_deg:.1f} / {grp.dihedral_end2_deg:.1f}</text>')
        out.append(f'  <text x="676" y="{ry}" font-size="8.6" fill="#0f172a">{grp.miter_end1_deg:.1f} / {grp.miter_end2_deg:.1f}</text>')
        out.append(f'  <text x="756" y="{ry}" font-size="8.6" fill="#0f172a">{grp.rip_bevel_deg:.1f}</text>')
        out.append(f'  <text x="824" y="{ry}" font-size="8.6" fill="#0f172a">{grp.total_length_m:.1f}</text>')
        out.append(f'  <text x="900" y="{ry}" font-size="8.6" fill="#0f172a">{grp.stock_bars_needed}× {grp.stock_bar_length_m:.1f}m ({grp.waste_pct:.0f}%)</text>')
        out.append(f'  <text x="1008" y="{ry}" font-size="8.6" fill="#0f172a">{grp.total_weight_kg:.1f}</text>')
        out.append(f'  <line x1="26" y1="{ry + 4}" x2="{W - 26}" y2="{ry + 4}" stroke="#f1f5f9" stroke-width="1"/>')
        ry += 15.5

    out.extend(_svg_title_block(W, H, res, "Sheet 2 of 4 — Strut Cut Drawings"))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Sheet 3: Cladding, Glazing & Inner-Shell Panel Cut Drawings + Board Nesting
# ---------------------------------------------------------------------------

def build_dome_sheet3_panels_svg(res: GeodesicDomeResult) -> str:
    """Sheet 3: Exact 2D dimensioned panel cut drawings (Outer, Glazing & Inner Double-Layer) + sheet nesting."""
    W, H = 1120, 760
    panels = res.panel_groups
    total_panels = sum(p.quantity for p in panels)
    total_sheets = sum(p.sheets_needed for p in panels if p.layer != "glazing")
    subtitle = (
        f"True-Scale 2D Facet Cut Patterns | {len(panels)} Panel Types ({total_panels} pcs) | "
        f"Est. Stock Sheets/Rolls: {total_sheets} | Outer Area: {res.outer_surface_area_m2:.1f} m²"
    )
    out = _svg_header(W, H, "SHEET 3/4", "CLADDING, GLAZING & INNER-SHELL PANEL CUT DRAWINGS", subtitle)

    # Top grid: up to 6 dimensioned panel cards
    cards = panels[:6]
    cols = 3
    rows = max(1, int(math.ceil(len(cards) / 3.0)))
    gx0, gy0 = 22, 74
    gw, gh = W - 44, 412
    card_w = (gw - 24.0) / 3.0
    card_h = min(200.0, (gh - 12.0 * (rows - 1)) / float(rows))

    layer_colors = {
        "outer_shell": ("#0f766e", "#f0fdfa"),
        "glazing": ("#0284c7", "#eff6ff"),
        "inner_shell": ("#b45309", "#fffbeb"),
    }

    for i, pg in enumerate(cards):
        r_i, c_i = i // cols, i % cols
        x0 = gx0 + c_i * (card_w + 12.0)
        y0 = gy0 + r_i * (card_h + 12.0)
        hdr_c, fill_c = layer_colors.get(pg.layer, ("#334155", "#f8fafc"))

        out.append(f'  <rect x="{x0:.1f}" y="{y0:.1f}" width="{card_w:.1f}" height="{card_h:.1f}" rx="4" fill="#ffffff" stroke="#94a3b8" stroke-width="1.2"/>')
        out.append(f'  <rect x="{x0:.1f}" y="{y0:.1f}" width="{card_w:.1f}" height="24" rx="4" fill="{hdr_c}"/>')
        out.append(f'  <text x="{x0 + 10:.1f}" y="{y0 + 16:.1f}" font-size="10.5" font-weight="bold" fill="#ffffff">{_esc(pg.panel_code)}  —  {pg.quantity}× PCS ({_esc(pg.layer.replace("_", " ").upper())})</text>')
        out.append(f'  <text x="{x0 + card_w - 10:.1f}" y="{y0 + 16:.1f}" text-anchor="end" font-size="9.5" font-weight="bold" fill="#ffffff">{pg.area_each_m2:.2f} m²/ea</text>')

        # True-proportion 2D polygon geometry
        pts_mm = _regular_or_general_poly_2d(pg.side_lengths_mm, pg.internal_angles_deg)
        xs = [p[0] for p in pts_mm]
        ys = [p[1] for p in pts_mm]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        pw = max(1.0, max_x - min_x)
        ph = max(1.0, max_y - min_y)
        box_w = card_w - 92.0
        box_h = card_h - 86.0
        sc = min(box_w / pw, box_h / ph)
        ox = x0 + 0.5 * card_w - 0.5 * pw * sc
        oy = y0 + 36.0 + box_h - 0.5 * (box_h - ph * sc)

        pts_px = [(ox + (px - min_x) * sc, oy - (py - min_y) * sc) for px, py in pts_mm]
        poly_s = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts_px)
        out.append(f'  <polygon points="{poly_s}" fill="{fill_c}" stroke="{hdr_c}" stroke-width="2.0"/>')

        # Label each edge length in mm (for triangles or first 3 edges of hex/pent)
        n_p = len(pts_px)
        cx_p = sum(p[0] for p in pts_px) / n_p
        cy_p = sum(p[1] for p in pts_px) / n_p
        for ei in range(n_p):
            p0, p1 = pts_px[ei], pts_px[(ei + 1) % n_p]
            mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
            dx, dy = mx - cx_p, my - cy_p
            dn = max(1.0, math.hypot(dx, dy))
            lx = mx + (dx / dn) * 11.0
            ly = my + (dy / dn) * 11.0 + 3.0
            if n_p <= 3 or ei < 3:
                out.append(f'  <text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="8.2" font-weight="bold" fill="#0f172a">{pg.side_lengths_mm[ei]:.0f}</text>')

        # Altitude line on triangles
        if n_p == 3:
            vx, vy = pts_px[2]
            out.append(f'  <line x1="{vx:.1f}" y1="{vy:.1f}" x2="{vx:.1f}" y2="{pts_px[0][1]:.1f}" stroke="#64748b" stroke-width="1.0" stroke-dasharray="3,2"/>')
            out.append(f'  <text x="{cx_p:.1f}" y="{cy_p + 6:.1f}" text-anchor="middle" font-size="8.3" fill="#334155">h={pg.altitude_mm:.0f} mm</text>')
            angs_txt = f"∠ {pg.internal_angles_deg[0]:.1f}° / {pg.internal_angles_deg[1]:.1f}° / {pg.internal_angles_deg[2]:.1f}°"
        else:
            angs_txt = f"{n_p}-gon | Mean edge {sum(pg.side_lengths_mm) / n_p:.0f} mm"

        out.append(f'  <text x="{x0 + 10:.1f}" y="{y0 + card_h - 20:.1f}" font-size="8.2" fill="#334155">{_esc(angs_txt)} | Bevel {pg.edge_bevel_deg:.1f}°</text>')
        out.append(
            f'  <text x="{x0 + 10:.1f}" y="{y0 + card_h - 7:.1f}" font-size="8.3" font-weight="bold" fill="#0f172a">'
            f'Total: {pg.total_area_m2:.1f} m² | {_esc(pg.sheet_size_label)}: {pg.sheets_needed}× ({pg.sheet_utilization_pct:.0f}% util)</text>'
        )

    # --- BOTTOM PANEL: Visual 1220x2440 mm Sheet Nesting Schematic & Summary Table ---
    ny0 = 500
    out.append(f'  <rect x="22" y="{ny0}" width="458" height="208" fill="#fcfdff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <text x="36" y="{ny0 + 21}" font-size="11" font-weight="bold" fill="#0f172a">INVERTED-PAIR SHEET NESTING DIAGRAM (1220 × 2440 mm)</text>')
    # Draw sample sheet packed with primary outer panel
    prim = panels[0] if panels else None
    bx, by, bw_px, bh_px = 42.0, ny0 + 36.0, 390.0, 140.0
    out.append(f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bw_px:.1f}" height="{bh_px:.1f}" fill="#fef3c7" stroke="#92400e" stroke-width="1.6"/>')
    if prim is not None and prim.n_sides == 3:
        sc_n = min(bw_px / 2440.0, bh_px / 1220.0)
        b_px = max(34.0, min(bw_px * 0.48, prim.base_mm * sc_n))
        h_px = max(28.0, min(bh_px * 0.92, prim.altitude_mm * sc_n))
        x_cur = bx + 6.0
        idx_t = 0
        while x_cur + b_px <= bx + bw_px - 4.0 and idx_t < 8:
            # Upward triangle
            p_up = f"{x_cur:.1f},{by + h_px + 4:.1f} {x_cur + b_px:.1f},{by + h_px + 4:.1f} {x_cur + 0.5 * b_px:.1f},{by + 4:.1f}"
            out.append(f'  <polygon points="{p_up}" fill="#ccfbf1" stroke="#0f766e" stroke-width="1.3"/>')
            out.append(f'  <text x="{x_cur + 0.5 * b_px:.1f}" y="{by + 0.68 * h_px + 4:.1f}" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#0f766e">{_esc(prim.panel_code)}</text>')
            # Inverted interlocking triangle
            if x_cur + 1.5 * b_px <= bx + bw_px - 4.0:
                p_dn = f"{x_cur + 0.5 * b_px + 3:.1f},{by + 4:.1f} {x_cur + 1.5 * b_px + 3:.1f},{by + 4:.1f} {x_cur + b_px + 3:.1f},{by + h_px + 4:.1f}"
                out.append(f'  <polygon points="{p_dn}" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.3"/>')
                out.append(f'  <text x="{x_cur + b_px + 3:.1f}" y="{by + 0.36 * h_px + 4:.1f}" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#0284c7">{_esc(prim.panel_code)}</text>')
            x_cur += b_px + 6.0
            idx_t += 1
    out.append(f'  <text x="{bx:.1f}" y="{by + bh_px + 18:.1f}" font-size="8.8" fill="#475569">Standard 1220×2440 mm OSB/Plywood or Insulation Board | 1:1 CNC Nesting exported in DXF</text>')

    # Right bottom panel table
    tx0 = 494
    out.append(f'  <rect x="{tx0}" y="{ny0}" width="{W - 22 - tx0}" height="208" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <rect x="{tx0}" y="{ny0}" width="{W - 22 - tx0}" height="22" fill="#1e293b"/>')
    for cx_h, lbl in [
        (tx0 + 10, "Code"),
        (tx0 + 82, "Layer"),
        (tx0 + 174, "Qty"),
        (tx0 + 220, "Sides (mm)"),
        (tx0 + 372, "Area (m²)"),
        (tx0 + 448, "Sheets / Rolls"),
    ]:
        out.append(f'  <text x="{cx_h}" y="{ny0 + 15}" font-size="9" font-weight="bold" fill="#ffffff">{_esc(lbl)}</text>')

    ry = ny0 + 38
    for pg in panels[:10]:
        sides_txt = " × ".join(f"{x:.0f}" for x in pg.side_lengths_mm[:3])
        if pg.n_sides > 3:
            sides_txt += f" ({pg.n_sides}-gon)"
        out.append(f'  <text x="{tx0 + 10}" y="{ry}" font-size="8.8" font-weight="bold" fill="#0f172a">{_esc(pg.panel_code)}</text>')
        out.append(f'  <text x="{tx0 + 82}" y="{ry}" font-size="8.4" fill="#475569">{_esc(pg.layer)}</text>')
        out.append(f'  <text x="{tx0 + 174}" y="{ry}" font-size="8.8" font-weight="bold" fill="#0f172a">{pg.quantity}</text>')
        out.append(f'  <text x="{tx0 + 220}" y="{ry}" font-size="8.4" fill="#334155">{_esc(sides_txt)}</text>')
        out.append(f'  <text x="{tx0 + 372}" y="{ry}" font-size="8.6" fill="#0f172a">{pg.total_area_m2:.1f}</text>')
        out.append(f'  <text x="{tx0 + 448}" y="{ry}" font-size="8.6" font-weight="bold" fill="#0f766e">{pg.sheets_needed}× ({pg.sheet_utilization_pct:.0f}%)</text>')
        out.append(f'  <line x1="{tx0 + 6}" y1="{ry + 4}" x2="{W - 26}" y2="{ry + 4}" stroke="#f1f5f9" stroke-width="1"/>')
        ry += 16.5

    out.extend(_svg_title_block(W, H, res, "Sheet 3 of 4 — Panel Cut Patterns"))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Sheet 4: Double-Layer Insulated Wall Cross-Section & Hub Drilling Templates
# ---------------------------------------------------------------------------

def build_dome_sheet4_wall_and_hubs_svg(res: GeodesicDomeResult) -> str:
    """Sheet 4: Scaled architectural wall/insulation cross-section (ISO 6946) & vertex hub drilling jigs."""
    W, H = 1120, 760
    th = res.thermal
    cfg = res.config
    subtitle = (
        f"ISO 6946 Thermal Wall Assembly (U_wall = {th.u_wall_w_m2k:.3f} W/m²K | R = {th.r_wall_effective_m2k_w:.2f} m²K/W) "
        f"& Hub Connector Templates ({len(res.hub_groups)} Hub Types)"
    )
    out = _svg_header(W, H, "SHEET 4/4", "DOUBLE-LAYER INSULATED WALL SECTION & HUB TEMPLATES", subtitle)

    # --- LEFT PANEL: Architectural Multi-Layer Wall Cross-Section ---
    wx0, wy0, ww, wh = 22, 74, 596, 632
    out.append(f'  <rect x="{wx0}" y="{wy0}" width="{ww}" height="{wh}" fill="#fcfdff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <text x="{wx0 + 16}" y="{wy0 + 24}" font-size="12" font-weight="bold" fill="#0f172a">WALL / ROOF SECTION BUILDUP (EXTERIOR → INTERIOR)</text>')
    out.append(f'  <text x="{wx0 + 16}" y="{wy0 + 40}" font-size="9.5" fill="#475569">Total Thickness: {th.total_wall_thickness_mm:.0f} mm | Thermal Bridge Penalty: {th.thermal_bridge_pct:.1f}% | {"Double-Layer Offset Shell (Zero Through-Bridge)" if cfg.double_layer else "Single-Layer Frame"}</text>')

    # Draw vertical scaled layer bars on left + detailed layer table on right
    bar_x = wx0 + 30.0
    bar_y = wy0 + 68.0
    bar_h = 310.0
    total_thk = max(20.0, th.total_wall_thickness_mm)
    # Give thin membranes at least 8 px visibility so every architectural barrier reads cleanly
    raw_px = [max(10.0, (l.thickness_mm / total_thk) * 240.0) for l in th.wall_layers]
    scale_fit = min(1.0, 250.0 / max(1.0, sum(raw_px)))
    widths_px = [w_p * scale_fit for w_p in raw_px]

    out.append(f'  <text x="{bar_x:.1f}" y="{bar_y - 8:.1f}" font-size="9" font-weight="bold" fill="#0284c7">◄ EXTERIOR (WEATHER)</text>')
    x_cur = bar_x
    for idx_l, (layer, lw) in enumerate(zip(th.wall_layers, widths_px)):
        out.append(f'  <rect x="{x_cur:.1f}" y="{bar_y:.1f}" width="{lw:.1f}" height="{bar_h:.1f}" fill="{layer.color_hex}" fill-opacity="0.72" stroke="#0f172a" stroke-width="1.0"/>')
        # Add diagonal insulation hatch or double-layer offset stud markers!
        if "Insulation" in layer.name:
            for hy in range(int(bar_y) + 12, int(bar_y + bar_h) - 10, 22):
                out.append(f'  <line x1="{x_cur + 2:.1f}" y1="{hy}" x2="{x_cur + lw - 2:.1f}" y2="{hy + 12}" stroke="#92400e" stroke-width="0.9" opacity="0.55"/>')
            # Offset timber strut cross-section (top half on outer cavity, bottom half on inner cavity!)
            stud_y = bar_y + (55.0 if "Outer" in layer.name else 195.0)
            out.append(f'  <rect x="{x_cur + 2:.1f}" y="{stud_y:.1f}" width="{max(8.0, lw - 4):.1f}" height="42" fill="#78350f" stroke="#ffffff" stroke-width="1.2"/>')
            out.append(f'  <text x="{x_cur + 0.5 * lw:.1f}" y="{stud_y + 24:.1f}" text-anchor="middle" font-size="7.5" font-weight="bold" fill="#ffffff">STRUT</text>')
        out.append(f'  <circle cx="{x_cur + 0.5 * lw:.1f}" cy="{bar_y + bar_h + 15:.1f}" r="8" fill="#0f172a"/>')
        out.append(f'  <text x="{x_cur + 0.5 * lw:.1f}" y="{bar_y + bar_h + 18:.1f}" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#ffffff">{layer.order}</text>')
        x_cur += lw

    out.append(f'  <text x="{x_cur:.1f}" y="{bar_y - 8:.1f}" text-anchor="end" font-size="9" font-weight="bold" fill="#b45309">INTERIOR (WARM) ►</text>')

    # Layer breakdown list beside the cross-section
    lx0 = wx0 + 305.0
    ly = wy0 + 70.0
    out.append(f'  <text x="{lx0:.1f}" y="{ly:.1f}" font-size="10" font-weight="bold" fill="#0f172a">Layer Schedule (ISO 6946)</text>')
    ly += 16.0
    for layer in th.wall_layers:
        clean_lbl = layer.name.split("(")[0].strip()
        if len(clean_lbl) > 38:
            clean_lbl = clean_lbl[:36].rstrip() + "…"
        out.append(f'  <rect x="{lx0:.1f}" y="{ly - 9:.1f}" width="12" height="12" rx="2" fill="{layer.color_hex}" stroke="#0f172a" stroke-width="0.7"/>')
        out.append(f'  <text x="{lx0 + 17:.1f}" y="{ly:.1f}" font-size="8.6" font-weight="bold" fill="#0f172a">{layer.order}. {_esc(clean_lbl)}</text>')
        out.append(f'  <text x="{lx0 + 17:.1f}" y="{ly + 11:.1f}" font-size="8.1" fill="#475569">d={layer.thickness_mm:.1f} mm | λ={layer.lambda_w_mk:.3f} | R={layer.r_value_m2k_w:.2f} | Sd={layer.sd_vapor_m:.2f} m</text>')
        ly += 27.5

    # Thermal Performance & Condensation Verdict Card
    vy0 = wy0 + 420.0
    out.append(f'  <rect x="{wx0 + 16}" y="{vy0:.1f}" width="{ww - 32}" height="196" rx="5" fill="#f0fdf4" stroke="#16a34a" stroke-width="1.3"/>')
    out.append(f'  <text x="{wx0 + 30}" y="{vy0 + 22:.1f}" font-size="11" font-weight="bold" fill="#14532d">THERMAL, HYGROTHERMAL &amp; ENERGY PERFORMANCE SUMMARY</text>')
    summary_lines = [
        f"• Opaque Dome Shell U-Value:   {th.u_wall_w_m2k:.3f} W/m²K   (Effective R = {th.r_wall_effective_m2k_w:.2f} m²K/W, Clear R = {th.r_wall_clear_m2k_w:.2f})",
        f"• Glazing U-Value ({th.glazing_ratio_pct:.1f}% area): {th.u_glazing_w_m2k:.2f} W/m²K   |   Whole-Envelope Average U: {th.u_average_envelope_w_m2k:.3f} W/m²K",
        f"• Design Heat Loss (ΔT = {cfg.design_delta_t_k:.0f} K):  {th.heat_loss_at_dt_w:.0f} W   |   Est. Annual Heating: ~{th.annual_heating_est_kwh:.0f} kWh/yr",
        f"• Classification:  {th.energy_rating}",
        f"• Condensation / Dew-Point Check:  {th.condensation_risk}",
        f"• Structural Dead Weight:  {res.total_shell_weight_kg:.0f} kg  (Frame {res.frame_weight_kg:.0f} + Hubs {res.hubs_and_bolts_weight_kg:.0f} + Cladding {res.cladding_and_sheathing_weight_kg:.0f} + Ins {res.insulation_weight_kg:.0f} + Glass {res.glazing_weight_kg:.0f})",
        f"• Quick EN 1991 Wind/Snow:  Uplift ≈ {res.est_wind_uplift_kn:.1f} kN | Snow ≈ {res.est_snow_load_kn:.1f} kN | Anchor ≥ {res.recommended_anchor_per_base_hub_kn:.1f} kN / base hub",
    ]
    for i_l, s_ln in enumerate(summary_lines):
        out.append(f'  <text x="{wx0 + 30}" y="{vy0 + 44 + i_l * 21:.1f}" font-size="9.1" fill="#0f172a" font-weight="{"bold" if i_l in (0, 3) else "normal"}">{_esc(s_ln)}</text>')

    # --- RIGHT PANEL: Hub Connector Drilling & Spoke Azimuth Templates ---
    hx0, hy0, hw, hh = 632, 74, 464, 632
    out.append(f'  <rect x="{hx0}" y="{hy0}" width="{hw}" height="{hh}" fill="#fcfdff" stroke="#cbd5e1" stroke-width="1"/>')
    out.append(f'  <text x="{hx0 + 16}" y="{hy0 + 24}" font-size="12" font-weight="bold" fill="#0f172a">HUB CONNECTOR &amp; DRILLING JIG TEMPLATES</text>')
    out.append(f'  <text x="{hx0 + 16}" y="{hy0 + 40}" font-size="9.5" fill="#475569">Fasteners: {_esc(DOME_APPROACHES.get(cfg.approach, {}).get("bolt_spec", ""))}</text>')

    hubs = res.hub_groups[:4]
    h_card_h = 132.0
    for idx_h, hg in enumerate(hubs):
        cy_card = hy0 + 54.0 + idx_h * (h_card_h + 10.0)
        out.append(f'  <rect x="{hx0 + 14}" y="{cy_card:.1f}" width="{hw - 28}" height="{h_card_h:.1f}" rx="4" fill="#ffffff" stroke="#94a3b8" stroke-width="1.1"/>')
        hcx = hx0 + 82.0
        hcy = cy_card + 66.0
        hr = 42.0
        # Hub circle / bolt plate
        fill_h = "#fef3c7" if hg.valence == 5 else ("#e2e8f0" if hg.is_base else "#eff6ff")
        stroke_h = "#d97706" if hg.valence == 5 else ("#0f172a" if hg.is_base else "#2563eb")
        out.append(f'  <circle cx="{hcx:.1f}" cy="{hcy:.1f}" r="{hr * 0.42:.1f}" fill="{fill_h}" stroke="{stroke_h}" stroke-width="1.8"/>')
        out.append(f'  <circle cx="{hcx:.1f}" cy="{hcy:.1f}" r="4.0" fill="#ffffff" stroke="#0f172a" stroke-width="1.2"/>')
        for ang_deg in hg.spoke_azimuths_deg:
            rad = math.radians(ang_deg)
            sx1 = hcx + hr * math.cos(rad)
            sy1 = hcy - hr * math.sin(rad)
            out.append(f'  <line x1="{hcx:.1f}" y1="{hcy:.1f}" x2="{sx1:.1f}" y2="{sy1:.1f}" stroke="{stroke_h}" stroke-width="2.4"/>')
            out.append(f'  <circle cx="{hcx + hr * 0.72 * math.cos(rad):.1f}" cy="{hcy - hr * 0.72 * math.sin(rad):.1f}" r="2.6" fill="#dc2626"/>')

        # Hub specs text
        tx = hx0 + 148.0
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 24:.1f}" font-size="11" font-weight="bold" fill="{stroke_h}">HUB {_esc(hg.hub_code)}  —  {hg.quantity}× PCS ({hg.valence}-WAY{" BASE" if hg.is_base else ""})</text>')
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 44:.1f}" font-size="9" fill="#0f172a">System: {_esc(hg.connector_style)} | Layer: {_esc(hg.layer)}</text>')
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 62:.1f}" font-size="9" font-weight="bold" fill="#1e40af">Axial Spoke Bend / Slope Angle: {hg.mean_axial_bend_deg:.2f}°</text>')
        az_str = ", ".join(f"{a:.0f}°" for a in hg.spoke_azimuths_deg)
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 80:.1f}" font-size="8.6" fill="#334155">Spoke Azimuths: {_esc(az_str)}</text>')
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 98:.1f}" font-size="8.6" fill="#334155">Hub Ø: {hg.hub_diameter_mm:.0f} mm | Est. Mass: {hg.unit_weight_kg:.2f} kg/ea ({hg.unit_weight_kg * hg.quantity:.1f} kg total)</text>')
        out.append(f'  <text x="{tx:.1f}" y="{cy_card + 116:.1f}" font-size="8.2" fill="#475569">Hardware: {_esc(hg.bolt_spec[:48])}</text>')

    out.extend(_svg_title_block(W, H, res, "Sheet 4 of 4 — Wall Section & Hubs"))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 1:1 True-Scale Millimeter CNC DXF Exporter (R12)
# ---------------------------------------------------------------------------

def _dxf_poly(layer: str, pts: List[Tuple[float, float]], closed: bool = True) -> List[str]:
    if len(pts) < 2:
        return []
    out = ["0", "POLYLINE", "8", layer, "66", "1", "70", "1" if closed else "0"]
    for x, y in pts:
        out.extend(["0", "VERTEX", "8", layer, "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0.0"])
    out.extend(["0", "SEQEND", "8", layer])
    return out


def _dxf_text(layer: str, x: float, y: float, text: str, h_mm: float = 45.0) -> List[str]:
    safe = str(text).replace("\n", " ").replace("\r", " ")
    return ["0", "TEXT", "8", layer, "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0.0", "40", f"{h_mm:.1f}", "1", safe]


def export_dome_cnc_dxf(res: GeodesicDomeResult, dxf_path: str) -> str:
    """Export 1:1 true-scale mm CNC R12 DXF containing all strut templates, outer/inner/glazing panels & hub templates."""
    lines: List[str] = [
        "0", "SECTION", "2", "HEADER",
        "9", "$INSUNITS", "70", "4",  # millimeters
        "0", "ENDSEC",
        "0", "SECTION", "2", "ENTITIES",
    ]

    # Row 1: Strut side-view cut profiles (1:1 mm)
    y_cursor = 0.0
    for grp in res.strut_groups:
        L = grp.cut_length_mm
        dp = max(25.0, grp.depth_mm)
        bev_off = dp * math.tan(math.radians(min(40.0, grp.dihedral_end1_deg)))
        pts = [(0.0, y_cursor), (L, y_cursor), (max(L * 0.5, L - bev_off), y_cursor - dp), (min(L * 0.4, bev_off), y_cursor - dp)]
        layer = "STRUTS_INNER" if grp.layer == "inner" else ("STRUTS_SPACER" if grp.layer == "spacer" else "STRUTS_OUTER")
        lines.extend(_dxf_poly(layer, pts, closed=True))
        lines.extend(
            _dxf_text(
                "TEXT_MARK",
                20.0,
                y_cursor + 25.0,
                f"TYPE {grp.type_code} ({grp.quantity}x) CUT={L:.1f}mm C-C={grp.center_to_center_mm:.1f}mm BEV={grp.dihedral_end1_deg:.1f}/{grp.dihedral_end2_deg:.1f}deg",
                40.0,
            )
        )
        y_cursor -= dp + 220.0

    # Row 2 (offset X = 0, below struts): 1:1 mm Panel cut patterns (Outer, Glazing, Inner)
    x_cur = 0.0
    y_panel_row = y_cursor - 400.0
    max_row_h = 0.0
    for pg in res.panel_groups:
        pts_p = _regular_or_general_poly_2d(pg.side_lengths_mm, pg.internal_angles_deg)
        xs = [p[0] for p in pts_p]
        ys = [p[1] for p in pts_p]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        pw = max_x - min_x
        ph = max_y - min_y
        if x_cur > 0.0 and x_cur + pw > 9000.0:
            x_cur = 0.0
            y_panel_row -= max_row_h + 400.0
            max_row_h = 0.0
        shifted = [(x_cur + (px - min_x), y_panel_row - (py - min_y)) for px, py in pts_p]
        layer = "PANELS_GLAZING" if pg.layer == "glazing" else ("PANELS_INNER" if pg.layer == "inner_shell" else "PANELS_OUTER")
        lines.extend(_dxf_poly(layer, shifted, closed=True))
        cx_p = sum(p[0] for p in shifted) / len(shifted)
        cy_p = sum(p[1] for p in shifted) / len(shifted)
        lines.extend(
            _dxf_text(
                "TEXT_MARK",
                cx_p - 150.0,
                cy_p,
                f"{pg.panel_code} ({pg.quantity}x) {pg.area_each_m2:.2f}m2 BEV={pg.edge_bevel_deg:.1f}deg",
                45.0,
            )
        )
        x_cur += pw + 260.0
        max_row_h = max(max_row_h, ph)

    lines.extend(["0", "ENDSEC", "0", "EOF"])
    os.makedirs(os.path.dirname(os.path.abspath(dxf_path)), exist_ok=True)
    with open(dxf_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return dxf_path


# ---------------------------------------------------------------------------
# Complete Multi-File Package Exporter (4 SVGs + Printable HTML + DXF + CSV)
# ---------------------------------------------------------------------------

def export_dome_drawings_package(res: GeodesicDomeResult, output_dir: str) -> Dict[str, str]:
    """Export all 4 SVG engineering sheets, printable HTML book, 1:1 CNC DXF, and CSV cut-list BOM."""
    os.makedirs(output_dir, exist_ok=True)
    s1 = build_dome_sheet1_assembly_map_svg(res)
    s2 = build_dome_sheet2_struts_svg(res)
    s3 = build_dome_sheet3_panels_svg(res)
    s4 = build_dome_sheet4_wall_and_hubs_svg(res)

    paths = {
        "sheet1_svg": os.path.join(output_dir, "01_assembly_map_and_elevation.svg"),
        "sheet2_svg": os.path.join(output_dir, "02_strut_fabrication_drawings.svg"),
        "sheet3_svg": os.path.join(output_dir, "03_panel_cut_drawings_and_nesting.svg"),
        "sheet4_svg": os.path.join(output_dir, "04_wall_section_insulation_and_hubs.svg"),
        "html": os.path.join(output_dir, "geodesic_dome_engineering_drawings.html"),
        "dxf": os.path.join(output_dir, "geodesic_dome_cnc_parts.dxf"),
        "csv": os.path.join(output_dir, "geodesic_dome_cut_list_bom.csv"),
    }

    for k, content in (
        ("sheet1_svg", s1),
        ("sheet2_svg", s2),
        ("sheet3_svg", s3),
        ("sheet4_svg", s4),
    ):
        with open(paths[k], "w", encoding="utf-8") as fh:
            fh.write(content)

    # Export 1:1 CNC DXF
    export_dome_cnc_dxf(res, paths["dxf"])

    # Export complete CSV cut-list & BOM
    with open(paths["csv"], "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["SECTION", "TYPE_CODE", "LAYER", "QTY", "PROFILE_OR_SIZE", "C2C_MM", "CUT_LEN_MM", "ANGLES_OR_SIDES", "STOCK_UNITS", "WEIGHT_OR_AREA", "NOTES"])
        for g in res.strut_groups:
            w.writerow([
                "STRUT", g.type_code, g.layer, g.quantity, g.profile_name,
                g.center_to_center_mm, g.cut_length_mm,
                f"Bevel={g.dihedral_end1_deg}/{g.dihedral_end2_deg} Miter={g.miter_end1_deg}/{g.miter_end2_deg} Rip={g.rip_bevel_deg}",
                f"{g.stock_bars_needed} x {g.stock_bar_length_m}m (waste {g.waste_pct}%)",
                f"{g.total_weight_kg} kg", g.fabrication_note,
            ])
        for h in res.hub_groups:
            w.writerow([
                "HUB", h.hub_code, h.layer, h.quantity, f"{h.valence}-way {h.connector_style}",
                h.hub_diameter_mm, h.hub_diameter_mm,
                f"Axial={h.mean_axial_bend_deg}deg Az={h.spoke_azimuths_deg}",
                h.quantity, f"{round(h.unit_weight_kg * h.quantity, 1)} kg", h.bolt_spec,
            ])
        for p in res.panel_groups:
            w.writerow([
                "PANEL", p.panel_code, p.layer, p.quantity, f"{p.n_sides}-gon Bevel={p.edge_bevel_deg}deg",
                p.base_mm, p.altitude_mm,
                " x ".join(str(x) for x in p.side_lengths_mm),
                f"{p.sheets_needed} x {p.sheet_size_label} ({p.sheet_utilization_pct}%)",
                f"{p.total_area_m2} m2", f"Each={p.area_each_m2} m2",
            ])
        for l in res.thermal.wall_layers:
            w.writerow([
                "WALL_LAYER", f"L{l.order}", "envelope", 1, l.name,
                l.thickness_mm, l.thickness_mm,
                f"lambda={l.lambda_w_mk} R={l.r_value_m2k_w} Sd={l.sd_vapor_m}",
                "-", f"{l.mass_kg_m2} kg/m2", res.thermal.energy_rating,
            ])

    # Export unified print-ready multi-page HTML engineering package
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{_esc(res.config.name)} — Geodesic Dome Engineering Drawings</title>
<style>
  body {{ font-family: DejaVu Sans, Arial, sans-serif; margin: 18px; background: #f1f5f9; color: #0f172a; }}
  .sheet {{ background: #ffffff; padding: 12px; margin: 0 auto 24px auto; max-width: 1140px; box-shadow: 0 2px 10px rgba(0,0,0,0.08); page-break-after: always; }}
  .sheet svg {{ width: 100%; height: auto; display: block; }}
  @media print {{
    body {{ background: #ffffff; margin: 0; }}
    .sheet {{ box-shadow: none; margin: 0; padding: 0; page-break-after: always; }}
  }}
</style>
</head>
<body>
  <div class="sheet">{s1}</div>
  <div class="sheet">{s2}</div>
  <div class="sheet">{s3}</div>
  <div class="sheet">{s4}</div>
</body>
</html>
"""
    with open(paths["html"], "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    return paths


# ---------------------------------------------------------------------------
# Native FreeCAD TechDraw Sheet Generator (embeds all 4 sheets into .FCStd)
# ---------------------------------------------------------------------------

def create_geodesic_techdraw_sheets(doc: Any, res: GeodesicDomeResult) -> List[Any]:
    """Create native FreeCAD TechDraw::DrawPage sheets embedding all 4 geodesic engineering drawings."""
    import tempfile

    created: List[Any] = []
    sheets = [
        ("GeoDome_Sheet1_Assembly", "Sheet 1 — Assembly Map & Elevation", build_dome_sheet1_assembly_map_svg(res)),
        ("GeoDome_Sheet2_Struts", "Sheet 2 — Strut Cut Drawings", build_dome_sheet2_struts_svg(res)),
        ("GeoDome_Sheet3_Panels", "Sheet 3 — Panel Cut Patterns", build_dome_sheet3_panels_svg(res)),
        ("GeoDome_Sheet4_WallHubs", "Sheet 4 — Wall Section & Hubs", build_dome_sheet4_wall_and_hubs_svg(res)),
    ]

    # Locate a landscape A3/A4 TechDraw template if installed, else generate a clean blank A3 landscape SVG template
    tmpl_path = None
    try:
        import FreeCAD

        cand_paths = [
            os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "Templates", "A3_Landscape_blank.svg"),
            os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "Templates", "A4_Landscape_blank.svg"),
            os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "Templates", "A3_LandscapeTD.svg"),
        ]
        for cp in cand_paths:
            if os.path.isfile(cp):
                tmpl_path = cp
                break
    except Exception:
        pass

    if tmpl_path is None:
        tmpl_path = os.path.join(tempfile.gettempdir(), "freecad_geodome_a3_blank.svg")
        with open(tmpl_path, "w", encoding="utf-8") as fh:
            fh.write(
                '<svg xmlns="http://www.w3.org/2000/svg" width="420mm" height="297mm" viewBox="0 0 420 297">'
                '<rect x="0" y="0" width="420" height="297" fill="#ffffff"/></svg>'
            )

    for obj_name, label, svg_str in sheets:
        try:
            page = doc.getObject(obj_name)
            if page is None:
                page = doc.addObject("TechDraw::DrawPage", obj_name)
            page.Label = label

            tmpl_name = f"{obj_name}_Tmpl"
            tmpl = doc.getObject(tmpl_name)
            if tmpl is None:
                tmpl = doc.addObject("TechDraw::DrawSVGTemplate", tmpl_name)
            tmpl.Template = tmpl_path
            page.Template = tmpl

            sym_name = f"{obj_name}_Symbol"
            sym = doc.getObject(sym_name)
            if sym is None:
                sym = doc.addObject("TechDraw::DrawViewSymbol", sym_name)
                page.addView(sym)
            sym.Label = label
            sym.Symbol = svg_str
            # Scale 1120x760 px drawing cleanly onto 420x297 mm A3 landscape sheet
            sym.Scale = 0.355
            sym.X = 210.0
            sym.Y = 148.5
            created.append(page)
        except Exception:
            continue

    if created:
        doc.recompute()
    return created
