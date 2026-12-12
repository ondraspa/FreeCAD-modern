# SPDX-License-Identifier: LGPL-2.1-or-later

"""Automated Closed (Internal) and Open (External) CFD fluid domain builders.

Supports:
  - Closed / Internal Flow:
      1. Automatic planar lid generation over openings on hollow pipes, valves,
         and manifolds (`create_planar_lids`).
      2. Watertight internal negative fluid cavity extraction with automatic
         `inlet`, `outlet`, and `walls` patch classification
         (`extract_internal_fluid_volume`).
  - Open / External Flow:
      1. Automatic padded wind-tunnel enclosure with CAD obstacle subtraction,
         optional ground wall / half-symmetry plane, and automatic `inlet`,
         `outlet`, `body`, `ground`, and `symmetry` patch classification
         (`create_wind_tunnel_domain`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Dict, List, Optional, Tuple


@dataclass
class FluidDomainResult:
    """Extracted fluid solid plus 1-based Gmsh/FreeCAD face indices per patch."""

    flow_mode: str  # "closed" or "open"
    fluid_object: object
    lid_objects: List[object] = field(default_factory=list)
    patch_faces: Dict[str, List[int]] = field(default_factory=dict)
    flow_direction: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    frontal_area_m2: float = 0.0
    char_length_m: float = 0.05
    watertight: bool = True
    volume_mm3: float = 0.0
    note: str = ""


def _normalize3(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-12:
        return (1.0, 0.0, 0.0)
    return (v[0] / n, v[1] / n, v[2] / n)


def _store_patch_metadata(fluid_obj, domain_res: FluidDomainResult) -> None:
    """Persist CFD patch face mapping onto the FreeCAD fluid volume object."""
    if not hasattr(fluid_obj, "CfdFlowMode"):
        fluid_obj.addProperty("App::PropertyString", "CfdFlowMode", "ModernCFD", "open or closed")
    if not hasattr(fluid_obj, "CfdPatchFacesJson"):
        fluid_obj.addProperty(
            "App::PropertyString",
            "CfdPatchFacesJson",
            "ModernCFD",
            "Mapping of OpenFOAM boundary patch names to 1-based Face indices",
        )
    if not hasattr(fluid_obj, "CfdFlowDirection"):
        fluid_obj.addProperty(
            "App::PropertyVector", "CfdFlowDirection", "ModernCFD", "Primary flow direction"
        )
    if not hasattr(fluid_obj, "CfdFrontalAreaM2"):
        fluid_obj.addProperty(
            "App::PropertyFloat", "CfdFrontalAreaM2", "ModernCFD", "Reference frontal area (m^2)"
        )
    import FreeCAD

    fluid_obj.CfdFlowMode = domain_res.flow_mode
    fluid_obj.CfdPatchFacesJson = json.dumps(domain_res.patch_faces)
    fluid_obj.CfdFlowDirection = FreeCAD.Vector(*domain_res.flow_direction)
    fluid_obj.CfdFrontalAreaM2 = float(domain_res.frontal_area_m2)


def read_patch_metadata(fluid_obj) -> Dict[str, List[int]]:
    """Read persisted patch-to-face-index mapping from a CFD fluid volume."""
    if fluid_obj is None or not hasattr(fluid_obj, "CfdPatchFacesJson"):
        return {}
    try:
        return {k: [int(i) for i in v] for k, v in json.loads(fluid_obj.CfdPatchFacesJson).items()}
    except Exception:
        return {}


def create_planar_lids(
    doc,
    source_obj,
    opening_face_names: Optional[List[str]] = None,
    lid_thickness_mm: float = 1.5,
) -> List[object]:
    """Create thin planar cap solids closing openings on a hollow CAD body.

    When *opening_face_names* is omitted, automatically detects planar faces
    containing inner hole loops (such as pipe flange ends, intake ports, or
    manifold openings) and generates a solid lid spanning each opening!
    """
    import FreeCAD
    import Part

    if source_obj is None or not hasattr(source_obj, "Shape") or source_obj.Shape.isNull():
        raise ValueError("Source CAD object has no valid shape for lid creation.")

    shape = source_obj.Shape
    candidate_faces = []
    if opening_face_names:
        for fname in opening_face_names:
            try:
                candidate_faces.append(shape.getElement(fname))
            except Exception:
                pass
    else:
        # Auto-detect planar faces that contain an inner hole wire (classic pipe/duct end)
        for face in shape.Faces:
            try:
                if not isinstance(face.Surface, Part.Plane):
                    continue
                if len(face.Wires) >= 2:
                    candidate_faces.append(face)
            except Exception:
                pass

    if not candidate_faces:
        raise ValueError(
            "No planar opening faces with inner loops found. Select opening end faces explicitly."
        )

    lids: List[object] = []
    seen_centers: List = []
    for idx, face in enumerate(candidate_faces, start=1):
        # Identify the inner opening wire(s) — every wire except the outer boundary wire
        outer_w = face.OuterWire
        inner_wires = [w for w in face.Wires if not w.isSame(outer_w)]
        if not inner_wires:
            inner_wires = [outer_w]

        normal = face.normalAt(0.5, 0.5)
        normal.normalize()

        for w_idx, wire in enumerate(inner_wires, start=1):
            try:
                cap_face = Part.Face(wire)
            except Exception:
                continue
            if cap_face.isNull() or cap_face.Area < 1e-4:
                continue
            # Reject flange shoulders or internal solid walls: a true fluid opening
            # must have zero solid-wall volume immediately inside and outside the cap!
            if not opening_face_names:
                try:
                    probe_slab_in = cap_face.extrude(-normal * 0.5)
                    probe_slab_out = cap_face.extrude(normal * 0.5)
                    ov_in = probe_slab_in.common(shape).Volume
                    ov_out = probe_slab_out.common(shape).Volume
                    if ov_in > 1e-2 or ov_out > 1e-2:
                        continue
                except Exception:
                    continue
                c = cap_face.CenterOfMass
                if any((c - sc).Length < 0.5 for sc in seen_centers):
                    continue
                seen_centers.append(c)
            # Extrude outward from the opening face so the lid caps the opening cleanly
            # without encroaching into the internal fluid volume
            lid_solid = cap_face.extrude(normal * float(lid_thickness_mm))
            lid_name = f"CfdLid_{idx}_{w_idx}"
            old = doc.getObject(lid_name)
            if old is not None:
                doc.removeObject(old.Name)
            lid_obj = doc.addObject("Part::Feature", lid_name)
            lid_obj.Label = f"Fluid Lid {len(lids) + 1}"
            lid_obj.Shape = lid_solid
            if FreeCAD.GuiUp:
                try:
                    lid_obj.ViewObject.ShapeColor = (0.95, 0.62, 0.14)
                    lid_obj.ViewObject.Transparency = 20
                except Exception:
                    pass
            lids.append(lid_obj)

    doc.recompute()
    return lids


def extract_internal_fluid_volume(
    doc,
    source_obj,
    lid_objs: Optional[List[object]] = None,
    name: str = "CfdInternalFluidVolume",
) -> FluidDomainResult:
    """Extract the watertight negative internal fluid cavity inside *source_obj* + *lid_objs*.

    Automatically identifies `inlet` (face touching Lid 1), `outlet` (faces
    touching Lid 2+), and `walls` (all remaining internal wetted walls).
    """
    import FreeCAD
    import Part

    if lid_objs is None or len(lid_objs) == 0:
        lid_objs = create_planar_lids(doc, source_obj)

    if len(lid_objs) < 2:
        raise ValueError("Closed internal flow needs at least 2 lids (inlet + outlet).")

    # Fuse solid body and lids into a sealed enclosure
    enclosure = source_obj.Shape
    for lid in lid_objs:
        enclosure = enclosure.fuse(lid.Shape)

    bb = enclosure.BoundBox
    pad = max(5.0, 0.2 * float(bb.DiagonalLength))
    outer_box = Part.makeBox(
        bb.XLength + 2.0 * pad,
        bb.YLength + 2.0 * pad,
        bb.ZLength + 2.0 * pad,
        FreeCAD.Vector(bb.XMin - pad, bb.YMin - pad, bb.ZMin - pad),
    )

    cut_result = outer_box.cut(enclosure)
    solids = list(cut_result.Solids)
    if len(solids) < 2:
        raise RuntimeError(
            "Internal cavity is not watertight (leak detected between interior and exterior). "
            "Check that all openings are capped with lids."
        )

    # Interior cavity solid(s) are those strictly inside outer_box (not touching box walls)
    eps = pad * 0.25
    interior_solids = []
    for s in solids:
        sbb = s.BoundBox
        touches_outer = (
            abs(sbb.XMin - (bb.XMin - pad)) < eps
            or abs(sbb.XMax - (bb.XMax + pad)) < eps
            or abs(sbb.YMin - (bb.YMin - pad)) < eps
            or abs(sbb.YMax - (bb.YMax + pad)) < eps
            or abs(sbb.ZMin - (bb.ZMin - pad)) < eps
            or abs(sbb.ZMax - (bb.ZMax + pad)) < eps
        )
        if not touches_outer and s.Volume > 1e-3:
            interior_solids.append(s)

    if not interior_solids:
        raise RuntimeError(
            "Could not isolate an interior fluid cavity. Verify lids seal all openings."
        )

    interior_solids.sort(key=lambda s: float(s.Volume), reverse=True)
    fluid_shape = interior_solids[0]

    old = doc.getObject(name)
    if old is not None:
        doc.removeObject(old.Name)
    fluid_obj = doc.addObject("Part::Feature", name)
    fluid_obj.Label = "Internal Fluid Volume"
    fluid_obj.Shape = fluid_shape
    if FreeCAD.GuiUp:
        try:
            fluid_obj.ViewObject.ShapeColor = (0.14, 0.68, 0.96)
            fluid_obj.ViewObject.Transparency = 50
        except Exception:
            pass

    # Classify fluid volume faces against lid_objs -> inlet (lid 0), outlet (lid 1+), walls
    patch_faces: Dict[str, List[int]] = {"inlet": [], "outlet": [], "walls": []}
    inlet_center = None
    outlet_center = None

    for f_idx, face in enumerate(fluid_shape.Faces, start=1):
        matched_lid = -1
        for lid_idx, lid in enumerate(lid_objs):
            try:
                dist, _, _ = face.distToShape(lid.Shape)
                if dist < 0.15:
                    # Confirm face normal aligns with lid plane (not perpendicular wall edge)
                    if isinstance(face.Surface, Part.Plane):
                        matched_lid = lid_idx
                        break
            except Exception:
                pass

        if matched_lid == 0:
            patch_faces["inlet"].append(f_idx)
            inlet_center = face.CenterOfMass
        elif matched_lid >= 1:
            patch_faces["outlet"].append(f_idx)
            outlet_center = face.CenterOfMass
        else:
            patch_faces["walls"].append(f_idx)

    # Infer nominal flow direction from inlet to outlet
    if inlet_center is not None and outlet_center is not None:
        dv = outlet_center - inlet_center
        flow_dir = _normalize3((dv.x, dv.y, dv.z))
    else:
        flow_dir = (1.0, 0.0, 0.0)

    # Compute inlet hydraulic diameter as characteristic length
    inlet_area_mm2 = sum(fluid_shape.Faces[i - 1].Area for i in patch_faces["inlet"])
    char_len_m = math.sqrt(max(1e-6, 4.0 * inlet_area_mm2 / math.pi)) * 1e-3

    res = FluidDomainResult(
        flow_mode="closed",
        fluid_object=fluid_obj,
        lid_objects=list(lid_objs),
        patch_faces=patch_faces,
        flow_direction=flow_dir,
        frontal_area_m2=float(inlet_area_mm2) * 1e-6,
        char_length_m=char_len_m,
        watertight=bool(fluid_shape.isClosed()),
        volume_mm3=float(fluid_shape.Volume),
        note=(
            f"Watertight internal cavity extracted ({fluid_shape.Volume * 1e-3:.1f} cm³; "
            f"{len(patch_faces['inlet'])} inlet, {len(patch_faces['outlet'])} outlet, "
            f"{len(patch_faces['walls'])} wall face(s))."
        ),
    )
    _store_patch_metadata(fluid_obj, res)
    doc.recompute()
    return res


def create_wind_tunnel_domain(
    doc,
    target_objs: List[object],
    flow_direction: Tuple[float, float, float] = (1.0, 0.0, 0.0),
    upstream_mult: float = 2.0,
    downstream_mult: float = 4.5,
    side_mult: float = 2.0,
    ground_wall: bool = False,
    symmetry_half: bool = False,
    name: str = "CfdWindTunnelFluid",
) -> FluidDomainResult:
    """Create an Open / External Flow wind-tunnel fluid volume around *target_objs*.

    Subtracts the CAD body from the wind tunnel and classifies every face into
    `inlet`, `outlet`, `body`, `ground` (optional), and `symmetry` (far-field slip).
    """
    import FreeCAD
    import Part

    valid = [
        o for o in target_objs if o is not None and hasattr(o, "Shape") and o.Shape and not o.Shape.isNull()
    ]
    if not valid:
        raise ValueError("Select at least one 3D solid body for external wind-tunnel flow.")

    obstacle = valid[0].Shape
    for extra in valid[1:]:
        obstacle = obstacle.fuse(extra.Shape)

    obb = obstacle.BoundBox
    fdir = _normalize3(flow_direction)

    # Determine dominant Cartesian axis for clean orthogonal wind-tunnel faces
    abs_d = (abs(fdir[0]), abs(fdir[1]), abs(fdir[2]))
    dom_axis = abs_d.index(max(abs_d))
    sign = 1.0 if fdir[dom_axis] >= 0 else -1.0

    lx = max(1.0, float(obb.XLength))
    ly = max(1.0, float(obb.YLength))
    lz = max(1.0, float(obb.ZLength))

    if dom_axis == 0:
        x_min = obb.XMin - (upstream_mult if sign > 0 else downstream_mult) * lx
        x_max = obb.XMax + (downstream_mult if sign > 0 else upstream_mult) * lx
        y_min = obb.Center.y if symmetry_half else (obb.YMin - side_mult * ly)
        y_max = obb.YMax + side_mult * ly
        z_min = obb.ZMin if ground_wall else (obb.ZMin - side_mult * lz)
        z_max = obb.ZMax + side_mult * lz
        frontal_area_m2 = (ly * lz) * 1e-6 * (0.5 if symmetry_half else 1.0)
        char_len_m = lx * 1e-3
    elif dom_axis == 1:
        y_min = obb.YMin - (upstream_mult if sign > 0 else downstream_mult) * ly
        y_max = obb.YMax + (downstream_mult if sign > 0 else upstream_mult) * ly
        x_min = obb.Center.x if symmetry_half else (obb.XMin - side_mult * lx)
        x_max = obb.XMax + side_mult * lx
        z_min = obb.ZMin if ground_wall else (obb.ZMin - side_mult * lz)
        z_max = obb.ZMax + side_mult * lz
        frontal_area_m2 = (lx * lz) * 1e-6 * (0.5 if symmetry_half else 1.0)
        char_len_m = ly * 1e-3
    else:
        z_min = obb.ZMin - (upstream_mult if sign > 0 else downstream_mult) * lz
        z_max = obb.ZMax + (downstream_mult if sign > 0 else upstream_mult) * lz
        x_min = obb.Center.x if symmetry_half else (obb.XMin - side_mult * lx)
        x_max = obb.XMax + side_mult * lx
        y_min = obb.YMin - side_mult * ly
        y_max = obb.YMax + side_mult * ly
        frontal_area_m2 = (lx * ly) * 1e-6 * (0.5 if symmetry_half else 1.0)
        char_len_m = lz * 1e-3

    tunnel_box = Part.makeBox(
        x_max - x_min,
        y_max - y_min,
        z_max - z_min,
        FreeCAD.Vector(x_min, y_min, z_min),
    )
    fluid_shape = tunnel_box.cut(obstacle)

    old = doc.getObject(name)
    if old is not None:
        doc.removeObject(old.Name)
    fluid_obj = doc.addObject("Part::Feature", name)
    fluid_obj.Label = "Wind Tunnel Fluid Domain"
    fluid_obj.Shape = fluid_shape
    if FreeCAD.GuiUp:
        try:
            fluid_obj.ViewObject.ShapeColor = (0.20, 0.65, 0.95)
            fluid_obj.ViewObject.Transparency = 80
        except Exception:
            pass

    # Classify faces on the outer box vs obstacle body
    tol = 0.25
    patch_faces: Dict[str, List[int]] = {
        "inlet": [],
        "outlet": [],
        "symmetry": [],
        "body": [],
    }
    if ground_wall:
        patch_faces["ground"] = []

    for f_idx, face in enumerate(fluid_shape.Faces, start=1):
        c = face.CenterOfMass
        fbb = face.BoundBox
        on_xmin = abs(fbb.XMin - x_min) < tol and abs(fbb.XMax - x_min) < tol
        on_xmax = abs(fbb.XMin - x_max) < tol and abs(fbb.XMax - x_max) < tol
        on_ymin = abs(fbb.YMin - y_min) < tol and abs(fbb.YMax - y_min) < tol
        on_ymax = abs(fbb.YMin - y_max) < tol and abs(fbb.YMax - y_max) < tol
        on_zmin = abs(fbb.ZMin - z_min) < tol and abs(fbb.ZMax - z_min) < tol
        on_zmax = abs(fbb.ZMin - z_max) < tol and abs(fbb.ZMax - z_max) < tol

        if dom_axis == 0 and ((sign > 0 and on_xmin) or (sign < 0 and on_xmax)):
            patch_faces["inlet"].append(f_idx)
        elif dom_axis == 0 and ((sign > 0 and on_xmax) or (sign < 0 and on_xmin)):
            patch_faces["outlet"].append(f_idx)
        elif dom_axis == 1 and ((sign > 0 and on_ymin) or (sign < 0 and on_ymax)):
            patch_faces["inlet"].append(f_idx)
        elif dom_axis == 1 and ((sign > 0 and on_ymax) or (sign < 0 and on_ymin)):
            patch_faces["outlet"].append(f_idx)
        elif dom_axis == 2 and ((sign > 0 and on_zmin) or (sign < 0 and on_zmax)):
            patch_faces["inlet"].append(f_idx)
        elif dom_axis == 2 and ((sign > 0 and on_zmax) or (sign < 0 and on_zmin)):
            patch_faces["outlet"].append(f_idx)
        elif ground_wall and on_zmin:
            patch_faces["ground"].append(f_idx)
        elif on_xmin or on_xmax or on_ymin or on_ymax or on_zmin or on_zmax:
            patch_faces["symmetry"].append(f_idx)
        else:
            patch_faces["body"].append(f_idx)

    res = FluidDomainResult(
        flow_mode="open",
        fluid_object=fluid_obj,
        patch_faces=patch_faces,
        flow_direction=fdir,
        frontal_area_m2=frontal_area_m2,
        char_length_m=char_len_m,
        watertight=bool(fluid_shape.isClosed()),
        volume_mm3=float(fluid_shape.Volume),
        note=(
            f"Wind-tunnel fluid domain built ({len(patch_faces['body'])} CAD body faces, "
            f"A_ref = {frontal_area_m2 * 1e4:.2f} cm²)."
        ),
    )
    _store_patch_metadata(fluid_obj, res)
    doc.recompute()
    return res


def create_demo_pipe_doc(doc=None):
    """Create a realistic hollow flanged pipe/venturi solid for Closed Flow testing."""
    import FreeCAD
    import Part

    if doc is None:
        doc = FreeCAD.newDocument("ClosedFlow_PipeDemo")

    # Hollow pipe along X: L=120 mm, R_outer=20 mm, R_inner=14 mm, with end flanges
    outer = Part.makeCylinder(20.0, 120.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
    flange_in = Part.makeCylinder(28.0, 10.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
    flange_out = Part.makeCylinder(28.0, 10.0, FreeCAD.Vector(110.0, 0, 0), FreeCAD.Vector(1, 0, 0))
    body = outer.fuse(flange_in).fuse(flange_out)
    bore = Part.makeCylinder(14.0, 120.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
    pipe_shape = body.cut(bore)

    pipe_obj = doc.addObject("Part::Feature", "FlangedPipe")
    pipe_obj.Label = "Flanged Cooling Pipe"
    pipe_obj.Shape = pipe_shape
    if FreeCAD.GuiUp:
        try:
            pipe_obj.ViewObject.ShapeColor = (0.72, 0.76, 0.80)
            pipe_obj.ViewObject.Transparency = 35
        except Exception:
            pass
    doc.recompute()
    return doc, pipe_obj


def create_demo_wind_tunnel_doc(doc=None):
    """Create a realistic aerodynamic pod/bluff obstacle for Open Wind-Tunnel testing."""
    import FreeCAD
    import Part

    if doc is None:
        doc = FreeCAD.newDocument("OpenFlow_WindTunnelDemo")

    # Streamlined aerodynamic cylinder/capsule along X (40 mm long, 24 mm diameter)
    body = Part.makeCylinder(12.0, 28.0, FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(1, 0, 0))
    nose = Part.makeSphere(12.0, FreeCAD.Vector(0, 0, 0))
    tail = Part.makeCone(12.0, 4.0, 20.0, FreeCAD.Vector(28.0, 0, 0), FreeCAD.Vector(1, 0, 0))
    pod_shape = body.fuse(nose).fuse(tail)

    pod_obj = doc.addObject("Part::Feature", "AeroPod")
    pod_obj.Label = "Aerodynamic Pod"
    pod_obj.Shape = pod_shape
    if FreeCAD.GuiUp:
        try:
            pod_obj.ViewObject.ShapeColor = (0.85, 0.28, 0.22)
        except Exception:
            pass
    doc.recompute()
    return doc, pod_obj
