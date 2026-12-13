# SPDX-License-Identifier: LGPL-2.1-or-later

"""Headless App-safe core package for the FreeCAD Tensile Membrane & Tent Engineering workbench."""

from .cad_builder import (
    create_or_update_tensile_study,
    get_active_tensile_study,
    load_mesh_from_study,
)
from .form_finding import FormFindingResult, PoleBendCheck, solve_fdm, solve_form_finding
from .materials import (
    CABLE_MATERIALS,
    MEMBRANE_MATERIALS,
    POLE_MATERIALS,
    CableMaterial,
    MembraneMaterial,
    PoleMaterial,
    get_cable_material,
    get_membrane_material,
    get_pole_material,
)
from .mesh_model import CableChain, GuyCable, PoleChain, TensileMesh
from .presets import (
    PRESET_CATALOG,
    generate_arch_vault_tent,
    generate_bending_active_tent,
    generate_conic_tent,
    generate_from_custom_boundary,
    generate_hypar_tent,
    generate_pneumatic_tent,
    generate_preset,
    generate_ridge_valley_tent,
    generate_star_shade_sail,
)
from .tensile_fea import (
    LOAD_CASE_PRESETS,
    AnchorReaction,
    LoadCaseSpec,
    PoleStructuralCheck,
    TensileFeaResult,
    export_tensile_fea_report_html,
    run_tensile_fea,
    run_tensile_fea_for_study,
    run_tensile_wind_cfd_and_fea,
)

__all__ = [
    "CABLE_MATERIALS",
    "LOAD_CASE_PRESETS",
    "MEMBRANE_MATERIALS",
    "POLE_MATERIALS",
    "PRESET_CATALOG",
    "AnchorReaction",
    "CableChain",
    "CableMaterial",
    "FormFindingResult",
    "GuyCable",
    "LoadCaseSpec",
    "MembraneMaterial",
    "PoleBendCheck",
    "PoleChain",
    "PoleMaterial",
    "PoleStructuralCheck",
    "TensileFeaResult",
    "TensileMesh",
    "create_or_update_tensile_study",
    "export_tensile_fea_report_html",
    "generate_arch_vault_tent",
    "generate_bending_active_tent",
    "generate_conic_tent",
    "generate_from_custom_boundary",
    "generate_hypar_tent",
    "generate_pneumatic_tent",
    "generate_preset",
    "generate_ridge_valley_tent",
    "generate_star_shade_sail",
    "get_active_tensile_study",
    "get_cable_material",
    "get_membrane_material",
    "get_pole_material",
    "load_mesh_from_study",
    "run_tensile_fea",
    "run_tensile_fea_for_study",
    "run_tensile_wind_cfd_and_fea",
    "solve_fdm",
    "solve_form_finding",
]
