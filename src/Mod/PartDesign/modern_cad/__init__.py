# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16 — Core CAD Accelerators (Smart Extrude/Revolve, Direct Edit, 3D Sketch/Tube, Threads/Fasteners, Mesh-to-CAD, Sheet Metal, Decals)."""

from .dfm_analyzer import (
    DfmAnalysisReport,
    DfmFaceResult,
    analyze_solid_dfm,
    apply_dfm_overlay,
    clear_dfm_overlay,
    export_dfm_report_html,
)
from .direct_edit import direct_delete_face_heal, direct_offset_face, direct_split_body
from .mesh_to_cad import convert_mesh_to_cad_solid, extract_cross_section_sketch
from .sheet_metal import (
    SHEET_METAL_PRESETS,
    add_edge_flange,
    compute_bend_allowance,
    create_base_flange,
    unfold_sheet_metal,
)
from .sketch3d_tube import create_3d_sketch_wire, sweep_tube_frame
from .smart_features import infer_extrude_operation, smart_extrude, smart_revolve
from .surface_decal import apply_surface_decal
from .threads_fasteners import (
    BEARING_SPECS,
    THREAD_SPECS,
    apply_cosmetic_thread,
    create_standard_fastener,
    detect_spec_from_diameter,
)
from .bolted_connection import (
    BOLT_PROPERTY_CLASSES,
    HOLE_SERIES_SPECS,
    STANDARD_BOLT_LENGTHS_MM,
    BoltedConnectionReport,
    Vdi2230JointCheck,
    build_bolted_connection,
    evaluate_bolted_joint_vdi2230,
    export_bolted_joint_csv,
    export_bolted_joint_html,
    select_standard_bolt_length,
)
from .weldments import (
    STRUCTURAL_PROFILES,
    StructuralProfileSpec,
    WeldmentCutListReport,
    build_weldment_frame,
    export_cutlist_csv,
    export_cutlist_html,
    extract_segments_from_objects,
    generate_frame_preset_segments,
)

__all__ = [
    "BEARING_SPECS",
    "BOLT_PROPERTY_CLASSES",
    "BoltedConnectionReport",
    "DfmAnalysisReport",
    "DfmFaceResult",
    "HOLE_SERIES_SPECS",
    "SHEET_METAL_PRESETS",
    "STANDARD_BOLT_LENGTHS_MM",
    "STRUCTURAL_PROFILES",
    "StructuralProfileSpec",
    "THREAD_SPECS",
    "Vdi2230JointCheck",
    "WeldmentCutListReport",
    "add_edge_flange",
    "analyze_solid_dfm",
    "apply_cosmetic_thread",
    "apply_dfm_overlay",
    "apply_surface_decal",
    "build_bolted_connection",
    "build_weldment_frame",
    "clear_dfm_overlay",
    "compute_bend_allowance",
    "convert_mesh_to_cad_solid",
    "create_3d_sketch_wire",
    "create_base_flange",
    "create_standard_fastener",
    "detect_spec_from_diameter",
    "direct_delete_face_heal",
    "direct_offset_face",
    "direct_split_body",
    "evaluate_bolted_joint_vdi2230",
    "export_bolted_joint_csv",
    "export_bolted_joint_html",
    "export_cutlist_csv",
    "export_cutlist_html",
    "export_dfm_report_html",
    "extract_cross_section_sketch",
    "extract_segments_from_objects",
    "generate_frame_preset_segments",
    "infer_extrude_operation",
    "select_standard_bolt_length",
    "smart_extrude",
    "smart_revolve",
    "sweep_tube_frame",
    "unfold_sheet_metal",
]
