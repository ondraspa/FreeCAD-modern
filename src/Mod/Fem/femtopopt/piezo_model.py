# SPDX-License-Identifier: LGPL-2.1-or-later

"""Linear Norton/Thevenin piezo-stack physics & preload validation helpers."""

from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class PiezoSpec:
    """Electro-mechanical parameters for a piezoelectric stack actuator."""

    free_stroke_um: float = 40.0
    blocking_force_n: float = 800.0
    preload_force_n: float = 120.0
    preload_stiffness_n_mm: float = 8.0
    piezo_length_mm: float = 18.0
    piezo_area_mm2: float = 25.0
    drive_axis: tuple[float, float, float] = (1.0, 0.0, 0.0)

    @property
    def free_stroke_mm(self) -> float:
        return max(1e-6, float(self.free_stroke_um) * 1e-3)

    @property
    def axial_stiffness_n_mm(self) -> float:
        """Internal stack stiffness k_p = F_blocking / DeltaL_0 [N/mm]."""
        return float(self.blocking_force_n) / self.free_stroke_mm

    @property
    def equivalent_modulus_mpa(self) -> float:
        """Effective 1D axial modulus E_p = k_p * L / A [MPa = N/mm^2]."""
        if self.piezo_area_mm2 <= 1e-6:
            return 60600.0
        return self.axial_stiffness_n_mm * max(1.0, self.piezo_length_mm) / self.piezo_area_mm2

    @property
    def free_strain(self) -> float:
        """Unloaded active piezo strain eps_0 = DeltaL_0 / L."""
        return self.free_stroke_mm / max(1.0, self.piezo_length_mm)


@dataclass
class PiezoOperatingPoint:
    """Loaded electro-mechanical equilibrium state of the actuator."""

    piezo_stiffness_n_mm: float
    external_stiffness_n_mm: float
    loaded_stroke_um: float
    output_force_n: float
    preload_compression_n: float
    preload_safe: bool
    efficiency_pct: float
    note: str


def evaluate_piezo_operating_point(
    spec: PiezoSpec,
    mechanism_stiffness_n_mm: float,
    dynamic_return_force_n: float = 0.0,
) -> PiezoOperatingPoint:
    """Compute loaded stroke, transmitted force, and tensile-safety preload check.

    Under a linear spring load k_ext = k_mech + k_preload, the piezo expands by:
        DeltaL_loaded = DeltaL_0 * k_p / (k_p + k_ext)
    and transmits force:
        F_trans = k_ext * DeltaL_loaded
    """
    kp = spec.axial_stiffness_n_mm
    k_ext = max(0.0, float(mechanism_stiffness_n_mm) + max(0.0, float(spec.preload_stiffness_n_mm)))
    stroke_mm = spec.free_stroke_mm * (kp / (kp + k_ext))
    stroke_um = stroke_mm * 1e3
    f_trans = k_ext * stroke_mm

    # Preload must remain compressive even under return acceleration / inertia
    min_compressive = spec.preload_force_n - abs(dynamic_return_force_n)
    preload_safe = min_compressive > 0.0 and spec.preload_force_n <= 0.5 * spec.blocking_force_n
    if spec.preload_force_n <= 0.0:
        note = "Warning: zero preload — piezo stack may experience tensile peeling during fast return."
    elif spec.preload_force_n > 0.5 * spec.blocking_force_n:
        note = "Warning: preload exceeds 50% of blocking force, reducing usable stroke budget."
    elif not preload_safe:
        note = "Warning: dynamic return load exceeds preload compression margin."
    else:
        note = (
            f"Preload OK ({spec.preload_force_n:.0f} N compressive; "
            f"loaded stroke {stroke_um:.1f} / {spec.free_stroke_um:.1f} µm)."
        )

    # Energy transfer efficiency peaks at impedance matching k_ext == k_p
    eff = 0.0
    if kp + k_ext > 1e-9:
        eff = 100.0 * (4.0 * kp * k_ext) / ((kp + k_ext) ** 2)

    return PiezoOperatingPoint(
        piezo_stiffness_n_mm=kp,
        external_stiffness_n_mm=k_ext,
        loaded_stroke_um=stroke_um,
        output_force_n=f_trans,
        preload_compression_n=min_compressive,
        preload_safe=preload_safe,
        efficiency_pct=eff,
        note=note,
    )


def normalize_vec3(vec: tuple[float, float, float]) -> tuple[float, float, float]:
    """Normalize a 3D direction tuple safely."""
    x, y, z = float(vec[0]), float(vec[1]), float(vec[2])
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        return (1.0, 0.0, 0.0)
    return (x / n, y / n, z / n)
