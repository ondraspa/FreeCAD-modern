# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16 — Core CAD Accelerators (Smart Extrude/Revolve, Direct Edit, 3D Sketch/Tube, Threads/Fasteners, Mesh-to-CAD, Sheet Metal, Decals)."""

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

__all__ = [
    "BEARING_SPECS",
    "SHEET_METAL_PRESETS",
    "THREAD_SPECS",
    "add_edge_flange",
    "apply_cosmetic_thread",
    "apply_surface_decal",
    "compute_bend_allowance",
    "convert_mesh_to_cad_solid",
    "create_3d_sketch_wire",
    "create_base_flange",
    "create_standard_fastener",
    "detect_spec_from_diameter",
    "direct_delete_face_heal",
    "direct_offset_face",
    "direct_split_body",
    "extract_cross_section_sketch",
    "infer_extrude_operation",
    "smart_extrude",
    "smart_revolve",
    "sweep_tube_frame",
    "unfold_sheet_metal",
]
