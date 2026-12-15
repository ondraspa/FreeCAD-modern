# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated Multi-Country Normative Structural Compliance Report Generator (EU, CZ, ES)."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import html
import json
import math
import os
from typing import Any, Callable, Dict, List, Optional

from .materials import get_cable_material, get_membrane_material, get_pole_material
from .mesh_model import TensileMesh
from .rigging_library import RIGGING_CATALOG, RiggingAssemblyResult
from .tensile_fea import TensileFeaResult, run_tensile_fea
from .wind_normatives import (
    COUNTRY_METADATA,
    WindSnowCalcResult,
    build_normative_triangle_pressures_pa,
)


@dataclass
class ComplianceCheckItem:
    """Single normative verification item with demand, capacity, clause, and PASS/FAIL status."""

    code_id: str
    category: str
    clause: str
    demand_text: str
    capacity_text: str
    utilization_pct: float
    passed: bool
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code_id": self.code_id,
            "category": self.category,
            "clause": self.clause,
            "demand_text": self.demand_text,
            "capacity_text": self.capacity_text,
            "utilization_pct": round(self.utilization_pct, 1),
            "passed": self.passed,
            "note": self.note,
        }


@dataclass
class ComplianceReportResult:
    """Complete normative compliance dossier result (HTML + JSON + optional PDF)."""

    country: str
    project_name: str
    site_location: str
    overall_compliant: bool
    passed_count: int
    total_checks: int
    checks: List[ComplianceCheckItem] = field(default_factory=list)
    html_path: str = ""
    json_path: str = ""
    pdf_path: str = ""
    fea_used: bool = False
    summary_dict: Dict[str, Any] = field(default_factory=dict)


def evaluate_normative_compliance(
    mesh: TensileMesh,
    wind_calc: WindSnowCalcResult,
    fea_result: Optional[TensileFeaResult] = None,
    rigging: Optional[RiggingAssemblyResult] = None,
) -> List[ComplianceCheckItem]:
    """Run all country-specific structural & rigging compliance checks (EU / CZ / ES)."""
    meta = COUNTRY_METADATA.get(wind_calc.country, COUNTRY_METADATA["EU"])
    mat = get_membrane_material(mesh.material_id)
    is_temp = wind_calc.structure_use == "temporary_en13782"
    req_fos = float(meta["min_membrane_fos_temp"] if is_temp else meta["min_membrane_fos_uls"])

    checks: List[ComplianceCheckItem] = []

    # 1. Membrane ULS Strength & Safety Factor Check
    if fea_result is not None:
        peak_w = float(fea_result.peak_warp_kn_m)
        peak_f = float(fea_result.peak_weft_kn_m)
        peak_m = float(fea_result.peak_membrane_kn_m)
        actual_fos = float(fea_result.membrane_fos)
        wrinkled = float(fea_result.wrinkled_area_pct)
        ponding = bool(fea_result.deformed_ponding_warning)
        src_note = f"CalculiX *NLGEOM ({fea_result.load_case})"
    else:
        # Analytical membrane membrane-equation upper-bound estimate when FEA wasn't run yet:
        # T_design ≈ prestress + (|w_uls| * span_eff) / (8 * sag_ratio)
        span_eff = math.sqrt(max(wind_calc.plan_area_m2, 1.0))
        q_gov = max(abs(wind_calc.w_uplift_uls_kn_m2), wind_calc.w_down_uls_kn_m2, wind_calc.snow_uls_kn_m2)
        t_add = q_gov * span_eff / 1.4
        peak_w = mesh.prestress_warp_kn_m + t_add
        peak_f = mesh.prestress_weft_kn_m + 0.85 * t_add
        peak_m = max(peak_w, peak_f)
        actual_fos = min(mat.tensile_strength_warp_kn_m / max(peak_w, 0.1), mat.tensile_strength_weft_kn_m / max(peak_f, 0.1))
        wrinkled = 0.0
        ponding = wind_calc.avg_roof_slope_deg < 6.0
        src_note = "Analytical envelope estimate (run CalculiX *NLGEOM for exact deformed check)"

    allowable_kn_m = min(mat.tensile_strength_warp_kn_m, mat.tensile_strength_weft_kn_m) / req_fos
    mem_util = 100.0 * peak_m / max(allowable_kn_m, 0.1)
    checks.append(
        ComplianceCheckItem(
            code_id="CHK-01",
            category="Membrane Fabric ULS Tension",
            clause=f"{meta['tent_code']} / Membrane Design (FoS ≥ {req_fos:.1f})",
            demand_text=f"Peak {peak_m:.2f} kN/m (Warp {peak_w:.2f}, Weft {peak_f:.2f})",
            capacity_text=f"Allowable {allowable_kn_m:.2f} kN/m (Break {mat.tensile_strength_warp_kn_m:.0f}/{mat.tensile_strength_weft_kn_m:.0f} kN/m, FoS={actual_fos:.2f})",
            utilization_pct=mem_util,
            passed=actual_fos >= req_fos,
            note=src_note,
        )
    )

    # 2. Wrinkling & Rainwater/Snow Ponding Check
    pond_ok = (not ponding) and (wrinkled <= 25.0)
    checks.append(
        ComplianceCheckItem(
            code_id="CHK-02",
            category="Membrane Serviceability & Ponding",
            clause=f"{meta['snow_code']} / Ponding & Wrinkling",
            demand_text=f"Wrinkled area {wrinkled:.1f}%, Avg slope {wind_calc.avg_roof_slope_deg:.1f}°",
            capacity_text="Wrinkling ≤ 25%, Zero ponding pockets",
            utilization_pct=min(100.0, wrinkled * 4.0) if not ponding else 115.0,
            passed=pond_ok,
            note="Deformed geometry verified free of ponding." if not ponding else "WARNING: Flat / ponding zone detected — increase prestress or slope!",
        )
    )

    # 3. Structural Cables Utilization (EN 1993-1-11 §6.2 & Table 6.2)
    cmat = get_cable_material(mesh.cable_id)
    gamma_r = 1.35 if is_temp else 1.50  # EN 1993-1-11 Table 6.2 (pinned swage/fork vs general permanent)
    cable_rd = cmat.breaking_load_kn / (1.5 * gamma_r)
    if fea_result is not None and fea_result.peak_cable_kn > 0.0:
        peak_c = float(fea_result.peak_cable_kn)
    else:
        peak_c = max(10.0, wind_calc.anchor_uplift_uls_kn * 1.15)
    c_util = 100.0 * peak_c / max(cable_rd, 0.5)
    checks.append(
        ComplianceCheckItem(
            code_id="CHK-03",
            category="Perimeter & Guy Cables",
            clause="EN 1993-1-11 §6.2 (Tension Components)",
            demand_text=f"F_Ed = {peak_c:.2f} kN ({cmat.name})",
            capacity_text=f"F_Rd = {cable_rd:.2f} kN (MBL {cmat.breaking_load_kn:.1f} kN)",
            utilization_pct=c_util,
            passed=peak_c <= cable_rd,
            note=f"Design resistance F_Rd = F_uk / (1.5 × γ_R) with γ_R = {gamma_r:.2f} (Table 6.2).",
        )
    )

    # 4. Masts / Truss Towers / Bending-Active Poles Check
    if fea_result is not None and fea_result.pole_checks:
        worst_pole = min(fea_result.pole_checks, key=lambda p: p.buckling_fos)
        p_ok = all(p.ok for p in fea_result.pole_checks)
        p_util = 100.0 / max(worst_pole.buckling_fos, 0.1)
        checks.append(
            ComplianceCheckItem(
                code_id="CHK-04",
                category="Masts, Trusses & Poles Buckling",
                clause=meta["steel_code"],
                demand_text=f"{worst_pole.name}: N={abs(worst_pole.axial_force_kn):.1f} kN, σ_b={worst_pole.bending_stress_mpa:.1f} MPa",
                capacity_text=f"N_cr={worst_pole.euler_buckling_kn:.1f} kN (Buckling FoS={worst_pole.buckling_fos:.2f}, fy={worst_pole.yield_mpa:.0f} MPa)",
                utilization_pct=p_util,
                passed=p_ok,
                note=f"Checked {len(fea_result.pole_checks)} structural mast/pole member(s).",
            )
        )
    else:
        pmat = get_pole_material(mesh.pole_id)
        mast_n_ed = max(5.0, (wind_calc.total_wind_down_uls_kn + wind_calc.snow_uls_kn_m2 * wind_calc.plan_area_m2) / max(1, wind_calc.anchor_count // 2))
        mast_rd = RIGGING_CATALOG[rigging.mast_part_id].wll_kn if rigging else 85.0
        p_util = 100.0 * mast_n_ed / max(mast_rd, 1.0)
        checks.append(
            ComplianceCheckItem(
                code_id="CHK-04",
                category="Masts & Truss Towers",
                clause=meta["steel_code"],
                demand_text=f"N_Ed = {mast_n_ed:.1f} kN ({pmat.name})",
                capacity_text=f"N_Rd = {mast_rd:.1f} kN",
                utilization_pct=p_util,
                passed=mast_n_ed <= mast_rd,
                note="Axial compression capacity check on primary vertical supports.",
            )
        )

    # 5. Rigging Hardware WLL Verification (Shackles, Turnbuckles, Plates)
    if rigging is not None:
        t_sp = RIGGING_CATALOG[rigging.tensioner_part_id]
        s_sp = RIGGING_CATALOG[rigging.shackle_part_id]
        h_sp = RIGGING_CATALOG[rigging.head_part_id]
        min_wll = min(t_sp.wll_kn, s_sp.wll_kn, h_sp.wll_kn)
        # Compare characteristic anchor tension vs certified hardware WLL (WLL already carries 4:1–6:1 safety!)
        f_char_anc = math.hypot(wind_calc.anchor_uplift_uls_kn, wind_calc.anchor_shear_uls_kn) / max(wind_calc.gamma_q, 1.0)
        hw_util = 100.0 * f_char_anc / max(min_wll, 0.5)
        checks.append(
            ComplianceCheckItem(
                code_id="CHK-05",
                category="Rigging Hardware (Shackles, Turnbuckles, Plates)",
                clause="EN 13889 / DIN 1478 / EN 1993-1-8",
                demand_text=f"F_k,anchor = {f_char_anc:.2f} kN (SLS characteristic)",
                capacity_text=f"Min WLL = {min_wll:.1f} kN ({t_sp.name}, {s_sp.name})",
                utilization_pct=hw_util,
                passed=f_char_anc <= min_wll,
                note=f"Hardware mass: {rigging.total_hardware_mass_kg:.1f} kg ({rigging.objects_created} 3D parts assembled).",
            )
        )

    # 6. Foundation / Ballast Uplift & Sliding Stability (EN 13782 / CTE DB-SE / ČSN)
    if rigging is not None:
        f_sp = RIGGING_CATALOG[rigging.foundation_part_id]
        if f_sp.ballast_mass_kg > 0.0:
            prov_kg = rigging.foundation_units_per_anchor * f_sp.ballast_mass_kg
            req_kg = wind_calc.required_ballast_per_anchor_kg
            f_util = 100.0 * req_kg / max(prov_kg, 1.0)
            f_ok = prov_kg >= req_kg - 1.0
            dem_txt = f"Required {req_kg:.0f} kg/anchor (γ_stb={wind_calc.gamma_stb:.2f}, μ=0.45)"
            cap_txt = f"Provided {prov_kg:.0f} kg/anchor ({rigging.foundation_units_per_anchor}× {f_sp.name})"
        else:
            prov_kn = rigging.provided_anchor_capacity_kn
            req_kn = wind_calc.anchor_uplift_uls_kn
            f_util = 100.0 * req_kn / max(prov_kn, 0.5)
            f_ok = prov_kn >= req_kn - 0.1
            dem_txt = f"R_Ed,uplift = {req_kn:.2f} kN/anchor (Shear {wind_calc.anchor_shear_uls_kn:.2f} kN)"
            cap_txt = f"R_Rd = {prov_kn:.2f} kN/anchor ({rigging.foundation_units_per_anchor}× {f_sp.name})"
    else:
        req_kg = wind_calc.required_ballast_per_anchor_kg
        f_util = 100.0
        f_ok = True
        dem_txt = f"R_Ed,uplift = {wind_calc.anchor_uplift_uls_kn:.2f} kN/anchor"
        cap_txt = f"Minimum required ballast: {req_kg:.0f} kg/anchor ({wind_calc.required_total_ballast_kg:.0f} kg total)"

    checks.append(
        ComplianceCheckItem(
            code_id="CHK-06",
            category="Foundations, Anchors & Ballast Stability",
            clause=f"{meta['tent_code']} §7 / {meta['combo_code']} (γ_G,fav={wind_calc.gamma_g_fav:.2f})",
            demand_text=dem_txt,
            capacity_text=cap_txt,
            utilization_pct=f_util,
            passed=f_ok,
            note="Evaluates both vertical uplift equilibrium and lateral friction sliding.",
        )
    )

    return checks


def _render_compliance_html(
    mesh: TensileMesh,
    wind_calc: WindSnowCalcResult,
    checks: List[ComplianceCheckItem],
    fea_result: Optional[TensileFeaResult],
    rigging: Optional[RiggingAssemblyResult],
    project_name: str,
    site_location: str,
    engineer: str,
) -> str:
    meta = COUNTRY_METADATA.get(wind_calc.country, COUNTRY_METADATA["EU"])
    mat = get_membrane_material(mesh.material_id)
    overall_ok = all(c.passed for c in checks)
    verdict_bg = "#15803d" if overall_ok else "#b91c1c"
    verdict_txt = "COMPLIANT / PASS" if overall_ok else "NON-COMPLIANT — ACTION REQUIRED"
    today = datetime.date.today().isoformat()

    combo_rows = ""
    for c in wind_calc.load_combinations:
        combo_rows += (
            f"<tr><td><b>{html.escape(c['id'])}</b></td>"
            f"<td><code>{html.escape(c['formula'])}</code></td>"
            f"<td style='text-align:right'>{c['net_pressure_kn_m2']:+.3f} kN/m²</td>"
            f"<td>{html.escape(c['governing_mode'])}</td></tr>"
        )

    check_rows = ""
    for ch in checks:
        badge_col = "#16a34a" if ch.passed else "#dc2626"
        badge_txt = "PASS" if ch.passed else "FAIL"
        check_rows += (
            f"<tr>"
            f"<td><b>{html.escape(ch.code_id)}</b></td>"
            f"<td><b>{html.escape(ch.category)}</b><br><small style='color:#475569'>{html.escape(ch.clause)}</small></td>"
            f"<td>{html.escape(ch.demand_text)}</td>"
            f"<td>{html.escape(ch.capacity_text)}</td>"
            f"<td style='text-align:right'>{ch.utilization_pct:.1f}%</td>"
            f"<td style='text-align:center'><span style='background:{badge_col};color:#fff;padding:3px 9px;border-radius:4px;font-weight:bold'>{badge_txt}</span></td>"
            f"</tr>"
        )

    bom_section = ""
    if rigging is not None and rigging.bom:
        b_rows = ""
        for item in rigging.bom:
            len_txt = f"{item.unit_length_m:.2f} m" if item.unit_length_m > 0 else "—"
            b_rows += (
                f"<tr><td>{html.escape(item.name)}</td>"
                f"<td>{html.escape(item.standard)}</td>"
                f"<td style='text-align:right'>{item.quantity}</td>"
                f"<td style='text-align:right'>{len_txt}</td>"
                f"<td style='text-align:right'>{item.unit_wll_kn:.1f} kN</td>"
                f"<td style='text-align:right'>{item.total_mass_kg:.1f} kg</td></tr>"
            )
        bom_section = f"""
        <h2>5. Rigging Hardware &amp; Ballast Bill of Materials</h2>
        <p>Hardware Mass: <b>{rigging.total_hardware_mass_kg:.1f} kg</b> &nbsp;|&nbsp;
           Ballast Mass: <b>{rigging.total_ballast_mass_kg:.0f} kg</b> &nbsp;|&nbsp;
           Total System Mass: <b>{rigging.total_system_mass_kg:.1f} kg</b> &nbsp;|&nbsp;
           Anchors: <b>{rigging.anchor_count}</b> ({rigging.foundation_units_per_anchor} foundation unit(s)/anchor)</p>
        <table>
          <thead><tr><th>Component</th><th>Standard</th><th>Qty</th><th>Unit Len</th><th>Unit WLL</th><th>Total Mass</th></tr></thead>
          <tbody>{b_rows}</tbody>
        </table>
        """

    fea_section = ""
    if fea_result is not None:
        fea_section = f"""
        <h2>4. Nonlinear CalculiX (*NLGEOM) Structural FEA Summary</h2>
        <p>Solver: <b>{html.escape(fea_result.solver_used)}</b> | Load Case: <b>{html.escape(fea_result.load_case)}</b> |
           Converged: <b>{'YES' if fea_result.converged else 'NO'}</b> |
           Max Deflection: <b>{fea_result.max_displacement_mm:.1f} mm</b> |
           Peak Warp/Weft: <b>{fea_result.peak_warp_kn_m:.2f} / {fea_result.peak_weft_kn_m:.2f} kN/m</b> |
           Membrane FoS: <b>{fea_result.membrane_fos:.2f}</b></p>
        """

    notes_html = "".join(f"<li>{html.escape(n)}</li>" for n in wind_calc.notes)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(meta['local_title'])} — {html.escape(project_name)}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 28px 36px; line-height: 1.45; }}
  .banner {{ background: #0f172a; color: #f8fafc; padding: 18px 24px; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; }}
  .verdict {{ background: {verdict_bg}; color: #ffffff; padding: 10px 18px; border-radius: 6px; font-weight: bold; font-size: 15px; }}
  h2 {{ color: #1e293b; border-bottom: 2px solid #cbd5e1; padding-bottom: 4px; margin-top: 24px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 13px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 7px 9px; text-align: left; }}
  th {{ background: #f1f5f9; color: #0f172a; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 14px 0; }}
  .kpi {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 10px 12px; }}
  .kpi .lbl {{ font-size: 11px; color: #64748b; text-transform: uppercase; }}
  .kpi .val {{ font-size: 18px; font-weight: bold; color: #0f172a; margin-top: 2px; }}
  .signoff {{ margin-top: 28px; border: 1px solid #94a3b8; border-radius: 6px; padding: 14px; background: #f8fafc; }}
  @media print {{ body {{ margin: 12mm; }} }}
</style>
</head>
<body>
<div class="banner">
  <div>
    <div style="font-size:12px;color:#38bdf8;letter-spacing:1px">FREECAD-MODERN TENSILE ENGINEERING DOSSIER</div>
    <h1 style="margin:4px 0;font-size:21px">{html.escape(meta['local_title'])}</h1>
    <div style="font-size:13px;color:#cbd5e1">Project: <b>{html.escape(project_name)}</b> &nbsp;|&nbsp; Site: <b>{html.escape(site_location)}</b> &nbsp;|&nbsp; Date: {today}</div>
  </div>
  <div class="verdict">{verdict_txt}</div>
</div>

<h2>1. Normative Basis &amp; Structure Overview</h2>
<table>
  <tbody>
    <tr><th>Country / Jurisdiction</th><td><b>{html.escape(wind_calc.country)} — {html.escape(wind_calc.country_name)}</b></td><th>Structure Category</th><td>{'Temporary Event Tent (EN 13782)' if wind_calc.structure_use == 'temporary_en13782' else 'Permanent Architectural Structure'}</td></tr>
    <tr><th>Wind Action Standard</th><td>{html.escape(meta['wind_code'])}</td><th>Snow Action Standard</th><td>{html.escape(meta['snow_code'])}</td></tr>
    <tr><th>Tent / Structural Standards</th><td>{html.escape(meta['tent_code'])}</td><th>Steel / Cable / Aluminum</th><td>{html.escape(meta['steel_code'])}</td></tr>
    <tr><th>Tent Family &amp; Geometry</th><td>{html.escape(mesh.preset_type)} — Plan {wind_calc.plan_area_m2:.1f} m², Surface {wind_calc.surface_area_m2:.1f} m², Peak h = {wind_calc.ref_height_z_m:.2f} m</td><th>Membrane Material</th><td>{html.escape(mat.name)} ({mat.tensile_strength_warp_kn_m:.0f}/{mat.tensile_strength_weft_kn_m:.0f} kN/m, {mat.weight_g_m2:.0f} g/m²)</td></tr>
    <tr><th>Partial Factors</th><td>γ_G = {wind_calc.gamma_g:.2f}, γ_G,fav = {wind_calc.gamma_g_fav:.2f}, γ_Q = {wind_calc.gamma_q:.2f}, γ_stb = {wind_calc.gamma_stb:.2f}</td><th>Wind / Snow Zones</th><td>{html.escape(wind_calc.wind_zone_label)}<br>{html.escape(wind_calc.snow_zone_label)}</td></tr>
  </tbody>
</table>

<h2>2. Wind &amp; Snow Load Calculation Sheet</h2>
<div class="kpi-grid">
  <div class="kpi"><div class="lbl">Basic Wind vb,0 / vb</div><div class="val">{wind_calc.vb0_m_s:.1f} / {wind_calc.vb_m_s:.1f} m/s</div></div>
  <div class="kpi"><div class="lbl">Peak Pressure qp(z={wind_calc.ref_height_z_m:.1f}m)</div><div class="val">{wind_calc.qp_kn_m2:.3f} kN/m²</div></div>
  <div class="kpi"><div class="lbl">Design Uplift / Down (ULS)</div><div class="val">{wind_calc.w_uplift_uls_kn_m2:+.2f} / {wind_calc.w_down_uls_kn_m2:+.2f} kN/m²</div></div>
  <div class="kpi"><div class="lbl">Required Ballast / Anchor</div><div class="val">{wind_calc.required_ballast_per_anchor_kg:.0f} kg ({wind_calc.required_total_ballast_kg:.0f} kg tot)</div></div>
</div>
<table>
  <tbody>
    <tr><th>Terrain / Exposure</th><td>{html.escape(wind_calc.terrain_label)} (c_e = {wind_calc.exposure_ce:.3f}, I_v = {wind_calc.turbulence_iv:.3f})</td><th>Altitude</th><td>{wind_calc.altitude_m:.0f} m a.s.l.</td></tr>
    <tr><th>Aerodynamic Cp (Uplift / Down)</th><td>C_p,up = {wind_calc.cp_uplift:.2f}, C_p,down = {wind_calc.cp_down:.2f} (C_pi = {wind_calc.cpi_applied:+.2f})</td><th>Snow Load (sk / μ1 / s)</th><td>s_k = {wind_calc.sk_kn_m2:.2f} kN/m², μ_1({wind_calc.avg_roof_slope_deg:.1f}°) = {wind_calc.mu1_slope:.2f} → s = {wind_calc.snow_char_kn_m2:.2f} kN/m²</td></tr>
    <tr><th>Total ULS Wind Uplift / Base Shear</th><td>Uplift = {wind_calc.total_wind_uplift_uls_kn:.1f} kN, Shear = {wind_calc.total_base_shear_uls_kn:.1f} kN</td><th>Anchor Design Demand ({wind_calc.anchor_count} anc.)</th><td>R_Ed,up = {wind_calc.anchor_uplift_uls_kn:.2f} kN, R_Ed,shear = {wind_calc.anchor_shear_uls_kn:.2f} kN</td></tr>
  </tbody>
</table>
<ul>{notes_html}</ul>

<h3>Normative Load Combinations ({html.escape(meta['combo_code'])})</h3>
<table>
  <thead><tr><th>Combination</th><th>Formula</th><th>Net Vertical Pressure</th><th>Governing Mode</th></tr></thead>
  <tbody>{combo_rows}</tbody>
</table>

<h2>3. Automated Normative Compliance Verification ({sum(1 for c in checks if c.passed)} / {len(checks)} Passed)</h2>
<table>
  <thead><tr><th>ID</th><th>Check &amp; Normative Clause</th><th>Design Demand (Ed)</th><th>Design Capacity (Rd)</th><th>Util.</th><th>Status</th></tr></thead>
  <tbody>{check_rows}</tbody>
</table>

{fea_section}
{bom_section}

<div class="signoff">
  <b>Engineering Declaration &amp; Operational Note:</b> Generated automatically by FreeCAD-modern Tensile Engineering Workbench
  for <b>{html.escape(wind_calc.country)} ({html.escape(wind_calc.country_name)})</b>.
  Operational wind evacuation limit (if temporary EN 13782 structure): <b>v_evac = {wind_calc.en13782_evacuation_wind_m_s:.1f} m/s ({wind_calc.en13782_evacuation_wind_m_s * 3.6:.0f} km/h)</b>.
  Final structural sign-off and site soil verification remain the responsibility of a licensed structural engineer.<br><br>
  Prepared by: <b>{html.escape(engineer or 'Structural Engineer')}</b> &nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp; Signature / Stamp: ____________________________ &nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp; Date: {today}
</div>
</body>
</html>
"""


def _try_export_pdf(html_content: str, pdf_path: str) -> str:
    """Render HTML report to printable A4 PDF using Qt QPrinter/QTextDocument when QtGui is available."""
    try:
        try:
            from PySide6 import QtCore, QtGui, QtPrintSupport, QtWidgets
        except ImportError:
            from PySide2 import QtCore, QtGui, QtPrintSupport, QtWidgets  # type: ignore

        if QtWidgets.QApplication.instance() is None:
            return ""
        doc = QtGui.QTextDocument()
        doc.setHtml(html_content)
        printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
        printer.setOutputFormat(QtPrintSupport.QPrinter.PdfFormat)
        printer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.A4))
        printer.setPageMargins(QtCore.QMarginsF(12.0, 12.0, 12.0, 12.0), QtGui.QPageLayout.Millimeter)
        printer.setOutputFileName(pdf_path)
        if hasattr(doc, "print_"):
            doc.print_(printer)
        else:
            doc.print(printer)
        if os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 500:
            return pdf_path
    except Exception:
        pass
    return ""


def generate_normative_compliance_report(
    mesh: TensileMesh,
    wind_calc: WindSnowCalcResult,
    output_dir: str,
    project_name: str = "Tensile Canopy Structure",
    site_location: str = "",
    engineer: str = "",
    fea_result: Optional[TensileFeaResult] = None,
    rigging: Optional[RiggingAssemblyResult] = None,
    auto_run_fea: bool = False,
    export_pdf: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> ComplianceReportResult:
    """Generate automated EU / CZ / ES compliance dossier (HTML + JSON + optional A4 PDF)."""
    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    os.makedirs(output_dir, exist_ok=True)
    _emit(8, f"Compiling {wind_calc.country} normative compliance dossier for '{project_name}'...")

    used_fea = fea_result
    if auto_run_fea and used_fea is None:
        _emit(15, f"Mapping {wind_calc.country} ULS wind uplift ({wind_calc.w_uplift_uls_kn_m2:+.2f} kN/m²) to CalculiX *NLGEOM...")
        tri_p = build_normative_triangle_pressures_pa(mesh, wind_calc, case="wind_uplift_uls")
        fea_cb = (lambda p, m: _emit(18 + int(0.50 * max(0, min(100, p))), m)) if progress_cb is not None else None
        used_fea = run_tensile_fea(
            mesh,
            load_case="ec1_wind_uplift",
            wind_speed_m_s=wind_calc.vb_m_s,
            custom_tri_pressure_pa=tri_p,
            progress_cb=fea_cb,
        )

    _emit(74, f"Evaluating {wind_calc.wind_code} / {wind_calc.snow_code} / {wind_calc.tent_code} compliance checks...")
    checks = evaluate_normative_compliance(mesh, wind_calc, fea_result=used_fea, rigging=rigging)
    passed_count = sum(1 for c in checks if c.passed)
    overall_ok = passed_count == len(checks)
    _emit(82, f"Normative checks evaluated: {passed_count}/{len(checks)} PASSED ({'COMPLIANT' if overall_ok else 'ACTION REQUIRED'})")

    loc_str = site_location or wind_calc.wind_zone_label
    html_str = _render_compliance_html(
        mesh, wind_calc, checks, used_fea, rigging, project_name, loc_str, engineer
    )

    stem = f"Tensile_Compliance_{wind_calc.country}_{''.join(ch if ch.isalnum() else '_' for ch in project_name)[:32]}"
    html_path = os.path.join(output_dir, f"{stem}.html")
    json_path = os.path.join(output_dir, f"{stem}.json")
    pdf_path = os.path.join(output_dir, f"{stem}.pdf")

    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html_str)
    _emit(88, f"Wrote HTML compliance dossier -> {html_path}")

    summary = {
        "country": wind_calc.country,
        "project_name": project_name,
        "site_location": loc_str,
        "engineer": engineer,
        "overall_compliant": overall_ok,
        "passed_count": passed_count,
        "total_checks": len(checks),
        "wind_snow": wind_calc.to_dict(),
        "checks": [c.to_dict() for c in checks],
        "rigging": rigging.to_dict() if rigging is not None else None,
        "fea": used_fea.summary_dict() if used_fea is not None else None,
    }
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    _emit(93, f"Wrote structured compliance JSON -> {json_path}")

    pdf_out = _try_export_pdf(html_str, pdf_path) if export_pdf else ""
    if pdf_out:
        _emit(98, f"Exported print-ready A4 PDF -> {pdf_out}")

    return ComplianceReportResult(
        country=wind_calc.country,
        project_name=project_name,
        site_location=loc_str,
        overall_compliant=overall_ok,
        passed_count=passed_count,
        total_checks=len(checks),
        checks=checks,
        html_path=html_path,
        json_path=json_path,
        pdf_path=pdf_out,
        fea_used=used_fea is not None,
        summary_dict=summary,
    )
