# SPDX-License-Identifier: LGPL-2.1-or-later

"""Universal Import/Export Hub package for FreeCAD-modern (Phase 17)."""

from .format_2d_fab import (
    convert_dwg_to_dxf,
    convert_dxf_to_dwg,
    discover_dwg_converters,
    export_clean_2d_dxf,
    export_clean_2d_svg,
)
from .format_3mf import (
    discover_installed_slicers,
    export_3mf,
    import_3mf_into_document,
    parse_3mf,
    send_to_slicer,
)
from .format_gltf_usdz import build_usda_text, export_glb, export_usdz
from .import_doctor import (
    ImportDiagnosis,
    diagnose_import_file,
    heal_imported_shape,
    smart_import_file,
)
from .normal_tessellator import (
    PbrMaterialInfo,
    TessellatedPart,
    collect_exportable_objects,
    extract_pbr_material,
    tessellate_document_objects,
    tessellate_shape_with_exact_normals,
)
from .release_pack import RELEASE_PRESETS, export_bom_csv, export_release_pack

__all__ = [
    "RELEASE_PRESETS",
    "ImportDiagnosis",
    "PbrMaterialInfo",
    "TessellatedPart",
    "build_usda_text",
    "collect_exportable_objects",
    "convert_dwg_to_dxf",
    "convert_dxf_to_dwg",
    "diagnose_import_file",
    "discover_dwg_converters",
    "discover_installed_slicers",
    "export_3mf",
    "export_bom_csv",
    "export_clean_2d_dxf",
    "export_clean_2d_svg",
    "export_glb",
    "export_release_pack",
    "export_usdz",
    "extract_pbr_material",
    "heal_imported_shape",
    "import_3mf_into_document",
    "parse_3mf",
    "send_to_slicer",
    "smart_import_file",
    "tessellate_document_objects",
    "tessellate_shape_with_exact_normals",
]
