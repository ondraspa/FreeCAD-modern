# SPDX-License-Identifier: LGPL-2.1-or-later

"""On-demand analysis mesher bridging pure parametric NURBS membranes & stretch tents
to Tensile Nonlinear FEA, FreeCAD Modern FEM, Open Wind-Tunnel CFD, and Closed Enclosure CFD.

Design principle:
  - During form-finding and sculpting, both architectural membranes (Formfinder Studio)
    and Freeform stretch tents live as pure smooth analytical NURBS CAD surfaces
    (`Part::BSplineSurface`) with zero mesh clutter in the document tree.
  - When ready for engineering simulation, this module meshes the exact smooth NURBS
    surface on demand at the requested element size and wires the result cleanly into:
      1. `tensile_fea`: Refined shell/cable/mast mesh for CalculiX *NLGEOM membrane FEA.
      2. `modern_fem`: Native FreeCAD `Fem::FemAnalysis` + `Fem::FemMeshObject` + material
         + shell thickness + boundary constraints + pressure load + CalculiX solver.
      3. `cfd_open`: Watertight thickened canopy solid + `femcfd` Open Wind-Tunnel Fluid Domain.
      4. `cfd_closed`: Watertight interior air cavity bounded by the NURBS canopy + walls + floor
         with `femcfd` Closed CFD boundary patch metadata (`inlet`, `outlet`, `walls`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .cad_builder import _build_membrane_shape, _study_sync_guard, load_mesh_from_study
from .materials import get_membrane_material
from .mesh_model import TensileMesh


# ---------------------------------------------------------------------------
# 1. Mesher Configuration & Quality Report
# ---------------------------------------------------------------------------

MESHER_TARGET_MODES: Dict[str, str] = {
    "tensile_fea": "Tensile Nonlinear FEA (CalculiX *NLGEOM Membrane + Cables)",
    "modern_fem": "FreeCAD Modern FEM Study (FemAnalysis + FemMesh + CalculiX)",
    "cfd_open": "Fluid CFD — Open Wind Tunnel (External Airflow around Canopy)",
    "cfd_closed": "Fluid CFD — Closed Interior Enclosure (Indoor Airflow / HVAC)",
}


@dataclass
class TensileMeshConfig:
    """User-configurable parameters for on-demand meshing of parametric canopies."""

    target_mode: str = "tensile_fea"  # "tensile_fea", "modern_fem", "cfd_open", "cfd_closed"
    target_edge_mm: float = 450.0  # target surface triangle edge size (150..1500 mm)
    curvature_refinement: bool = True
    second_order: bool = False  # 2nd-order Tri6 shell elements for Modern FEM
    canopy_thickness_mm: float = 60.0  # baffle solid thickness for CFD wind-tunnel boolean cut
    wind_direction_deg: float = 0.0  # 0° = +X, 90° = +Y
    wind_speed_m_s: float = 26.0
    design_pressure_pa: float = -650.0  # default wind uplift for Modern FEM study
    include_ground_wall: bool = True
    show_mesh_overlay: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_mode": str(self.target_mode),
            "target_edge_mm": round(float(self.target_edge_mm), 1),
            "curvature_refinement": bool(self.curvature_refinement),
            "second_order": bool(self.second_order),
            "canopy_thickness_mm": round(float(self.canopy_thickness_mm), 1),
            "wind_direction_deg": round(float(self.wind_direction_deg), 1),
            "wind_speed_m_s": round(float(self.wind_speed_m_s), 1),
            "design_pressure_pa": round(float(self.design_pressure_pa), 1),
            "include_ground_wall": bool(self.include_ground_wall),
            "show_mesh_overlay": bool(self.show_mesh_overlay),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "TensileMeshConfig":
        return cls(
            target_mode=str(d.get("target_mode", "tensile_fea")),
            target_edge_mm=float(d.get("target_edge_mm", 450.0)),
            curvature_refinement=bool(d.get("curvature_refinement", True)),
            second_order=bool(d.get("second_order", False)),
            canopy_thickness_mm=float(d.get("canopy_thickness_mm", 60.0)),
            wind_direction_deg=float(d.get("wind_direction_deg", 0.0)),
            wind_speed_m_s=float(d.get("wind_speed_m_s", 26.0)),
            design_pressure_pa=float(d.get("design_pressure_pa", -650.0)),
            include_ground_wall=bool(d.get("include_ground_wall", True)),
            show_mesh_overlay=bool(d.get("show_mesh_overlay", True)),
        )


@dataclass
class TensileMeshReport:
    """Comprehensive mesh quality and simulation-handoff report."""

    target_mode: str
    node_count: int
    triangle_count: int
    min_edge_mm: float
    mean_edge_mm: float
    max_edge_mm: float
    min_angle_deg: float
    max_aspect_ratio: float
    surface_area_m2: float
    watertight: bool = False
    created_objects: List[str] = field(default_factory=list)
    fem_analysis_name: str = ""
    fem_mesh_name: str = ""
    cfd_fluid_name: str = ""
    cfd_patches: Dict[str, int] = field(default_factory=dict)
    summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target_mode": self.target_mode,
            "node_count": int(self.node_count),
            "triangle_count": int(self.triangle_count),
            "min_edge_mm": round(float(self.min_edge_mm), 1),
            "mean_edge_mm": round(float(self.mean_edge_mm), 1),
            "max_edge_mm": round(float(self.max_edge_mm), 1),
            "min_angle_deg": round(float(self.min_angle_deg), 1),
            "max_aspect_ratio": round(float(self.max_aspect_ratio), 2),
            "surface_area_m2": round(float(self.surface_area_m2), 2),
            "watertight": bool(self.watertight),
            "created_objects": list(self.created_objects),
            "fem_analysis_name": self.fem_analysis_name,
            "fem_mesh_name": self.fem_mesh_name,
            "cfd_fluid_name": self.cfd_fluid_name,
            "cfd_patches": dict(self.cfd_patches),
            "summary": self.summary,
        }


# ---------------------------------------------------------------------------
# 2. Exact NURBS Surface Meshing & Quality Metrics
# ---------------------------------------------------------------------------

def _compute_tri_mesh_quality(
    nodes_mm: np.ndarray,
    triangles: np.ndarray,
) -> Tuple[float, float, float, float, float, float]:
    """Compute (min_edge_mm, mean_edge_mm, max_edge_mm, min_angle_deg, max_aspect, area_m2)."""
    if len(nodes_mm) == 0 or len(triangles) == 0:
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    p0 = nodes_mm[triangles[:, 0]]
    p1 = nodes_mm[triangles[:, 1]]
    p2 = nodes_mm[triangles[:, 2]]
    e01 = p1 - p0
    e12 = p2 - p1
    e20 = p0 - p2

    l0 = np.linalg.norm(e01, axis=1)
    l1 = np.linalg.norm(e12, axis=1)
    l2 = np.linalg.norm(e20, axis=1)
    all_l = np.concatenate([l0, l1, l2])
    valid_l = all_l[all_l > 1e-6]
    min_e = float(np.min(valid_l)) if len(valid_l) else 0.0
    mean_e = float(np.mean(valid_l)) if len(valid_l) else 0.0
    max_e = float(np.max(valid_l)) if len(valid_l) else 0.0

    # Triangle area & interior angles
    cross = np.cross(e01, -e20)
    dbl_area = np.linalg.norm(cross, axis=1)
    area_m2 = float(0.5 * np.sum(dbl_area)) * 1e-6

    s_half = 0.5 * (l0 + l1 + l2)
    l_max = np.maximum(np.maximum(l0, l1), l2)
    inradius = np.where(s_half > 1e-6, (0.5 * dbl_area) / s_half, 1e-6)
    aspect = l_max / np.maximum(2.0 * math.sqrt(3.0) * inradius, 1e-6)
    valid_tri = dbl_area > 1e-3
    max_aspect = float(np.percentile(aspect[valid_tri], 99.0)) if np.any(valid_tri) else 1.0

    # Law of cosines for min triangle angle
    def _angle_deg(a_len, b_len, c_len):
        cos_v = np.clip((a_len * a_len + b_len * b_len - c_len * c_len) / np.maximum(2.0 * a_len * b_len, 1e-9), -1.0, 1.0)
        return np.degrees(np.arccos(cos_v))

    ang0 = _angle_deg(l0, l2, l1)
    ang1 = _angle_deg(l0, l1, l2)
    ang2 = _angle_deg(l1, l2, l0)
    all_ang = np.minimum(np.minimum(ang0, ang1), ang2)
    min_ang = float(np.min(all_ang[valid_tri])) if np.any(valid_tri) else 0.0

    return (min_e, mean_e, max_e, min_ang, max_aspect, area_m2)


def _mesh_single_bspline_face_uv(
    face,
    target_edge_mm: float,
    curvature_refinement: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Generate a high-quality structured triangle mesh directly by evaluating a smooth OCCT BSpline Face."""
    u0, u1, v0, v1 = face.ParameterRange
    surf = face.Surface

    # Estimate physical U and V span along 3 sample isoparametric curves
    def _iso_len(fixed_param: float, along_u: bool) -> float:
        ts = np.linspace(u0, u1, 13) if along_u else np.linspace(v0, v1, 13)
        pts = [
            surf.value(float(t), fixed_param) if along_u else surf.value(fixed_param, float(t))
            for t in ts
        ]
        return sum((pts[i + 1] - pts[i]).Length for i in range(len(pts) - 1))

    u_len = max(_iso_len(v0 + f * (v1 - v0), True) for f in (0.15, 0.5, 0.85))
    v_len = max(_iso_len(u0 + f * (u1 - u0), False) for f in (0.15, 0.5, 0.85))

    h = max(120.0, min(1800.0, float(target_edge_mm)))
    if curvature_refinement:
        h *= 0.90

    nu = max(6, min(72, int(round(u_len / h))))
    nv = max(6, min(72, int(round(v_len / h))))
    v_periodic = bool(getattr(surf, "isVPeriodic", lambda: False)())

    us = np.linspace(u0, u1, nu + 1)
    if v_periodic:
        vs = np.linspace(v0, v1, nv, endpoint=False)
        cols = nv
    else:
        vs = np.linspace(v0, v1, nv + 1)
        cols = nv + 1

    pts_list: List[Tuple[float, float, float]] = []
    for u in us:
        for v in vs:
            p = surf.value(float(u), float(v))
            pts_list.append((float(p.x), float(p.y), float(p.z)))
    nodes_mm = np.asarray(pts_list, dtype=np.float64)

    tris: List[Tuple[int, int, int]] = []
    for iu in range(nu):
        r0 = iu * cols
        r1 = (iu + 1) * cols
        n_v_steps = nv
        for iv in range(n_v_steps):
            iv_n = (iv + 1) % cols if v_periodic else (iv + 1)
            a = r0 + iv
            b = r0 + iv_n
            c = r1 + iv
            d = r1 + iv_n
            if (iu + iv) % 2 == 0:
                tris.append((a, b, d))
                tris.append((a, d, c))
            else:
                tris.append((a, b, c))
                tris.append((b, d, c))

    # Filter out any micro-degenerate polar triangles
    valid_tris: List[Tuple[int, int, int]] = []
    for a, b, c in tris:
        pa, pb, pc = nodes_mm[a], nodes_mm[b], nodes_mm[c]
        if np.linalg.norm(np.cross(pb - pa, pc - pa)) > 1.0:
            valid_tris.append((a, b, c))
    return nodes_mm, np.asarray(valid_tris, dtype=np.int32)


def mesh_nurbs_surface(
    nurbs_shape,
    target_edge_mm: float = 450.0,
    curvature_refinement: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Mesh any analytical OCCT smooth NURBS membrane shape into clean triangles (nodes_mm, tris).

    Evaluates directly on the smooth `Part.BSplineSurface` faces so every vertex lies
    mathematically ON the parametric CAD surface with uniform element sizing!
    """
    import Part

    if nurbs_shape is None or nurbs_shape.isNull():
        raise ValueError("Cannot mesh empty NURBS shape.")

    all_nodes: List[np.ndarray] = []
    all_tris: List[np.ndarray] = []
    offset = 0

    for face in nurbs_shape.Faces:
        # Skip tiny polar cap micro-faces (< 0.05 m² = 50,000 mm²) that seal the polar apex
        if face.Area < 50000.0 and len(nurbs_shape.Faces) > 1:
            continue
        if isinstance(face.Surface, Part.BSplineSurface):
            n_f, t_f = _mesh_single_bspline_face_uv(face, target_edge_mm, curvature_refinement)
        else:
            deflection = max(15.0, float(target_edge_mm) * (0.08 if curvature_refinement else 0.15))
            v_raw, t_raw = face.tessellate(deflection)
            n_f = np.asarray([(float(v.x), float(v.y), float(v.z)) for v in v_raw], dtype=np.float64)
            t_f = np.asarray(t_raw, dtype=np.int32)

        if len(n_f) > 0 and len(t_f) > 0:
            all_nodes.append(n_f)
            all_tris.append(t_f + offset)
            offset += len(n_f)

    if not all_nodes:
        # Fallback to global OCCT tessellation
        v_raw, t_raw = nurbs_shape.tessellate(max(20.0, float(target_edge_mm) * 0.12))
        nodes_mm = np.asarray([(float(v.x), float(v.y), float(v.z)) for v in v_raw], dtype=np.float64)
        tris = np.asarray(t_raw, dtype=np.int32)
        return nodes_mm, tris

    return np.vstack(all_nodes), np.vstack(all_tris)


# ---------------------------------------------------------------------------
# 3. Watertight 3D CFD Solid Builders (Open Wind Tunnel & Closed Enclosure)
# ---------------------------------------------------------------------------

def _make_closed_solid_from_tri_soup(
    nodes_mm: np.ndarray,
    tris: List[Tuple[int, int, int]],
):
    """Build a watertight OCCT Part.Solid from an oriented closed triangular boundary soup."""
    import FreeCAD
    import Part

    faces = []
    for a, b, c in tris:
        p0 = FreeCAD.Vector(float(nodes_mm[a, 0]), float(nodes_mm[a, 1]), float(nodes_mm[a, 2]))
        p1 = FreeCAD.Vector(float(nodes_mm[b, 0]), float(nodes_mm[b, 1]), float(nodes_mm[b, 2]))
        p2 = FreeCAD.Vector(float(nodes_mm[c, 0]), float(nodes_mm[c, 1]), float(nodes_mm[c, 2]))
        if (p1 - p0).Length < 0.5 or (p2 - p1).Length < 0.5 or (p0 - p2).Length < 0.5:
            continue
        try:
            faces.append(Part.Face(Part.makePolygon([p0, p1, p2, p0])))
        except Exception:
            continue
    if len(faces) < 4:
        raise RuntimeError("Insufficient valid faces to form a watertight CFD solid.")
    shell = Part.Shell(faces)
    solid = Part.Solid(shell)
    if solid.Volume < 0.0:
        solid.reverse()
    return solid


def _extract_primary_bspline_grid_mm(
    nurbs_shape,
    max_u: int = 16,
    max_v: int = 16,
) -> Tuple[np.ndarray, bool]:
    """Evaluate a clean (nu+1, nv, 3) grid in mm on the primary NURBS canopy face."""
    import Part

    bs_faces = [f for f in nurbs_shape.Faces if isinstance(f.Surface, Part.BSplineSurface)]
    if not bs_faces:
        raise ValueError("No BSplineSurface face found on canopy shape.")
    face = max(bs_faces, key=lambda f: f.Area)
    u0, u1, v0, v1 = face.ParameterRange
    surf = face.Surface
    v_periodic = bool(getattr(surf, "isVPeriodic", lambda: False)())

    nu = max(6, min(max_u, 14))
    nv = max(8, min(max_v, 18 if v_periodic else 14))
    us = np.linspace(u0, u1, nu + 1)
    vs = np.linspace(v0, v1, nv, endpoint=not v_periodic)
    grid = np.zeros((len(us), len(vs), 3), dtype=np.float64)
    for iu, u in enumerate(us):
        for iv, v in enumerate(vs):
            p = surf.value(float(u), float(v))
            grid[iu, iv] = (float(p.x), float(p.y), float(p.z))
    return grid, v_periodic


def build_thickened_canopy_solid(nurbs_shape, thickness_mm: float = 60.0):
    """Build a watertight 3D thin-shell baffle solid directly from the smooth NURBS canopy.

    Used for Open Wind-Tunnel CFD boolean subtraction (`create_wind_tunnel_domain`) so
    external airflow around an open membrane or stretch tent meshes cleanly with zero leaks.
    """
    import FreeCAD
    import Part

    t = max(15.0, min(300.0, float(thickness_mm)))
    half_t = 0.5 * t

    # Fast analytical BSpline offset solid on non-periodic 1-face canopies
    bs_faces = [f for f in nurbs_shape.Faces if isinstance(f.Surface, Part.BSplineSurface)]
    if bs_faces:
        face = max(bs_faces, key=lambda f: f.Area)
        try:
            u0, u1, v0, v1 = face.ParameterRange
            v_per = bool(getattr(face.Surface, "isVPeriodic", lambda: False)())
            if not v_per:
                nu, nv = 12, 12
                us = np.linspace(u0, u1, nu + 1)
                vs = np.linspace(v0, v1, nv + 1)
                top_poles: List[List[Any]] = []
                bot_poles: List[List[Any]] = []
                for u in us:
                    t_row = []
                    b_row = []
                    for v in vs:
                        p = face.Surface.value(float(u), float(v))
                        n = face.normalAt(float(u), float(v))
                        if n.Length < 1e-6:
                            n = FreeCAD.Vector(0, 0, 1)
                        else:
                            n.normalize()
                        if n.z < 0.0:
                            n = -n
                        t_row.append(p + n * half_t)
                        b_row.append(p - n * half_t)
                    top_poles.append(t_row)
                    bot_poles.append(b_row)

                bs_top = Part.BSplineSurface()
                bs_top.interpolate(top_poles)
                bs_bot = Part.BSplineSurface()
                bs_bot.interpolate(bot_poles)
                f_top = bs_top.toShape()
                f_bot = bs_bot.toShape()

                # 4 smooth ruled border strips closing the perimeter
                def _edge_curve(pts_seq):
                    c = Part.BSplineCurve()
                    c.interpolate(pts_seq)
                    return c.toShape()

                side_faces = []
                strips = [
                    (top_poles[0], bot_poles[0]),
                    (top_poles[-1], bot_poles[-1]),
                    ([r[0] for r in top_poles], [r[0] for r in bot_poles]),
                    ([r[-1] for r in top_poles], [r[-1] for r in bot_poles]),
                ]
                for t_seq, b_seq in strips:
                    side_faces.append(Part.makeRuledSurface(_edge_curve(t_seq), _edge_curve(b_seq)))

                shell = Part.Shell([f_top, f_bot] + side_faces)
                solid = Part.Solid(shell)
                if solid.Volume < 0.0:
                    solid.reverse()
                if solid.isValid() and solid.isClosed() and solid.Volume > 1e3:
                    return solid
        except Exception:
            pass

    # Universal watertight fallback for periodic polar canopies (conic, star sail, octa stretch)
    grid, v_per = _extract_primary_bspline_grid_mm(nurbs_shape, max_u=10, max_v=14)
    nu_p, nv_p, _ = grid.shape

    # Compute smooth upward unit normals at every grid point
    normals = np.zeros_like(grid)
    for iu in range(nu_p):
        iu0, iu1 = max(0, iu - 1), min(nu_p - 1, iu + 1)
        for iv in range(nv_p):
            iv0 = (iv - 1) % nv_p if v_per else max(0, iv - 1)
            iv1 = (iv + 1) % nv_p if v_per else min(nv_p - 1, iv + 1)
            du = grid[iu1, iv] - grid[iu0, iv]
            dv = grid[iu, iv1] - grid[iu, iv0]
            cr = np.cross(du, dv)
            ln = float(np.linalg.norm(cr))
            if ln < 1e-6:
                nrm = np.array([0.0, 0.0, 1.0])
            else:
                nrm = cr / ln
                if nrm[2] < 0.0:
                    nrm = -nrm
            normals[iu, iv] = nrm

    top = (grid + normals * half_t).reshape(-1, 3)
    bot = (grid - normals * half_t).reshape(-1, 3)
    n_layer = len(top)
    all_pts = np.vstack([top, bot])

    def _idx(iu, iv, layer):
        return layer * n_layer + iu * nv_p + (iv % nv_p)

    tris: List[Tuple[int, int, int]] = []
    v_lim = nv_p if v_per else (nv_p - 1)
    for iu in range(nu_p - 1):
        for iv in range(v_lim):
            iv_n = (iv + 1) % nv_p
            # Top skin
            tris.append((_idx(iu, iv, 0), _idx(iu, iv_n, 0), _idx(iu + 1, iv_n, 0)))
            tris.append((_idx(iu, iv, 0), _idx(iu + 1, iv_n, 0), _idx(iu + 1, iv, 0)))
            # Bottom skin (reversed winding)
            tris.append((_idx(iu, iv, 1), _idx(iu + 1, iv_n, 1), _idx(iu, iv_n, 1)))
            tris.append((_idx(iu, iv, 1), _idx(iu + 1, iv, 1), _idx(iu + 1, iv_n, 1)))

    # Close perimeter boundary rims
    for iv in range(v_lim):
        iv_n = (iv + 1) % nv_p
        # u = 0 rim
        tris.append((_idx(0, iv, 0), _idx(0, iv, 1), _idx(0, iv_n, 1)))
        tris.append((_idx(0, iv, 0), _idx(0, iv_n, 1), _idx(0, iv_n, 0)))
        # u = nu_p - 1 rim
        tris.append((_idx(nu_p - 1, iv, 0), _idx(nu_p - 1, iv_n, 1), _idx(nu_p - 1, iv, 1)))
        tris.append((_idx(nu_p - 1, iv, 0), _idx(nu_p - 1, iv_n, 0), _idx(nu_p - 1, iv_n, 1)))
    if not v_per:
        for iu in range(nu_p - 1):
            tris.append((_idx(iu, 0, 0), _idx(iu + 1, 0, 0), _idx(iu + 1, 0, 1)))
            tris.append((_idx(iu, 0, 0), _idx(iu + 1, 0, 1), _idx(iu, 0, 1)))
            tris.append((_idx(iu, nv_p - 1, 0), _idx(iu + 1, nv_p - 1, 1), _idx(iu + 1, nv_p - 1, 0)))
            tris.append((_idx(iu, nv_p - 1, 0), _idx(iu, nv_p - 1, 1), _idx(iu + 1, nv_p - 1, 1)))

    return _make_closed_solid_from_tri_soup(all_pts, tris)


def build_closed_interior_fluid_solid(
    doc,
    nurbs_shape,
    flow_direction: Tuple[float, float, float] = (1.0, 0.0, 0.0),
    name: str = "CfdInteriorFluid",
):
    """Build a watertight Closed Interior Fluid Solid under the smooth NURBS canopy down to floor z=0.

    Classifies patches cleanly (`inlet`, `outlet`, `walls`, `roof_membrane`, `floor`) and persists
    OpenFOAM `femcfd` patch metadata (`CfdFlowMode = "closed"`) so internal tent/hall HVAC &
    ventilation airflow can run directly in the Modern Fluid CFD workbench.
    """
    import FreeCAD
    import Part

    try:
        from femcfd.fluid_domain import FluidDomainResult, _store_patch_metadata
    except ImportError:
        FluidDomainResult = None
        _store_patch_metadata = None

    bb = nurbs_shape.BoundBox
    z_floor = min(0.0, float(bb.ZMin) - 50.0)
    if float(bb.ZMin) > 250.0:
        z_floor = 0.0

    solid = None
    bs_faces = [f for f in nurbs_shape.Faces if isinstance(f.Surface, Part.BSplineSurface)]
    if bs_faces:
        face = max(bs_faces, key=lambda f: f.Area)
        try:
            u0, u1, v0, v1 = face.ParameterRange
            v_per = bool(getattr(face.Surface, "isVPeriodic", lambda: False)())
            if not v_per:
                nu, nv = 12, 12
                us = np.linspace(u0, u1, nu + 1)
                vs = np.linspace(v0, v1, nv + 1)
                roof_pts = [[face.Surface.value(float(u), float(v)) for v in vs] for u in us]
                bs_roof = Part.BSplineSurface()
                bs_roof.interpolate(roof_pts)
                f_roof = bs_roof.toShape()

                def _bcurve(seq):
                    c = Part.BSplineCurve()
                    c.interpolate(seq)
                    return c.toShape()

                def _floor_proj(seq):
                    return [FreeCAD.Vector(p.x, p.y, z_floor) for p in seq]

                r_edges = [
                    roof_pts[0],
                    [r[-1] for r in roof_pts],
                    list(reversed(roof_pts[-1])),
                    list(reversed([r[0] for r in roof_pts])),
                ]
                wall_faces = []
                floor_edges = []
                for seq in r_edges:
                    c_top = _bcurve(seq)
                    c_bot = _bcurve(_floor_proj(seq))
                    wall_faces.append(Part.makeRuledSurface(c_top, c_bot))
                    floor_edges.append(c_bot)

                f_floor = Part.Face(Part.Wire(floor_edges))
                shell = Part.Shell([f_roof, f_floor] + wall_faces)
                cand = Part.Solid(shell)
                if cand.Volume < 0.0:
                    cand.reverse()
                if cand.isValid() and cand.isClosed() and cand.Volume > 1e5:
                    solid = cand
        except Exception:
            solid = None

    if solid is None:
        # Universal fallback: closed prism directly under NURBS grid down to z_floor
        grid, v_per = _extract_primary_bspline_grid_mm(nurbs_shape, max_u=10, max_v=14)
        nu_p, nv_p, _ = grid.shape
        roof_pts_flat = grid.reshape(-1, 3)
        floor_pts_flat = roof_pts_flat.copy()
        floor_pts_flat[:, 2] = z_floor
        n_layer = len(roof_pts_flat)
        all_pts = np.vstack([roof_pts_flat, floor_pts_flat])

        def _idx(iu, iv, layer):
            return layer * n_layer + iu * nv_p + (iv % nv_p)

        tris: List[Tuple[int, int, int]] = []
        v_lim = nv_p if v_per else (nv_p - 1)
        for iu in range(nu_p - 1):
            for iv in range(v_lim):
                iv_n = (iv + 1) % nv_p
                tris.append((_idx(iu, iv, 0), _idx(iu, iv_n, 0), _idx(iu + 1, iv_n, 0)))
                tris.append((_idx(iu, iv, 0), _idx(iu + 1, iv_n, 0), _idx(iu + 1, iv, 0)))
                tris.append((_idx(iu, iv, 1), _idx(iu + 1, iv_n, 1), _idx(iu, iv_n, 1)))
                tris.append((_idx(iu, iv, 1), _idx(iu + 1, iv, 1), _idx(iu + 1, iv_n, 1)))
        for iv in range(v_lim):
            iv_n = (iv + 1) % nv_p
            tris.append((_idx(0, iv, 0), _idx(0, iv, 1), _idx(0, iv_n, 1)))
            tris.append((_idx(0, iv, 0), _idx(0, iv_n, 1), _idx(0, iv_n, 0)))
            tris.append((_idx(nu_p - 1, iv, 0), _idx(nu_p - 1, iv_n, 1), _idx(nu_p - 1, iv, 1)))
            tris.append((_idx(nu_p - 1, iv, 0), _idx(nu_p - 1, iv_n, 0), _idx(nu_p - 1, iv_n, 1)))
        if not v_per:
            for iu in range(nu_p - 1):
                tris.append((_idx(iu, 0, 0), _idx(iu + 1, 0, 0), _idx(iu + 1, 0, 1)))
                tris.append((_idx(iu, 0, 0), _idx(iu + 1, 0, 1), _idx(iu, 0, 1)))
                tris.append((_idx(iu, nv_p - 1, 0), _idx(iu + 1, nv_p - 1, 1), _idx(iu + 1, nv_p - 1, 0)))
                tris.append((_idx(iu, nv_p - 1, 0), _idx(iu, nv_p - 1, 1), _idx(iu + 1, nv_p - 1, 1)))
        solid = _make_closed_solid_from_tri_soup(all_pts, tris)

    old = doc.getObject(name)
    if old is not None:
        doc.removeObject(old.Name)
    fluid_obj = doc.addObject("Part::Feature", name)
    fluid_obj.Label = "Closed Interior Air Cavity (CFD)"
    fluid_obj.Shape = solid
    if FreeCAD.GuiUp and fluid_obj.ViewObject is not None:
        try:
            fluid_obj.ViewObject.ShapeColor = (0.14, 0.72, 0.94)
            fluid_obj.ViewObject.Transparency = 65
        except Exception:
            pass

    # Classify faces into inlet (upwind sidewall), outlet (downwind sidewall), floor, roof & walls
    fdir = np.asarray(flow_direction, dtype=np.float64)
    fn = float(np.linalg.norm(fdir))
    fdir = fdir / fn if fn > 1e-6 else np.array([1.0, 0.0, 0.0])

    sbb = solid.BoundBox
    cx = 0.5 * (sbb.XMin + sbb.XMax)
    cy = 0.5 * (sbb.YMin + sbb.YMax)
    patch_faces: Dict[str, List[int]] = {"inlet": [], "outlet": [], "walls": []}
    side_scores: List[Tuple[float, int]] = []
    for f_idx, f in enumerate(solid.Faces, start=1):
        c = f.CenterOfMass
        if abs(c.z - z_floor) < 80.0 and f.BoundBox.ZLength < 120.0:
            patch_faces["walls"].append(f_idx)
        elif abs(c.z - sbb.ZMax) < max(150.0, 0.35 * sbb.ZLength) and f.BoundBox.XLength > 0.5 * sbb.XLength and f.BoundBox.YLength > 0.5 * sbb.YLength:
            patch_faces["walls"].append(f_idx)
        else:
            proj = float((c.x - cx) * fdir[0] + (c.y - cy) * fdir[1])
            side_scores.append((proj, f_idx))

    if side_scores:
        side_scores.sort(key=lambda t: t[0])
        patch_faces["inlet"].append(side_scores[0][1])
        if len(side_scores) >= 2:
            patch_faces["outlet"].append(side_scores[-1][1])
        for _, fi in side_scores[1:-1]:
            patch_faces["walls"].append(fi)

    if FluidDomainResult is not None and _store_patch_metadata is not None:
        res = FluidDomainResult(
            flow_mode="closed",
            fluid_object=fluid_obj,
            patch_faces=patch_faces,
            flow_direction=(float(fdir[0]), float(fdir[1]), float(fdir[2])),
            frontal_area_m2=max(0.5, float(sbb.YLength * sbb.ZLength) * 1e-6),
            char_length_m=max(0.5, float(sbb.XLength) * 1e-3),
            watertight=bool(solid.isClosed()),
            volume_mm3=float(solid.Volume),
            note=f"Closed tent/membrane interior air volume ({solid.Volume * 1e-9:.1f} m³).",
        )
        _store_patch_metadata(fluid_obj, res)
    return fluid_obj, patch_faces


# ---------------------------------------------------------------------------
# 4. Native FreeCAD Modern FEM Study Builder (Fem::FemAnalysis + FemMesh)
# ---------------------------------------------------------------------------

def _build_native_modern_fem_study(
    doc,
    study,
    nodes_mm: np.ndarray,
    triangles: np.ndarray,
    tmesh: Optional[TensileMesh],
    config: TensileMeshConfig,
) -> Tuple[str, str, List[str]]:
    """Create a complete FreeCAD Modern FEM study wired to the meshed NURBS canopy."""
    import Fem
    import FreeCAD
    import ObjectsFem

    created: List[str] = []
    analysis_name = f"{study.Name}_ModernFemStudy"
    old_an = doc.getObject(analysis_name)
    if old_an is not None:
        # Clean up children of previous generated FEM study cleanly
        for ch in list(getattr(old_an, "Group", [])):
            try:
                doc.removeObject(ch.Name)
            except Exception:
                pass
        doc.removeObject(old_an.Name)

    analysis = ObjectsFem.makeAnalysis(doc, analysis_name)
    analysis.Label = f"Modern FEM — {study.Label}"
    if not hasattr(analysis, "ModernStudyType"):
        analysis.addProperty("App::PropertyString", "ModernStudyType", "ModernFEM", "Modern FEM study type")
    analysis.ModernStudyType = "static"
    created.append(analysis.Name)

    # 1. Native Fem::FemMeshObject built directly from the meshed NURBS triangles (optional 2nd-order Tri6!)
    fm = Fem.FemMesh()
    for idx, pt in enumerate(nodes_mm, start=1):
        fm.addNode(float(pt[0]), float(pt[1]), float(pt[2]), idx)

    if config.second_order:
        edge_mid: Dict[Tuple[int, int], int] = {}
        next_nid = len(nodes_mm) + 1

        def _mid_node(a1: int, b1: int) -> int:
            nonlocal next_nid
            key = (a1, b1) if a1 < b1 else (b1, a1)
            if key in edge_mid:
                return edge_mid[key]
            pa = nodes_mm[a1 - 1]
            pb = nodes_mm[b1 - 1]
            pm = 0.5 * (pa + pb)
            nid = next_nid
            next_nid += 1
            fm.addNode(float(pm[0]), float(pm[1]), float(pm[2]), nid)
            edge_mid[key] = nid
            return nid

        for tri in triangles:
            n1, n2, n3 = int(tri[0]) + 1, int(tri[1]) + 1, int(tri[2]) + 1
            n4 = _mid_node(n1, n2)
            n5 = _mid_node(n2, n3)
            n6 = _mid_node(n3, n1)
            fm.addFace([n1, n2, n3, n4, n5, n6])
    else:
        for tri in triangles:
            fm.addFace([int(tri[0]) + 1, int(tri[1]) + 1, int(tri[2]) + 1])

    fem_mesh_obj = doc.addObject("Fem::FemMeshObject", f"{study.Name}_FemShellMesh")
    fem_mesh_obj.Label = "Membrane FEM Shell Mesh"
    fem_mesh_obj.FemMesh = fm
    analysis.addObject(fem_mesh_obj)
    created.append(fem_mesh_obj.Name)

    # 2. Fabric Mechanical Material (from active membrane or stretch fabric!)
    mat_id = str(getattr(study, "MaterialId", "pvc_type3_1002") or "pvc_type3_1002")
    mat_spec = get_membrane_material(mat_id)
    thick_mm = max(0.35, float(mat_spec.thickness_mm))
    e_mpa = max(50.0, float(mat_spec.e_warp_kn_m) / thick_mm)
    rho_kg_m3 = max(500.0, (float(mat_spec.weight_g_m2) * 1e-3) / (thick_mm * 1e-3))

    mat_obj = ObjectsFem.makeMaterialSolid(doc, f"{study.Name}_FemFabricMat")
    mat_obj.Label = f"Fabric — {mat_spec.name}"
    mat_dict = dict(mat_obj.Material)
    mat_dict["Name"] = mat_spec.name
    mat_dict["YoungsModulus"] = f"{e_mpa:.1f} MPa"
    mat_dict["PoissonRatio"] = f"{float(mat_spec.nu_wf):.2f}"
    mat_dict["Density"] = f"{rho_kg_m3:.0f} kg/m^3"
    mat_obj.Material = mat_dict
    analysis.addObject(mat_obj)
    created.append(mat_obj.Name)

    # 3. 2D Membrane Shell Thickness
    shell_geom = ObjectsFem.makeElementGeometry2D(doc, thick_mm, f"{study.Name}_ShellThickness")
    shell_geom.Label = f"Membrane Thickness ({thick_mm:.2f} mm)"
    analysis.addObject(shell_geom)
    created.append(shell_geom.Name)

    # 4. Fixed Anchor Constraints & Wind/Snow Pressure Load on Smooth NURBS MembraneSurface
    surf_obj = doc.getObject(f"{study.Name}_MembraneSurface")
    if surf_obj is not None and surf_obj.Shape and not surf_obj.Shape.isNull():
        try:
            fix = ObjectsFem.makeConstraintFixed(doc, f"{study.Name}_FemAnchorSupports")
            fix.Label = "Perimeter Anchor Supports"
            if surf_obj.Shape.Vertexes:
                fix.References = [(surf_obj, tuple(f"Vertex{i + 1}" for i in range(min(len(surf_obj.Shape.Vertexes), 16))))]
            analysis.addObject(fix)
            created.append(fix.Name)
        except Exception:
            pass

        try:
            pres = ObjectsFem.makeConstraintPressure(doc, f"{study.Name}_FemWindPressure")
            pres.Label = f"Design Wind/Snow Load ({config.design_pressure_pa:+.0f} Pa)"
            pres.Pressure = f"{abs(float(config.design_pressure_pa)) * 1e-6:.6f} MPa"
            pres.Reversed = float(config.design_pressure_pa) < 0.0
            if surf_obj.Shape.Faces:
                pres.References = [(surf_obj, tuple(f"Face{i + 1}" for i in range(len(surf_obj.Shape.Faces))))]
            analysis.addObject(pres)
            created.append(pres.Name)
        except Exception:
            pass

    # 5. Nonlinear CalculiX Solver ready in Modern FEM Workbench
    try:
        solver = ObjectsFem.makeSolverCalculiXCcxTools(doc, f"{study.Name}_FemCalculiX")
        solver.Label = "CalculiX Nonlinear Shell Solver"
        solver.AnalysisType = "static"
        if hasattr(solver, "GeometricalNonlinearity"):
            if isinstance(solver.GeometricalNonlinearity, bool):
                solver.GeometricalNonlinearity = True
            else:
                solver.GeometricalNonlinearity = "nonlinear"
        analysis.addObject(solver)
        created.append(solver.Name)
    except Exception:
        pass

    return analysis.Name, fem_mesh_obj.Name, created


# ---------------------------------------------------------------------------
# 5. Main On-Demand Mesher Entry Point & Cleanup
# ---------------------------------------------------------------------------

def clear_tensile_analysis_mesh(doc, study) -> int:
    """Remove generated analysis mesh, Modern FEM, and CFD domain objects and return to Pure Parametric CAD mode."""
    if doc is None or study is None:
        return 0
    prefix = study.Name
    removed = 0

    # Remove generated Modern FEM analysis container & its sub-objects if present
    fem_study = doc.getObject(f"{prefix}_ModernFemStudy")
    if fem_study is not None:
        for child in list(getattr(fem_study, "Group", []) or []):
            try:
                doc.removeObject(child.Name)
                removed += 1
            except Exception:
                pass
        try:
            doc.removeObject(fem_study.Name)
            removed += 1
        except Exception:
            pass

    targets = [
        f"{prefix}_AnalysisMesh",
        f"{prefix}_MembraneShell",
        f"{prefix}_MembraneMesh",
        f"{prefix}_CfdCanopySolid",
        f"{prefix}_CfdWindTunnelFluid",
        f"{prefix}_CfdInteriorFluid",
    ]
    for name in targets:
        obj = doc.getObject(name)
        if obj is not None:
            try:
                doc.removeObject(obj.Name)
                removed += 1
            except Exception:
                pass

    key = (doc.Name, study.Name)
    with _study_sync_guard(key):
        if hasattr(study, "ShowCalculationMesh"):
            study.ShowCalculationMesh = False
        if hasattr(study, "AnalysisMeshStatus"):
            study.AnalysisMeshStatus = "Not Meshed (Pure Parametric NURBS)"
        if hasattr(study, "PureParametricMode"):
            study.PureParametricMode = True
        try:
            from .cad_builder import apply_membrane_display_state

            apply_membrane_display_state(study)
        except Exception:
            pass
        doc.recompute()
    return removed


def generate_tensile_analysis_mesh(
    doc,
    study,
    config: Optional[TensileMeshConfig] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> TensileMeshReport:
    """On-demand mesher: meshes the smooth NURBS canopy and prepares FEA / Modern FEM / Fluid CFD."""
    import FreeCAD
    import Part

    try:
        import Mesh as _MeshMod
    except ImportError:
        _MeshMod = None

    if doc is None or study is None:
        raise ValueError("No active Tensile study found to mesh.")

    cfg = config or TensileMeshConfig()
    prefix = study.Name
    surf_obj = doc.getObject(f"{prefix}_MembraneSurface")
    if surf_obj is None or surf_obj.Shape is None or surf_obj.Shape.isNull():
        raise ValueError(f"Smooth NURBS surface '{prefix}_MembraneSurface' not found on study '{study.Label}'.")

    if progress_cb:
        progress_cb(12, f"Sampling exact analytical NURBS surface at {cfg.target_edge_mm:.0f} mm target edge...")

    nodes_mm, triangles = mesh_nurbs_surface(
        surf_obj.Shape,
        target_edge_mm=cfg.target_edge_mm,
        curvature_refinement=cfg.curvature_refinement,
    )
    min_e, mean_e, max_e, min_ang, max_asp, area_m2 = _compute_tri_mesh_quality(nodes_mm, triangles)
    created_objs: List[str] = []

    if progress_cb:
        progress_cb(38, f"Built {len(nodes_mm)} nodes / {len(triangles)} triangles (mean edge {mean_e:.0f} mm, min angle {min_ang:.1f}°)...")

    # Create visual analysis mesh object (Mesh::Feature when Mesh module is available, else Part::Feature tri shell)
    am_name = f"{prefix}_AnalysisMesh"
    am_obj = doc.getObject(am_name)
    if _MeshMod is not None:
        facets = [
            [
                (float(nodes_mm[a, 0]), float(nodes_mm[a, 1]), float(nodes_mm[a, 2])),
                (float(nodes_mm[b, 0]), float(nodes_mm[b, 1]), float(nodes_mm[b, 2])),
                (float(nodes_mm[c, 0]), float(nodes_mm[c, 1]), float(nodes_mm[c, 2])),
            ]
            for a, b, c in triangles
        ]
        if am_obj is not None and am_obj.TypeId != "Mesh::Feature":
            doc.removeObject(am_obj.Name)
            am_obj = None
        if am_obj is None:
            am_obj = doc.addObject("Mesh::Feature", am_name)
        am_obj.Mesh = _MeshMod.Mesh(facets)
    else:
        tri_faces = []
        for a, b, c in triangles:
            p0 = FreeCAD.Vector(float(nodes_mm[a, 0]), float(nodes_mm[a, 1]), float(nodes_mm[a, 2]))
            p1 = FreeCAD.Vector(float(nodes_mm[b, 0]), float(nodes_mm[b, 1]), float(nodes_mm[b, 2]))
            p2 = FreeCAD.Vector(float(nodes_mm[c, 0]), float(nodes_mm[c, 1]), float(nodes_mm[c, 2]))
            if (p1 - p0).Length < 0.5 or (p2 - p1).Length < 0.5 or (p0 - p2).Length < 0.5:
                continue
            try:
                tri_faces.append(Part.Face(Part.makePolygon([p0, p1, p2, p0])))
            except Exception:
                continue
        if am_obj is not None and am_obj.TypeId != "Part::Feature":
            doc.removeObject(am_obj.Name)
            am_obj = None
        if am_obj is None:
            am_obj = doc.addObject("Part::Feature", am_name)
        if tri_faces:
            try:
                am_obj.Shape = Part.Shell(tri_faces)
            except Exception:
                am_obj.Shape = Part.makeCompound(tri_faces)
        else:
            am_obj.Shape = Part.Shape()

    am_obj.Label = f"Analysis Mesh ({len(triangles)} tris @ {mean_e:.0f} mm)"
    if am_obj not in study.Group:
        study.addObject(am_obj)
    created_objs.append(am_obj.Name)

    if FreeCAD.GuiUp and am_obj.ViewObject is not None:
        try:
            am_obj.ViewObject.Visibility = bool(cfg.show_mesh_overlay)
            am_obj.ViewObject.DisplayMode = "Flat Lines"
            am_obj.ViewObject.ShapeColor = (0.16, 0.72, 0.56)
            am_obj.ViewObject.LineColor = (0.04, 0.25, 0.20)
            am_obj.ViewObject.Transparency = 45
        except Exception:
            pass

    # Also materialize the FEA calculation shell from stored TensileMesh when targeting Tensile FEA
    tmesh = load_mesh_from_study(study)
    fem_analysis_name = ""
    fem_mesh_name = ""
    cfd_fluid_name = ""
    cfd_patches: Dict[str, int] = {}
    watertight = False

    if cfg.target_mode == "tensile_fea":
        if progress_cb:
            progress_cb(68, "Materializing equilibrium membrane calculation shell for CalculiX *NLGEOM FEA...")
        if tmesh is not None:
            shell_name = f"{prefix}_MembraneShell"
            shell_obj = doc.getObject(shell_name)
            if shell_obj is None:
                shell_obj = doc.addObject("Part::Feature", shell_name)
            shell_obj.Label = "Calculation Mesh (FEA / Form-Finding)"
            shell_obj.Shape = _build_membrane_shape(tmesh)
            if shell_obj not in study.Group:
                study.addObject(shell_obj)
            if FreeCAD.GuiUp and shell_obj.ViewObject is not None:
                shell_obj.ViewObject.Visibility = False
            created_objs.append(shell_obj.Name)

    elif cfg.target_mode == "modern_fem":
        if progress_cb:
            progress_cb(68, "Creating FreeCAD Modern FEM Study (FemAnalysis + FemMesh + Supports + Wind Load)...")
        fem_analysis_name, fem_mesh_name, fem_created = _build_native_modern_fem_study(
            doc, study, nodes_mm, triangles, tmesh, cfg
        )
        created_objs.extend(fem_created)

    elif cfg.target_mode == "cfd_open":
        if progress_cb:
            progress_cb(62, f"Thickening smooth NURBS canopy ({cfg.canopy_thickness_mm:.0f} mm) into watertight CFD solid...")
        canopy_solid = build_thickened_canopy_solid(surf_obj.Shape, thickness_mm=cfg.canopy_thickness_mm)
        watertight = bool(canopy_solid.isClosed())
        solid_name = f"{prefix}_CfdCanopySolid"
        solid_obj = doc.getObject(solid_name)
        if solid_obj is None:
            solid_obj = doc.addObject("Part::Feature", solid_name)
        solid_obj.Label = f"CFD Canopy Solid ({cfg.canopy_thickness_mm:.0f} mm)"
        solid_obj.Shape = canopy_solid
        if solid_obj not in study.Group:
            study.addObject(solid_obj)
        if FreeCAD.GuiUp and solid_obj.ViewObject is not None:
            solid_obj.ViewObject.Visibility = False
        created_objs.append(solid_obj.Name)

        if progress_cb:
            progress_cb(82, "Generating Open Wind-Tunnel CFD Fluid Domain with automatic patch classification...")
        from femcfd.fluid_domain import create_wind_tunnel_domain

        ang = math.radians(float(cfg.wind_direction_deg))
        fdir = (math.cos(ang), math.sin(ang), 0.0)
        dom = create_wind_tunnel_domain(
            doc,
            [solid_obj],
            flow_direction=fdir,
            upstream_mult=1.5,
            downstream_mult=3.0,
            side_mult=1.5,
            ground_wall=bool(cfg.include_ground_wall),
            name=f"{prefix}_CfdWindTunnelFluid",
        )
        cfd_fluid_name = dom.fluid_object.Name
        cfd_patches = {k: len(v) for k, v in dom.patch_faces.items()}
        watertight = bool(dom.watertight)
        created_objs.append(cfd_fluid_name)

    elif cfg.target_mode == "cfd_closed":
        if progress_cb:
            progress_cb(72, "Building watertight Closed Interior Air Cavity under NURBS canopy for Indoor CFD...")
        ang = math.radians(float(cfg.wind_direction_deg))
        fdir = (math.cos(ang), math.sin(ang), 0.0)
        fluid_obj, p_faces = build_closed_interior_fluid_solid(
            doc,
            surf_obj.Shape,
            flow_direction=fdir,
            name=f"{prefix}_CfdInteriorFluid",
        )
        cfd_fluid_name = fluid_obj.Name
        cfd_patches = {k: len(v) for k, v in p_faces.items()}
        watertight = bool(fluid_obj.Shape.isClosed())
        created_objs.append(cfd_fluid_name)

    # Update study mesh metadata cleanly
    key = (doc.Name, study.Name)
    with _study_sync_guard(key):
        if hasattr(study, "AnalysisMeshStatus"):
            study.AnalysisMeshStatus = f"Meshed ({cfg.target_mode}, {len(triangles)} tris @ {mean_e:.0f} mm)"
        if hasattr(study, "AnalysisMeshTargetSizeMm"):
            study.AnalysisMeshTargetSizeMm = float(cfg.target_edge_mm)
        doc.recompute()

    extra_tag = ""
    if fem_analysis_name:
        extra_tag = f" -> Modern FEM Study '{fem_analysis_name}' ready"
    elif cfd_fluid_name:
        extra_tag = f" -> CFD Domain '{cfd_fluid_name}' ({'watertight' if watertight else 'open'}, patches={cfd_patches})"

    summary = (
        f"Meshed NURBS canopy ({len(nodes_mm)} nodes, {len(triangles)} tris, "
        f"edge {min_e:.0f}–{max_e:.0f} mm, min angle {min_ang:.1f}°, AR {max_asp:.2f}, "
        f"area {area_m2:.1f} m²){extra_tag}"
    )

    if progress_cb:
        progress_cb(100, summary)

    return TensileMeshReport(
        target_mode=cfg.target_mode,
        node_count=int(len(nodes_mm)),
        triangle_count=int(len(triangles)),
        min_edge_mm=min_e,
        mean_edge_mm=mean_e,
        max_edge_mm=max_e,
        min_angle_deg=min_ang,
        max_aspect_ratio=max_asp,
        surface_area_m2=area_m2,
        watertight=watertight,
        created_objects=created_objs,
        fem_analysis_name=fem_analysis_name,
        fem_mesh_name=fem_mesh_name,
        cfd_fluid_name=cfd_fluid_name,
        cfd_patches=cfd_patches,
        summary=summary,
    )
