# SPDX-License-Identifier: LGPL-2.1-or-later

"""Engineering material presets synchronized with Modern CAD Quick Material Swatches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class MaterialPreset:
    """Mechanical and thermal properties in SI / engineering units."""

    name: str
    category: str
    youngs_modulus_mpa: float
    poisson_ratio: float
    density_kg_m3: float
    yield_strength_mpa: float
    thermal_conductivity_w_mk: float
    thermal_expansion_1_k: float
    specific_heat_j_kgk: float
    swatch_aliases: tuple[str, ...] = ()

    def to_fem_material_dict(self) -> Dict[str, str]:
        """Convert preset to FreeCAD Fem::MaterialCommon dictionary format."""
        return {
            "Name": self.name,
            "YoungsModulus": f"{self.youngs_modulus_mpa:.1f} MPa",
            "PoissonRatio": f"{self.poisson_ratio:.4f}",
            "Density": f"{self.density_kg_m3:.1f} kg/m^3",
            "YieldStrength": f"{self.yield_strength_mpa:.1f} MPa",
            "ThermalConductivity": f"{self.thermal_conductivity_w_mk:.2f} W/m/K",
            "ThermalExpansionCoefficient": f"{self.thermal_expansion_1_k:.3e} m/m/K",
            "SpecificHeat": f"{self.specific_heat_j_kgk:.1f} J/kg/K",
        }


MATERIAL_PRESETS: List[MaterialPreset] = [
    MaterialPreset(
        name="Aluminum 6061-T6",
        category="Metal",
        youngs_modulus_mpa=68900.0,
        poisson_ratio=0.33,
        density_kg_m3=2700.0,
        yield_strength_mpa=276.0,
        thermal_conductivity_w_mk=167.0,
        thermal_expansion_1_k=2.36e-5,
        specific_heat_j_kgk=896.0,
        swatch_aliases=("Aluminum", "Anod. Blue", "Anod. Red", "Anod. Black"),
    ),
    MaterialPreset(
        name="Aluminum 7075-T6",
        category="Metal",
        youngs_modulus_mpa=71700.0,
        poisson_ratio=0.33,
        density_kg_m3=2810.0,
        yield_strength_mpa=503.0,
        thermal_conductivity_w_mk=130.0,
        thermal_expansion_1_k=2.34e-5,
        specific_heat_j_kgk=960.0,
    ),
    MaterialPreset(
        name="Stainless Steel 304",
        category="Metal",
        youngs_modulus_mpa=193000.0,
        poisson_ratio=0.29,
        density_kg_m3=8000.0,
        yield_strength_mpa=215.0,
        thermal_conductivity_w_mk=16.2,
        thermal_expansion_1_k=1.72e-5,
        specific_heat_j_kgk=500.0,
        swatch_aliases=("Stainless",),
    ),
    MaterialPreset(
        name="Stainless Steel 17-4PH",
        category="Flexure Metal",
        youngs_modulus_mpa=197000.0,
        poisson_ratio=0.272,
        density_kg_m3=7800.0,
        yield_strength_mpa=1100.0,
        thermal_conductivity_w_mk=18.4,
        thermal_expansion_1_k=1.08e-5,
        specific_heat_j_kgk=460.0,
    ),
    MaterialPreset(
        name="Carbon Steel 1045",
        category="Metal",
        youngs_modulus_mpa=205000.0,
        poisson_ratio=0.29,
        density_kg_m3=7850.0,
        yield_strength_mpa=450.0,
        thermal_conductivity_w_mk=49.8,
        thermal_expansion_1_k=1.15e-5,
        specific_heat_j_kgk=486.0,
        swatch_aliases=("Carbon Steel",),
    ),
    MaterialPreset(
        name="Titanium Ti-6Al-4V",
        category="Flexure Metal",
        youngs_modulus_mpa=113800.0,
        poisson_ratio=0.342,
        density_kg_m3=4430.0,
        yield_strength_mpa=880.0,
        thermal_conductivity_w_mk=6.7,
        thermal_expansion_1_k=8.6e-6,
        specific_heat_j_kgk=526.0,
    ),
    MaterialPreset(
        name="Invar 36",
        category="Precision Metal",
        youngs_modulus_mpa=148000.0,
        poisson_ratio=0.29,
        density_kg_m3=8050.0,
        yield_strength_mpa=275.0,
        thermal_conductivity_w_mk=10.5,
        thermal_expansion_1_k=1.2e-6,
        specific_heat_j_kgk=515.0,
    ),
    MaterialPreset(
        name="Brass C360",
        category="Metal",
        youngs_modulus_mpa=97000.0,
        poisson_ratio=0.31,
        density_kg_m3=8500.0,
        yield_strength_mpa=310.0,
        thermal_conductivity_w_mk=115.0,
        thermal_expansion_1_k=2.05e-5,
        specific_heat_j_kgk=380.0,
        swatch_aliases=("Brass",),
    ),
    MaterialPreset(
        name="Copper C110",
        category="Metal",
        youngs_modulus_mpa=117000.0,
        poisson_ratio=0.34,
        density_kg_m3=8960.0,
        yield_strength_mpa=220.0,
        thermal_conductivity_w_mk=398.0,
        thermal_expansion_1_k=1.65e-5,
        specific_heat_j_kgk=385.0,
        swatch_aliases=("Copper",),
    ),
    MaterialPreset(
        name="PZT-5H Piezo Ceramic",
        category="Actuator Ceramic",
        youngs_modulus_mpa=60600.0,
        poisson_ratio=0.31,
        density_kg_m3=7500.0,
        yield_strength_mpa=80.0,
        thermal_conductivity_w_mk=1.1,
        thermal_expansion_1_k=4.0e-6,
        specific_heat_j_kgk=420.0,
    ),
    MaterialPreset(
        name="ABS Polymer",
        category="Polymer",
        youngs_modulus_mpa=2300.0,
        poisson_ratio=0.35,
        density_kg_m3=1050.0,
        yield_strength_mpa=42.0,
        thermal_conductivity_w_mk=0.17,
        thermal_expansion_1_k=7.3e-5,
        specific_heat_j_kgk=1400.0,
        swatch_aliases=("ABS Orange",),
    ),
    MaterialPreset(
        name="PLA Polymer",
        category="Polymer",
        youngs_modulus_mpa=3500.0,
        poisson_ratio=0.36,
        density_kg_m3=1240.0,
        yield_strength_mpa=55.0,
        thermal_conductivity_w_mk=0.13,
        thermal_expansion_1_k=6.8e-5,
        specific_heat_j_kgk=1800.0,
        swatch_aliases=("Matte PLA",),
    ),
    MaterialPreset(
        name="Acrylic (PMMA)",
        category="Polymer",
        youngs_modulus_mpa=3100.0,
        poisson_ratio=0.37,
        density_kg_m3=1180.0,
        yield_strength_mpa=65.0,
        thermal_conductivity_w_mk=0.19,
        thermal_expansion_1_k=7.0e-5,
        specific_heat_j_kgk=1470.0,
        swatch_aliases=("Clear Acrylic",),
    ),
]

_BY_NAME: Dict[str, MaterialPreset] = {p.name.lower(): p for p in MATERIAL_PRESETS}
_BY_ALIAS: Dict[str, MaterialPreset] = {}
for _p in MATERIAL_PRESETS:
    for _alias in _p.swatch_aliases:
        _BY_ALIAS[_alias.lower()] = _p


def get_material_preset(name: str, default: str = "Aluminum 6061-T6") -> MaterialPreset:
    """Look up a preset by exact name, Phase 10 swatch alias, or partial keyword."""
    if name:
        key = name.strip().lower()
        if key in _BY_NAME:
            return _BY_NAME[key]
        if key in _BY_ALIAS:
            return _BY_ALIAS[key]
        for preset in MATERIAL_PRESETS:
            if key in preset.name.lower():
                return preset
    return _BY_NAME[default.lower()]


def resolve_material_for_object(obj, fallback: str = "Aluminum 6061-T6") -> MaterialPreset:
    """Infer mechanical material from Phase 10 Quick Swatch metadata if present."""
    if obj is not None:
        for prop_name in ("ModernMaterialName", "MaterialName"):
            if hasattr(obj, prop_name):
                val = getattr(obj, prop_name)
                if isinstance(val, str) and val.strip():
                    return get_material_preset(val, default=fallback)
        for dens_prop in ("ModernDensityKgM3", "ModernDensity"):
            if hasattr(obj, dens_prop):
                try:
                    dens = float(getattr(obj, dens_prop))
                    if dens > 100.0:
                        closest = min(
                            MATERIAL_PRESETS,
                            key=lambda p: abs(p.density_kg_m3 - dens),
                        )
                        if abs(closest.density_kg_m3 - dens) < 150.0:
                            return closest
                except Exception:
                    pass
    return get_material_preset(fallback)


def apply_material_preset(doc, analysis, preset: MaterialPreset, objects: Optional[List] = None):
    """Create a native Fem::MaterialCommon in *analysis* from *preset*."""
    import ObjectsFem

    safe_label = "".join(c if c.isalnum() else "_" for c in preset.name)
    mat_obj = ObjectsFem.makeMaterialSolid(doc, f"Mat_{safe_label}")
    mat_obj.Label = preset.name
    mat_obj.Material = preset.to_fem_material_dict()
    if objects:
        refs = []
        for obj in objects:
            if hasattr(obj, "Shape") and obj.Shape and not obj.Shape.isNull():
                solids = obj.Shape.Solids
                if solids:
                    refs.append((obj, tuple(f"Solid{i + 1}" for i in range(len(solids)))))
                else:
                    refs.append((obj, ()))
        if refs:
            mat_obj.References = refs
    if analysis is not None:
        analysis.addObject(mat_obj)
    return mat_obj
