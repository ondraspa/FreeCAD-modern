# SPDX-License-Identifier: LGPL-2.1-or-later

"""1:1 Layered CNC Plotter DXF (Zund/Lectra/Gerber/Summa), SVG, and Hardware Cut-List Exporter."""

from __future__ import annotations

import csv
import html
import math
import os
from typing import Dict, List, Optional, Tuple

import numpy as np

from .cad_builder import load_mesh_from_study
from .materials import get_cable_material, get_membrane_material, get_pole_material
from .mesh_model import TensileMesh
from .patterning import CuttingPanel, PatterningResult, generate_cutting_patterns


_DXF_LAYERS: List[Tuple[str, int]] = [
    ("ROLL_BOUNDARY", 8),
    ("SEAM_LINE", 5),
    ("CUT_LINE", 1),
    ("NOTCH", 3),
    ("PATCH_CUT", 6),
    ("TEXT_MARK", 2),
]


def _dxf_polyline(layer: str, pts: List[Tuple[float, float]], closed: bool = True) -> List[str]:
    if len(pts) < 2:
        return []
    out = [
        "0",
        "POLYLINE",
        "8",
        layer,
        "66",
        "1",
        "70",
        "1" if closed else "0",
    ]
    for x, y in pts:
        out.extend(["0", "VERTEX", "8", layer, "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0.0"])
    out.extend(["0", "SEQEND", "8", layer])
    return out


def _dxf_line(layer: str, p0: Tuple[float, float], p1: Tuple[float, float]) -> List[str]:
    return [
        "0",
        "LINE",
        "8",
        layer,
        "10",
        f"{p0[0]:.3f}",
        "20",
        f"{p0[1]:.3f}",
        "30",
        "0.0",
        "11",
        f"{p1[0]:.3f}",
        "21",
        f"{p1[1]:.3f}",
        "31",
        "0.0",
    ]


def _dxf_text(layer: str, x: float, y: float, text: str, height_mm: float = 55.0) -> List[str]:
    safe = text.replace("\n", " ").replace("\r", " ")
    return [
        "0",
        "TEXT",
        "8",
        layer,
        "10",
        f"{x:.3f}",
        "20",
        f"{y:.3f}",
        "30",
        "0.0",
        "40",
        f"{height_mm:.2f}",
        "1",
        safe,
    ]


def export_patterns_dxf(pattern_res: PatterningResult, output_path: str) -> str:
    """Export 1:1 true-scale millimeter layered CNC plotter DXF (R12 compatible)."""
    roll_w_mm = pattern_res.roll_width_m * 1000.0
    roll_l_mm = max(1000.0, pattern_res.total_roll_length_m * 1000.0)

    lines: List[str] = [
        "0",
        "SECTION",
        "2",
        "HEADER",
        "9",
        "$INSUNITS",
        "70",
        "4",  # millimeters
        "0",
        "ENDSEC",
        "0",
        "SECTION",
        "2",
        "TABLES",
        "0",
        "TABLE",
        "2",
        "LAYER",
        "70",
        str(len(_DXF_LAYERS)),
    ]
    for lname, color_aci in _DXF_LAYERS:
        lines.extend(
            [
                "0",
                "LAYER",
                "2",
                lname,
                "70",
                "0",
                "62",
                str(color_aci),
                "6",
                "CONTINUOUS",
            ]
        )
    lines.extend(["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"])

    # Fabric roll boundary & 1-meter tick marks
    lines.extend(
        _dxf_polyline(
            "ROLL_BOUNDARY",
            [(0.0, 0.0), (roll_l_mm, 0.0), (roll_l_mm, roll_w_mm), (0.0, roll_w_mm)],
            closed=True,
        )
    )
    for m_tick in range(0, int(math.ceil(roll_l_mm / 1000.0)) + 1):
        xm = m_tick * 1000.0
        if xm <= roll_l_mm:
            lines.extend(_dxf_line("ROLL_BOUNDARY", (xm, -40.0), (xm, 0.0)))
            lines.extend(_dxf_text("TEXT_MARK", xm + 10.0, -90.0, f"{m_tick}m", height_mm=45.0))

    # Nested cutting panels
    for panel in pattern_res.panels:
        ox, oy = panel.roll_offset_mm
        seam_pts = [(x + ox, y + oy) for x, y in panel.seam_outline_mm]
        cut_pts = [(x + ox, y + oy) for x, y in panel.cut_outline_mm]

        lines.extend(_dxf_polyline("SEAM_LINE", seam_pts, closed=True))
        lines.extend(_dxf_polyline("CUT_LINE", cut_pts, closed=True))

        # Alignment V-notches
        for notch in panel.notches_mm:
            pl = (notch.p_left[0] + ox, notch.p_left[1] + oy)
            pt = (notch.p_tip[0] + ox, notch.p_tip[1] + oy)
            pr = (notch.p_right[0] + ox, notch.p_right[1] + oy)
            lines.extend(_dxf_line("NOTCH", pl, pt))
            lines.extend(_dxf_line("NOTCH", pt, pr))

        # Panel ID, warp grain arrow & compensation label at centroid
        s_arr = np.asarray(seam_pts, dtype=np.float64)
        cx, cy = float(np.mean(s_arr[:, 0])), float(np.mean(s_arr[:, 1]))
        lbl = (
            f"{panel.panel_id} | {panel.net_area_m2:.2f}m2 | "
            f"COMP W:{pattern_res.comp_warp_pct:.1f}% F:{pattern_res.comp_weft_pct:.1f}%"
        )
        lines.extend(_dxf_text("TEXT_MARK", cx - 0.25 * panel.cut_length_mm, cy + 20.0, lbl, height_mm=50.0))
        if panel.seam_match_labels:
            lines.extend(
                _dxf_text(
                    "TEXT_MARK",
                    cx - 0.25 * panel.cut_length_mm,
                    cy - 55.0,
                    " / ".join(panel.seam_match_labels),
                    height_mm=38.0,
                )
            )
        # Warp grain arrow along +X
        arr_len = min(350.0, 0.35 * panel.cut_length_mm)
        a0 = (cx - 0.5 * arr_len, cy - 110.0)
        a1 = (cx + 0.5 * arr_len, cy - 110.0)
        lines.extend(_dxf_line("TEXT_MARK", a0, a1))
        lines.extend(_dxf_line("TEXT_MARK", a1, (a1[0] - 35.0, a1[1] + 18.0)))
        lines.extend(_dxf_line("TEXT_MARK", a1, (a1[0] - 35.0, a1[1] - 18.0)))

    # Corner reinforcement doubling patches
    for rp in pattern_res.corner_patches:
        ox, oy = rp.roll_offset_mm
        pts = [(x + ox, y + oy) for x, y in rp.outline_mm]
        lines.extend(_dxf_polyline("PATCH_CUT", pts, closed=True))
        arr = np.asarray(pts, dtype=np.float64)
        lines.extend(
            _dxf_text(
                "TEXT_MARK",
                float(np.mean(arr[:, 0])) - 60.0,
                float(np.mean(arr[:, 1])),
                f"{rp.patch_id} ({rp.anchor_label})",
                height_mm=32.0,
            )
        )

    lines.extend(["0", "ENDSEC", "0", "EOF"])
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return output_path


def export_patterns_svg(pattern_res: PatterningResult, output_path: str) -> str:
    """Export 1:1 millimeter layered CNC / laser SVG with crisp visual roll nesting layout."""
    roll_w_mm = pattern_res.roll_width_m * 1000.0
    roll_l_mm = max(1000.0, pattern_res.total_roll_length_m * 1000.0)
    pad = 180.0
    vb_w = roll_l_mm + 2.0 * pad
    vb_h = roll_w_mm + 2.0 * pad + 260.0

    def _y(y_mm: float) -> float:
        # Flip Y so Y=0 is bottom of roll
        return pad + 220.0 + (roll_w_mm - y_mm)

    def _poly_str(pts: List[Tuple[float, float]]) -> str:
        return " ".join(f"{pad + x:.2f},{_y(y):.2f}" for x, y in pts)

    seam_els: List[str] = []
    cut_els: List[str] = []
    notch_els: List[str] = []
    patch_els: List[str] = []
    text_els: List[str] = []

    for panel in pattern_res.panels:
        ox, oy = panel.roll_offset_mm
        seam_pts = [(x + ox, y + oy) for x, y in panel.seam_outline_mm]
        cut_pts = [(x + ox, y + oy) for x, y in panel.cut_outline_mm]
        cut_els.append(
            f'  <polygon points="{_poly_str(cut_pts)}" fill="#0ea5e9" fill-opacity="0.14" '
            f'stroke="#ef4444" stroke-width="6" />'
        )
        seam_els.append(
            f'  <polygon points="{_poly_str(seam_pts)}" fill="none" '
            f'stroke="#2563eb" stroke-width="4" stroke-dasharray="22,12" />'
        )
        for n in panel.notches_mm:
            pts_n = [
                (n.p_left[0] + ox, n.p_left[1] + oy),
                (n.p_tip[0] + ox, n.p_tip[1] + oy),
                (n.p_right[0] + ox, n.p_right[1] + oy),
            ]
            notch_els.append(
                f'  <polyline points="{_poly_str(pts_n)}" fill="none" stroke="#16a34a" stroke-width="6" />'
            )
        s_arr = np.asarray(seam_pts, dtype=np.float64)
        cx, cy = float(np.mean(s_arr[:, 0])), float(np.mean(s_arr[:, 1]))
        text_els.append(
            f'  <text x="{pad + cx:.1f}" y="{_y(cy):.1f}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="85" font-weight="700" fill="#0f172a">'
            f"{html.escape(panel.panel_id)} ({panel.net_area_m2:.2f} m&#178;)</text>"
        )

    for rp in pattern_res.corner_patches:
        ox, oy = rp.roll_offset_mm
        pts = [(x + ox, y + oy) for x, y in rp.outline_mm]
        patch_els.append(
            f'  <polygon points="{_poly_str(pts)}" fill="#a855f7" fill-opacity="0.18" '
            f'stroke="#9333ea" stroke-width="5" />'
        )
        arr = np.asarray(pts, dtype=np.float64)
        text_els.append(
            f'  <text x="{pad + float(np.mean(arr[:, 0])):.1f}" y="{_y(float(np.mean(arr[:, 1]))):.1f}" '
            f'text-anchor="middle" font-family="sans-serif" font-size="55" fill="#581c87">'
            f"{html.escape(rp.patch_id)}</text>"
        )

    header_txt = (
        f"Tensile Cutting Patterns ({pattern_res.seam_mode.title()}) | "
        f"Roll: {pattern_res.roll_width_m:.2f} m x {pattern_res.total_roll_length_m:.2f} m | "
        f"{len(pattern_res.panels)} Panels + {len(pattern_res.corner_patches)} Patches | "
        f"Waste: {pattern_res.waste_pct:.1f}% | "
        f"Comp: W {pattern_res.comp_warp_pct:.1f}% / F {pattern_res.comp_weft_pct:.1f}%"
    )

    svg = "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{vb_w:.1f}mm" height="{vb_h:.1f}mm" '
            f'viewBox="0 0 {vb_w:.1f} {vb_h:.1f}">',
            f'  <rect x="0" y="0" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#f8fafc" />',
            f'  <text x="{pad:.1f}" y="130" font-family="sans-serif" font-size="105" font-weight="700" fill="#0f172a">'
            f"{html.escape(header_txt)}</text>",
            '  <g id="ROLL_BOUNDARY">',
            f'    <rect x="{pad:.1f}" y="{pad + 220.0:.1f}" width="{roll_l_mm:.1f}" height="{roll_w_mm:.1f}" '
            f'fill="#ffffff" stroke="#64748b" stroke-width="8" />',
            "  </g>",
            '  <g id="CUT_LINE">',
            *cut_els,
            "  </g>",
            '  <g id="SEAM_LINE">',
            *seam_els,
            "  </g>",
            '  <g id="NOTCH">',
            *notch_els,
            "  </g>",
            '  <g id="PATCH_CUT">',
            *patch_els,
            "  </g>",
            '  <g id="TEXT_MARK">',
            *text_els,
            "  </g>",
            "</svg>",
        ]
    )
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg + "\n")
    return output_path


def export_hardware_cut_list_csv(
    mesh: TensileMesh,
    pattern_res: PatterningResult,
    output_path: str,
    cable_end_deduction_mm: float = 80.0,
) -> str:
    """Export shop fabrication cut-list CSV for fabric panels, cables, masts, arches & poles."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    mat = get_membrane_material(mesh.material_id)

    with open(output_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Category", "Item ID", "Description / Spec", "Nominal Len (mm)", "Cut Len (mm)", "Width / Diam (mm)", "Area (m2)", "Est Weight (kg)", "Notes"])

        # 1. Membrane cutting panels
        for p in pattern_res.panels:
            wt = p.cut_area_m2 * mat.weight_g_m2 * 1.0e-3
            writer.writerow([
                "Membrane Panel",
                p.panel_id,
                mat.name,
                f"{p.flattened.length_m * 1000.0:.1f}",
                f"{p.cut_length_mm:.1f}",
                f"{p.cut_width_mm:.1f}",
                f"{p.cut_area_m2:.3f}",
                f"{wt:.2f}",
                f"Comp W:{p.flattened.comp_warp_pct:.1f}% F:{p.flattened.comp_weft_pct:.1f}%, {len(p.notches_mm)} notches",
            ])

        # 2. Corner reinforcement patches
        for rp in pattern_res.corner_patches:
            wt = rp.area_m2 * mat.weight_g_m2 * 1.0e-3
            writer.writerow([
                "Corner Patch",
                rp.patch_id,
                f"Doubling Patch ({rp.anchor_label})",
                "-",
                "-",
                "-",
                f"{rp.area_m2:.3f}",
                f"{wt:.2f}",
                "Corner membrane plate reinforcement",
            ])

        # 3. Structural edge/ridge/valley & guy cables
        for c in mesh.edge_cables:
            cmat = get_cable_material(c.cable_id)
            pts = mesh.nodes[c.node_indices]
            nom_mm = float(np.sum(np.linalg.norm(pts[1:] - pts[:-1], axis=1))) * 1000.0
            cut_mm = max(100.0, nom_mm - 2.0 * cable_end_deduction_mm)
            wt = (cut_mm * 1.0e-3) * cmat.weight_kg_m
            writer.writerow([
                "Structural Cable",
                c.name,
                cmat.name,
                f"{nom_mm:.1f}",
                f"{cut_mm:.1f}",
                f"D{cmat.diameter_mm:.1f}",
                "-",
                f"{wt:.2f}",
                f"Role={c.role}, -2x{cable_end_deduction_mm:.0f}mm swage/turnbuckle deduction",
            ])

        for g in mesh.guy_cables:
            cmat = get_cable_material(g.cable_id)
            p_top = mesh.nodes[int(g.top_node)]
            p_anc = np.asarray(g.anchor_xyz_m, dtype=np.float64)
            nom_mm = float(np.linalg.norm(p_top - p_anc)) * 1000.0
            cut_mm = max(100.0, nom_mm - 2.0 * cable_end_deduction_mm)
            wt = (cut_mm * 1.0e-3) * cmat.weight_kg_m
            writer.writerow([
                "Guy Cable",
                g.name,
                cmat.name,
                f"{nom_mm:.1f}",
                f"{cut_mm:.1f}",
                f"D{cmat.diameter_mm:.1f}",
                "-",
                f"{wt:.2f}",
                f"External tie-down, -2x{cable_end_deduction_mm:.0f}mm end fittings",
            ])

        # 4. Masts, Arches, Bale Rings & Flexible Bending-Active Poles
        for pole in mesh.poles:
            pmat = get_pole_material(pole.pole_id)
            if pole.node_indices:
                pts = mesh.nodes[pole.node_indices]
                if pole.closed and len(pts) >= 3:
                    pts = np.vstack([pts, pts[0:1]])
                nom_mm = float(np.sum(np.linalg.norm(pts[1:] - pts[:-1], axis=1))) * 1000.0
            elif len(pole.extra_coords_m) >= 2:
                pts = np.asarray(pole.extra_coords_m, dtype=np.float64)
                nom_mm = float(np.sum(np.linalg.norm(pts[1:] - pts[:-1], axis=1))) * 1000.0
            else:
                nom_mm = 0.0
            wt = (nom_mm * 1.0e-3) * pmat.weight_kg_m
            writer.writerow([
                "Pole / Mast / Arch",
                pole.name,
                pmat.name,
                f"{nom_mm:.1f}",
                f"{nom_mm:.1f}",
                f"OD {pmat.outer_diam_mm:.1f}x{pmat.wall_mm:.1f}",
                "-",
                f"{wt:.2f}",
                f"Role={pole.role}" + (" (Bending-Active)" if pole.is_bending_active else ""),
            ])

    return output_path


def export_cnc_fabrication_pack(
    study,
    output_dir: str,
    pattern_result: Optional[PatterningResult] = None,
    seam_mode: str = "geodesic",
) -> Dict[str, object]:
    """One-click CNC Plotter Fabrication Release Pack: 1:1 DXF + Layered SVG + Hardware CSV + HTML Sheet."""
    mesh = load_mesh_from_study(study)
    if mesh is None:
        raise ValueError("Active Tensile study has no serialized TensileMesh.")

    pat = pattern_result or generate_cutting_patterns(mesh, seam_mode=seam_mode)
    os.makedirs(output_dir, exist_ok=True)

    dxf_path = export_patterns_dxf(pat, os.path.join(output_dir, "cutting_patterns_1to1.dxf"))
    svg_path = export_patterns_svg(pat, os.path.join(output_dir, "cutting_patterns_nested.svg"))
    csv_path = export_hardware_cut_list_csv(mesh, pat, os.path.join(output_dir, "hardware_cut_list.csv"))

    # Build shop-floor HTML release sheet embedding the nested SVG preview
    svg_inline = open(svg_path, "r", encoding="utf-8").read()
    panel_rows = "\n".join(
        f"<tr><td><b>{html.escape(p.panel_id)}</b></td><td>{p.net_area_m2:.2f} m&sup2;</td>"
        f"<td>{p.cut_area_m2:.2f} m&sup2;</td><td>{p.cut_length_mm:.0f} mm</td>"
        f"<td>{p.cut_width_mm:.0f} mm</td><td>{p.flattened.area_error_pct:.2f}%</td>"
        f"<td>{len(p.notches_mm)}</td></tr>"
        for p in pat.panels
    )
    html_path = os.path.join(output_dir, "fabrication_summary.html")
    html_doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Tensile CNC Fabrication Pack</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 24px; color: #0f172a; }}
.kpi {{ display: flex; gap: 12px; flex-wrap: wrap; margin: 14px 0 18px; }}
.card {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 14px; background: #f8fafc; }}
.val {{ font-size: 19px; font-weight: 700; }}
.svgbox {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px; background: #fff; overflow-x: auto; }}
.svgbox svg {{ width: 100%; height: auto; max-height: 460px; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 14px; font-size: 13px; }}
th, td {{ border: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; }}
th {{ background: #e2e8f0; }}
</style></head><body>
<h1>Tensile CNC Fabrication &amp; Cutting Pattern Pack</h1>
<div class="kpi">
  <div class="card">Panels<div class="val">{len(pat.panels)} (+{len(pat.corner_patches)} patches)</div></div>
  <div class="card">Roll Width<div class="val">{pat.roll_width_m:.2f} m</div></div>
  <div class="card">Roll Required<div class="val">{pat.total_roll_length_m:.2f} m</div></div>
  <div class="card">Fabric Waste<div class="val">{pat.waste_pct:.1f}%</div></div>
  <div class="card">Compensation<div class="val">W {pat.comp_warp_pct:.1f}% / F {pat.comp_weft_pct:.1f}%</div></div>
  <div class="card">Max Flat Error<div class="val">{pat.max_area_error_pct:.2f}%</div></div>
</div>
<div class="svgbox">{svg_inline}</div>
<h2>Cutting Panel Schedule</h2>
<table><tr><th>Panel</th><th>Net Area</th><th>Cut Area</th><th>Cut Length</th><th>Cut Width</th><th>Flat Err</th><th>V-Notches</th></tr>
{panel_rows}
</table>
</body></html>"""
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    return {
        "panel_count": len(pat.panels),
        "corner_patch_count": len(pat.corner_patches),
        "dxf_path": dxf_path,
        "svg_path": svg_path,
        "csv_path": csv_path,
        "html_path": html_path,
        "roll_length_m": pat.total_roll_length_m,
        "waste_pct": pat.waste_pct,
    }
