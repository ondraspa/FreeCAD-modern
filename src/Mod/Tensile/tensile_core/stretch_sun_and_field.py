# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 26: Stretch Tent Sun-Path & Real-Time Shade Projection Simulator
+ Printable Crew Field Rigging Sheet & Stakeout Plan.

Provides exact astronomical solar position (altitude & azimuth for any European or
custom site, date, hour, and tent compass orientation), 3D canopy shadow projection
onto flat/sloped/terraced/rough terrain, hourly guest-floor shade coverage profiles,
3D FreeCAD viewport shadow & sun-ray overlays, and print-ready Crew Field Rigging
Sheets with embedded SVG stakeout plans and modular pole stack packing lists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html as _html
import math
from typing import Dict, List, Optional, Sequence, Tuple

import FreeCAD
import Part
import numpy as np

from .stretch_physics import SiteTerrainConfig, eval_terrain_z_array


@dataclass(frozen=True)
class SiteLocationPreset:
    loc_id: str
    label: str
    lat_deg: float
    lon_deg: float
    utc_offset_h: float


SITE_LOCATIONS: Dict[str, SiteLocationPreset] = {
    "madrid_es": SiteLocationPreset("madrid_es", "Madrid / Central Spain (40.4°N)", 40.4168, -3.7038, 2.0),
    "barcelona_es": SiteLocationPreset("barcelona_es", "Barcelona / Costa Brava (41.4°N)", 41.3874, 2.1686, 2.0),
    "marbella_es": SiteLocationPreset("marbella_es", "Marbella / Andalusia (36.5°N)", 36.5101, -4.8824, 2.0),
    "ibiza_es": SiteLocationPreset("ibiza_es", "Ibiza / Balearics (38.9°N)", 38.9067, 1.4206, 2.0),
    "prague_cz": SiteLocationPreset("prague_cz", "Prague / Czechia (50.1°N)", 50.0755, 14.4378, 2.0),
    "brno_cz": SiteLocationPreset("brno_cz", "Brno / South Moravia (49.2°N)", 49.1951, 16.6068, 2.0),
    "vienna_at": SiteLocationPreset("vienna_at", "Vienna / Austria (48.2°N)", 48.2082, 16.3738, 2.0),
    "lisbon_pt": SiteLocationPreset("lisbon_pt", "Lisbon / Portugal (38.7°N)", 38.7223, -9.1393, 1.0),
    "london_uk": SiteLocationPreset("london_uk", "London / UK (51.5°N)", 51.5072, -0.1276, 1.0),
}


@dataclass
class SolarPosition:
    """Instantaneous sun position and unit vector pointing FROM ground TOWARD sun in tent coordinates."""

    lat_deg: float
    lon_deg: float
    month: int
    day: int
    local_hour: float
    utc_offset_h: float
    north_rotation_deg: float
    altitude_deg: float
    azimuth_deg: float  # 0=North, 90=East, 180=South, 270=West
    sun_vec_local: Tuple[float, float, float]  # Unit vector toward sun in tent (X, Y, Z)
    daylight: bool


@dataclass
class ShadeSnapshot:
    """Projected canopy shadow & usable guest-floor coverage at a single solar instant."""

    solar: SolarPosition
    shadow_vertices_m: np.ndarray  # (N, 3) projected vertices on terrain
    shadow_triangles: np.ndarray  # (T, 3) triangle vertex indices
    shadow_hull_2d_m: List[Tuple[float, float]]  # Ordered 2D convex outline for canvas / SVG
    shaded_ground_area_m2: float
    guest_floor_shaded_pct: float  # % of usable tent footprint (W x L) covered by shade
    shadow_centroid_xy_m: Tuple[float, float]
    recommended_drop_side: str  # "none", "south", "west", "east", "north"
    summary: str


@dataclass
class HourlyShadePoint:
    hour: float
    altitude_deg: float
    azimuth_deg: float
    guest_shaded_pct: float
    shaded_area_m2: float


@dataclass
class DailyShadeProfile:
    location_label: str
    month: int
    day: int
    north_rotation_deg: float
    points: List[HourlyShadePoint] = field(default_factory=list)
    mean_daytime_shade_pct: float = 0.0
    min_afternoon_shade_pct: float = 0.0
    worst_hour: float = 17.0
    advisory: str = ""


def _day_of_year(month: int, day: int) -> int:
    mdays = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    m = max(1, min(12, int(month)))
    d = max(1, min(mdays[m - 1], int(day)))
    return sum(mdays[: m - 1]) + d


def compute_solar_position(
    lat_deg: float = 40.4168,
    lon_deg: float = -3.7038,
    month: int = 7,
    day: int = 15,
    local_hour: float = 16.0,
    utc_offset_h: float = 2.0,
    north_rotation_deg: float = 0.0,
) -> SolarPosition:
    """Compute NOAA/Spencer astronomical solar altitude, azimuth, and tent-local sun unit vector.

    Convention:
    - With ``north_rotation_deg == 0``, tent ``+Y`` points True North, ``+X`` points True East, ``+Z`` is Up.
    - Increasing ``north_rotation_deg`` rotates the tent clockwise relative to True North.
    """
    doy = _day_of_year(month, day)
    gamma = 2.0 * math.pi / 365.0 * (doy - 1 + (float(local_hour) - 12.0) / 24.0)

    # Spencer equation of time (minutes) and solar declination (radians)
    eot_min = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2.0 * gamma)
        - 0.040849 * math.sin(2.0 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2.0 * gamma)
        + 0.000907 * math.sin(2.0 * gamma)
        - 0.002697 * math.cos(3.0 * gamma)
        + 0.00148 * math.sin(3.0 * gamma)
    )

    time_offset_min = eot_min + 4.0 * float(lon_deg) - 60.0 * float(utc_offset_h)
    tst_min = float(local_hour) * 60.0 + time_offset_min
    hour_angle_rad = math.radians(tst_min / 4.0 - 180.0)
    lat_rad = math.radians(float(lat_deg))

    sin_alt = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(decl) * math.cos(hour_angle_rad)
    sin_alt = max(-1.0, min(1.0, sin_alt))
    alt_rad = math.asin(sin_alt)
    alt_deg = math.degrees(alt_rad)

    cos_alt = max(1.0e-6, math.cos(alt_rad))
    cos_az = (math.sin(decl) - math.sin(lat_rad) * sin_alt) / (max(1.0e-6, math.cos(lat_rad)) * cos_alt)
    cos_az = max(-1.0, min(1.0, cos_az))
    az_deg = math.degrees(math.acos(cos_az))
    if math.sin(hour_angle_rad) > 0.0:
        az_deg = (360.0 - az_deg) % 360.0

    # World ENU sun vector (E=+X, N=+Y, U=+Z)
    az_rad = math.radians(az_deg)
    sx_w = math.cos(alt_rad) * math.sin(az_rad)
    sy_w = math.cos(alt_rad) * math.cos(az_rad)
    sz_w = math.sin(alt_rad)

    # Transform into tent-local frame rotated clockwise by north_rotation_deg
    th = math.radians(float(north_rotation_deg))
    c_t, s_t = math.cos(th), math.sin(th)
    sx_l = sx_w * c_t - sy_w * s_t
    sy_l = sx_w * s_t + sy_w * c_t
    sz_l = sz_w

    return SolarPosition(
        lat_deg=float(lat_deg),
        lon_deg=float(lon_deg),
        month=int(month),
        day=int(day),
        local_hour=float(local_hour),
        utc_offset_h=float(utc_offset_h),
        north_rotation_deg=float(north_rotation_deg),
        altitude_deg=round(alt_deg, 2),
        azimuth_deg=round(az_deg, 2),
        sun_vec_local=(float(sx_l), float(sy_l), float(sz_l)),
        daylight=(alt_deg > 2.5),
    )


def _convex_hull_2d(points_xy: np.ndarray) -> List[Tuple[float, float]]:
    """Andrew's monotone chain 2D convex hull returning ordered CCW vertices."""
    if len(points_xy) < 3:
        return [(float(p[0]), float(p[1])) for p in points_xy]
    pts = sorted({(round(float(p[0]), 3), round(float(p[1]), 3)) for p in points_xy})
    if len(pts) < 3:
        return pts

    def _cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: List[Tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and _cross(lower[-2], lower[-1], p) <= 0.0:
            lower.pop()
        lower.append(p)
    upper: List[Tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) <= 0.0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _poly_area_2d(hull: Sequence[Tuple[float, float]]) -> float:
    if len(hull) < 3:
        return 0.0
    a = 0.0
    n = len(hull)
    for i in range(n):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return abs(a) * 0.5


def _points_in_triangles_2d(grid_xy: np.ndarray, v0: np.ndarray, v1: np.ndarray, v2: np.ndarray) -> np.ndarray:
    """Vectorized 2D point-in-any-triangle mask across all projected canopy shadow triangles."""
    n_pts = len(grid_xy)
    covered = np.zeros(n_pts, dtype=bool)
    if n_pts == 0 or len(v0) == 0:
        return covered

    px = grid_xy[:, 0]
    py = grid_xy[:, 1]
    # Process in chunks to keep memory tiny even on fine meshes
    for i in range(len(v0)):
        ax, ay = v0[i, 0], v0[i, 1]
        bx, by = v1[i, 0], v1[i, 1]
        cx, cy = v2[i, 0], v2[i, 1]
        # Quick AABB reject per triangle
        min_x = min(ax, bx, cx)
        max_x = max(ax, bx, cx)
        min_y = min(ay, by, cy)
        max_y = max(ay, by, cy)
        cand = (~covered) & (px >= min_x) & (px <= max_x) & (py >= min_y) & (py <= max_y)
        if not np.any(cand):
            continue
        c_idx = np.where(cand)[0]
        qx = px[c_idx]
        qy = py[c_idx]
        d1 = (qx - bx) * (ay - by) - (ax - bx) * (qy - by)
        d2 = (qx - cx) * (by - cy) - (bx - cx) * (qy - cy)
        d3 = (qx - ax) * (cy - ay) - (cx - ax) * (qy - ay)
        has_neg = (d1 < -1.0e-9) | (d2 < -1.0e-9) | (d3 < -1.0e-9)
        has_pos = (d1 > 1.0e-9) | (d2 > 1.0e-9) | (d3 > 1.0e-9)
        inside = ~(has_neg & has_pos)
        if np.any(inside):
            covered[c_idx[inside]] = True
    return covered


def simulate_shade_at_time(
    config,
    result,
    lat_deg: float = 40.4168,
    lon_deg: float = -3.7038,
    month: int = 7,
    day: int = 15,
    local_hour: float = 16.0,
    utc_offset_h: float = 2.0,
    north_rotation_deg: float = 0.0,
) -> ShadeSnapshot:
    """Project the form-found stretch tent canopy onto flat/sloped/rough site terrain along sun rays."""
    solar = compute_solar_position(
        lat_deg=lat_deg,
        lon_deg=lon_deg,
        month=month,
        day=day,
        local_hour=local_hour,
        utc_offset_h=utc_offset_h,
        north_rotation_deg=north_rotation_deg,
    )
    nodes = np.asarray(result.mesh.nodes, dtype=np.float64)
    tris = np.asarray(result.mesh.triangles, dtype=np.int32)
    terrain: SiteTerrainConfig = config.terrain if getattr(config, "terrain", None) else SiteTerrainConfig()

    if not solar.daylight or len(nodes) == 0 or len(tris) == 0:
        return ShadeSnapshot(
            solar=solar,
            shadow_vertices_m=np.zeros((0, 3), dtype=np.float64),
            shadow_triangles=np.zeros((0, 3), dtype=np.int32),
            shadow_hull_2d_m=[],
            shaded_ground_area_m2=0.0,
            guest_floor_shaded_pct=0.0,
            shadow_centroid_xy_m=(0.0, 0.0),
            recommended_drop_side="none",
            summary=f"Sun below horizon ({solar.altitude_deg:.1f}°) at {local_hour:04.1f}h — no direct solar shadow.",
        )

    sx, sy, sz = solar.sun_vec_local
    inv_sz = 1.0 / max(0.05, sz)

    # Project every canopy node along (-sx, -sy, -sz) onto exact terrain z_g(x, y) using 2 vectorized steps
    obstacles = getattr(config, "obstacles", None)
    xy_cur = nodes[:, :2].copy()
    zg = eval_terrain_z_array(xy_cur, terrain, obstacles)
    for _ in range(2):
        dz = np.maximum(0.0, nodes[:, 2] - zg)
        t = dz * inv_sz
        xy_cur = np.column_stack([nodes[:, 0] - sx * t, nodes[:, 1] - sy * t])
        zg = eval_terrain_z_array(xy_cur, terrain, obstacles)
    proj = np.column_stack([xy_cur[:, 0], xy_cur[:, 1], zg + 0.035])  # +35 mm hover prevents Z-fighting

    hull_2d = _convex_hull_2d(proj[:, :2])
    shaded_area = _poly_area_2d(hull_2d)

    # Evaluate exact guest-floor shade coverage inside usable W x L tent footprint
    w_half = max(1.0, float(config.width_m) * 0.48)
    l_half = max(1.0, float(config.length_m) * 0.48)
    gx = np.linspace(-w_half, w_half, 19)
    gy = np.linspace(-l_half, l_half, 19)
    gxx, gyy = np.meshgrid(gx, gy)
    grid_xy = np.column_stack([gxx.ravel(), gyy.ravel()])

    v0 = proj[tris[:, 0], :2]
    v1 = proj[tris[:, 1], :2]
    v2 = proj[tris[:, 2], :2]
    covered = _points_in_triangles_2d(grid_xy, v0, v1, v2)
    shaded_pct = float(np.mean(covered) * 100.0)
    cx = float(np.mean(proj[:, 0]))
    cy = float(np.mean(proj[:, 1]))

    # Recommend which perimeter side to drop/sidewall if direct low-angle sun penetrates guest floor
    drop_side = "none"
    if shaded_pct < 75.0:
        # Sun enters from the side pointed to by (sx, sy)
        if abs(sx) >= abs(sy):
            drop_side = "east" if sx > 0 else "west"
        else:
            drop_side = "north" if sy > 0 else "south"

    hh = int(local_hour)
    mm = int(round((local_hour - hh) * 60.0))
    drop_note = f" | Tip: drop {drop_side.upper()} side" if drop_side != "none" else " | Full guest shade!"
    summary = (
        f"{hh:02d}:{mm:02d} — Sun Alt {solar.altitude_deg:.1f}° · Az {solar.azimuth_deg:.0f}° | "
        f"Guest Floor Shaded: {shaded_pct:.0f}% ({shaded_area:.0f} m²){drop_note}"
    )

    return ShadeSnapshot(
        solar=solar,
        shadow_vertices_m=proj,
        shadow_triangles=tris,
        shadow_hull_2d_m=hull_2d,
        shaded_ground_area_m2=round(shaded_area, 1),
        guest_floor_shaded_pct=round(shaded_pct, 1),
        shadow_centroid_xy_m=(round(cx, 2), round(cy, 2)),
        recommended_drop_side=drop_side,
        summary=summary,
    )


def simulate_daily_shade_profile(
    config,
    result,
    location_label: str = "Madrid / Central Spain",
    lat_deg: float = 40.4168,
    lon_deg: float = -3.7038,
    month: int = 7,
    day: int = 15,
    utc_offset_h: float = 2.0,
    north_rotation_deg: float = 0.0,
    hours: Sequence[float] = (9.0, 11.0, 13.0, 15.0, 17.0, 19.0),
) -> DailyShadeProfile:
    """Evaluate hourly shade coverage across an event day to identify low-sun exposure windows."""
    pts: List[HourlyShadePoint] = []
    for hr in hours:
        snap = simulate_shade_at_time(
            config,
            result,
            lat_deg=lat_deg,
            lon_deg=lon_deg,
            month=month,
            day=day,
            local_hour=float(hr),
            utc_offset_h=utc_offset_h,
            north_rotation_deg=north_rotation_deg,
        )
        pts.append(
            HourlyShadePoint(
                hour=float(hr),
                altitude_deg=snap.solar.altitude_deg,
                azimuth_deg=snap.solar.azimuth_deg,
                guest_shaded_pct=snap.guest_floor_shaded_pct,
                shaded_area_m2=snap.shaded_ground_area_m2,
            )
        )

    day_pts = [p for p in pts if p.altitude_deg > 5.0]
    aft_pts = [p for p in day_pts if 13.0 <= p.hour <= 19.5]
    mean_sh = float(np.mean([p.guest_shaded_pct for p in day_pts])) if day_pts else 0.0
    if aft_pts:
        worst = min(aft_pts, key=lambda p: p.guest_shaded_pct)
        min_aft = worst.guest_shaded_pct
        worst_hr = worst.hour
    elif day_pts:
        worst = min(day_pts, key=lambda p: p.guest_shaded_pct)
        min_aft = worst.guest_shaded_pct
        worst_hr = worst.hour
    else:
        min_aft = 0.0
        worst_hr = 17.0

    if min_aft >= 75.0:
        adv = f"Strong full-day shade protection (mean {mean_sh:.0f}%, afternoon min {min_aft:.0f}% at {worst_hr:.0f}:00)."
    else:
        adv = (
            f"Low-sun afternoon penetration at {worst_hr:.0f}:00 ({min_aft:.0f}% floor shaded) — "
            f"consider lowering sun-facing side to Down/Sidewall or rotating tent orientation."
        )

    return DailyShadeProfile(
        location_label=location_label,
        month=int(month),
        day=int(day),
        north_rotation_deg=float(north_rotation_deg),
        points=pts,
        mean_daytime_shade_pct=round(mean_sh, 1),
        min_afternoon_shade_pct=round(min_aft, 1),
        worst_hour=float(worst_hr),
        advisory=adv,
    )


def clear_3d_shade_overlay(doc) -> None:
    """Remove 3D solar shadow, flat site pad, and sun-ray vector objects from the FreeCAD document."""
    if doc is None:
        return
    for old_name in ("Stretch_ShadeShadow", "Stretch_SunRayVector", "Stretch_FlatSitePad"):
        old_obj = doc.getObject(old_name)
        if old_obj is not None:
            try:
                doc.removeObject(old_name)
            except Exception:
                pass
    try:
        doc.recompute()
    except Exception:
        pass


def update_3d_shade_overlay(doc, study_group, snapshot: ShadeSnapshot, config=None) -> Optional[object]:
    """Create or update the 3D ground shadow projection (Mesh::Feature) and golden sun-ray arrow inside FreeCAD."""
    if doc is None:
        return None

    shadow_name = "Stretch_ShadeShadow"
    ray_name = "Stretch_SunRayVector"
    pad_name = "Stretch_FlatSitePad"
    for old_name in (shadow_name, ray_name, pad_name):
        old_obj = doc.getObject(old_name)
        if old_obj is not None:
            try:
                doc.removeObject(old_name)
            except Exception:
                pass

    if not snapshot.solar.daylight or len(snapshot.shadow_vertices_m) == 0 or len(snapshot.shadow_triangles) == 0:
        doc.recompute()
        return None

    scale = 1000.0
    v_mm = snapshot.shadow_vertices_m * scale
    v_mm = v_mm.copy()
    v_mm[:, 2] += 15.0

    # Ensure existing sloped terrain renders opaque under shadow so Coin3D depth-sorting is crisp
    ground_obj = doc.getObject("SiteGroundSurface")
    if ground_obj is not None and FreeCAD.GuiUp and getattr(ground_obj, "ViewObject", None) is not None:
        try:
            ground_obj.ViewObject.Transparency = 0
        except Exception:
            pass

    # On flat sites without SiteGroundSurface, add an opaque lawn/terrace pad so the shadow reads crisply in 3D
    if ground_obj is None:
        try:
            min_x = float(np.min(v_mm[:, 0]))
            max_x = float(np.max(v_mm[:, 0]))
            min_y = float(np.min(v_mm[:, 1]))
            max_y = float(np.max(v_mm[:, 1]))
            if config is not None:
                pw_mm = (float(config.width_m) + 2.0 * float(config.guy_offset_m) + 4.0) * 500.0
                pl_mm = (float(config.length_m) + 2.0 * float(config.guy_offset_m) + 4.0) * 500.0
                min_x = min(min_x, -pw_mm)
                max_x = max(max_x, pw_mm)
                min_y = min(min_y, -pl_mm)
                max_y = max(max_y, pl_mm)
            pad_margin = 2000.0
            px0, px1 = min_x - pad_margin, max_x + pad_margin
            py0, py1 = min_y - pad_margin, max_y + pad_margin
            pad_face = Part.Face(
                Part.makePolygon(
                    [
                        FreeCAD.Vector(px0, py0, 0.0),
                        FreeCAD.Vector(px1, py0, 0.0),
                        FreeCAD.Vector(px1, py1, 0.0),
                        FreeCAD.Vector(px0, py1, 0.0),
                        FreeCAD.Vector(px0, py0, 0.0),
                    ]
                )
            )
            pad_obj = doc.addObject("Part::Feature", pad_name)
            pad_obj.Label = "Site Lawn / Terrace Reference Pad"
            pad_obj.Shape = pad_face
            if FreeCAD.GuiUp and getattr(pad_obj, "ViewObject", None) is not None:
                pad_obj.ViewObject.ShapeColor = (0.33, 0.44, 0.29, 1.0)
                pad_obj.ViewObject.Transparency = 0
                try:
                    pad_obj.ViewObject.DisplayMode = "Shaded"
                except Exception:
                    pass
            if study_group is not None and hasattr(study_group, "addObject"):
                try:
                    study_group.addObject(pad_obj)
                except Exception:
                    pass
        except Exception:
            pass

    # Build fast Mesh::Feature projected shadow surface
    try:
        import Mesh
    except ImportError:
        Mesh = None

    hh = int(snapshot.solar.local_hour)
    mm = int(round((snapshot.solar.local_hour - hh) * 60.0))
    sh_obj = None

    if Mesh is not None:
        facets = []
        for a, b, c in snapshot.shadow_triangles:
            pa = v_mm[a]
            pb = v_mm[b]
            pc = v_mm[c]
            facets.append(
                [
                    (float(pa[0]), float(pa[1]), float(pa[2])),
                    (float(pb[0]), float(pb[1]), float(pb[2])),
                    (float(pc[0]), float(pc[1]), float(pc[2])),
                ]
            )
        if not facets:
            return None
        sh_obj = doc.addObject("Mesh::Feature", shadow_name)
        sh_obj.Label = f"Solar Shade Projection ({hh:02d}:{mm:02d} · {snapshot.guest_floor_shaded_pct:.0f}%)"
        sh_obj.Mesh = Mesh.Mesh(facets)
        if FreeCAD.GuiUp and getattr(sh_obj, "ViewObject", None) is not None:
            sh_obj.ViewObject.ShapeColor = (0.10, 0.16, 0.28, 1.0)
            sh_obj.ViewObject.Transparency = 0
            try:
                sh_obj.ViewObject.DisplayMode = "Shaded"
            except Exception:
                pass
    else:
        faces = []
        for a, b, c in snapshot.shadow_triangles:
            p0 = FreeCAD.Vector(float(v_mm[a, 0]), float(v_mm[a, 1]), float(v_mm[a, 2]))
            p1 = FreeCAD.Vector(float(v_mm[b, 0]), float(v_mm[b, 1]), float(v_mm[b, 2]))
            p2 = FreeCAD.Vector(float(v_mm[c, 0]), float(v_mm[c, 1]), float(v_mm[c, 2]))
            if p0.distanceToPoint(p1) > 1.0 and p1.distanceToPoint(p2) > 1.0 and p2.distanceToPoint(p0) > 1.0:
                try:
                    faces.append(Part.Face(Part.makePolygon([p0, p1, p2, p0])))
                except Exception:
                    continue
        if not faces:
            return None
        sh_obj = doc.addObject("Part::Feature", shadow_name)
        sh_obj.Label = f"Solar Shade Projection ({hh:02d}:{mm:02d} · {snapshot.guest_floor_shaded_pct:.0f}%)"
        sh_obj.Shape = Part.Compound(faces)
        if FreeCAD.GuiUp and getattr(sh_obj, "ViewObject", None) is not None:
            sh_obj.ViewObject.ShapeColor = (0.10, 0.16, 0.28, 1.0)
            sh_obj.ViewObject.Transparency = 0
            try:
                sh_obj.ViewObject.DisplayMode = "Shaded"
            except Exception:
                pass

    if sh_obj is not None and study_group is not None and hasattr(study_group, "addObject"):
        try:
            study_group.addObject(sh_obj)
        except Exception:
            pass

    # Build golden Sun-Ray direction beacon (cylinder shaft + glowing sun sphere cleanly above canopy apex)
    sx, sy, sz = snapshot.solar.sun_vec_local
    s_vec = FreeCAD.Vector(sx, sy, sz)
    s_vec.normalize()
    pole_top_mm = max((float(p.height_m) for p in getattr(config, "poles", [])), default=5.0) * 1000.0 if config is not None else 5000.0
    max_gnd_mm = float(np.max(v_mm[:, 2])) if len(v_mm) else 0.0
    tip_pt = FreeCAD.Vector(0.0, 0.0, max(pole_top_mm + 2400.0, max_gnd_mm + 5600.0)).add(s_vec * 2000.0)
    sun_pt = tip_pt.add(s_vec * 3600.0)
    ray_dir = tip_pt.sub(sun_pt)
    try:
        sun_orb = Part.makeSphere(520.0, sun_pt)
        shaft = Part.makeCylinder(85.0, ray_dir.Length * 0.76, sun_pt, ray_dir)
        cone_base = sun_pt.add(ray_dir * 0.76)
        cone = Part.makeCone(240.0, 10.0, ray_dir.Length * 0.24, cone_base, ray_dir)
        ray_obj = doc.addObject("Part::Feature", ray_name)
        ray_obj.Label = f"Sun Vector (Alt {snapshot.solar.altitude_deg:.0f}° / Az {snapshot.solar.azimuth_deg:.0f}°)"
        ray_obj.Shape = Part.Compound([sun_orb, shaft, cone])
        if FreeCAD.GuiUp and getattr(ray_obj, "ViewObject", None) is not None:
            ray_obj.ViewObject.ShapeColor = (0.98, 0.78, 0.16, 1.0)
            ray_obj.ViewObject.Transparency = 0
        if study_group is not None and hasattr(study_group, "addObject"):
            try:
                study_group.addObject(ray_obj)
            except Exception:
                pass
    except Exception:
        pass

    doc.recompute()
    return sh_obj


def decompose_modular_pole_stack(height_m: float) -> str:
    """Decompose a stretch tent pole height into standard modular 2.0 m / 1.5 m / 1.0 m / 0.5 m segments."""
    rem = max(0.5, round(float(height_m) * 2.0) / 2.0)
    parts: List[str] = []
    for seg in (2.0, 1.5, 1.0, 0.5):
        cnt = int(rem // (seg - 1.0e-6))
        if cnt > 0:
            parts.append(f"{cnt}×{seg:.1f}m" if cnt > 1 else f"{seg:.1f}m")
            rem = round(rem - cnt * seg, 2)
    return " + ".join(parts) if parts else f"{height_m:.1f}m"


def export_crew_field_sheet_html(
    config,
    result,
    rigging_bom,
    filepath: str,
    shade_snapshot: Optional[ShadeSnapshot] = None,
    daily_profile: Optional[DailyShadeProfile] = None,
    project_title: str = "Stretch Tent Field Rigging & Stakeout Sheet",
) -> str:
    """Export a print-ready Crew Field Rigging Sheet & Stakeout Plan (HTML + scaled SVG plan + hourly shade chart)."""
    w_m = float(config.width_m)
    l_m = float(config.length_m)
    pw_m = float(result.plot_width_m)
    pl_m = float(result.plot_length_m)

    # 1. Build scaled Top-Down SVG Stakeout Plan (with poles, pegs, obstacles, shadow & North compass!)
    svg_w, svg_h = 680.0, 420.0
    pad = 48.0
    span_x = max(8.0, pw_m + 3.0)
    span_y = max(8.0, pl_m + 3.0)
    sc = min((svg_w - 2.0 * pad) / span_x, (svg_h - 2.0 * pad) / span_y)
    cx0, cy0 = svg_w * 0.5, svg_h * 0.5

    def _sx(x_m: float) -> float:
        return cx0 + x_m * sc

    def _sy(y_m: float) -> float:
        return cy0 - y_m * sc

    svg_elems: List[str] = []
    # Outer stakeout plot dashed box
    x_pl = _sx(-0.5 * pw_m)
    y_pl = _sy(0.5 * pl_m)
    svg_elems.append(
        f"<rect x='{x_pl:.1f}' y='{y_pl:.1f}' width='{pw_m * sc:.1f}' height='{pl_m * sc:.1f}' "
        f"fill='none' stroke='#64748b' stroke-width='1.5' stroke-dasharray='6,4'/>"
        f"<text x='{cx0:.1f}' y='{y_pl - 8:.1f}' text-anchor='middle' font-size='11' fill='#94a3b8'>"
        f"Required Stakeout Plot: {pw_m:.1f} m × {pl_m:.1f} m</text>"
    )

    # Projected afternoon shadow polygon (if supplied)
    if shade_snapshot is not None and len(shade_snapshot.shadow_hull_2d_m) >= 3:
        spts = " ".join(f"{_sx(x):.1f},{_sy(y):.1f}" for x, y in shade_snapshot.shadow_hull_2d_m)
        svg_elems.append(
            f"<polygon points='{spts}' fill='#1e3a8a' fill-opacity='0.38' stroke='#60a5fa' stroke-width='1.2' stroke-dasharray='4,3'/>"
        )

    # Canopy footprint rectangle
    x_cn = _sx(-0.5 * w_m)
    y_cn = _sy(0.5 * l_m)
    svg_elems.append(
        f"<rect x='{x_cn:.1f}' y='{y_cn:.1f}' width='{w_m * sc:.1f}' height='{l_m * sc:.1f}' "
        f"fill='#f5e6cc' fill-opacity='0.22' stroke='#38bdf8' stroke-width='2.2'/>"
    )

    # 500 mm Perimeter Side Patches
    for patch in getattr(result, "perimeter_patches", []) or []:
        px0, py0 = float(patch.x_m), float(patch.y_m)
        nx_p, ny_p = float(patch.normal_xy[0]), float(patch.normal_xy[1])
        x0p, y0p = _sx(px0), _sy(py0)
        x1p, y1p = _sx(px0 + 0.34 * nx_p), _sy(py0 + 0.34 * ny_p)
        if patch.role in ("pole_patch", "corner_patch", "coupled_seam"):
            svg_elems.append(f"<line x1='{x0p:.1f}' y1='{y0p:.1f}' x2='{x1p:.1f}' y2='{y1p:.1f}' stroke='#facc15' stroke-width='2.0'/>")
        elif patch.role == "bridle_patch":
            svg_elems.append(f"<line x1='{x0p:.1f}' y1='{y0p:.1f}' x2='{x1p:.1f}' y2='{y1p:.1f}' stroke='#38bdf8' stroke-width='1.3'/>")
        elif patch.role == "ground_tie":
            svg_elems.append(f"<line x1='{x0p:.1f}' y1='{y0p:.1f}' x2='{x1p:.1f}' y2='{y1p:.1f}' stroke='#fb7185' stroke-width='1.3'/>")
        else:
            svg_elems.append(f"<line x1='{x0p:.1f}' y1='{y0p:.1f}' x2='{x1p:.1f}' y2='{y1p:.1f}' stroke='#64748b' stroke-width='0.9'/>")

    # Guy ropes, 3-leg V-bridle windows, O-rings & ground anchor markers
    for idx_a, ac in enumerate(result.anchor_checks, start=1):
        tx, ty = _sx(ac.top_xyz_m[0]), _sy(ac.top_xyz_m[1])
        gx, gy = _sx(ac.ground_xyz_m[0]), _sy(ac.ground_xyz_m[1])
        col = "#fb7185" if ac.anchor_kind == "ground_tie" else ("#f97316" if ac.recommend_two_peg_plate else "#38bdf8")
        if ac.o_ring_xyz_m is not None:
            ox_r, oy_r = _sx(ac.o_ring_xyz_m[0]), _sy(ac.o_ring_xyz_m[1])
            svg_elems.append(f"<line x1='{tx:.1f}' y1='{ty:.1f}' x2='{ox_r:.1f}' y2='{oy_r:.1f}' stroke='#38bdf8' stroke-width='1.2'/>")
            if ac.bridle_left_xyz_m is not None:
                lx_r, ly_r = _sx(ac.bridle_left_xyz_m[0]), _sy(ac.bridle_left_xyz_m[1])
                svg_elems.append(f"<line x1='{lx_r:.1f}' y1='{ly_r:.1f}' x2='{ox_r:.1f}' y2='{oy_r:.1f}' stroke='#38bdf8' stroke-width='1.1'/>")
            if ac.bridle_right_xyz_m is not None:
                rx_r, ry_r = _sx(ac.bridle_right_xyz_m[0]), _sy(ac.bridle_right_xyz_m[1])
                svg_elems.append(f"<line x1='{rx_r:.1f}' y1='{ry_r:.1f}' x2='{ox_r:.1f}' y2='{oy_r:.1f}' stroke='#38bdf8' stroke-width='1.1'/>")
            svg_elems.append(
                f"<line x1='{ox_r:.1f}' y1='{oy_r:.1f}' x2='{gx:.1f}' y2='{gy:.1f}' stroke='#e2e8f0' stroke-width='1.4'/>"
                f"<circle cx='{ox_r:.1f}' cy='{oy_r:.1f}' r='2.5' fill='#0f172a' stroke='#facc15' stroke-width='1.2'/>"
                f"<circle cx='{tx:.1f}' cy='{ty:.1f}' r='4.2' fill='#38bdf8' stroke='#ffffff' stroke-width='1.2'/>"
            )
        else:
            lcol = "#fb7185" if ac.anchor_kind == "ground_tie" else "#cbd5e1"
            svg_elems.append(f"<line x1='{tx:.1f}' y1='{ty:.1f}' x2='{gx:.1f}' y2='{gy:.1f}' stroke='{lcol}' stroke-width='1.2'/>")
        svg_elems.append(f"<circle cx='{gx:.1f}' cy='{gy:.1f}' r='3.5' fill='{col}'/>")

    # Over-canopy 6000 daN Storm Belts
    for sb in getattr(result, "storm_belts", []) or []:
        sx0, sy0 = _sx(sb.start_anchor_xyz_m[0]), _sy(sb.start_anchor_xyz_m[1])
        sx1, sy1 = _sx(sb.end_anchor_xyz_m[0]), _sy(sb.end_anchor_xyz_m[1])
        svg_elems.append(
            f"<line x1='{sx0:.1f}' y1='{sy0:.1f}' x2='{sx1:.1f}' y2='{sy1:.1f}' "
            f"stroke='#f97316' stroke-width='2.0' stroke-dasharray='7,4'/>"
            f"<rect x='{sx0 - 3:.1f}' y='{sy0 - 3:.1f}' width='6' height='6' fill='#f97316'/>"
            f"<rect x='{sx1 - 3:.1f}' y='{sy1 - 3:.1f}' width='6' height='6' fill='#f97316'/>"
        )

    # 1.5 m-inset Side Wall Soldier Poles
    for sp in getattr(result, "soldier_poles", []) or []:
        pxs, pys = _sx(sp.x_m), _sy(sp.y_m)
        svg_elems.append(
            f"<circle cx='{pxs:.1f}' cy='{pys:.1f}' r='5.0' fill='#10b981' stroke='#0f172a' stroke-width='1.3'/>"
            f"<text x='{pxs:.1f}' y='{pys + 13:.1f}' text-anchor='middle' font-size='9' font-weight='700' fill='#6ee7b7'>"
            f"{_html.escape(sp.pole_id)}</text>"
        )

    # Internal poles with labels & status colors
    pole_coords = {p.pole_id: (float(p.x_m), float(p.y_m)) for p in getattr(config, "poles", [])}
    for pc in result.pole_checks:
        if pc.role not in ("king", "queen"):
            continue
        p_xm, p_ym = pole_coords.get(pc.pole_id, (0.0, 0.0))
        px, py = _sx(p_xm), _sy(p_ym)
        pcol = "#fb7185" if pc.stability_status in ("SLIP RISK", "UNLOAD RISK") else ("#f59e0b" if pc.stability_status == "MARGINAL" else "#34d399")
        r_px = 9.0 if pc.role == "king" else 7.0
        svg_elems.append(
            f"<circle cx='{px:.1f}' cy='{py:.1f}' r='{r_px:.1f}' fill='{pcol}' stroke='#0f172a' stroke-width='1.8'/>"
            f"<text x='{px:.1f}' y='{py - r_px - 4:.1f}' text-anchor='middle' font-size='10.5' font-weight='700' fill='#f8fafc'>"
            f"{_html.escape(pc.pole_id)} ({pc.height_m:.1f}m)</text>"
        )

    # Datum origin cross at bottom-left corner of plot (-pw/2, -pl/2)
    ox, oy = _sx(-0.5 * pw_m), _sy(-0.5 * pl_m)
    svg_elems.append(
        f"<circle cx='{ox:.1f}' cy='{oy:.1f}' r='5' fill='#fbbf24' stroke='#0f172a' stroke-width='1.5'/>"
        f"<text x='{ox + 8:.1f}' y='{oy + 14:.1f}' font-size='10' font-weight='700' fill='#fbbf24'>DATUM (0.0, 0.0)</text>"
    )

    # North compass arrow top-right
    n_rot = shade_snapshot.solar.north_rotation_deg if shade_snapshot else 0.0
    nx, ny = svg_w - 42.0, 44.0
    n_rad = math.radians(-n_rot)
    dx_n, dy_n = math.sin(n_rad) * 18.0, -math.cos(n_rad) * 18.0
    svg_elems.append(
        f"<circle cx='{nx:.1f}' cy='{ny:.1f}' r='22' fill='#0f172a' stroke='#475569' stroke-width='1.2'/>"
        f"<line x1='{nx:.1f}' y1='{ny:.1f}' x2='{nx + dx_n:.1f}' y2='{ny + dy_n:.1f}' stroke='#fbbf24' stroke-width='2.5'/>"
        f"<text x='{nx + dx_n * 1.35:.1f}' y='{ny + dy_n * 1.35 + 4:.1f}' text-anchor='middle' font-size='10' font-weight='700' fill='#fbbf24'>N</text>"
    )

    # 2. Pole Stakeout & Modular Stack Table
    pole_rows = []
    for pc in result.pole_checks:
        if pc.role not in ("king", "queen"):
            continue
        p_xm, p_ym = pole_coords.get(pc.pole_id, (0.0, 0.0))
        dx_d = p_xm + 0.5 * pw_m
        dy_d = p_ym + 0.5 * pl_m
        stack = decompose_modular_pole_stack(pc.height_m)
        st_col = "#16a34a" if pc.stability_status == "LOCKED" else ("#d97706" if pc.stability_status == "MARGINAL" else "#dc2626")
        pole_rows.append(
            f"<tr><td><b>{_html.escape(pc.pole_id)}</b> ({pc.role.title()})</td>"
            f"<td><b>{pc.height_m:.2f} m</b></td><td>{_html.escape(stack)}</td>"
            f"<td>({p_xm:+.2f}, {p_ym:+.2f}) m</td>"
            f"<td>({dx_d:.2f}, {dy_d:.2f}) m</td>"
            f"<td>{pc.min_overflow_deg:.1f}° / {pc.slip_ratio:.2f}×</td>"
            f"<td><span style='background:{st_col};color:#fff;padding:2px 7px;border-radius:4px;font-weight:700'>{pc.stability_status}</span></td></tr>"
        )

    # 3. Anchor Stakeout Summary Table
    anchor_rows = []
    for idx_a, ac in enumerate(result.anchor_checks, start=1):
        gx_m, gy_m, gz_m = ac.ground_xyz_m
        dx_d = gx_m + 0.5 * pw_m
        dy_d = gy_m + 0.5 * pl_m
        note = "2-Peg Spreader Plate Recommended" if ac.recommend_two_peg_plate else "Single Stake / Ballast OK"
        anchor_rows.append(
            f"<tr><td>{_html.escape(ac.anchor_id)}</td><td>({dx_d:.2f}, {dy_d:.2f}) m</td>"
            f"<td>{gz_m:+.2f} m</td><td>{ac.guy_tension_kn:.2f} kN ({ac.pullout_kgf:.0f} kgf)</td><td>{note}</td></tr>"
        )

    # 4. Daily Shade SVG Bar Chart (optional)
    shade_card_html = ""
    if daily_profile is not None and daily_profile.points:
        bars = []
        bx = 28.0
        for p in daily_profile.points:
            bh = max(4.0, p.guest_shaded_pct * 0.9)
            bcol = "#34d399" if p.guest_shaded_pct >= 75.0 else ("#fbbf24" if p.guest_shaded_pct >= 50.0 else "#fb7185")
            bars.append(
                f"<rect x='{bx:.1f}' y='{105.0 - bh:.1f}' width='52' height='{bh:.1f}' rx='4' fill='{bcol}'/>"
                f"<text x='{bx + 26:.1f}' y='{99.0 - bh:.1f}' text-anchor='middle' font-size='10.5' font-weight='700' fill='#f8fafc'>{p.guest_shaded_pct:.0f}%</text>"
                f"<text x='{bx + 26:.1f}' y='121' text-anchor='middle' font-size='10' fill='#94a3b8'>{p.hour:02.0f}:00</text>"
            )
            bx += 72.0
        shade_card_html = (
            f"<div class='card'><h2 style='margin-top:0'>Solar Shade Profile — {_html.escape(daily_profile.location_label)} "
            f"({daily_profile.month:02d}/{daily_profile.day:02d} · Orient {daily_profile.north_rotation_deg:.0f}°)</h2>"
            f"<p style='margin:0 0 8px 0;color:#cbd5e1'>{_html.escape(daily_profile.advisory)}</p>"
            f"<svg width='{max(480, int(bx + 20))}' height='132' style='background:#0f172a;border-radius:6px'>{''.join(bars)}</svg></div>"
        )

    # 5. Rigging Kit Packing Summary
    bom_rows = []
    if rigging_bom is not None:
        for item in rigging_bom.bom:
            bom_rows.append(
                f"<tr><td>{_html.escape(item.name)}</td><td><b>{item.quantity}×</b></td>"
                f"<td>{item.unit_wll_kn:.1f} kN</td><td>{item.total_mass_kg:.1f} kg</td></tr>"
            )

    kz = result.knit_zone_summary or {}
    verdict_bg = "#dc2626" if result.any_pole_slip_risk else "#16a34a"
    verdict_txt = "ADJUST POLE SPACING / TENSION" if result.any_pole_slip_risk else "APPROVED FOR FIELD RIGGING"

    doc_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{_html.escape(project_title)}</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#0f172a;color:#e2e8f0;margin:24px;line-height:1.45}}
.card{{background:#1e293b;border-radius:10px;padding:16px 20px;margin-bottom:16px;page-break-inside:avoid}}
table{{width:100%;border-collapse:collapse;font-size:12.5px}}
th,td{{padding:6px 9px;border-bottom:1px solid #334155;text-align:left}}
th{{background:#0f172a;color:#93c5fd}}
@media print{{body{{background:#fff;color:#0f172a}} .card{{background:#f8fafc;border:1px solid #cbd5e1}} th{{background:#e2e8f0;color:#0f172a}}}}
</style></head><body>
<div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center">
    <h1 style="margin:0">{_html.escape(project_title)}</h1>
    <span style="background:{verdict_bg};color:#fff;padding:5px 12px;border-radius:6px;font-weight:700">{verdict_txt}</span>
  </div>
  <p style="margin:8px 0 0 0;color:#94a3b8">
    Canopy: <strong style="color:#f8fafc">{w_m:.1f} × {l_m:.1f} m</strong> &bull;
    Stakeout Plot: <strong style="color:#38bdf8">{pw_m:.1f} × {pl_m:.1f} m</strong> &bull;
    Knit Lock-Up: <strong style="color:#facc15">{kz.get('locked_pct', 0.0):.0f}%</strong> (Peak {result.peak_stretch_pct:.1f}%) &bull;
    Max Peg Pullout: <strong style="color:#fb923c">{result.max_peg_pullout_kgf:.0f} kgf</strong> &bull;
    Capacity: <strong style="color:#f8fafc">{result.seated_dinner_pax} seated / {result.cocktail_pax} cocktail</strong>
  </p>
</div>
<div class="card">
  <h2 style="margin-top:0">Scaled Top-Down Stakeout &amp; Shade Plan (Tape-Measure Datum at Bottom-Left)</h2>
  <svg width="{svg_w:.0f}" height="{svg_h:.0f}" style="background:#0f172a;border-radius:6px;display:block">{''.join(svg_elems)}</svg>
</div>
{shade_card_html}
<div class="card">
  <h2 style="margin-top:0">Internal Push-Up Pole Stack &amp; Stakeout Coordinates</h2>
  <table><thead><tr><th>Pole</th><th>Height</th><th>Modular Pole Stack</th><th>Center XY</th><th>From Datum (0,0)</th><th>Overflow / Slip</th><th>Status</th></tr></thead>
  <tbody>{''.join(pole_rows)}</tbody></table>
</div>
<div class="card">
  <h2 style="margin-top:0">Perimeter Anchor / Peg Stakeout List ({len(result.anchor_checks)} Anchors)</h2>
  <table><thead><tr><th>Anchor</th><th>From Datum (0,0)</th><th>Ground Z</th><th>Tension</th><th>Crew Hardware Note</th></tr></thead>
  <tbody>{''.join(anchor_rows)}</tbody></table>
</div>
<div class="card">
  <h2 style="margin-top:0">Truck Loadout — Rigging Hardware BOM</h2>
  <table><thead><tr><th>Component</th><th>Qty</th><th>Unit WLL</th><th>Total Mass</th></tr></thead>
  <tbody>{''.join(bom_rows)}</tbody></table>
</div>
<div class="card">
  <h2 style="margin-top:0">3-Stage Crew Field Erection Checklist</h2>
  <ol style="margin:0;padding-left:20px">
    <li><b>Stage 1 — Flat Lay &amp; Perimeter Staking:</b> Mark Datum (0,0), lay fabric flat with corners aligned, drive stakes / place ballast at all {len(result.anchor_checks)} anchor coordinates (use 2-peg spreader plates on flagged high-tension corners).</li>
    <li><b>Stage 2 — Push-Up Poles &amp; Overflow Verification:</b> Assemble modular King/Queen pole stacks, seat 250 mm mushroom domes cleanly under fabric, verify ≥ 5.0 m pole-to-pole spacing and ≥ 12° overflow wrap on all four quadrants.</li>
    <li><b>Stage 3 — Ratchet Tensioning &amp; Lock-Up Check:</b> Tension perimeter ratchets symmetrically until knitted membrane enters its stiff ~18–20% lock-up zone, verify rain drainage valleys have zero ponding pockets, and tension storm belts if forecast gusts exceed 60 km/h.</li>
  </ol>
</div>
</body></html>"""
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return filepath
