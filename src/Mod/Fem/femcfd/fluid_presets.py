# SPDX-License-Identifier: LGPL-2.1-or-later

"""Standard engineering fluid presets for Open and Closed CFD simulations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class FluidPreset:
    """Incompressible/thermal fluid properties in SI units."""

    name: str
    density_kg_m3: float
    kinematic_viscosity_m2_s: float
    dynamic_viscosity_pa_s: float
    specific_heat_j_kgk: float
    thermal_conductivity_w_mk: float
    prandtl_number: float
    reference_temp_k: float = 293.15


FLUID_PRESETS: List[FluidPreset] = [
    FluidPreset(
        name="Air (20 °C)",
        density_kg_m3=1.204,
        kinematic_viscosity_m2_s=1.516e-5,
        dynamic_viscosity_pa_s=1.825e-5,
        specific_heat_j_kgk=1007.0,
        thermal_conductivity_w_mk=0.02514,
        prandtl_number=0.7309,
    ),
    FluidPreset(
        name="Water (20 °C)",
        density_kg_m3=998.2,
        kinematic_viscosity_m2_s=1.004e-6,
        dynamic_viscosity_pa_s=1.002e-3,
        specific_heat_j_kgk=4182.0,
        thermal_conductivity_w_mk=0.598,
        prandtl_number=7.01,
    ),
    FluidPreset(
        name="Water-Glycol 50/50 (20 °C)",
        density_kg_m3=1075.0,
        kinematic_viscosity_m2_s=3.80e-6,
        dynamic_viscosity_pa_s=4.085e-3,
        specific_heat_j_kgk=3285.0,
        thermal_conductivity_w_mk=0.382,
        prandtl_number=35.1,
    ),
    FluidPreset(
        name="Engine Oil SAE 30 (40 °C)",
        density_kg_m3=876.0,
        kinematic_viscosity_m2_s=1.10e-4,
        dynamic_viscosity_pa_s=9.64e-2,
        specific_heat_j_kgk=1960.0,
        thermal_conductivity_w_mk=0.144,
        prandtl_number=1312.0,
    ),
]

_FLUID_MAP: Dict[str, FluidPreset] = {f.name.lower(): f for f in FLUID_PRESETS}


def get_fluid_preset(name: str, default: str = "Air (20 °C)") -> FluidPreset:
    """Retrieve a fluid preset by exact or partial name."""
    if name:
        key = name.strip().lower()
        if key in _FLUID_MAP:
            return _FLUID_MAP[key]
        for preset in FLUID_PRESETS:
            if key in preset.name.lower():
                return preset
    return _FLUID_MAP[default.lower()]
