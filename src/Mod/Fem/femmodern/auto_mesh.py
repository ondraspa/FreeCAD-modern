# SPDX-License-Identifier: LGPL-2.1-or-later

"""Single-slider automatic Gmsh sizing and meshing for parts and assemblies."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass
class AutoMeshMetrics:
    """Summary of generated FEM mesh quality and sizing."""

    mesh_object: object
    node_count: int
    volume_count: int
    char_len_min_mm: float
    char_len_max_mm: float
    quality_level: int


# Quality level 1 (Coarse) .. 5 (Very Fine) -> fraction of bounding diagonal
_QUALITY_MAX_DIVISOR = {
    1: 8.0,
    2: 12.0,
    3: 18.0,
    4: 26.0,
    5: 38.0,
}

_QUALITY_MIN_RATIO = {
    1: 0.35,
    2: 0.28,
    3: 0.22,
    4: 0.16,
    5: 0.12,
}


def compute_auto_mesh_sizes(shape, quality_level: int = 3) -> Tuple[float, float]:
    """Compute (char_len_min_mm, char_len_max_mm) automatically from CAD geometry.

    Inspects both overall bounding diagonal and shortest positive bounding
    dimension (thin walls / monolithic flexures) so thin sections get at least
    ~2 elements across thickness without exploding element count globally.
    """
    level = max(1, min(5, int(quality_level)))
    bb = shape.BoundBox
    diag = float(bb.DiagonalLength)
    if diag <= 1e-6:
        return (0.5, 2.0)

    positive_dims = [d for d in (bb.XLength, bb.YLength, bb.ZLength) if d > 1e-3]
    min_dim = min(positive_dims) if positive_dims else diag * 0.1

    char_max = diag / _QUALITY_MAX_DIVISOR[level]
    # Never let max element size exceed ~1.5x the thinnest overall dimension
    char_max = min(char_max, max(min_dim * 1.25, diag / 45.0))
    char_min = max(diag / 250.0, min(char_max * _QUALITY_MIN_RATIO[level], min_dim * 0.45))

    return (round(char_min, 4), round(char_max, 4))


def generate_auto_mesh(
    doc,
    analysis,
    part_obj,
    quality_level: int = 3,
    second_order: bool = True,
    local_refinements: Optional[List[Tuple[object, str, float]]] = None,
    mesh_name: str = "AutoMesh",
) -> AutoMeshMetrics:
    """Create or update a Gmsh FEM mesh with automatic sizing and run Gmsh."""
    import ObjectsFem
    from femmesh import gmshtools
    from .solver_discovery import ensure_configured_solvers

    ensure_configured_solvers()

    mesh_obj = None
    if analysis is not None:
        for member in analysis.Group:
            if member.isDerivedFrom("Fem::FemMeshObject") and getattr(member, "Shape", None) == part_obj:
                mesh_obj = member
                break

    if mesh_obj is None:
        mesh_obj = ObjectsFem.makeMeshGmsh(doc, mesh_name)
        mesh_obj.Shape = part_obj
        if analysis is not None:
            analysis.addObject(mesh_obj)

    char_min, char_max = compute_auto_mesh_sizes(part_obj.Shape, quality_level)
    mesh_obj.CharacteristicLengthMin = f"{char_min} mm"
    mesh_obj.CharacteristicLengthMax = f"{char_max} mm"
    mesh_obj.ElementOrder = "2nd" if second_order else "1st"
    mesh_obj.ElementDimension = "From Shape"
    mesh_obj.OptimizeStd = True
    mesh_obj.OptimizeNetgen = False

    if local_refinements:
        for idx, (ref_obj, sub_name, elem_size_mm) in enumerate(local_refinements, start=1):
            region = ObjectsFem.makeMeshRegion(
                doc,
                mesh_obj,
                element_length=float(elem_size_mm),
                name=f"LocalRefine_{idx}",
            )
            region.References = [(ref_obj, (sub_name,))]

    doc.recompute()

    mesher = gmshtools.GmshTools(mesh_obj)
    error = mesher.create_mesh()
    if error:
        raise RuntimeError(f"Auto-meshing failed: {error}")

    doc.recompute()
    fm = mesh_obj.FemMesh
    return AutoMeshMetrics(
        mesh_object=mesh_obj,
        node_count=int(fm.NodeCount),
        volume_count=int(fm.VolumeCount),
        char_len_min_mm=char_min,
        char_len_max_mm=char_max,
        quality_level=quality_level,
    )
