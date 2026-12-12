# SPDX-License-Identifier: LGPL-2.1-or-later

"""Native FreeCAD document object & parametric 3D CAD hardware builder for Tensile studies."""

from __future__ import annotations

import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from .form_finding import FormFindingResult
from .materials import get_cable_material, get_membrane_material, get_pole_material
from .mesh_model import TensileMesh


def _mm_vec(pt_m: np.ndarray | Tuple[float, float, float]):
    import FreeCAD

    return FreeCAD.Vector(float(pt_m[0]) * 1000.0, float(pt_m[1]) * 1000.0, float(pt_m[2]) * 1000.0)


def _sweep_polyline_tube(pts_m: List[Tuple[float, float, float]], radius_mm: float, closed: bool = False):
    """Build a smooth OCCT tubular solid along a 3D polyline (meters -> mm)."""
    import FreeCAD
    import Part

    if len(pts_m) < 2:
        return None
    vecs = [_mm_vec(p) for p in pts_m]
    # Remove near-duplicate consecutive vertices
    clean = [vecs[0]]
    for v in vecs[1:]:
        if (v - clean[-1]).Length > 1.0:
            clean.append(v)
    if closed and len(clean) >= 3 and (clean[-1] - clean[0]).Length > 1.0:
        clean.append(clean[0])
    if len(clean) < 2:
        return None

    r = max(2.0, float(radius_mm))
    # Build smooth BSpline wire for curved poles/cables (or straight segment for 2-pt mast/guy)
    try:
        if len(clean) == 2:
            d = clean[1] - clean[0]
            h = d.Length
            if h < 1.0:
                return None
            return Part.makeCylinder(r, h, clean[0], d)

        bs = Part.BSplineCurve()
        if closed and len(clean) >= 4:
            bs.interpolate(clean[:-1], PeriodicFlag=True)
        else:
            bs.interpolate(clean)
        spine = Part.Wire([bs.toShape()])
        t0 = bs.tangent(bs.FirstParameter)[0]
        circle = Part.makeCircle(r, clean[0], t0)
        profile = Part.Wire([circle])
        return spine.makePipeShell([profile], True, True)
    except Exception:
        # Fallback: compound of cylinders + spheres at joints (100% bulletproof)
        parts = []
        for a, b in zip(clean[:-1], clean[1:]):
            d = b - a
            if d.Length > 1.0:
                parts.append(Part.makeCylinder(r, d.Length, a, d))
                parts.append(Part.makeSphere(r * 1.02, a))
        if clean:
            parts.append(Part.makeSphere(r * 1.02, clean[-1]))
        return Part.makeCompound(parts) if parts else None


def _build_membrane_shape(mesh: TensileMesh):
    """Build a native OCCT compound shell of triangular faces from the TensileMesh (mm)."""
    import Part

    faces = []
    pts = mesh.nodes * 1000.0
    for tri in mesh.triangles:
        p0 = _mm_vec(mesh.nodes[int(tri[0])])
        p1 = _mm_vec(mesh.nodes[int(tri[1])])
        p2 = _mm_vec(mesh.nodes[int(tri[2])])
        if (p1 - p0).Length < 0.5 or (p2 - p1).Length < 0.5 or (p0 - p2).Length < 0.5:
            continue
        try:
            poly = Part.makePolygon([p0, p1, p2, p0])
            faces.append(Part.Face(poly))
        except Exception:
            continue
    if not faces:
        return Part.Shape()
    try:
        return Part.Shell(faces)
    except Exception:
        return Part.makeCompound(faces)


def _build_mesh_object(doc, name: str, mesh: TensileMesh):
    """Build a fast FreeCAD Mesh::Feature from TensileMesh (mm), or None if Mesh module is unavailable."""
    try:
        import Mesh
    except ImportError:
        return None

    facets = []
    pts = mesh.nodes * 1000.0
    for a, b, c in mesh.triangles:
        facets.append(
            [
                (float(pts[a, 0]), float(pts[a, 1]), float(pts[a, 2])),
                (float(pts[b, 0]), float(pts[b, 1]), float(pts[b, 2])),
                (float(pts[c, 0]), float(pts[c, 1]), float(pts[c, 2])),
            ]
        )
    fc_mesh = Mesh.Mesh(facets)
    obj = doc.getObject(name)
    if obj is None:
        obj = doc.addObject("Mesh::Feature", name)
    obj.Mesh = fc_mesh
    return obj


def _color_from_curvature(k_val: float) -> Tuple[float, float, float]:
    """Map Gaussian curvature K (1/m^2) -> intuitive tensile color (cyan anticlastic, gold flat, red ponding)."""
    if k_val < -0.08:
        return (0.12, 0.72, 0.85)  # strong anticlastic saddle (ideal!)
    if k_val < -0.01:
        return (0.28, 0.84, 0.65)  # good anticlastic curvature
    if k_val < 0.02:
        return (0.95, 0.84, 0.28)  # near-flat warning
    return (0.92, 0.35, 0.25)  # synclastic / pneumatic dome


def _ensure_study_properties(group) -> None:
    """Attach canonical Tensile persistence properties to the study DocumentObjectGroup."""
    props = [
        ("App::PropertyString", "TensileStudyType", "Tensile", "Preset structure family"),
        ("App::PropertyString", "TensileMeshJson", "Tensile", "Serialized TensileMesh JSON"),
        ("App::PropertyString", "FormFindingSummaryJson", "Tensile", "Form-finding summary JSON"),
        ("App::PropertyString", "FeaSummaryJson", "Tensile", "Structural FEA summary JSON"),
        ("App::PropertyString", "PatternSummaryJson", "Tensile", "Cutting pattern summary JSON"),
        ("App::PropertyString", "MaterialId", "Tensile", "Architectural membrane material ID"),
        ("App::PropertyString", "CableId", "Tensile", "Structural cable material ID"),
        ("App::PropertyString", "PoleId", "Tensile", "Mast/arch/pole material ID"),
        ("App::PropertyFloat", "SurfaceAreaM2", "Tensile", "Equilibrium membrane surface area (m^2)"),
    ]
    for ptype, pname, pgroup, pdoc in props:
        if not hasattr(group, pname):
            group.addProperty(ptype, pname, pgroup, pdoc)


def get_active_tensile_study(doc=None):
    """Return the active (most recent) TensileStudy group in the document, or None."""
    import FreeCAD

    doc = doc or FreeCAD.ActiveDocument
    if doc is None:
        return None
    studies = [o for o in doc.Objects if hasattr(o, "TensileStudyType")]
    return studies[-1] if studies else None


def load_mesh_from_study(study) -> Optional[TensileMesh]:
    """Deserialize the TensileMesh stored on a TensileStudy group."""
    if study is None or not hasattr(study, "TensileMeshJson") or not study.TensileMeshJson:
        return None
    return TensileMesh.from_json(study.TensileMeshJson)


def create_or_update_tensile_study(
    doc,
    mesh: TensileMesh,
    ff_result: Optional[FormFindingResult] = None,
    study_name: str = "TensileStudy",
    build_cad_hardware: bool = True,
    show_curvature_colors: bool = False,
):
    """Create or update a native FreeCAD TensileStudy group with membrane CAD shell, masts, cables & anchors."""
    import FreeCAD
    import Part

    study = doc.getObject(study_name)
    if study is None:
        study = doc.addObject("App::DocumentObjectGroup", study_name)
        study.Label = f"Tensile — {mesh.preset_type.replace('_', ' ').title()}"
    _ensure_study_properties(study)

    study.TensileStudyType = mesh.preset_type
    study.TensileMeshJson = mesh.to_json()
    study.MaterialId = mesh.material_id
    study.CableId = mesh.cable_id
    study.PoleId = mesh.pole_id
    study.SurfaceAreaM2 = float(ff_result.surface_area_m2 if ff_result else mesh.total_area_m2())
    if ff_result is not None:
        study.FormFindingSummaryJson = json.dumps(ff_result.summary_dict())

    prefix = study.Name

    def _attach(obj) -> None:
        if obj is not None and obj not in study.Group:
            study.addObject(obj)

    # 1. Optional Fast Membrane Visual Mesh (when BUILD_MESH is enabled)
    mem_mesh_obj = _build_mesh_object(doc, f"{prefix}_MembraneMesh", mesh)
    if mem_mesh_obj is not None:
        mem_mesh_obj.Label = "Membrane Mesh"
        _attach(mem_mesh_obj)

    # 2. Exact OCCT BREP Shell (for viewport rendering, STEP/GLB/Blender export & OpenFOAM wind tunnel!)
    mem_brep_obj = doc.getObject(f"{prefix}_MembraneShell")
    if mem_brep_obj is None:
        mem_brep_obj = doc.addObject("Part::Feature", f"{prefix}_MembraneShell")
    mem_brep_obj.Label = "Membrane Surface"
    mem_brep_obj.Shape = _build_membrane_shape(mesh)
    _attach(mem_brep_obj)

    # 3. Structural Hardware CAD (Masts, Arches, Bale Rings, Flexible Poles, Cables, Anchor Baseplates)
    if build_cad_hardware:
        pole_shapes = []
        for pole in mesh.poles:
            pmat = get_pole_material(pole.pole_id)
            r_mm = max(6.0, 0.5 * pmat.outer_diam_mm)
            if pole.node_indices:
                pts = [tuple(mesh.nodes[i]) for i in pole.node_indices]
            else:
                pts = list(pole.extra_coords_m)
            shp = _sweep_polyline_tube(pts, r_mm, closed=pole.closed)
            if shp is not None:
                pole_shapes.append(shp)

        if pole_shapes:
            poles_obj = doc.getObject(f"{prefix}_MastsAndPoles")
            if poles_obj is None:
                poles_obj = doc.addObject("Part::Feature", f"{prefix}_MastsAndPoles")
            poles_obj.Label = "Masts, Arches & Poles"
            poles_obj.Shape = Part.makeCompound(pole_shapes)
            _attach(poles_obj)

        cable_shapes = []
        for cable in mesh.edge_cables:
            cmat = get_cable_material(cable.cable_id)
            r_mm = max(4.0, 0.5 * cmat.diameter_mm)
            pts = [tuple(mesh.nodes[i]) for i in cable.node_indices]
            shp = _sweep_polyline_tube(pts, r_mm, closed=False)
            if shp is not None:
                cable_shapes.append(shp)
        for guy in mesh.guy_cables:
            cmat = get_cable_material(guy.cable_id)
            r_mm = max(4.0, 0.5 * cmat.diameter_mm)
            p_top = tuple(mesh.nodes[int(guy.top_node)])
            shp = _sweep_polyline_tube([p_top, guy.anchor_xyz_m], r_mm, closed=False)
            if shp is not None:
                cable_shapes.append(shp)

        if cable_shapes:
            cables_obj = doc.getObject(f"{prefix}_Cables")
            if cables_obj is None:
                cables_obj = doc.addObject("Part::Feature", f"{prefix}_Cables")
            cables_obj.Label = "Edge, Ridge & Guy Cables"
            cables_obj.Shape = Part.makeCompound(cable_shapes)
            _attach(cables_obj)

        # Ground Anchor Baseplates (at ground pole feet and guy anchors)
        anchor_plates = []
        seen_xy: List[Tuple[float, float]] = []
        anchor_candidates: List[Tuple[float, float, float]] = []
        for pole in mesh.poles:
            if pole.extra_coords_m:
                anchor_candidates.append(pole.extra_coords_m[0])
            elif pole.is_bending_active and pole.node_indices:
                anchor_candidates.append(tuple(mesh.nodes[pole.node_indices[0]]))
                anchor_candidates.append(tuple(mesh.nodes[pole.node_indices[-1]]))
        for guy in mesh.guy_cables:
            anchor_candidates.append(guy.anchor_xyz_m)
        if not anchor_candidates and mesh.fixed_nodes:
            for fid in mesh.fixed_nodes[:12]:
                anchor_candidates.append(tuple(mesh.nodes[fid]))

        plate_sz = 180.0 if mesh.preset_type == "bending_active_tent" else 420.0
        plate_h = 25.0 if mesh.preset_type == "bending_active_tent" else 45.0
        for ax, ay, az in anchor_candidates:
            if any(math.hypot(ax - sx, ay - sy) < 0.15 for sx, sy in seen_xy):
                continue
            seen_xy.append((ax, ay))
            bx = ax * 1000.0 - 0.5 * plate_sz
            by = ay * 1000.0 - 0.5 * plate_sz
            bz = az * 1000.0 - plate_h
            anchor_plates.append(Part.makeBox(plate_sz, plate_sz, plate_h, FreeCAD.Vector(bx, by, bz)))

        if anchor_plates:
            anchors_obj = doc.getObject(f"{prefix}_Anchors")
            if anchors_obj is None:
                anchors_obj = doc.addObject("Part::Feature", f"{prefix}_Anchors")
            anchors_obj.Label = "Anchor Plates & Footings"
            anchors_obj.Shape = Part.makeCompound(anchor_plates)
            _attach(anchors_obj)

    # Apply crisp architectural styling in GUI mode
    if FreeCAD.GuiUp:
        try:
            mat = get_membrane_material(mesh.material_id)
            vo_shell = mem_brep_obj.ViewObject
            vo_shell.Visibility = True
            vo_shell.DisplayMode = "Flat Lines"
            vo_shell.ShapeColor = mat.color_rgb
            vo_shell.LineColor = (0.35, 0.42, 0.50)
            vo_shell.LineWidth = 1.0
            vo_shell.Transparency = int(min(65, max(0, mat.translucency_pct)))

            if mem_mesh_obj is not None and mem_mesh_obj.ViewObject is not None:
                mem_mesh_obj.ViewObject.Visibility = False

            if show_curvature_colors and ff_result is not None and len(ff_result.gaussian_curvature) == len(mesh.nodes):
                vo_shell.LineColor = (0.20, 0.25, 0.30)
                k_arr = ff_result.gaussian_curvature
                face_colors = []
                for tri in mesh.triangles:
                    k_tri = float(np.mean(k_arr[tri]))
                    r, g, b = _color_from_curvature(k_tri)
                    face_colors.append((r, g, b, 0.0))
                if len(face_colors) == len(mem_brep_obj.Shape.Faces):
                    vo_shell.DiffuseColor = face_colors

            poles_obj = doc.getObject(f"{prefix}_MastsAndPoles")
            if poles_obj and poles_obj.ViewObject:
                poles_obj.ViewObject.ShapeColor = (
                    (0.18, 0.22, 0.28) if mesh.preset_type != "bending_active_tent" else (0.95, 0.55, 0.12)
                )
            cables_obj = doc.getObject(f"{prefix}_Cables")
            if cables_obj and cables_obj.ViewObject:
                cables_obj.ViewObject.ShapeColor = (0.76, 0.80, 0.86)
            anchors_obj = doc.getObject(f"{prefix}_Anchors")
            if anchors_obj and anchors_obj.ViewObject:
                anchors_obj.ViewObject.ShapeColor = (0.38, 0.42, 0.48)
        except Exception:
            pass

    doc.recompute()
    return study
