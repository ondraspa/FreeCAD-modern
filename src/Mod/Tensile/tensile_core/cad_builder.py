# SPDX-License-Identifier: LGPL-2.1-or-later

"""Native FreeCAD parametric document object, smooth NURBS membrane surface & 3D CAD hardware builder."""

from __future__ import annotations

from contextlib import contextmanager
import json
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .form_finding import FormFindingResult
from .materials import get_cable_material, get_membrane_material, get_pole_material
from .mesh_model import TensileMesh


# Re-entrancy guard keyed by (doc_name, study_name) so internal property syncs never recurse
_SYNCING_STUDIES: set[Tuple[str, str]] = set()


@contextmanager
def _study_sync_guard(key: Tuple[str, str]):
    """Reentrant guard around `_SYNCING_STUDIES` so nested syncs never unlock an outer caller."""
    already = key in _SYNCING_STUDIES
    _SYNCING_STUDIES.add(key)
    try:
        yield
    finally:
        if not already:
            _SYNCING_STUDIES.discard(key)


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
    clean = [vecs[0]]
    for v in vecs[1:]:
        if (v - clean[-1]).Length > 1.0:
            clean.append(v)
    if closed and len(clean) >= 3 and (clean[-1] - clean[0]).Length > 1.0:
        clean.append(clean[0])
    if len(clean) < 2:
        return None

    r = max(2.0, float(radius_mm))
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
    """Build the exact faceted OCCT calculation shell of triangular faces from TensileMesh (mm)."""
    import Part

    faces = []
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


def _build_bspline_face(grid_vecs: List[List[Any]], v_periodic: bool = False, degree: int = 2):
    """Build a variation-diminishing C1/C2 analytical B-Spline Face with exact convex-hull bounds.

    Using the equilibrium mesh grid directly as clamped (or V-periodic) B-Spline control poles
    eliminates Runge oscillation near sharp mast pins and diagonal flexible poles while keeping
    smooth continuous surface normals and exact bounding extents in ~0.2 ms.
    """
    import Part

    nu = len(grid_vecs)
    nv = len(grid_vecs[0])
    du = min(degree, nu - 1)
    dv = min(degree, nv - 1)
    ku = [float(i) / (nu - du) for i in range(nu - du + 1)]
    mu = [du + 1] + [1] * (nu - du - 1) + [du + 1]

    bs = Part.BSplineSurface()
    if v_periodic and nv >= dv + 2:
        kv = [float(i) / nv for i in range(nv + 1)]
        mv = [1] * (nv + 1)
        bs.buildFromPolesMultsKnots(grid_vecs, mu, mv, ku, kv, False, True, du, dv)
    else:
        kv = [float(i) / (nv - dv) for i in range(nv - dv + 1)]
        mv = [dv + 1] + [1] * (nv - dv - 1) + [dv + 1]
        bs.buildFromPolesMultsKnots(grid_vecs, mu, mv, ku, kv, False, False, du, dv)
    return bs.toShape()


def build_smooth_membrane_surface(mesh: TensileMesh) -> Tuple[Any, str]:
    """Build a smooth analytical NURBS membrane surface from a TensileMesh.

    Returns ``(shape, description_string)``. Falls back gracefully to the faceted shell
    only if no structured grid topology is available or OCCT surface creation fails.
    """
    import Part

    sg = mesh.params.get("surface_grid") if isinstance(mesh.params, dict) else None
    n_nodes = len(mesh.nodes)

    if isinstance(sg, dict) and sg:
        kind = str(sg.get("kind", ""))
        try:
            if kind == "rect":
                rows = int(sg["rows"])
                cols = int(sg["cols"])
                if rows >= 2 and cols >= 2 and rows * cols <= n_nodes:
                    grid = [[_mm_vec(mesh.nodes[j * cols + i]) for i in range(cols)] for j in range(rows)]
                    face = _build_bspline_face(grid, v_periodic=False)
                    return face, f"Smooth NURBS (1 BSpline Face, {rows}×{cols})"

            elif kind == "double_rect":
                rows = int(sg["rows"])
                cols = int(sg["cols"])
                lower_idx = sg.get("lower_grid")
                if rows >= 2 and cols >= 2 and rows * cols <= n_nodes:
                    upper_grid = [[_mm_vec(mesh.nodes[j * cols + i]) for i in range(cols)] for j in range(rows)]
                    faces = [_build_bspline_face(upper_grid, v_periodic=False)]
                    if isinstance(lower_idx, list) and len(lower_idx) == rows:
                        lower_grid = [
                            [_mm_vec(mesh.nodes[int(lower_idx[j][i])]) for i in range(cols)]
                            for j in range(rows)
                        ]
                        faces.append(_build_bspline_face(lower_grid, v_periodic=False))
                    comp = Part.makeCompound(faces) if len(faces) > 1 else faces[0]
                    return comp, f"Smooth NURBS ({len(faces)} Cushion Foils, {rows}×{cols})"

            elif kind == "polar_annulus":
                rings = int(sg["rings"])
                sectors = int(sg["sectors"])
                if rings >= 2 and sectors >= 4 and rings * sectors <= n_nodes:
                    grid = [
                        [_mm_vec(mesh.nodes[r_i * sectors + s]) for s in range(sectors)]
                        for r_i in range(rings)
                    ]
                    face = _build_bspline_face(grid, v_periodic=True)
                    return face, f"Smooth NURBS (1 Seamless Periodic BSpline Face, {rings}×{sectors})"

            elif kind == "polar_disc":
                rings = int(sg["rings"])
                sectors = int(sg["sectors"])
                c_idx = int(sg.get("center_idx", 0))
                r0_start = int(sg.get("first_ring_idx", 1))
                if rings >= 2 and sectors >= 4 and r0_start + rings * sectors <= n_nodes:
                    c_pt = mesh.nodes[c_idx]
                    # Tiny non-degenerate micro-ring (1.5% toward ring 1) keeps OCCT surface normals
                    # well-defined at the pole while remaining visually seamless at architectural scale.
                    micro_row = [
                        _mm_vec(c_pt + 0.015 * (mesh.nodes[r0_start + s] - c_pt))
                        for s in range(sectors)
                    ]
                    grid = [micro_row] + [
                        [_mm_vec(mesh.nodes[r0_start + r_i * sectors + s]) for s in range(sectors)]
                        for r_i in range(rings)
                    ]
                    main_face = _build_bspline_face(grid, v_periodic=True)
                    try:
                        cap_pts = list(micro_row) + [micro_row[0]]
                        cap_face = Part.Face(Part.makePolygon(cap_pts))
                        return Part.makeCompound([main_face, cap_face]), (
                            f"Smooth NURBS (1 Seamless Polar BSpline Face, {rings}×{sectors})"
                        )
                    except Exception:
                        return main_face, f"Smooth NURBS (1 Seamless Polar BSpline Face, {rings}×{sectors})"
        except Exception:
            pass

    fallback = _build_membrane_shape(mesh)
    return fallback, f"Shaded Triangulated Shell ({len(mesh.triangles)} triangles)"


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
        return (0.12, 0.72, 0.85)  # strong anticlastic saddle (ideal)
    if k_val < -0.01:
        return (0.28, 0.84, 0.65)  # good anticlastic curvature
    if k_val < 0.02:
        return (0.95, 0.84, 0.28)  # near-flat warning
    return (0.92, 0.35, 0.25)  # synclastic / pneumatic dome


def _ensure_study_properties(group) -> None:
    """Attach canonical Tensile persistence & live parametric geometry properties."""
    props = [
        # Persistence & engineering summaries
        ("App::PropertyString", "TensileStudyType", "Tensile", "Preset structure family"),
        ("App::PropertyString", "TensileMeshJson", "Tensile", "Serialized TensileMesh JSON"),
        ("App::PropertyString", "FormfinderSpecJSON", "Tensile", "Serialized Formfinder parametric membrane spec JSON"),
        ("App::PropertyString", "FormFindingSummaryJson", "Tensile", "Form-finding summary JSON"),
        ("App::PropertyString", "FeaSummaryJson", "Tensile", "Structural FEA summary JSON"),
        ("App::PropertyString", "PatternSummaryJson", "Tensile", "Cutting pattern summary JSON"),
        ("App::PropertyString", "MaterialId", "Tensile", "Architectural membrane material ID"),
        ("App::PropertyString", "CableId", "Tensile", "Structural cable material ID"),
        ("App::PropertyString", "PoleId", "Tensile", "Mast/arch/pole material ID"),
        # Live Parametric Geometry (bindable to Expressions / VarSet!)
        ("App::PropertyLength", "SpanX", "Form Geometry", "Primary span X or overall diameter"),
        ("App::PropertyLength", "SpanY", "Form Geometry", "Secondary span Y or canopy length"),
        ("App::PropertyLength", "HighPointZ", "Form Geometry", "High point / peak / arch crown height"),
        ("App::PropertyLength", "LowPointZ", "Form Geometry", "Low corner / eave anchor height"),
        ("App::PropertyFloat", "CableSagPct", "Form Geometry", "Perimeter catenary cable scallop sag (%)"),
        ("App::PropertyInteger", "PointOrBayCount", "Form Geometry", "Number of corners, masts, bays, arches, or hoops"),
        # Live Form-Finding & Mesher controls
        ("App::PropertyFloat", "PrestressWarp", "Form-Finding", "Membrane warp prestress (kN/m)"),
        ("App::PropertyFloat", "PrestressWeft", "Form-Finding", "Membrane weft prestress (kN/m)"),
        ("App::PropertyFloat", "InternalPressurePa", "Form-Finding", "Internal pneumatic pressure (Pa)"),
        ("App::PropertyInteger", "MeshResolution", "Form-Finding", "Underlying form-finding grid density"),
        ("App::PropertyBool", "AutoFormFind", "Form-Finding", "Automatically solve FDM+DR equilibrium on parameter change"),
        ("App::PropertyBool", "PureParametricMode", "Form-Finding", "Keep pure smooth NURBS CAD surface without generating FEA/CFD mesh objects until Mesher is run"),
        ("App::PropertyFloat", "AnalysisMeshTargetSizeMm", "Form-Finding", "Target element size (mm) for on-demand FEA / FEM / CFD mesher"),
        # Display & Calculation Mesh Visibility (Mesh HIDDEN / omitted by default!)
        ("App::PropertyBool", "SmoothNurbsSurface", "Display", "Render smooth analytical NURBS membrane surface"),
        ("App::PropertyBool", "ShowCalculationMesh", "Display", "Show underlying FEA/form-finding calculation triangle mesh"),
        ("App::PropertyBool", "ShowHardware", "Display", "Show 3D masts, arches, cables & anchor plates"),
        ("App::PropertyBool", "ShowCurvatureMap", "Display", "Overlay Gaussian curvature / ponding color map"),
        # Read-only engineering readouts
        ("App::PropertyFloat", "SurfaceAreaM2", "Summary", "Equilibrium membrane surface area (m^2)"),
        ("App::PropertyInteger", "CalculationNodes", "Summary", "Calculation mesh node count"),
        ("App::PropertyInteger", "CalculationTriangles", "Summary", "Calculation mesh triangle count"),
        ("App::PropertyString", "SurfaceRepresentation", "Summary", "Active CAD surface representation"),
        ("App::PropertyString", "AnalysisMeshStatus", "Summary", "On-demand FEA/FEM/CFD analysis mesh status"),
    ]
    defaults = {
        "SpanX": 8000.0,
        "SpanY": 8000.0,
        "HighPointZ": 4200.0,
        "LowPointZ": 2000.0,
        "CableSagPct": 8.0,
        "PointOrBayCount": 4,
        "PrestressWarp": 3.0,
        "PrestressWeft": 3.0,
        "InternalPressurePa": 0.0,
        "MeshResolution": 14,
        "AutoFormFind": True,
        "PureParametricMode": False,
        "AnalysisMeshTargetSizeMm": 450.0,
        "SmoothNurbsSurface": True,
        "ShowCalculationMesh": False,
        "ShowHardware": True,
        "ShowCurvatureMap": False,
        "AnalysisMeshStatus": "Not Meshed (Pure Parametric NURBS)",
    }
    for ptype, pname, pgroup, pdoc in props:
        if not hasattr(group, pname):
            group.addProperty(ptype, pname, pgroup, pdoc)
            if pname in defaults:
                setattr(group, pname, defaults[pname])


def _sync_parametric_props_from_mesh(study, mesh: TensileMesh, surf_desc: str, ff_result: Optional[FormFindingResult]) -> None:
    """Synchronize the study's parametric Data properties from a solved TensileMesh without re-triggering execute()."""
    key = (study.Document.Name, study.Name)
    with _study_sync_guard(key):
        p = mesh.params if isinstance(mesh.params, dict) else {}
        ptype = mesh.preset_type

        if ptype == "hypar":
            sx = float(p.get("span_x_m", 8.0))
            sy = float(p.get("span_y_m", 8.0))
            hz = float(p.get("high_z_m", 4.2))
            lz = float(p.get("low_z_m", 2.0))
            cnt = 4
            res = int(p.get("nx", 14))
        elif ptype == "star_sail":
            r = float(p.get("radius_m", 5.5))
            sx = 2.0 * r
            sy = 2.0 * r
            hz = float(p.get("high_z_m", 3.8))
            lz = float(p.get("low_z_m", 2.1))
            cnt = int(p.get("n_points", 6))
            res = int(p.get("rings", 8))
        elif ptype == "conic":
            r = float(p.get("radius_m", 6.5))
            sx = 2.0 * r
            sy = 2.0 * r
            hz = float(p.get("peak_z_m", 6.2))
            lz = float(p.get("eave_z_m", 2.6))
            cnt = int(p.get("n_perimeter_masts", 8))
            res = int(p.get("ring_segs", 8))
        elif ptype == "ridge_valley":
            bays = int(p.get("n_bays", 3))
            sx = float(p.get("bay_width_m", 4.0)) * bays
            sy = float(p.get("span_y_m", 10.0))
            hz = float(p.get("ridge_z_m", 4.8))
            lz = float(p.get("eave_z_m", 2.6))
            cnt = bays
            res = int(p.get("ny", 14))
        elif ptype == "arch_vault":
            sx = float(p.get("span_x_m", 10.0))
            sy = float(p.get("length_y_m", 14.0))
            hz = float(p.get("arch_height_m", 4.6))
            lz = float(p.get("eave_z_m", 1.2))
            cnt = int(p.get("n_arches", 3))
            res = int(p.get("nx", 14))
        elif ptype == "pneumatic_cushion":
            sx = float(p.get("span_x_m", 8.0))
            sy = float(p.get("span_y_m", 5.0))
            hz = float(p.get("rise_m", 1.1))
            lz = 0.0
            cnt = 2 if p.get("double_layer", True) else 1
            res = int(p.get("nx", 14))
        elif ptype == "bending_active_tent":
            sx = float(p.get("span_x_m", 3.2))
            sy = float(p.get("span_y_m", 3.2))
            hz = float(p.get("arch_height_m", 1.55))
            lz = 0.0
            cnt = int(p.get("n_hoops", 3))
            res = int(p.get("nx", 12))
        elif ptype.startswith("stretch_"):
            sc = p.get("stretch_config", {})
            sx = float(sc.get("width_m", 15.0))
            sy = float(sc.get("length_m", 10.5))
            poles_d = sc.get("poles", [])
            hz = max((float(pd.get("height_m", 4.2)) for pd in poles_d), default=4.2)
            lz = float(sc.get("eave_height_m", 2.4))
            cnt = len(poles_d)
            res = 24
        else:
            bb_min = np.min(mesh.nodes, axis=0)
            bb_max = np.max(mesh.nodes, axis=0)
            sx = float(bb_max[0] - bb_min[0])
            sy = float(bb_max[1] - bb_min[1])
            hz = float(bb_max[2])
            lz = float(bb_min[2])
            cnt = int(p.get("n_corners", len(mesh.fixed_nodes)))
            res = int(p.get("rings", 7))

        study.TensileStudyType = ptype
        study.TensileMeshJson = mesh.to_json()
        study.MaterialId = mesh.material_id
        study.CableId = mesh.cable_id
        study.PoleId = mesh.pole_id
        study.SpanX = max(500.0, sx * 1000.0)
        study.SpanY = max(500.0, sy * 1000.0)
        study.HighPointZ = max(100.0, hz * 1000.0)
        study.LowPointZ = max(0.0, lz * 1000.0)
        study.CableSagPct = float(p.get("cable_sag_pct", 8.0))
        study.PointOrBayCount = max(1, cnt)
        study.PrestressWarp = float(mesh.prestress_warp_kn_m)
        study.PrestressWeft = float(mesh.prestress_weft_kn_m)
        study.InternalPressurePa = float(mesh.internal_pressure_pa)
        study.MeshResolution = max(4, min(40, res))
        study.SurfaceAreaM2 = float(ff_result.surface_area_m2 if ff_result else mesh.total_area_m2())
        study.CalculationNodes = int(len(mesh.nodes))
        study.CalculationTriangles = int(len(mesh.triangles))
        study.SurfaceRepresentation = surf_desc
        if ff_result is not None:
            study.FormFindingSummaryJson = json.dumps(ff_result.summary_dict())


def _regenerate_mesh_from_study_properties(study) -> Optional[TensileMesh]:
    """Rebuild a fresh TensileMesh from the study's live parametric Data properties."""
    from .presets import generate_from_custom_boundary, generate_preset

    ptype = str(getattr(study, "TensileStudyType", "hypar") or "hypar")
    old_mesh = load_mesh_from_study(study)
    old_params = old_mesh.params if (old_mesh is not None and isinstance(old_mesh.params, dict)) else {}

    sx_m = max(0.5, float(study.SpanX.Value) / 1000.0)
    sy_m = max(0.5, float(study.SpanY.Value) / 1000.0)
    hz_m = max(0.2, float(study.HighPointZ.Value) / 1000.0)
    lz_m = max(0.0, float(study.LowPointZ.Value) / 1000.0)
    sag = max(2.0, min(22.0, float(study.CableSagPct)))
    cnt = max(2, min(16, int(study.PointOrBayCount)))
    res = max(6, min(32, int(study.MeshResolution)))
    ps_w = max(0.01, float(study.PrestressWarp))
    ps_f = max(0.01, float(study.PrestressWeft))
    p_int = max(0.0, float(study.InternalPressurePa))
    mat_id = str(getattr(study, "MaterialId", "pvc_type3_1002") or "pvc_type3_1002")
    cab_id = str(getattr(study, "CableId", "cable_ss_12") or "cable_ss_12")
    pol_id = str(getattr(study, "PoleId", "steel_chs_139") or "steel_chs_139")

    if ptype == "hypar":
        mesh = generate_preset(
            "hypar",
            span_x_m=sx_m,
            span_y_m=sy_m,
            high_z_m=hz_m,
            low_z_m=lz_m,
            cable_sag_pct=sag,
            nx=res,
            ny=res,
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "star_sail":
        mesh = generate_preset(
            "star_sail",
            n_points=max(3, min(12, cnt)),
            radius_m=0.5 * sx_m,
            high_z_m=hz_m,
            low_z_m=lz_m,
            cable_sag_pct=sag,
            rings=max(4, min(14, res)),
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "conic":
        mesh = generate_preset(
            "conic",
            radius_m=0.5 * sx_m,
            peak_z_m=hz_m,
            eave_z_m=lz_m,
            bale_ring_radius_m=float(old_params.get("bale_ring_radius_m", 0.55)),
            n_perimeter_masts=max(4, min(16, cnt)),
            cable_sag_pct=sag,
            ring_segs=max(4, min(16, res)),
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "ridge_valley":
        bays = max(1, min(6, cnt))
        mesh = generate_preset(
            "ridge_valley",
            n_bays=bays,
            bay_width_m=sx_m / float(bays),
            span_y_m=sy_m,
            ridge_z_m=hz_m,
            valley_z_m=max(lz_m + 0.3, 0.5 * (hz_m + lz_m)),
            eave_z_m=lz_m,
            cable_sag_pct=sag,
            ny=res,
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "arch_vault":
        mesh = generate_preset(
            "arch_vault",
            span_x_m=sx_m,
            length_y_m=sy_m,
            arch_height_m=hz_m,
            eave_z_m=lz_m,
            n_arches=max(2, min(8, cnt)),
            cable_sag_pct=sag,
            nx=res,
            ny=max(8, res + 2),
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "pneumatic_cushion":
        mesh = generate_preset(
            "pneumatic_cushion",
            span_x_m=sx_m,
            span_y_m=sy_m,
            rise_m=hz_m,
            internal_pressure_pa=p_int if p_int > 1.0 else 350.0,
            double_layer=bool(old_params.get("double_layer", True)),
            nx=res,
            ny=max(6, int(round(res * sy_m / max(sx_m, 0.5)))),
            material_id=mat_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "bending_active_tent":
        mesh = generate_preset(
            "bending_active_tent",
            style=str(old_params.get("style", "dome")),
            span_x_m=sx_m,
            span_y_m=sy_m,
            arch_height_m=hz_m,
            n_hoops=max(2, min(5, cnt)),
            nx=res,
            ny=res,
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "custom_boundary" and old_params.get("corner_points_m"):
        mesh = generate_from_custom_boundary(
            old_params["corner_points_m"],
            edge_roles=old_params.get("edge_roles"),
            cable_sag_pct=sag,
            rings=max(4, min(14, res)),
            material_id=mat_id,
            cable_id=cab_id,
            pole_id=pol_id,
            prestress_kn_m=ps_w,
        )
    elif ptype == "formfinder_membrane" and hasattr(study, "FormfinderSpecJSON") and study.FormfinderSpecJSON:
        from .formfinder_studio import (
            FormfinderSpec,
            scale_formfinder_spec_to_bounds,
            solve_formfinder_membrane,
        )

        spec = FormfinderSpec.from_dict(json.loads(study.FormfinderSpecJSON))
        scale_formfinder_spec_to_bounds(spec, sx_m, sy_m, hz_m, lz_m, default_sag_pct=sag)
        spec.prestress_warp_kn_m = ps_w
        spec.prestress_weft_kn_m = ps_f
        spec.internal_pressure_pa = p_int
        spec.material_id = mat_id
        spec.cable_id = cab_id
        spec.pole_id = pol_id
        spec.grid_density = max(6, min(22, res))
        ff_res = solve_formfinder_membrane(spec, live_preview=False)
        study.FormfinderSpecJSON = json.dumps(spec.to_dict())
        return ff_res.mesh
    elif ptype.startswith("stretch_") and hasattr(study, "StretchConfigJSON") and study.StretchConfigJSON:
        from .stretch_tent import StretchTentConfig, solve_stretch_form_finding

        cfg = StretchTentConfig.from_dict(json.loads(study.StretchConfigJSON))
        # Scale pole layout smoothly if user edits SpanX / SpanY / HighPointZ / LowPointZ
        old_w = max(1.0, cfg.width_m)
        old_l = max(1.0, cfg.length_m)
        old_max_h = max((p.height_m for p in cfg.poles), default=4.2)
        scale_x = sx_m / old_w
        scale_y = sy_m / old_l
        scale_h = hz_m / max(0.5, old_max_h)
        cfg.width_m = sx_m
        cfg.length_m = sy_m
        cfg.eave_height_m = lz_m
        for p in cfg.poles:
            p.x_m *= scale_x
            p.y_m *= scale_y
            p.height_m = max(lz_m + 0.35, p.height_m * scale_h)
        sres = solve_stretch_form_finding(cfg)
        study.StretchConfigJSON = json.dumps(cfg.to_dict())
        return sres.mesh
    else:
        return old_mesh

    mesh.prestress_warp_kn_m = ps_w
    mesh.prestress_weft_kn_m = ps_f
    return mesh


def apply_membrane_display_state(
    study,
    mesh: Optional[TensileMesh] = None,
    ff_result: Optional[FormFindingResult] = None,
) -> None:
    """Apply clean architectural display visibility: smooth NURBS visible, calculation mesh hidden unless toggled."""
    import FreeCAD

    if not FreeCAD.GuiUp or study is None or study.Document is None:
        return

    doc = study.Document
    prefix = study.Name
    surf_obj = doc.getObject(f"{prefix}_MembraneSurface")
    shell_obj = doc.getObject(f"{prefix}_MembraneShell")
    mesh_obj = doc.getObject(f"{prefix}_MembraneMesh")

    smooth = bool(getattr(study, "SmoothNurbsSurface", True))
    show_calc_mesh = bool(getattr(study, "ShowCalculationMesh", False))
    show_curv = bool(getattr(study, "ShowCurvatureMap", False))
    show_hw = bool(getattr(study, "ShowHardware", True))

    if mesh is None:
        mesh = load_mesh_from_study(study)

    # Lazily materialize calculation shell ONLY if user explicitly requests mesh/curvature/faceted view on a pure-parametric study
    if (show_curv or show_calc_mesh or not smooth) and shell_obj is None and mesh is not None:
        try:
            shell_obj = doc.addObject("Part::Feature", f"{prefix}_MembraneShell")
            shell_obj.Label = "Calculation Mesh (FEA / Form-Finding)"
            shell_obj.Shape = _build_membrane_shape(mesh)
            if shell_obj not in study.Group:
                study.addObject(shell_obj)
            shell_obj.purgeTouched()
        except Exception:
            shell_obj = None

    mat_rgb = (0.94, 0.95, 0.96)
    transp = 12
    ptype = str(getattr(study, "TensileStudyType", "") or "")
    if ptype.startswith("stretch_") and hasattr(study, "StretchConfigJSON") and study.StretchConfigJSON:
        try:
            from .stretch_tent import STRETCH_FABRIC_COLORS

            sc_d = json.loads(study.StretchConfigJSON)
            fc = str(sc_d.get("fabric_color", "chino_sand"))
            _, mat_rgb = STRETCH_FABRIC_COLORS.get(fc, STRETCH_FABRIC_COLORS["chino_sand"])
            transp = 12 if fc == "white_translucent" else 0
        except Exception:
            pass
    elif mesh is not None:
        try:
            mat = get_membrane_material(mesh.material_id)
            mat_rgb = mat.color_rgb
            transp = int(min(65, max(0, mat.translucency_pct)))
        except Exception:
            pass

    try:
        if show_curv and shell_obj is not None and shell_obj.ViewObject is not None:
            if surf_obj is not None and surf_obj.ViewObject is not None:
                surf_obj.ViewObject.Visibility = False
            shell_obj.ViewObject.Visibility = True
            shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_calc_mesh else "Shaded"
            shell_obj.ViewObject.LineColor = (0.20, 0.25, 0.30)
            shell_obj.ViewObject.LineWidth = 1.0
            k_arr = None
            if ff_result is not None and mesh is not None and len(ff_result.gaussian_curvature) == len(mesh.nodes):
                k_arr = ff_result.gaussian_curvature
            elif mesh is not None and len(mesh.triangles) > 0:
                try:
                    from .form_finding import _compute_curvatures_and_ponding

                    k_arr, _, _, _ = _compute_curvatures_and_ponding(mesh)
                except Exception:
                    k_arr = None
            if k_arr is not None and mesh is not None:
                face_colors = []
                for tri in mesh.triangles:
                    k_tri = float(np.mean(k_arr[tri]))
                    r, g, b = _color_from_curvature(k_tri)
                    face_colors.append((r, g, b, 1.0))
                if len(face_colors) == len(shell_obj.Shape.Faces):
                    shell_obj.ViewObject.DiffuseColor = face_colors
                    shell_obj.ViewObject.Transparency = 0
        else:
            if smooth and not show_calc_mesh and surf_obj is not None and surf_obj.ViewObject is not None:
                surf_obj.ViewObject.Visibility = True
                surf_obj.ViewObject.DisplayMode = "Shaded"
                surf_obj.ViewObject.ShapeColor = mat_rgb
                surf_obj.ViewObject.Transparency = transp
                if shell_obj is not None and shell_obj.ViewObject is not None:
                    shell_obj.ViewObject.Visibility = False
            elif shell_obj is not None and shell_obj.ViewObject is not None:
                if surf_obj is not None and surf_obj.ViewObject is not None:
                    surf_obj.ViewObject.Visibility = False
                shell_obj.ViewObject.Visibility = True
                shell_obj.ViewObject.DisplayMode = "Flat Lines" if show_calc_mesh else "Shaded"
                shell_obj.ViewObject.ShapeColor = mat_rgb
                shell_obj.ViewObject.LineColor = (0.16, 0.42, 0.65)
                shell_obj.ViewObject.LineWidth = 1.0
                shell_obj.ViewObject.Transparency = transp

        if mesh_obj is not None and mesh_obj.ViewObject is not None:
            mesh_obj.ViewObject.Visibility = False

        for hw_suffix in ("MastsAndPoles", "Cables", "Anchors"):
            hw = doc.getObject(f"{prefix}_{hw_suffix}")
            if hw is not None and hw.ViewObject is not None:
                hw.ViewObject.Visibility = show_hw
    except Exception:
        pass


def set_calculation_mesh_visibility(study, visible: bool) -> None:
    """Toggle the underlying FEA/form-finding calculation triangle mesh visibility in one call."""
    if study is None:
        return
    if hasattr(study, "ShowCalculationMesh"):
        key = (study.Document.Name, study.Name)
        with _study_sync_guard(key):
            study.ShowCalculationMesh = bool(visible)
    apply_membrane_display_state(study)


def set_smooth_surface_mode(study, smooth: bool) -> None:
    """Switch between analytical smooth NURBS membrane surface and faceted shell."""
    if study is None:
        return
    if hasattr(study, "SmoothNurbsSurface"):
        key = (study.Document.Name, study.Name)
        with _study_sync_guard(key):
            study.SmoothNurbsSurface = bool(smooth)
    apply_membrane_display_state(study)


class ParametricTensileStudyProxy:
    """Live parametric FreeCAD DocumentObjectGroupPython proxy for Tensile membrane studies."""

    _GEOM_PROPS = frozenset(
        {
            "SpanX",
            "SpanY",
            "HighPointZ",
            "LowPointZ",
            "CableSagPct",
            "PointOrBayCount",
            "PrestressWarp",
            "PrestressWeft",
            "InternalPressurePa",
            "MeshResolution",
            "AutoFormFind",
            "MaterialId",
            "CableId",
            "PoleId",
        }
    )
    _DISPLAY_PROPS = frozenset(
        {
            "SmoothNurbsSurface",
            "ShowCalculationMesh",
            "ShowHardware",
            "ShowCurvatureMap",
        }
    )

    def execute(self, obj) -> None:
        if obj is None or obj.Document is None:
            return
        key = (obj.Document.Name, obj.Name)
        if key in _SYNCING_STUDIES:
            return
        if not getattr(obj, "TensileStudyType", ""):
            return

        ptype = str(obj.TensileStudyType)
        if ptype.startswith("stretch_") and hasattr(obj, "StretchConfigJSON") and obj.StretchConfigJSON:
            from .stretch_tent import (
                StretchTentConfig,
                build_stretch_tent_scene,
                reset_stretch_rigging_overrides,
                solve_stretch_form_finding,
            )

            cfg = StretchTentConfig.from_dict(json.loads(obj.StretchConfigJSON))
            sx_m = max(4.5, float(obj.SpanX.Value) / 1000.0)
            sy_m = max(4.5, float(obj.SpanY.Value) / 1000.0)
            hz_m = max(1.5, float(obj.HighPointZ.Value) / 1000.0)
            lz_m = max(0.5, float(obj.LowPointZ.Value) / 1000.0)
            old_w = max(1.0, cfg.width_m)
            old_l = max(1.0, cfg.length_m)
            old_max_h = max((p.height_m for p in cfg.poles), default=4.2)
            footprint_changed = (abs(sx_m - old_w) > 0.05) or (abs(sy_m - old_l) > 0.05)
            height_changed = (abs(hz_m - old_max_h) > 0.02) or (abs(lz_m - cfg.eave_height_m) > 0.02)
            if footprint_changed or height_changed:
                scale_x = sx_m / old_w
                scale_y = sy_m / old_l
                scale_h = hz_m / max(0.5, old_max_h)
                cfg.width_m = sx_m
                cfg.length_m = sy_m
                cfg.eave_height_m = lz_m
                for p in cfg.poles:
                    p.x_m = round(p.x_m * scale_x, 3)
                    p.y_m = round(p.y_m * scale_y, 3)
                    p.height_m = round(max(lz_m + 0.35, p.height_m * scale_h), 3)
                if footprint_changed:
                    reset_stretch_rigging_overrides(cfg)
            sres = solve_stretch_form_finding(cfg)
            with _study_sync_guard(key):
                build_stretch_tent_scene(
                    obj.Document,
                    cfg,
                    stretch_res=sres,
                    study_name=obj.Name,
                    show_calculation_mesh=bool(getattr(obj, "ShowCalculationMesh", False)),
                    pure_parametric=bool(getattr(obj, "PureParametricMode", True)),
                    recompute_doc=False,
                )
            return

        if ptype == "formfinder_membrane" and hasattr(obj, "FormfinderSpecJSON") and obj.FormfinderSpecJSON:
            from .formfinder_studio import (
                FormfinderSpec,
                build_formfinder_scene,
                scale_formfinder_spec_to_bounds,
                solve_formfinder_membrane,
            )

            spec = FormfinderSpec.from_dict(json.loads(obj.FormfinderSpecJSON))
            sx_m = max(1.0, float(obj.SpanX.Value) / 1000.0)
            sy_m = max(1.0, float(obj.SpanY.Value) / 1000.0)
            hz_m = max(0.5, float(obj.HighPointZ.Value) / 1000.0)
            lz_m = max(0.0, float(obj.LowPointZ.Value) / 1000.0)
            sag = max(2.0, min(22.0, float(obj.CableSagPct)))
            scale_formfinder_spec_to_bounds(spec, sx_m, sy_m, hz_m, lz_m, default_sag_pct=sag)
            spec.prestress_warp_kn_m = max(0.05, float(obj.PrestressWarp))
            spec.prestress_weft_kn_m = max(0.05, float(obj.PrestressWeft))
            spec.internal_pressure_pa = max(0.0, float(obj.InternalPressurePa))
            spec.grid_density = max(6, min(22, int(obj.MeshResolution)))
            ff_sres = solve_formfinder_membrane(spec, live_preview=False)
            with _study_sync_guard(key):
                build_formfinder_scene(
                    obj.Document,
                    spec,
                    solve_res=ff_sres,
                    study_name=obj.Name,
                    pure_parametric=bool(getattr(obj, "PureParametricMode", True)),
                    recompute_doc=False,
                )
            return

        if ptype.startswith("geodesic_dome_") and hasattr(obj, "GeodesicDomeConfigJSON") and obj.GeodesicDomeConfigJSON:
            from .geodesic_dome import (
                GeodesicDomeConfig,
                build_geodesic_dome_scene,
                solve_geodesic_dome,
            )

            g_cfg = GeodesicDomeConfig.from_dict(json.loads(obj.GeodesicDomeConfigJSON))
            sx_m = max(2.5, float(obj.SpanX.Value) / 1000.0)
            lz_m = max(0.0, float(obj.LowPointZ.Value) / 1000.0)
            freq_v = max(1, min(6, int(obj.PointOrBayCount)))
            if abs(sx_m - g_cfg.diameter_m) > 0.05:
                g_cfg.diameter_m = round(sx_m, 3)
            if abs(lz_m - g_cfg.stem_wall_height_m) > 0.02:
                g_cfg.stem_wall_height_m = round(lz_m, 3)
            if freq_v != g_cfg.frequency:
                g_cfg.frequency = freq_v
            gres = solve_geodesic_dome(g_cfg)
            with _study_sync_guard(key):
                build_geodesic_dome_scene(
                    obj.Document,
                    g_cfg,
                    dome_res=gres,
                    study_name=obj.Name,
                    recompute_doc=False,
                )
            return

        mesh = _regenerate_mesh_from_study_properties(obj)
        if mesh is None:
            return

        ff_result: Optional[FormFindingResult] = None
        if getattr(obj, "AutoFormFind", True):
            from .form_finding import solve_form_finding

            ff_result = solve_form_finding(mesh)
            mesh = ff_result.mesh

        _rebuild_study_children(
            obj.Document,
            obj,
            mesh,
            ff_result=ff_result,
            build_cad_hardware=not ptype.startswith("k3_"),
            show_curvature_colors=bool(getattr(obj, "ShowCurvatureMap", False)),
            pure_parametric=bool(getattr(obj, "PureParametricMode", False)),
        )

    def onChanged(self, obj, prop: str) -> None:
        if obj is None or obj.Document is None:
            return
        key = (obj.Document.Name, obj.Name)
        if key in _SYNCING_STUDIES:
            return
        if prop in self._DISPLAY_PROPS:
            apply_membrane_display_state(obj)
        elif prop in self._GEOM_PROPS:
            obj.touch()

    def dumps(self):
        return None

    def loads(self, state):
        return None


class ParametricTensileStudyViewProvider:
    """Lightweight ViewProvider proxy for DocumentObjectGroupPython Tensile studies."""

    def attach(self, vobj) -> None:
        self.Object = vobj.Object

    def getIcon(self) -> str:
        import os

        return os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "Resources", "icons", "Tensile_Workbench.svg"
        )

    def dumps(self):
        return None

    def loads(self, state):
        return None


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


def _rebuild_study_children(
    doc,
    study,
    mesh: TensileMesh,
    ff_result: Optional[FormFindingResult] = None,
    build_cad_hardware: bool = True,
    show_curvature_colors: bool = False,
    pure_parametric: bool = False,
) -> None:
    """Populate smooth NURBS membrane surface, optional calculation mesh, and 3D hardware inside `study`.

    When ``pure_parametric=True`` and neither curvature overlay nor calculation-mesh display is
    active, ONLY the smooth analytical NURBS CAD surface (`MembraneSurface`) and 3D structural
    hardware are built — zero calculation mesh objects clutter the document until the Mesher runs!
    """
    import FreeCAD
    import Part

    prefix = study.Name

    def _attach(obj) -> None:
        if obj is not None and obj not in study.Group:
            study.addObject(obj)

    # 1. Smooth Analytical NURBS Membrane Surface (clean shaded canopy, VISIBLE by default)
    smooth_shape, surf_desc = build_smooth_membrane_surface(mesh)
    mem_surf_obj = doc.getObject(f"{prefix}_MembraneSurface")
    if mem_surf_obj is None:
        mem_surf_obj = doc.addObject("Part::Feature", f"{prefix}_MembraneSurface")
    mem_surf_obj.Label = "Membrane Surface (Smooth NURBS)"
    mem_surf_obj.Shape = smooth_shape
    _attach(mem_surf_obj)

    need_calc_mesh = (
        (not pure_parametric)
        or bool(show_curvature_colors)
        or bool(getattr(study, "ShowCalculationMesh", False))
        or (not bool(getattr(study, "SmoothNurbsSurface", True)))
    )

    if need_calc_mesh:
        # 2. Exact Faceted Calculation Mesh Shell (for FEA/CFD/Curvature/Patterning; HIDDEN by default!)
        mem_brep_obj = doc.getObject(f"{prefix}_MembraneShell")
        if mem_brep_obj is None:
            mem_brep_obj = doc.addObject("Part::Feature", f"{prefix}_MembraneShell")
        mem_brep_obj.Label = "Calculation Mesh (FEA / Form-Finding)"
        mem_brep_obj.Shape = _build_membrane_shape(mesh)
        _attach(mem_brep_obj)

        # 3. Optional Fast Tessellated Export Mesh (hidden by default)
        mem_mesh_obj = _build_mesh_object(doc, f"{prefix}_MembraneMesh", mesh)
        if mem_mesh_obj is not None:
            mem_mesh_obj.Label = "Export Mesh (STL / OBJ)"
            _attach(mem_mesh_obj)

    # Sync all live parametric Data properties & engineering summary readouts
    _sync_parametric_props_from_mesh(study, mesh, surf_desc, ff_result)

    key = (doc.Name, study.Name)
    with _study_sync_guard(key):
        if hasattr(study, "PureParametricMode"):
            study.PureParametricMode = bool(pure_parametric)
        if hasattr(study, "AnalysisMeshStatus"):
            has_am = (
                doc.getObject(f"{prefix}_AnalysisMesh") is not None
                or doc.getObject(f"{prefix}_ModernFemStudy") is not None
                or doc.getObject(f"{prefix}_CfdWindTunnelFluid") is not None
                or doc.getObject(f"{prefix}_CfdInteriorFluid") is not None
            )
            if pure_parametric:
                study.AnalysisMeshStatus = (
                    "Out of Date — Re-Mesh Needed"
                    if has_am
                    else "Not Meshed (Pure Parametric NURBS)"
                )
        if show_curvature_colors:
            study.ShowCurvatureMap = True

    # 4. Structural Hardware CAD (Masts, Arches, Bale Rings, Flexible Poles, Cables, Anchor Baseplates)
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

    # Mark populated child Part/Mesh features clean so FreeCAD never logs 'still touched after recompute'
    for suffix in ("MembraneSurface", "MembraneShell", "MembraneMesh", "MastsAndPoles", "Cables", "Anchors"):
        child = doc.getObject(f"{prefix}_{suffix}")
        if child is not None:
            try:
                child.purgeTouched()
            except Exception:
                pass

    # Apply crisp architectural styling in GUI mode
    if FreeCAD.GuiUp:
        try:
            apply_membrane_display_state(study, mesh=mesh, ff_result=ff_result)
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


def create_or_update_tensile_study(
    doc,
    mesh: TensileMesh,
    ff_result: Optional[FormFindingResult] = None,
    study_name: str = "TensileStudy",
    build_cad_hardware: bool = True,
    show_curvature_colors: bool = False,
    show_calculation_mesh: Optional[bool] = None,
    pure_parametric: Optional[bool] = None,
    recompute_doc: bool = True,
):
    """Create or update a live parametric FreeCAD TensileStudy group.

    Supports both pure CAD-first parametric mode (`pure_parametric=True`, creating ONLY
    the smooth analytical NURBS surface + 3D hardware until the dedicated Mesher runs)
    and legacy eager calculation-mesh mode when `pure_parametric=False`.
    """
    import FreeCAD

    study = doc.getObject(study_name)
    if study is None:
        study = doc.addObject("App::DocumentObjectGroupPython", study_name)
        study.Proxy = ParametricTensileStudyProxy()
        if FreeCAD.GuiUp and study.ViewObject is not None:
            study.ViewObject.Proxy = ParametricTensileStudyViewProvider()
    elif getattr(study, "Proxy", None) is None and study.TypeId == "App::DocumentObjectGroupPython":
        study.Proxy = ParametricTensileStudyProxy()

    study.Label = f"Tensile — {mesh.preset_type.replace('_', ' ').title()}"
    _ensure_study_properties(study)

    is_pure = (
        bool(pure_parametric)
        if pure_parametric is not None
        else bool(getattr(study, "PureParametricMode", False))
    )

    key = (doc.Name, study.Name)
    with _study_sync_guard(key):
        if show_calculation_mesh is not None:
            study.ShowCalculationMesh = bool(show_calculation_mesh)
        study.ShowCurvatureMap = bool(show_curvature_colors)
        study.PureParametricMode = is_pure
        _rebuild_study_children(
            doc,
            study,
            mesh,
            ff_result=ff_result,
            build_cad_hardware=build_cad_hardware,
            show_curvature_colors=show_curvature_colors,
            pure_parametric=is_pure,
        )

    # Recompute non-reentrantly so FreeCAD marks the group up-to-date cleanly
    if recompute_doc:
        with _study_sync_guard(key):
            doc.recompute()
    return study
