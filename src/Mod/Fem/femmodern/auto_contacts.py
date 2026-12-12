# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automatic multi-part assembly contact detection and FEM interface wiring."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class ContactPair:
    """Detected touching face pair between two distinct solid objects."""

    obj_a: object
    face_a: str
    obj_b: object
    face_b: str
    gap_mm: float
    overlap_area_mm2: float
    contact_type: str = "bonded"  # "bonded" (*TIE), "contact" (*CONTACT), "sliding"
    friction: float = 0.15
    stiffness_n_mm3: float = 1.0e6


def _bbox_intersects(bb_a, bb_b, tol: float) -> bool:
    return not (
        bb_a.XMax + tol < bb_b.XMin
        or bb_b.XMax + tol < bb_a.XMin
        or bb_a.YMax + tol < bb_b.YMin
        or bb_b.YMax + tol < bb_a.YMin
        or bb_a.ZMax + tol < bb_b.ZMin
        or bb_b.ZMax + tol < bb_a.ZMin
    )


def _estimate_overlap_area(face_a, face_b, tol: float) -> float:
    """Estimate common contact area between two close faces safely."""
    bb_a = face_a.BoundBox
    bb_b = face_b.BoundBox
    dx = max(0.0, min(bb_a.XMax, bb_b.XMax) - max(bb_a.XMin, bb_b.XMin))
    dy = max(0.0, min(bb_a.YMax, bb_b.YMax) - max(bb_a.YMin, bb_b.YMin))
    dz = max(0.0, min(bb_a.ZMax, bb_b.ZMax) - max(bb_a.ZMin, bb_b.ZMin))
    dims = sorted([dx, dy, dz], reverse=True)
    bbox_area = dims[0] * dims[1]
    min_face_area = min(float(face_a.Area), float(face_b.Area))
    if bbox_area <= 0.0:
        return 0.0
    # Use common section when planar/coincident and cheap, bounded by bbox overlap
    try:
        if tol <= 0.2:
            common = face_a.common(face_b)
            if common and common.Area > 1e-6:
                return float(common.Area)
    except Exception:
        pass
    return min(bbox_area, min_face_area)


def _faces_oppose_or_align(face_a, face_b) -> bool:
    """Check whether two planar faces have parallel/anti-parallel normals."""
    try:
        surf_a = face_a.Surface
        surf_b = face_b.Surface
        if hasattr(surf_a, "Axis") and hasattr(surf_b, "Axis"):
            dot = abs(surf_a.Axis.dot(surf_b.Axis))
            return dot >= 0.92
    except Exception:
        pass
    return True


def detect_touching_face_pairs(
    solids: List[object],
    tolerance_mm: float = 0.08,
    min_overlap_area_mm2: float = 0.25,
    default_type: str = "bonded",
) -> List[ContactPair]:
    """Detect all contacting face pairs across a list of CAD objects."""
    pairs: List[ContactPair] = []
    valid = [
        o for o in solids if o is not None and hasattr(o, "Shape") and o.Shape and not o.Shape.isNull()
    ]

    for i in range(len(valid)):
        obj_a = valid[i]
        bb_a = obj_a.Shape.BoundBox
        for j in range(i + 1, len(valid)):
            obj_b = valid[j]
            bb_b = obj_b.Shape.BoundBox
            if not _bbox_intersects(bb_a, bb_b, tolerance_mm):
                continue

            faces_a = obj_a.Shape.Faces
            faces_b = obj_b.Shape.Faces
            for idx_a, f_a in enumerate(faces_a, start=1):
                fbb_a = f_a.BoundBox
                for idx_b, f_b in enumerate(faces_b, start=1):
                    if not _bbox_intersects(fbb_a, f_b.BoundBox, tolerance_mm):
                        continue
                    if not _faces_oppose_or_align(f_a, f_b):
                        continue
                    try:
                        dist, _, _ = f_a.distToShape(f_b)
                    except Exception:
                        continue
                    if dist > tolerance_mm:
                        continue
                    overlap = _estimate_overlap_area(f_a, f_b, tolerance_mm)
                    if overlap < min_overlap_area_mm2:
                        continue
                    pairs.append(
                        ContactPair(
                            obj_a=obj_a,
                            face_a=f"Face{idx_a}",
                            obj_b=obj_b,
                            face_b=f"Face{idx_b}",
                            gap_mm=float(dist),
                            overlap_area_mm2=float(overlap),
                            contact_type=default_type,
                        )
                    )

    return pairs


def create_fem_constraints_for_pairs(
    doc,
    analysis,
    pairs: List[ContactPair],
) -> List[object]:
    """Instantiate native FEM Tie / Contact constraints for detected pairs."""
    import ObjectsFem

    created: List[object] = []
    for idx, pair in enumerate(pairs, start=1):
        label = f"{pair.obj_a.Label}_{pair.face_a}_to_{pair.obj_b.Label}_{pair.face_b}"
        if pair.contact_type == "bonded":
            tie = ObjectsFem.makeConstraintTie(doc, f"AutoBond_{idx}")
            tie.Label = f"Bonded: {label}"
            tie.References = [
                (pair.obj_a, (pair.face_a,)),
                (pair.obj_b, (pair.face_b,)),
            ]
            tie.Tolerance = max(0.5, pair.gap_mm * 3.0 + 0.2)
            analysis.addObject(tie)
            created.append(tie)
        else:
            contact = ObjectsFem.makeConstraintContact(doc, f"AutoContact_{idx}")
            contact.Label = (
                f"Sliding: {label}" if pair.contact_type == "sliding" else f"Contact: {label}"
            )
            contact.References = [
                (pair.obj_a, (pair.face_a,)),
                (pair.obj_b, (pair.face_b,)),
            ]
            contact.Slope = pair.stiffness_n_mm3
            contact.Friction = pair.contact_type != "sliding" and pair.friction > 0.0
            if hasattr(contact, "FrictionCoefficient"):
                contact.FrictionCoefficient = (
                    0.0 if pair.contact_type == "sliding" else pair.friction
                )
            analysis.addObject(contact)
            created.append(contact)
    return created


def build_assembly_mesh_source(doc, solids: List[object], conformal: bool = True, name: str = "SimAssemblyShape"):
    """Build a single Part object suitable for multi-body Gmsh meshing.

    When *conformal* is True, tries BOPTools BooleanFragments (CompSolid) so
    touching bodies share nodes across interfaces. Falls back cleanly to a
    Part::Compound (paired with *TIE / *CONTACT constraints) when solids are
    disjoint or non-manifold.
    """
    import Part

    if len(solids) == 1:
        return solids[0]

    if conformal:
        try:
            from BOPTools import SplitFeatures

            bf = SplitFeatures.makeBooleanFragments(name=name)
            bf.Objects = list(solids)
            bf.Mode = "CompSolid"
            doc.recompute()
            if bf.Shape and not bf.Shape.isNull() and len(bf.Shape.Solids) >= len(solids):
                return bf
            doc.removeObject(bf.Name)
        except Exception:
            pass

    comp = doc.addObject("Part::Compound", name)
    comp.Links = list(solids)
    doc.recompute()
    return comp
