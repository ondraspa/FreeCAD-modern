# SPDX-License-Identifier: LGPL-2.1-or-later

"""Country-specific Wind & Snow Load Calculator for Tensile Membranes & Tents (EU, CZ, ES)."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .mesh_model import TensileMesh


# ---------------------------------------------------------------------------
# Country Normative Catalogs (EU Eurocode, CZ ČSN EN NA, ES CTE DB-SE-AE)
# ---------------------------------------------------------------------------

COUNTRY_METADATA: Dict[str, Dict[str, Any]] = {
    "EU": {
        "name": "European Union (Eurocode Generic)",
        "local_title": "Structural Normative Compliance Report — Eurocode (EU)",
        "wind_code": "EN 1991-1-4:2005 + A1:2010",
        "snow_code": "EN 1991-1-3:2003 + A1:2015",
        "tent_code": "EN 13782:2015 (Temporary Structures — Tents)",
        "steel_code": "EN 1993-1-1 / EN 1993-1-11 (Cables) / EN 1999-1-1 (Aluminum)",
        "combo_code": "EN 1990:2002 (Basis of Structural Design)",
        "gamma_g": 1.35,
        "gamma_g_fav": 0.90,
        "gamma_q": 1.50,
        "gamma_stb_ballast": 1.50,
        "psi0_wind": 0.60,
        "psi0_snow": 0.50,
        "air_density": 1.25,
        "min_membrane_fos_uls": 4.0,
        "min_membrane_fos_temp": 3.5,
    },
    "CZ": {
        "name": "Czech Republic (Česká republika — ČSN EN NA)",
        "local_title": "Statický posudek a soulad s normami — Česká republika (ČSN EN)",
        "wind_code": "ČSN EN 1991-1-4 + Národní příloha NA (Větrné oblasti I–V)",
        "snow_code": "ČSN EN 1991-1-3 + Národní příloha NA (Sněhové oblasti I–VIII)",
        "tent_code": "ČSN EN 13782:2015 (Dočasné stavby — Stany)",
        "steel_code": "ČSN EN 1993-1-1 / ČSN EN 1993-1-11 / ČSN EN 1999-1-1",
        "combo_code": "ČSN EN 1990 + NA",
        "gamma_g": 1.35,
        "gamma_g_fav": 0.90,
        "gamma_q": 1.50,
        "gamma_stb_ballast": 1.50,
        "psi0_wind": 0.60,
        "psi0_snow": 0.50,
        "air_density": 1.25,
        "min_membrane_fos_uls": 4.0,
        "min_membrane_fos_temp": 3.5,
    },
    "ES": {
        "name": "Spain (España — CTE DB-SE-AE + UNE-EN)",
        "local_title": "Informe de Cumplimiento Normativo Estructural — España (CTE DB-SE-AE / UNE-EN)",
        "wind_code": "CTE DB-SE-AE §3.3 (Zonas Eólicas A, B, C) + UNE-EN 1991-1-4",
        "snow_code": "CTE DB-SE-AE §3.5 (Zonas Climáticas de Nieve 1–7) + UNE-EN 1991-1-3",
        "tent_code": "UNE-EN 13782:2016 (Estructuras Temporales — Carpas)",
        "steel_code": "Código Estructural / CTE DB-SE-A / UNE-EN 1993-1-11 / UNE-EN 1999-1-1",
        "combo_code": "CTE DB-SE §4.2 + UNE-EN 1990",
        "gamma_g": 1.35,
        "gamma_g_fav": 0.80,  # CTE DB-SE Table 4.1 favorable permanent action = 0.80 (stricter uplift check!)
        "gamma_q": 1.50,
        "gamma_stb_ballast": 1.50,
        "psi0_wind": 0.60,
        "psi0_snow": 0.50,
        "air_density": 1.25,
        "min_membrane_fos_uls": 4.0,
        "min_membrane_fos_temp": 3.5,
    },
}


# Wind zones per country: zone_id -> (label, vb0_m_s)
WIND_ZONES: Dict[str, Dict[str, Tuple[str, float]]] = {
    "EU": {
        "EU_22": ("Zone 1 — Sheltered Inland (vb,0 = 22.0 m/s)", 22.0),
        "EU_24": ("Zone 2 — Central Inland (vb,0 = 24.0 m/s)", 24.0),
        "EU_26": ("Zone 3 — Standard European (vb,0 = 26.0 m/s)", 26.0),
        "EU_28": ("Zone 4 — Exposed / Coastal (vb,0 = 28.0 m/s)", 28.0),
        "EU_30": ("Zone 5 — High Wind Coastal / Alpine (vb,0 = 30.0 m/s)", 30.0),
    },
    "CZ": {
        "CZ_I": ("Oblast I — Praha, Plzeň, Č. Budějovice (vb,0 = 22.5 m/s)", 22.5),
        "CZ_II": ("Oblast II — Brno, Olomouc, Pardubice, H. Králové (vb,0 = 25.0 m/s)", 25.0),
        "CZ_III": ("Oblast III — Ostrava, Liberec, Vysočina, Zlín (vb,0 = 27.5 m/s)", 27.5),
        "CZ_IV": ("Oblast IV — Krušné hory, Jeseníky, Beskydy (vb,0 = 30.0 m/s)", 30.0),
        "CZ_V": ("Oblast V — Krkonoše / Vrcholové partie >1200 m (vb,0 = 36.0 m/s)", 36.0),
    },
    "ES": {
        "ES_A": ("Zona A — Madrid, Zaragoza, Valladolid, Córdoba (vb = 26.0 m/s)", 26.0),
        "ES_B": ("Zona B — Barcelona, Valencia, Sevilla, Málaga, Alicante (vb = 27.0 m/s)", 27.0),
        "ES_C": ("Zona C — Bilbao, A Coruña, Cádiz, Baleares, Canarias, Pirineos (vb = 29.0 m/s)", 29.0),
    },
}


# Snow zones per country: zone_id -> (label, sk_base_kn_m2, alt_slope_kn_m2_per_100m)
SNOW_ZONES: Dict[str, Dict[str, Tuple[str, float, float]]] = {
    "EU": {
        "EU_S1": ("Lowland / Maritime (sk = 0.50 kN/m²)", 0.50, 0.08),
        "EU_S2": ("Central European Standard (sk = 0.85 kN/m²)", 0.85, 0.12),
        "EU_S3": ("Sub-Alpine / Continental (sk = 1.50 kN/m²)", 1.50, 0.20),
        "EU_S4": ("Alpine High Snow (sk = 2.50 kN/m²)", 2.50, 0.35),
    },
    "CZ": {
        "CZ_I": ("Sněhová oblast I — Praha, Polabí, Jižní Morava (sk = 0.70 kN/m²)", 0.70, 0.0),
        "CZ_II": ("Sněhová oblast II — Brno, Plzeň, Ostrava (sk = 1.00 kN/m²)", 1.00, 0.0),
        "CZ_III": ("Sněhová oblast III — České Budějovice, Zlín, Vysočina (sk = 1.50 kN/m²)", 1.50, 0.0),
        "CZ_IV": ("Sněhová oblast IV — Liberec, Podhůří (sk = 2.00 kN/m²)", 2.00, 0.0),
        "CZ_V": ("Sněhová oblast V — Šumava, Jeseníky (sk = 2.50 kN/m²)", 2.50, 0.0),
        "CZ_VI": ("Sněhová oblast VI — Beskydy, Jizerské hory (sk = 3.00 kN/m²)", 3.00, 0.0),
        "CZ_VII": ("Sněhová oblast VII — Horské oblasti (sk = 4.00 kN/m²)", 4.00, 0.0),
    },
    "ES": {
        # CTE DB-SE-AE Table 3.8 exact Spanish winter zones (base at 0m + altitude curve)
        "ES_Z1": ("Zona 1 — Pirineos / Cordillera Cantábrica alta (ej. Jaca, Vielha)", 0.60, 0.18),
        "ES_Z2": ("Zona 2 — Meseta Norte / Sistema Ibérico (ej. Burgos, Soria, León)", 0.50, 0.14),
        "ES_Z3": ("Zona 3 — Navarra, La Rioja, Aragón interior (ej. Pamplona, Teruel)", 0.40, 0.12),
        "ES_Z4": ("Zona 4 — Madrid, Castilla-La Mancha, Zaragoza (ej. Madrid 650 m ≈ 0.60)", 0.25, 0.06),
        "ES_Z5": ("Zona 5 — Cataluña / Levante / Baleares (ej. Barcelona, Valencia)", 0.20, 0.05),
        "ES_Z6": ("Zona 6 — Andalucía / Extremadura / Galicia costa (ej. Sevilla, Bilbao)", 0.20, 0.04),
        "ES_Z7": ("Zona 7 — Canarias / Costa Sur cálida (ej. Málaga, Tenerife)", 0.00, 0.02),
    },
}


# Quick City Presets: (country, city_label, wind_zone, snow_zone, terrain_cat, altitude_m)
CITY_PRESETS: List[Dict[str, Any]] = [
    {"country": "ES", "city": "Madrid (Zona A, Nieve Z4, 650 m)", "wind_zone": "ES_A", "snow_zone": "ES_Z4", "terrain": "III", "altitude_m": 650.0},
    {"country": "ES", "city": "Barcelona (Zona B, Nieve Z5, 25 m)", "wind_zone": "ES_B", "snow_zone": "ES_Z5", "terrain": "III", "altitude_m": 25.0},
    {"country": "ES", "city": "Bilbao / Costa Norte (Zona C, Nieve Z6, 30 m)", "wind_zone": "ES_C", "snow_zone": "ES_Z6", "terrain": "II", "altitude_m": 30.0},
    {"country": "ES", "city": "Sevilla / Andalucía (Zona B, Nieve Z6, 20 m)", "wind_zone": "ES_B", "snow_zone": "ES_Z6", "terrain": "III", "altitude_m": 20.0},
    {"country": "ES", "city": "Pirineos / Estación Montaña (Zona C, Nieve Z1, 1400 m)", "wind_zone": "ES_C", "snow_zone": "ES_Z1", "terrain": "II", "altitude_m": 1400.0},
    {"country": "CZ", "city": "Praha (Vítr I, Sníh I, 250 m)", "wind_zone": "CZ_I", "snow_zone": "CZ_I", "terrain": "III", "altitude_m": 250.0},
    {"country": "CZ", "city": "Brno (Vítr II, Sníh II, 240 m)", "wind_zone": "CZ_II", "snow_zone": "CZ_II", "terrain": "III", "altitude_m": 240.0},
    {"country": "CZ", "city": "Ostrava (Vítr III, Sníh II, 220 m)", "wind_zone": "CZ_III", "snow_zone": "CZ_II", "terrain": "III", "altitude_m": 220.0},
    {"country": "CZ", "city": "Liberec / Podhůří (Vítr III, Sníh IV, 400 m)", "wind_zone": "CZ_III", "snow_zone": "CZ_IV", "terrain": "II", "altitude_m": 400.0},
    {"country": "CZ", "city": "Krkonoše / Hory (Vítr V, Sníh VII, 1250 m)", "wind_zone": "CZ_V", "snow_zone": "CZ_VII", "terrain": "I", "altitude_m": 1250.0},
    {"country": "EU", "city": "EU Standard Inland Open Field (26 m/s, Cat II)", "wind_zone": "EU_26", "snow_zone": "EU_S2", "terrain": "II", "altitude_m": 200.0},
    {"country": "EU", "city": "EU Urban Festival Plaza (24 m/s, Cat III)", "wind_zone": "EU_24", "snow_zone": "EU_S2", "terrain": "III", "altitude_m": 150.0},
    {"country": "EU", "city": "EU Coastal Exposed Marina (28 m/s, Cat I)", "wind_zone": "EU_28", "snow_zone": "EU_S1", "terrain": "I", "altitude_m": 10.0},
]


# EN 1991-1-4 Table 4.1 terrain parameters (z0_m, z_min_m)
_EC1_TERRAIN: Dict[str, Tuple[str, float, float]] = {
    "0": ("Cat 0 — Open Sea / Exposed Coast", 0.003, 1.0),
    "I": ("Cat I — Lakes / Flat Open Coast (ES Grado I)", 0.01, 1.0),
    "II": ("Cat II — Open Countryside / Event Field (ES Grado II)", 0.05, 2.0),
    "III": ("Cat III — Suburban / Industrial / Town (ES Grado III–IV)", 0.30, 5.0),
    "IV": ("Cat IV — Dense Urban City Center (ES Grado V)", 1.00, 10.0),
}

# CTE DB-SE-AE Table D.2 (Anejo D) exact Spanish exposure parameters (k, L_m, Z_m)
_CTE_EXPOSURE: Dict[str, Tuple[float, float, float]] = {
    "0": (0.156, 0.003, 1.0),   # Grado I (Borde marítimo)
    "I": (0.156, 0.003, 1.0),   # Grado I
    "II": (0.17, 0.01, 1.0),    # Grado II (Rural llano sin obstáculos)
    "III": (0.19, 0.05, 2.0),   # Grado III (Zona rural accidentada / suburbana)
    "IV": (0.22, 0.30, 5.0),    # Grado IV (Zona urbana / industrial)
    "V": (0.24, 1.00, 10.0),    # Grado V (Centro de gran ciudad)
}


# Aerodynamic net pressure coefficients (Cp_uplift, Cp_down, Cf_lateral) by tent family
# Reference: EN 1991-1-4 Table 7.6 (Duopitch/Canopy), Table 7.7, EN 13782 §6.4.2
_CANOPY_CP: Dict[str, Tuple[float, float, float]] = {
    "hypar": (-0.95, 0.65, 0.35),
    "star_sail": (-1.05, 0.60, 0.30),
    "conic": (-0.85, 0.70, 0.45),
    "ridge_valley": (-0.90, 0.70, 0.40),
    "arch_vault": (-0.90, 0.75, 0.55),
    "pneumatic_cushion": (-0.80, 0.60, 0.35),
    "bending_active_tent": (-0.85, 0.75, 0.60),
    "custom": (-0.95, 0.70, 0.45),
}


@dataclass
class WindSnowCalcInput:
    """User-friendly inputs for EU / CZ / ES tent wind & snow calculation."""

    country: str = "EU"  # "EU", "CZ", "ES"
    wind_zone: str = "EU_26"
    snow_zone: str = "EU_S2"
    terrain_category: str = "II"  # "0", "I", "II", "III", "IV"
    altitude_m: float = 200.0
    structure_use: str = "temporary_en13782"  # "permanent" or "temporary_en13782"
    enclosed_sidewalls: bool = False  # False = open canopy, True = enclosed tent (adds Cpi!)
    summer_only_no_snow: bool = False
    blockage_ratio: float = 0.0  # 0.0 = open underneath, 1.0 = blocked underneath
    custom_vb0_m_s: Optional[float] = None
    custom_sk_kn_m2: Optional[float] = None
    c_dir: float = 1.0
    c_season: float = 1.0
    friction_coeff_ballast: float = 0.45


@dataclass
class WindSnowCalcResult:
    """Complete normative wind, snow, uplift, base shear & ballast calculation result."""

    country: str
    country_name: str
    wind_code: str
    snow_code: str
    tent_code: str
    wind_zone_label: str
    snow_zone_label: str
    terrain_label: str
    structure_use: str
    altitude_m: float
    # Geometry metrics derived from tent
    ref_height_z_m: float
    eaves_height_m: float
    plan_area_m2: float
    surface_area_m2: float
    lateral_area_m2: float
    avg_roof_slope_deg: float
    anchor_count: int
    # Wind outputs
    vb0_m_s: float
    vb_m_s: float
    qb_kn_m2: float
    exposure_ce: float
    turbulence_iv: float
    qp_kn_m2: float
    cp_uplift: float
    cp_down: float
    cpi_applied: float
    w_uplift_char_kn_m2: float   # negative = suction upward
    w_down_char_kn_m2: float     # positive = downward
    w_uplift_uls_kn_m2: float
    w_down_uls_kn_m2: float
    # Snow outputs
    sk_kn_m2: float
    mu1_slope: float
    snow_char_kn_m2: float
    snow_uls_kn_m2: float
    # Global force & ballast sizing
    total_self_weight_kn: float
    total_wind_uplift_char_kn: float
    total_wind_uplift_uls_kn: float
    total_wind_down_uls_kn: float
    total_base_shear_char_kn: float
    total_base_shear_uls_kn: float
    overturning_moment_uls_knm: float
    anchor_uplift_uls_kn: float
    anchor_shear_uls_kn: float
    required_ballast_per_anchor_kg: float
    required_total_ballast_kg: float
    en13782_evacuation_wind_m_s: float
    # Partial safety factors & combinations
    gamma_g: float
    gamma_g_fav: float
    gamma_q: float
    gamma_stb: float
    load_combinations: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "country": self.country,
            "country_name": self.country_name,
            "wind_code": self.wind_code,
            "snow_code": self.snow_code,
            "tent_code": self.tent_code,
            "wind_zone_label": self.wind_zone_label,
            "snow_zone_label": self.snow_zone_label,
            "terrain_label": self.terrain_label,
            "structure_use": self.structure_use,
            "altitude_m": round(self.altitude_m, 1),
            "ref_height_z_m": round(self.ref_height_z_m, 2),
            "plan_area_m2": round(self.plan_area_m2, 2),
            "surface_area_m2": round(self.surface_area_m2, 2),
            "lateral_area_m2": round(self.lateral_area_m2, 2),
            "avg_roof_slope_deg": round(self.avg_roof_slope_deg, 1),
            "anchor_count": self.anchor_count,
            "vb0_m_s": round(self.vb0_m_s, 2),
            "vb_m_s": round(self.vb_m_s, 2),
            "qb_kn_m2": round(self.qb_kn_m2, 4),
            "exposure_ce": round(self.exposure_ce, 3),
            "turbulence_iv": round(self.turbulence_iv, 3),
            "qp_kn_m2": round(self.qp_kn_m2, 4),
            "cp_uplift": round(self.cp_uplift, 3),
            "cp_down": round(self.cp_down, 3),
            "w_uplift_char_kn_m2": round(self.w_uplift_char_kn_m2, 4),
            "w_down_char_kn_m2": round(self.w_down_char_kn_m2, 4),
            "w_uplift_uls_kn_m2": round(self.w_uplift_uls_kn_m2, 4),
            "w_down_uls_kn_m2": round(self.w_down_uls_kn_m2, 4),
            "sk_kn_m2": round(self.sk_kn_m2, 3),
            "mu1_slope": round(self.mu1_slope, 3),
            "snow_char_kn_m2": round(self.snow_char_kn_m2, 4),
            "snow_uls_kn_m2": round(self.snow_uls_kn_m2, 4),
            "total_wind_uplift_uls_kn": round(self.total_wind_uplift_uls_kn, 2),
            "total_base_shear_uls_kn": round(self.total_base_shear_uls_kn, 2),
            "overturning_moment_uls_knm": round(self.overturning_moment_uls_knm, 2),
            "anchor_uplift_uls_kn": round(self.anchor_uplift_uls_kn, 2),
            "anchor_shear_uls_kn": round(self.anchor_shear_uls_kn, 2),
            "required_ballast_per_anchor_kg": round(self.required_ballast_per_anchor_kg, 0),
            "required_total_ballast_kg": round(self.required_total_ballast_kg, 0),
            "en13782_evacuation_wind_m_s": round(self.en13782_evacuation_wind_m_s, 1),
            "load_combinations": self.load_combinations,
            "notes": self.notes,
        }


def _compute_exposure_ec1(terrain_cat: str, z_m: float) -> Tuple[float, float]:
    """EN 1991-1-4 Eq. (4.4)–(4.8) roughness & exposure factor ce(z) and turbulence intensity Iv(z)."""
    _, z0, z_min = _EC1_TERRAIN.get(terrain_cat, _EC1_TERRAIN["II"])
    z_eff = max(float(z_m), z_min)
    z0_ii = 0.05
    kr = 0.19 * ((z0 / z0_ii) ** 0.07)
    cr = kr * math.log(z_eff / z0)
    iv = 1.0 / math.log(z_eff / z0)
    ce = (1.0 + 7.0 * iv) * (cr ** 2)
    return ce, iv


def _compute_exposure_cte_es(terrain_cat: str, z_m: float) -> Tuple[float, float]:
    """Spain CTE DB-SE-AE Anejo D Eq. (D.1)–(D.2) exposure coefficient ce(z) = F * (F + 7*k)."""
    # Map EN categories 0/I/II/III/IV cleanly to CTE Grades I..V
    grade_map = {"0": "I", "I": "I", "II": "II", "III": "IV", "IV": "V"}
    g_key = grade_map.get(terrain_cat, "III")
    k, L, Z = _CTE_EXPOSURE.get(g_key, _CTE_EXPOSURE["III"])
    z_eff = max(float(z_m), Z)
    F = k * math.log(z_eff / L)
    ce = F * (F + 7.0 * k)
    iv = 1.0 / math.log(z_eff / L)
    return ce, iv


def _snow_shape_coeff_mu1(slope_deg: float) -> float:
    """EN 1991-1-3 Table 5.2 / CTE DB-SE-AE Table 3.7 roof snow shape coefficient mu_1(alpha)."""
    a = abs(float(slope_deg))
    if a <= 30.0:
        return 0.80
    if a >= 60.0:
        return 0.0
    return 0.80 * (60.0 - a) / 30.0


def calculate_tent_wind_snow_loads(
    mesh: TensileMesh,
    inp: WindSnowCalcInput,
    fabric_weight_g_m2: float = 1050.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> WindSnowCalcResult:
    """Compute exact country-compliant EU / CZ / ES wind, snow, uplift, base shear & ballast loads."""
    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    country = inp.country.upper().strip()
    if country not in COUNTRY_METADATA:
        country = "EU"
    meta = COUNTRY_METADATA[country]
    _emit(8, f"Jurisdiction: {country} — {meta['wind_code']} / {meta['snow_code']} / {meta['tent_code']}")

    # 1. Resolve wind zone & basic velocity vb,0
    wz_map = WIND_ZONES[country]
    wz_key = inp.wind_zone if inp.wind_zone in wz_map else next(iter(wz_map.keys()))
    wz_label, vb0_default = wz_map[wz_key]
    vb0 = float(inp.custom_vb0_m_s) if inp.custom_vb0_m_s is not None else vb0_default

    # 2. Resolve snow zone & characteristic ground snow sk
    sz_map = SNOW_ZONES[country]
    sz_key = inp.snow_zone if inp.snow_zone in sz_map else next(iter(sz_map.keys()))
    sz_label, sk_base, sk_slope = sz_map[sz_key]
    if inp.custom_sk_kn_m2 is not None:
        sk = max(0.0, float(inp.custom_sk_kn_m2))
    else:
        if country == "ES":
            # CTE DB-SE-AE Table 3.8 altitude progression (smoothly calibrated)
            sk = max(0.0, sk_base + sk_slope * max(0.0, float(inp.altitude_m) - 200.0) / 100.0)
        elif country == "CZ":
            # Czech NA defines fixed map zone values I..VII directly
            sk = sk_base
        else:
            sk = max(0.0, sk_base + sk_slope * max(0.0, float(inp.altitude_m) - 200.0) / 100.0)

    if inp.summer_only_no_snow:
        sk = 0.0
    _emit(
        20,
        f"Zones resolved: Wind={wz_label} (v_b,0={vb0:.1f} m/s) | Snow={sz_label} (s_k={sk:.2f} kN/m² @ {inp.altitude_m:.0f} m a.s.l.)",
    )

    # 3. Analyze tent geometry directly from TensileMesh (meters)
    pts = mesh.nodes
    z_min = float(np.min(pts[:, 2])) if len(pts) else 0.0
    z_max = float(np.max(pts[:, 2])) if len(pts) else 4.0
    z_e = max(2.0, z_max - min(0.0, z_min))
    eaves_h = max(1.5, float(np.percentile(pts[:, 2], 15)) if len(pts) else 2.5)
    span_x = max(1.0, float(np.max(pts[:, 0]) - np.min(pts[:, 0]))) if len(pts) else 8.0
    span_y = max(1.0, float(np.max(pts[:, 1]) - np.min(pts[:, 1]))) if len(pts) else 8.0

    areas, normals = mesh.triangle_areas_and_normals()
    surf_area = max(1.0, float(np.sum(areas)))
    nz = np.abs(normals[:, 2]) if len(normals) else np.array([0.9])
    plan_area = max(1.0, float(np.sum(areas * nz)))
    # Effective lateral projected windward area (canopy vertical projection + sidewalls if enclosed)
    ny_lat = np.sqrt(np.maximum(0.0, 1.0 - nz**2))
    canopy_lat_area = 0.55 * float(np.sum(areas * ny_lat))
    sidewall_area = max(span_x, span_y) * eaves_h if inp.enclosed_sidewalls else 0.0
    lateral_area = max(0.25 * max(span_x, span_y) * (z_e - eaves_h + 0.5), canopy_lat_area + sidewall_area)

    avg_cos = float(np.sum(areas * nz) / surf_area)
    avg_slope_deg = math.degrees(math.acos(max(0.0, min(1.0, avg_cos))))

    # Count distinct perimeter/ground anchors (fixed nodes + guy cable ground anchors)
    n_anchors = max(4, len(mesh.fixed_nodes) + len(mesh.guy_cables))
    # Cap duplicate ring nodes on conic bale ring
    if mesh.preset_type == "conic":
        n_anchors = max(6, len(mesh.guy_cables) if mesh.guy_cables else 8)
    _emit(
        35,
        f"3D Canopy Geometry ({mesh.preset_type}): {span_x:.1f}×{span_y:.1f} m, z_e={z_e:.2f} m, "
        f"Area={surf_area:.1f} m² (Plan {plan_area:.1f} m²), Avg Slope={avg_slope_deg:.1f}°, Anchors={n_anchors}",
    )

    # 4. Wind velocity & peak velocity pressure qp(z)
    c_dir = max(0.7, min(1.2, float(inp.c_dir)))
    c_season = max(0.7, min(1.2, float(inp.c_season)))
    notes: List[str] = []

    if inp.structure_use == "temporary_en13782":
        # EN 13782 §6.4.2 permits reduced reference velocity for temporary tents (<3 months)
        # while enforcing mandatory EN 13782 minimum peak velocity pressure floors!
        vb = vb0 * c_dir * min(c_season, 0.90)
        notes.append(
            "Temporary Structure (EN 13782): applied seasonal factor and EN 13782 Table 1 minimum dynamic pressure floor."
        )
    else:
        vb = vb0 * c_dir * c_season

    rho = float(meta["air_density"])
    qb_kn_m2 = 0.5 * rho * (vb ** 2) / 1000.0

    terrain_cat = inp.terrain_category if inp.terrain_category in _EC1_TERRAIN else "II"
    terrain_label = _EC1_TERRAIN[terrain_cat][0]
    if country == "ES":
        ce, iv = _compute_exposure_cte_es(terrain_cat, z_e)
        notes.append(f"Spain CTE DB-SE-AE Anejo D exposure ce(z={z_e:.1f} m) = {ce:.3f} (Cat {terrain_cat}).")
    else:
        ce, iv = _compute_exposure_ec1(terrain_cat, z_e)
        notes.append(f"EN 1991-1-4 exposure ce(z={z_e:.1f} m) = {ce:.3f}, Iv(z) = {iv:.3f} (Cat {terrain_cat}).")

    qp_kn_m2 = qb_kn_m2 * ce

    # EN 13782 Table 1 mandatory minimum peak velocity pressure for temporary event tents
    if inp.structure_use == "temporary_en13782":
        en13782_floor = 0.30 if z_e <= 5.0 else (0.50 if z_e <= 10.0 else 0.60)
        if qp_kn_m2 < en13782_floor:
            qp_kn_m2 = en13782_floor
            notes.append(f"Applied EN 13782 Table 1 floor qp = {en13782_floor:.2f} kN/m² for h = {z_e:.1f} m.")
        evac_wind = math.sqrt(2.0 * (qp_kn_m2 * 1000.0 / max(ce, 1.0)) / rho) * 0.80
    else:
        evac_wind = vb
    _emit(
        52,
        f"Peak Velocity Pressure: v_b={vb:.2f} m/s, q_b={qb_kn_m2:.3f} kN/m², "
        f"c_e({z_e:.1f}m)={ce:.3f}, I_v={iv:.3f} -> q_p(z)={qp_kn_m2:.3f} kN/m²",
    )

    # 5. Aerodynamic pressure coefficients Cp (canopy + optional enclosed internal pressure Cpi)
    base_cp_up, base_cp_down, cf_lat = _CANOPY_CP.get(mesh.preset_type, _CANOPY_CP["custom"])
    phi = max(0.0, min(1.0, float(inp.blockage_ratio)))
    # Higher blockage underneath increases canopy suction slightly (EN 1991-1-4 Table 7.6)
    cp_up = base_cp_up - 0.25 * phi
    cp_down = base_cp_down
    cpi = 0.20 if inp.enclosed_sidewalls else 0.0
    if inp.enclosed_sidewalls:
        cp_up -= cpi  # internal positive pressure adds to roof suction!
        cp_down += 0.15
        cf_lat = max(cf_lat, 1.05)
        notes.append("Enclosed sidewalls active: added internal pressure Cpi = +0.20 to roof suction and full wall drag Cf = 1.05.")

    gamma_g = float(meta["gamma_g"])
    gamma_g_fav = float(meta["gamma_g_fav"])
    gamma_q = float(meta["gamma_q"])
    gamma_stb = float(meta["gamma_stb_ballast"])
    psi0_w = float(meta["psi0_wind"])
    psi0_s = float(meta["psi0_snow"])

    w_up_char = qp_kn_m2 * cp_up  # negative (upward)
    w_down_char = qp_kn_m2 * cp_down  # positive (downward)
    w_up_uls = gamma_q * w_up_char
    w_down_uls = gamma_q * w_down_char

    # 6. Snow load on canopy
    mu1 = _snow_shape_coeff_mu1(avg_slope_deg)
    snow_char = mu1 * sk
    snow_uls = gamma_q * snow_char
    if inp.summer_only_no_snow:
        notes.append("Summer / snow-free operation selected (sk = 0.0 kN/m²; mandatory snow clearance protocol applies).")
    _emit(
        70,
        f"Surface Pressures: C_pe,up={cp_up:+.2f}, C_pe,down={cp_down:+.2f}, C_pi={cpi:+.2f} | "
        f"w_up,ULS={w_up_uls:+.3f} kN/m², w_down,ULS={w_down_uls:+.3f} kN/m², Snow ULS={snow_uls:.3f} kN/m² (μ1={mu1:.2f})",
    )

    # 7. Global Forces, Overturning & Ballast / Anchor Sizing
    # Membrane + typical cables/hardware self-weight estimate
    self_weight_kn = (surf_area * (fabric_weight_g_m2 / 1000.0) * 1.45) * 9.81 / 1000.0
    total_uplift_char = max(0.0, abs(w_up_char) * plan_area - self_weight_kn)
    total_uplift_uls = max(0.0, abs(w_up_uls) * plan_area - gamma_g_fav * self_weight_kn)
    total_down_uls = w_down_uls * plan_area + gamma_g * self_weight_kn

    total_shear_char = qp_kn_m2 * cf_lat * lateral_area
    total_shear_uls = gamma_q * total_shear_char
    lever_h = 0.65 * z_e
    overturning_uls = total_shear_uls * lever_h

    # Per-anchor peak design demand (includes 1.25 non-uniform wind distribution / corner concentration factor)
    non_uniform = 1.25
    overturn_arm = max(1.5, 0.70 * min(span_x, span_y))
    anchor_uplift_uls = non_uniform * (total_uplift_uls / n_anchors + overturning_uls / (overturn_arm * max(2, n_anchors // 2)))
    anchor_shear_uls = non_uniform * (total_shear_uls / n_anchors)

    # Required gravity ballast per anchor for BOTH uplift (gamma_stb) AND sliding (mu * W >= gamma_stb * H_char)
    mu_fric = max(0.25, float(inp.friction_coeff_ballast))
    req_uplift_kn = gamma_stb * (anchor_uplift_uls / gamma_q)  # characteristic uplift * 1.50
    req_slide_kn = gamma_stb * (anchor_shear_uls / gamma_q) / mu_fric
    req_ballast_kn = max(req_uplift_kn, req_slide_kn, 1.5)
    req_ballast_per_anchor_kg = req_ballast_kn * 1000.0 / 9.81
    # Round up neatly to nearest 25 kg
    req_ballast_per_anchor_kg = math.ceil(req_ballast_per_anchor_kg / 25.0) * 25.0
    req_total_ballast_kg = req_ballast_per_anchor_kg * n_anchors
    _emit(
        88,
        f"Global Equilibrium & Ballast: Uplift ULS={total_uplift_uls:.1f} kN, Base Shear ULS={total_shear_uls:.1f} kN, "
        f"Overturning={overturning_uls:.1f} kN·m -> Anchor Demand={anchor_uplift_uls:.2f} kN, "
        f"Ballast={req_ballast_per_anchor_kg:.0f} kg/anchor ({req_total_ballast_kg:.0f} kg total)",
    )

    # 8. Normative ULS / SLS Load Combinations
    g_pa = (self_weight_kn / plan_area)
    combos = [
        {
            "id": "ULS-1 (Wind Uplift)",
            "formula": f"{gamma_g_fav:.2f}·G + {gamma_q:.2f}·W_up",
            "net_pressure_kn_m2": round(gamma_g_fav * g_pa + w_up_uls, 3),
            "governing_mode": "Anchor Uplift & Membrane Suction",
        },
        {
            "id": "ULS-2 (Wind Downward)",
            "formula": f"{gamma_g:.2f}·G + {gamma_q:.2f}·W_down",
            "net_pressure_kn_m2": round(gamma_g * g_pa + w_down_uls, 3),
            "governing_mode": "Mast Compression & Downward Membrane",
        },
        {
            "id": "ULS-3 (Snow Dominant)",
            "formula": f"{gamma_g:.2f}·G + {gamma_q:.2f}·S + {gamma_q * psi0_w:.2f}·W_down",
            "net_pressure_kn_m2": round(gamma_g * g_pa + snow_uls + psi0_w * w_down_uls, 3),
            "governing_mode": "Ponding & Peak Downward Load",
        },
        {
            "id": "ULS-4 (Wind + Snow)",
            "formula": f"{gamma_g:.2f}·G + {gamma_q:.2f}·W_down + {gamma_q * psi0_s:.2f}·S",
            "net_pressure_kn_m2": round(gamma_g * g_pa + w_down_uls + psi0_s * snow_uls, 3),
            "governing_mode": "Combined Lateral & Downward",
        },
        {
            "id": "SLS-1 (Characteristic Wind)",
            "formula": "1.00·G + 1.00·W_up",
            "net_pressure_kn_m2": round(g_pa + w_up_char, 3),
            "governing_mode": "Deflection & Serviceability",
        },
    ]
    _emit(100, f"Assembled {len(combos)} ULS/SLS normative load combinations ({country}).")

    return WindSnowCalcResult(
        country=country,
        country_name=meta["name"],
        wind_code=meta["wind_code"],
        snow_code=meta["snow_code"],
        tent_code=meta["tent_code"],
        wind_zone_label=wz_label,
        snow_zone_label=sz_label,
        terrain_label=terrain_label,
        structure_use=inp.structure_use,
        altitude_m=float(inp.altitude_m),
        ref_height_z_m=z_e,
        eaves_height_m=eaves_h,
        plan_area_m2=plan_area,
        surface_area_m2=surf_area,
        lateral_area_m2=lateral_area,
        avg_roof_slope_deg=avg_slope_deg,
        anchor_count=n_anchors,
        vb0_m_s=vb0,
        vb_m_s=vb,
        qb_kn_m2=qb_kn_m2,
        exposure_ce=ce,
        turbulence_iv=iv,
        qp_kn_m2=qp_kn_m2,
        cp_uplift=cp_up,
        cp_down=cp_down,
        cpi_applied=cpi,
        w_uplift_char_kn_m2=w_up_char,
        w_down_char_kn_m2=w_down_char,
        w_uplift_uls_kn_m2=w_up_uls,
        w_down_uls_kn_m2=w_down_uls,
        sk_kn_m2=sk,
        mu1_slope=mu1,
        snow_char_kn_m2=snow_char,
        snow_uls_kn_m2=snow_uls,
        total_self_weight_kn=self_weight_kn,
        total_wind_uplift_char_kn=total_uplift_char,
        total_wind_uplift_uls_kn=total_uplift_uls,
        total_wind_down_uls_kn=total_down_uls,
        total_base_shear_char_kn=total_shear_char,
        total_base_shear_uls_kn=total_shear_uls,
        overturning_moment_uls_knm=overturning_uls,
        anchor_uplift_uls_kn=anchor_uplift_uls,
        anchor_shear_uls_kn=anchor_shear_uls,
        required_ballast_per_anchor_kg=req_ballast_per_anchor_kg,
        required_total_ballast_kg=req_total_ballast_kg,
        en13782_evacuation_wind_m_s=evac_wind,
        gamma_g=gamma_g,
        gamma_g_fav=gamma_g_fav,
        gamma_q=gamma_q,
        gamma_stb=gamma_stb,
        load_combinations=combos,
        notes=notes,
    )


def build_normative_triangle_pressures_pa(
    mesh: TensileMesh,
    calc: WindSnowCalcResult,
    case: str = "wind_uplift_uls",
) -> np.ndarray:
    """Convert a WindSnowCalcResult into a per-triangle normal pressure array (Pa) for CalculiX *NLGEOM."""
    n_t = len(mesh.triangles)
    if case == "wind_uplift_uls":
        p_pa = float(calc.w_uplift_uls_kn_m2) * 1000.0  # negative = suction upward
        return np.full(n_t, p_pa, dtype=np.float64)
    if case == "wind_down_uls":
        p_pa = float(calc.w_down_uls_kn_m2) * 1000.0
        return np.full(n_t, p_pa, dtype=np.float64)
    if case == "snow_uls":
        _, normals = mesh.triangle_areas_and_normals()
        nz = np.abs(normals[:, 2])
        # Local slope reduction per triangle!
        slopes_deg = np.degrees(np.arccos(np.clip(nz, 0.0, 1.0)))
        mu_arr = np.where(slopes_deg <= 30.0, 0.80, np.where(slopes_deg >= 60.0, 0.0, 0.80 * (60.0 - slopes_deg) / 30.0))
        return calc.gamma_q * mu_arr * float(calc.sk_kn_m2) * 1000.0
    # Default: governing downward or uplift
    return np.full(n_t, float(calc.w_uplift_uls_kn_m2) * 1000.0, dtype=np.float64)
