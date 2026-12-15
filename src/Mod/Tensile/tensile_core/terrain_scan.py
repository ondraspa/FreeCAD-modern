# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   FreeCAD-modern Tensile Workbench - Scanned Terrain & Auto-Fit Engine  *
# ***************************************************************************
"""Scanned 3D terrain importer (OBJ/STL/PLY/XYZ/ASC/FreeCAD), CorelDRAW-style
reference rescaling (2-point known distance & proportional W×L×H sizing),
and automatic physics-backed stretch-tent terrain fitting.

Pure Python + NumPy core module (zero Qt/GUI imports).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
import struct
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np


# ---------------------------------------------------------------------------
# 1. Scanned Terrain Heightfield Data Model & Fast Vectorized Evaluation
# ---------------------------------------------------------------------------

@dataclass
class ScannedTerrainData:
    """Compact JSON-serializable scanned terrain heightfield with CorelDRAW-style scale & transform state."""

    source_name: str = "Scanned Terrain"
    x_min_m: float = -15.0
    x_max_m: float = 15.0
    y_min_m: float = -15.0
    y_max_m: float = 15.0
    z_grid: List[List[float]] = field(default_factory=list)  # shape (ny, nx), meters
    offset_x_m: float = 0.0
    offset_y_m: float = 0.0
    offset_z_m: float = 0.0
    yaw_deg: float = 0.0
    total_scale_x: float = 1.0
    total_scale_y: float = 1.0
    total_scale_z: float = 1.0
    point_count: int = 0
    calibration_note: str = "Unscaled (1.000×)"

    @property
    def width_m(self) -> float:
        return max(1.0e-6, float(self.x_max_m) - float(self.x_min_m))

    @property
    def length_m(self) -> float:
        return max(1.0e-6, float(self.y_max_m) - float(self.y_min_m))

    @property
    def z_min_m(self) -> float:
        if not self.z_grid:
            return 0.0
        arr = np.asarray(self.z_grid, dtype=np.float64)
        return float(np.min(arr)) + float(self.offset_z_m)

    @property
    def z_max_m(self) -> float:
        if not self.z_grid:
            return 0.0
        arr = np.asarray(self.z_grid, dtype=np.float64)
        return float(np.max(arr)) + float(self.offset_z_m)

    @property
    def relief_m(self) -> float:
        return max(0.0, self.z_max_m - self.z_min_m)

    def to_dict(self) -> Dict[str, Any]:
        z_rounded = [[round(float(v), 4) for v in row] for row in self.z_grid]
        return {
            "source_name": self.source_name,
            "x_min_m": round(float(self.x_min_m), 4),
            "x_max_m": round(float(self.x_max_m), 4),
            "y_min_m": round(float(self.y_min_m), 4),
            "y_max_m": round(float(self.y_max_m), 4),
            "z_grid": z_rounded,
            "offset_x_m": round(float(self.offset_x_m), 4),
            "offset_y_m": round(float(self.offset_y_m), 4),
            "offset_z_m": round(float(self.offset_z_m), 4),
            "yaw_deg": round(float(self.yaw_deg), 2),
            "total_scale_x": round(float(self.total_scale_x), 6),
            "total_scale_y": round(float(self.total_scale_y), 6),
            "total_scale_z": round(float(self.total_scale_z), 6),
            "point_count": int(self.point_count),
            "calibration_note": str(self.calibration_note),
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> Optional["ScannedTerrainData"]:
        if not isinstance(d, dict) or not d.get("z_grid"):
            return None
        return cls(
            source_name=str(d.get("source_name", "Scanned Terrain")),
            x_min_m=float(d.get("x_min_m", -15.0)),
            x_max_m=float(d.get("x_max_m", 15.0)),
            y_min_m=float(d.get("y_min_m", -15.0)),
            y_max_m=float(d.get("y_max_m", 15.0)),
            z_grid=[[float(v) for v in row] for row in d["z_grid"]],
            offset_x_m=float(d.get("offset_x_m", 0.0)),
            offset_y_m=float(d.get("offset_y_m", 0.0)),
            offset_z_m=float(d.get("offset_z_m", 0.0)),
            yaw_deg=float(d.get("yaw_deg", 0.0)),
            total_scale_x=float(d.get("total_scale_x", 1.0)),
            total_scale_y=float(d.get("total_scale_y", 1.0)),
            total_scale_z=float(d.get("total_scale_z", 1.0)),
            point_count=int(d.get("point_count", 0)),
            calibration_note=str(d.get("calibration_note", "Unscaled (1.000×)")),
        )


def _as_scan_obj(scan: Any) -> Optional[ScannedTerrainData]:
    if isinstance(scan, ScannedTerrainData):
        return scan
    if isinstance(scan, dict):
        return ScannedTerrainData.from_dict(scan)
    return None


def eval_scanned_z_array(xy: np.ndarray, scan: Any) -> np.ndarray:
    """Fast vectorized bilinear ground elevation query z(x, y) in meters on a ScannedTerrainData heightfield."""
    xy_arr = np.asarray(xy, dtype=np.float64)
    n_pts = len(xy_arr)
    if n_pts == 0:
        return np.zeros(0, dtype=np.float64)

    sd = _as_scan_obj(scan)
    if sd is None or not sd.z_grid:
        return np.zeros(n_pts, dtype=np.float64)

    zg = np.asarray(sd.z_grid, dtype=np.float64)
    ny, nx = zg.shape
    if ny < 2 or nx < 2:
        return np.full(n_pts, float(zg[0, 0]) + float(sd.offset_z_m), dtype=np.float64)

    # Transform world (x, y) -> scan local frame (inverse translation + inverse yaw)
    dx = xy_arr[:, 0] - float(sd.offset_x_m)
    dy = xy_arr[:, 1] - float(sd.offset_y_m)
    if abs(sd.yaw_deg) > 1.0e-5:
        rad = math.radians(-float(sd.yaw_deg))
        c, s = math.cos(rad), math.sin(rad)
        lx = c * dx - s * dy
        ly = s * dx + c * dy
    else:
        lx, ly = dx, dy

    x0, x1 = float(sd.x_min_m), float(sd.x_max_m)
    y0, y1 = float(sd.y_min_m), float(sd.y_max_m)
    u = np.clip((lx - x0) / max(x1 - x0, 1.0e-9), 0.0, 1.0) * (nx - 1)
    v = np.clip((ly - y0) / max(y1 - y0, 1.0e-9), 0.0, 1.0) * (ny - 1)

    ix0 = np.clip(np.floor(u).astype(np.int32), 0, nx - 2)
    iy0 = np.clip(np.floor(v).astype(np.int32), 0, ny - 2)
    fx = u - ix0
    fy = v - iy0

    z00 = zg[iy0, ix0]
    z10 = zg[iy0, ix0 + 1]
    z01 = zg[iy0 + 1, ix0]
    z11 = zg[iy0 + 1, ix0 + 1]
    z_interp = (
        z00 * (1.0 - fx) * (1.0 - fy)
        + z10 * fx * (1.0 - fy)
        + z01 * (1.0 - fx) * fy
        + z11 * fx * fy
    )
    return z_interp + float(sd.offset_z_m)


def eval_scanned_z(x_m: float, y_m: float, scan: Any) -> float:
    return float(eval_scanned_z_array(np.array([[x_m, y_m]], dtype=np.float64), scan)[0])


# ---------------------------------------------------------------------------
# 2. Multi-Format 3D Scan Parsers (OBJ, STL, PLY, XYZ/CSV/PTS/ASC, FreeCAD)
# ---------------------------------------------------------------------------

def _parse_obj_points(path: str) -> np.ndarray:
    pts: List[Tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v ") or line.startswith("v\t"):
                parts = line.split()
                if len(parts) >= 4:
                    try:
                        pts.append((float(parts[1]), float(parts[2]), float(parts[3])))
                    except ValueError:
                        continue
    if not pts:
        raise ValueError(f"No vertices ('v x y z') found in OBJ file: {path}")
    return np.asarray(pts, dtype=np.float64)


def _parse_stl_points(path: str) -> np.ndarray:
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < 84:
        raise ValueError(f"STL file too small: {path}")

    # Distinguish binary vs ASCII STL cleanly (binary size == 84 + 50 * n_tris)
    n_tris_bin = struct.unpack("<I", raw[80:84])[0]
    if 84 + n_tris_bin * 50 == len(raw) and n_tris_bin > 0:
        dt = np.dtype([
            ("normal", "<f4", (3,)),
            ("v0", "<f4", (3,)),
            ("v1", "<f4", (3,)),
            ("v2", "<f4", (3,)),
            ("attr", "<u2"),
        ])
        arr = np.frombuffer(raw[84:], dtype=dt, count=n_tris_bin)
        pts = np.vstack([arr["v0"], arr["v1"], arr["v2"]]).astype(np.float64)
        return pts

    # ASCII STL
    pts_list: List[Tuple[float, float, float]] = []
    for line in raw.decode("utf-8", errors="ignore").splitlines():
        s = line.strip()
        if s.startswith("vertex "):
            parts = s.split()
            if len(parts) >= 4:
                try:
                    pts_list.append((float(parts[1]), float(parts[2]), float(parts[3])))
                except ValueError:
                    continue
    if not pts_list:
        raise ValueError(f"No vertices found in STL file: {path}")
    return np.asarray(pts_list, dtype=np.float64)


def _parse_ply_points(path: str) -> np.ndarray:
    ply_types = {
        "char": ("b", 1), "int8": ("b", 1),
        "uchar": ("B", 1), "uint8": ("B", 1),
        "short": ("h", 2), "int16": ("h", 2),
        "ushort": ("H", 2), "uint16": ("H", 2),
        "int": ("i", 4), "int32": ("i", 4),
        "uint": ("I", 4), "uint32": ("I", 4),
        "float": ("f", 4), "float32": ("f", 4),
        "double": ("d", 8), "float64": ("d", 8),
    }
    fmt = "ascii"
    n_verts = 0
    in_vertex = False
    v_props: List[Tuple[str, str]] = []
    header_end_pos = 0

    with open(path, "rb") as f:
        while True:
            line_b = f.readline()
            if not line_b:
                break
            line = line_b.decode("utf-8", errors="ignore").strip()
            if line.startswith("format "):
                parts = line.split()
                if len(parts) >= 2:
                    fmt = parts[1].lower()
            elif line.startswith("element "):
                parts = line.split()
                if len(parts) >= 3 and parts[1] == "vertex":
                    n_verts = int(parts[2])
                    in_vertex = True
                else:
                    in_vertex = False
            elif line.startswith("property ") and in_vertex:
                parts = line.split()
                if len(parts) >= 3 and parts[1] != "list":
                    v_props.append((parts[2], parts[1]))
            elif line == "end_header":
                header_end_pos = f.tell()
                break

        if n_verts <= 0 or not v_props:
            raise ValueError(f"Invalid PLY vertex header in: {path}")

        prop_names = [p[0] for p in v_props]
        if not all(k in prop_names for k in ("x", "y", "z")):
            raise ValueError(f"PLY vertex properties missing x/y/z in: {path}")
        ix, iy, iz = prop_names.index("x"), prop_names.index("y"), prop_names.index("z")

        if fmt == "ascii":
            pts_list: List[Tuple[float, float, float]] = []
            for _ in range(n_verts):
                lb = f.readline()
                if not lb:
                    break
                parts = lb.decode("utf-8", errors="ignore").split()
                if len(parts) > max(ix, iy, iz):
                    pts_list.append((float(parts[ix]), float(parts[iy]), float(parts[iz])))
            return np.asarray(pts_list, dtype=np.float64)

        endian = "<" if "little" in fmt else ">"
        dt_fields = []
        for idx_p, (pname, ptype) in enumerate(v_props):
            code, _sz = ply_types.get(ptype.lower(), ("f", 4))
            dt_fields.append((f"p{idx_p}_{pname}", endian + code))
        dt = np.dtype(dt_fields)
        f.seek(header_end_pos)
        arr = np.fromfile(f, dtype=dt, count=n_verts)
        pts = np.column_stack([
            arr[f"p{ix}_x"].astype(np.float64),
            arr[f"p{iy}_y"].astype(np.float64),
            arr[f"p{iz}_z"].astype(np.float64),
        ])
        return pts


def _parse_asc_esri_grid(path: str) -> Optional[Tuple[np.ndarray, float, float, float, float]]:
    """Parse ESRI ASCII Grid (.asc) DEM directly if header matches `ncols` + `nrows`."""
    meta: Dict[str, float] = {}
    data_lines: List[str] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            parts = s.split()
            k = parts[0].lower()
            if k in ("ncols", "nrows", "xllcorner", "yllcorner", "xllcenter", "yllcenter", "cellsize", "nodata_value") and len(parts) >= 2:
                try:
                    meta[k] = float(parts[1])
                    continue
                except ValueError:
                    pass
            data_lines.append(s)

    if "ncols" not in meta or "nrows" not in meta or "cellsize" not in meta:
        return None
    ncols = int(meta["ncols"])
    nrows = int(meta["nrows"])
    cs = float(meta["cellsize"])
    xll = float(meta.get("xllcorner", meta.get("xllcenter", 0.0)))
    yll = float(meta.get("yllcorner", meta.get("yllcenter", 0.0)))
    nodata = meta.get("nodata_value", -9999.0)

    vals = np.fromstring(" ".join(data_lines), sep=" ", dtype=np.float64)
    if vals.size < ncols * nrows:
        return None
    grid = vals[: ncols * nrows].reshape((nrows, ncols))
    # ESRI grid row 0 is North (ymax) -> flip vertically so row 0 is South (ymin)
    grid = np.flipud(grid)
    mask_nd = np.isclose(grid, nodata) | ~np.isfinite(grid)
    if np.any(mask_nd):
        valid_med = float(np.median(grid[~mask_nd])) if np.any(~mask_nd) else 0.0
        grid = np.where(mask_nd, valid_med, grid)
    return grid, xll, xll + (ncols - 1) * cs, yll, yll + (nrows - 1) * cs


def _parse_xyz_points(path: str) -> np.ndarray:
    pts: List[Tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("//"):
                continue
            parts = s.replace(",", " ").replace(";", " ").split()
            if len(parts) < 3:
                continue
            try:
                x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
                if math.isfinite(x) and math.isfinite(y) and math.isfinite(z):
                    pts.append((x, y, z))
            except ValueError:
                continue
    if not pts:
        raise ValueError(f"No valid 3D XYZ coordinates found in file: {path}")
    return np.asarray(pts, dtype=np.float64)


def rasterize_points_to_scanned_terrain(
    points_xyz: np.ndarray,
    source_name: str = "Scanned Terrain",
    grid_res: int = 56,
    up_axis: str = "z",
    auto_center: bool = True,
    auto_zero_z: bool = True,
) -> ScannedTerrainData:
    """Convert raw 3D scanned points (N, 3) into a hole-filled, bilinear-ready ScannedTerrainData heightfield."""
    pts = np.asarray(points_xyz, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[1] < 3 or len(pts) < 4:
        raise ValueError("Scanned terrain requires at least 4 valid 3D (x, y, z) points.")
    pts = pts[:, :3]
    valid_mask = np.all(np.isfinite(pts), axis=1)
    pts = pts[valid_mask]
    if len(pts) < 4:
        raise ValueError("Scanned terrain contains fewer than 4 finite points.")

    # Handle Y-up scans (common from Polycam / iPhone LiDAR / Unity / glTF)
    ua = (up_axis or "z").lower()
    if ua == "y":
        pts = np.column_stack([pts[:, 0], -pts[:, 2], pts[:, 1]])
    elif ua == "auto":
        spans = np.ptp(pts, axis=0)
        # If Y span is noticeably smaller than Z span (< 0.45×), likely Y-up photogrammetry scan
        if spans[1] < 0.45 * max(spans[0], spans[2]) and spans[2] > 2.0 * spans[1]:
            pts = np.column_stack([pts[:, 0], -pts[:, 2], pts[:, 1]])

    # Downsample ultra-dense LiDAR scans (> 180k points) deterministically for fast rasterization
    n_orig = len(pts)
    if n_orig > 180000:
        stride = max(1, n_orig // 180000)
        pts = pts[::stride]

    x_min, y_min = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
    x_max, y_max = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
    span_x = max(x_max - x_min, 1.0e-3)
    span_y = max(y_max - y_min, 1.0e-3)

    # Preserve approximate cell aspect ratio while capping resolution to keep JSON snappy
    base_res = max(16, min(72, int(grid_res)))
    if span_x >= span_y:
        nx = base_res
        ny = max(16, min(base_res, int(round(base_res * (span_y / span_x)))))
    else:
        ny = base_res
        nx = max(16, min(base_res, int(round(base_res * (span_x / span_y)))))

    # Bin points onto grid cells using vectorized accumulation
    ix = np.clip(np.round((pts[:, 0] - x_min) / span_x * (nx - 1)).astype(np.int32), 0, nx - 1)
    iy = np.clip(np.round((pts[:, 1] - y_min) / span_y * (ny - 1)).astype(np.int32), 0, ny - 1)
    flat_idx = iy * nx + ix

    z_sum = np.zeros(nx * ny, dtype=np.float64)
    z_cnt = np.zeros(nx * ny, dtype=np.int32)
    np.add.at(z_sum, flat_idx, pts[:, 2])
    np.add.at(z_cnt, flat_idx, 1)

    known = (z_cnt > 0).reshape((ny, nx))
    zg = np.zeros((ny, nx), dtype=np.float64)
    zg[known] = z_sum.reshape((ny, nx))[known] / z_cnt.reshape((ny, nx))[known]

    # Smooth iterative harmonic hole-filling for sparse LiDAR / photogrammetry gaps
    if not np.all(known):
        # Seed unknown cells with global median then diffuse from known boundary cells
        global_med = float(np.median(zg[known])) if np.any(known) else 0.0
        zg[~known] = global_med
        filled = known.copy()
        max_iters = max(nx, ny) * 2
        for _ in range(max_iters):
            if np.all(filled):
                break
            nb_sum = np.zeros_like(zg)
            nb_cnt = np.zeros_like(zg)
            for dy_s, dx_s in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                y_src = slice(max(0, -dy_s), ny - max(0, dy_s))
                x_src = slice(max(0, -dx_s), nx - max(0, dx_s))
                y_dst = slice(max(0, dy_s), ny - max(0, -dy_s))
                x_dst = slice(max(0, dx_s), nx - max(0, -dx_s))
                m_src = filled[y_src, x_src]
                nb_sum[y_dst, x_dst] += np.where(m_src, zg[y_src, x_src], 0.0)
                nb_cnt[y_dst, x_dst] += m_src.astype(np.float64)
            grow = (~filled) & (nb_cnt > 0)
            if not np.any(grow):
                break
            zg[grow] = nb_sum[grow] / nb_cnt[grow]
            filled[grow] = True

        # Light 8-iteration Laplacian relaxation strictly on previously missing cells for C1 smoothness
        hole_mask = ~known
        for _ in range(8):
            avg = zg.copy()
            avg[1:-1, 1:-1] = 0.25 * (zg[:-2, 1:-1] + zg[2:, 1:-1] + zg[1:-1, :-2] + zg[1:-1, 2:])
            zg[hole_mask] = avg[hole_mask]

    if auto_center:
        cx = 0.5 * (x_min + x_max)
        cy = 0.5 * (y_min + y_max)
        x_min -= cx
        x_max -= cx
        y_min -= cy
        y_max -= cy

    if auto_zero_z:
        z_center = float(zg[ny // 2, nx // 2])
        zg = zg - z_center

    return ScannedTerrainData(
        source_name=source_name,
        x_min_m=x_min,
        x_max_m=x_max,
        y_min_m=y_min,
        y_max_m=y_max,
        z_grid=zg.tolist(),
        offset_x_m=0.0,
        offset_y_m=0.0,
        offset_z_m=0.0,
        yaw_deg=0.0,
        total_scale_x=1.0,
        total_scale_y=1.0,
        total_scale_z=1.0,
        point_count=n_orig,
        calibration_note="Imported raw (1.000×)",
    )


def load_scanned_terrain_file(
    path: str,
    *,
    grid_res: int = 56,
    up_axis: str = "auto",
    unit_scale: float = 1.0,
    auto_center: bool = True,
    auto_zero_z: bool = True,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> ScannedTerrainData:
    """Load a scanned 3D terrain file (OBJ, STL, PLY, XYZ, CSV, PTS, ASC) into a ScannedTerrainData heightfield."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Terrain scan file not found: {path}")

    fname = os.path.basename(path)
    ext = os.path.splitext(fname)[1].lower()
    if progress_cb is not None:
        progress_cb(12, f"Reading scanned terrain '{fname}' ({ext or 'raw'})...")

    if ext == ".asc":
        esri = _parse_asc_esri_grid(path)
        if esri is not None:
            grid, x0, x1, y0, y1 = esri
            if unit_scale != 1.0:
                grid = grid * unit_scale
                x0, x1, y0, y1 = x0 * unit_scale, x1 * unit_scale, y0 * unit_scale, y1 * unit_scale
            # Resample cleanly to target grid_res if larger
            ny_in, nx_in = grid.shape
            if max(ny_in, nx_in) > grid_res:
                ys = np.linspace(0, ny_in - 1, min(ny_in, grid_res)).astype(np.int32)
                xs = np.linspace(0, nx_in - 1, min(nx_in, grid_res)).astype(np.int32)
                grid = grid[np.ix_(ys, xs)]
            if auto_center:
                cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
                x0, x1, y0, y1 = x0 - cx, x1 - cx, y0 - cy, y1 - cy
            if auto_zero_z:
                grid = grid - float(grid[grid.shape[0] // 2, grid.shape[1] // 2])
            if progress_cb is not None:
                progress_cb(100, f"Loaded ESRI DEM '{fname}': {x1 - x0:.2f} × {y1 - y0:.2f} m.")
            return ScannedTerrainData(
                source_name=fname,
                x_min_m=x0,
                x_max_m=x1,
                y_min_m=y0,
                y_max_m=y1,
                z_grid=grid.tolist(),
                point_count=int(ny_in * nx_in),
                calibration_note=f"ESRI Grid ({unit_scale:.4g}×)",
            )

    if ext == ".obj":
        pts = _parse_obj_points(path)
    elif ext == ".stl":
        pts = _parse_stl_points(path)
    elif ext == ".ply":
        pts = _parse_ply_points(path)
    else:
        pts = _parse_xyz_points(path)

    if unit_scale != 1.0:
        pts = pts * float(unit_scale)

    if progress_cb is not None:
        progress_cb(55, f"Parsed {len(pts):,} raw 3D scan points — rasterizing & hole-filling heightfield...")

    scan = rasterize_points_to_scanned_terrain(
        pts,
        source_name=fname,
        grid_res=grid_res,
        up_axis=up_axis,
        auto_center=auto_center,
        auto_zero_z=auto_zero_z,
    )
    if progress_cb is not None:
        progress_cb(
            100,
            f"Terrain ready: {scan.width_m:.2f} × {scan.length_m:.2f} m, relief {scan.relief_m:.2f} m ({scan.point_count:,} pts).",
        )
    return scan


def load_scanned_terrain_from_freecad_object(
    obj: Any,
    *,
    grid_res: int = 56,
    auto_center: bool = True,
    auto_zero_z: bool = True,
) -> ScannedTerrainData:
    """Extract a ScannedTerrainData heightfield from any FreeCAD Mesh::Feature or Part::Feature (mm -> m)."""
    pts_mm: List[Tuple[float, float, float]] = []
    if hasattr(obj, "Mesh") and getattr(obj.Mesh, "CountPoints", 0) > 0:
        pts_mm = [(float(p.x), float(p.y), float(p.z)) for p in obj.Mesh.Points]
    elif hasattr(obj, "Shape") and not obj.Shape.isNull():
        verts, _tris = obj.Shape.tessellate(50.0)
        pts_mm = [(float(v.x), float(v.y), float(v.z)) for v in verts]
    else:
        raise ValueError(f"Selected object '{getattr(obj, 'Label', obj)}' has no Mesh or Shape geometry.")

    pts_m = np.asarray(pts_mm, dtype=np.float64) * 0.001
    return rasterize_points_to_scanned_terrain(
        pts_m,
        source_name=str(getattr(obj, "Label", getattr(obj, "Name", "FreeCAD Terrain"))),
        grid_res=grid_res,
        up_axis="z",
        auto_center=auto_center,
        auto_zero_z=auto_zero_z,
    )


def generate_sample_scanned_terrain(
    preset: str = "vineyard_hillside",
    *,
    grid_res: int = 48,
) -> ScannedTerrainData:
    """Create a realistic synthetic LiDAR-style venue terrain scan for testing, demos & calibration."""
    xs = np.linspace(-18.0, 18.0, grid_res)
    ys = np.linspace(-15.0, 15.0, grid_res)
    X, Y = np.meshgrid(xs, ys)
    if preset == "courtyard_terrace":
        # Two-level stone courtyard terrace with gentle drainage slope + garden berm
        Z = (
            0.035 * X
            - 0.025 * Y
            + 0.65 * (0.5 + 0.5 * np.tanh((X - 5.5) / 0.55))
            + 0.22 * np.exp(-((X + 9.0) ** 2 + (Y - 5.0) ** 2) / 14.0)
        )
        name = "Demo Scan — Stone Courtyard Terrace (36×30 m)"
    else:
        # Vineyard hillside with gently flatter clearing offset slightly at (-2.5, +1.5)
        Z = (
            0.075 * X
            + 0.045 * Y
            + 0.35 * np.sin(0.22 * X + 0.18 * Y)
            + 0.28 * np.exp(-((X - 9.5) ** 2 + (Y + 6.5) ** 2) / 16.0)
            - 0.20 * np.exp(-((X + 2.0) ** 2 + (Y - 1.0) ** 2) / 38.0)
        )
        name = "Demo Scan — Vineyard Hillside Venue (36×30 m)"

    Z = Z - float(Z[grid_res // 2, grid_res // 2])
    return ScannedTerrainData(
        source_name=name,
        x_min_m=float(xs[0]),
        x_max_m=float(xs[-1]),
        y_min_m=float(ys[0]),
        y_max_m=float(ys[-1]),
        z_grid=Z.tolist(),
        point_count=int(grid_res * grid_res),
        calibration_note="Demo LiDAR Scan (1.000×)",
    )


# ---------------------------------------------------------------------------
# 3. CorelDRAW-Style Reference Rescaling & Transform Operations
# ---------------------------------------------------------------------------

def rescale_terrain_by_factor(
    scan: ScannedTerrainData,
    factor_x: float,
    factor_y: Optional[float] = None,
    factor_z: Optional[float] = None,
    note: str = "",
) -> Tuple[float, float, float]:
    """Scale the entire scanned terrain about its center (x_c, y_c, z=0) by (fx, fy, fz)."""
    fx = float(factor_x)
    fy = float(fx if factor_y is None else factor_y)
    fz = float(fx if factor_z is None else factor_z)
    if fx <= 1.0e-6 or fy <= 1.0e-6 or fz <= 1.0e-6:
        raise ValueError("Scale factor must be strictly positive.")

    cx = 0.5 * (scan.x_min_m + scan.x_max_m)
    cy = 0.5 * (scan.y_min_m + scan.y_max_m)
    scan.x_min_m = cx + (scan.x_min_m - cx) * fx
    scan.x_max_m = cx + (scan.x_max_m - cx) * fx
    scan.y_min_m = cy + (scan.y_min_m - cy) * fy
    scan.y_max_m = cy + (scan.y_max_m - cy) * fy
    scan.offset_x_m *= fx
    scan.offset_y_m *= fy
    scan.offset_z_m *= fz

    if scan.z_grid:
        zg = np.asarray(scan.z_grid, dtype=np.float64) * fz
        scan.z_grid = zg.tolist()

    scan.total_scale_x *= fx
    scan.total_scale_y *= fy
    scan.total_scale_z *= fz
    scan.calibration_note = note or f"Scaled ×({fx:.4g}, {fy:.4g}, {fz:.4g}) [total {scan.total_scale_x:.4g}×]"
    return fx, fy, fz


def rescale_terrain_by_two_points(
    scan: ScannedTerrainData,
    p1_xy_m: Tuple[float, float],
    p2_xy_m: Tuple[float, float],
    real_distance_m: float,
    *,
    include_z_in_measure: bool = False,
    scale_z: bool = True,
) -> float:
    """CorelDRAW / CAD 2-Point Known-Size Rescale: set the true real-world distance between two picked points.

    Returns the applied uniform scale factor ``real_distance_m / measured_distance``.
    """
    real_d = float(real_distance_m)
    if real_d <= 1.0e-4:
        raise ValueError("Real-world reference distance must be > 0 m.")

    dx = float(p2_xy_m[0]) - float(p1_xy_m[0])
    dy = float(p2_xy_m[1]) - float(p1_xy_m[1])
    if include_z_in_measure:
        z1 = eval_scanned_z(p1_xy_m[0], p1_xy_m[1], scan)
        z2 = eval_scanned_z(p2_xy_m[0], p2_xy_m[1], scan)
        meas_d = math.sqrt(dx * dx + dy * dy + (z2 - z1) ** 2)
    else:
        meas_d = math.hypot(dx, dy)

    if meas_d <= 1.0e-5:
        raise ValueError("Reference points A and B are identical; pick two distinct points on the terrain.")

    factor = real_d / meas_d
    fz = factor if scale_z else 1.0
    note = f"2-Pt Ref: {meas_d:.3f} m → {real_d:.3f} m (×{factor:.4f})"
    rescale_terrain_by_factor(scan, factor, factor, fz, note=note)
    return factor


def rescale_terrain_by_target_dimension(
    scan: ScannedTerrainData,
    axis: str,
    target_real_m: float,
    *,
    lock_aspect: bool = True,
) -> Tuple[float, float, float]:
    """CorelDRAW Object Size Box rescaling: enter real Width (X), Length (Y), or Relief (Z) with optional 🔒 aspect lock."""
    target = float(target_real_m)
    if target <= 1.0e-4:
        raise ValueError("Target real dimension must be > 0 m.")

    ax = axis.lower()
    if ax == "x":
        cur = scan.width_m
        f = target / max(cur, 1.0e-6)
        return rescale_terrain_by_factor(
            scan,
            f,
            f if lock_aspect else 1.0,
            f if lock_aspect else 1.0,
            note=f"Width X: {cur:.2f} → {target:.2f} m ({'🔒 uniform' if lock_aspect else 'X-only'} ×{f:.4f})",
        )
    if ax == "y":
        cur = scan.length_m
        f = target / max(cur, 1.0e-6)
        return rescale_terrain_by_factor(
            scan,
            f if lock_aspect else 1.0,
            f,
            f if lock_aspect else 1.0,
            note=f"Length Y: {cur:.2f} → {target:.2f} m ({'🔒 uniform' if lock_aspect else 'Y-only'} ×{f:.4f})",
        )
    if ax == "z":
        cur = scan.relief_m
        if cur <= 1.0e-5:
            raise ValueError("Terrain has zero elevation relief; cannot compute Z scale ratio.")
        f = target / cur
        return rescale_terrain_by_factor(
            scan,
            f if lock_aspect else 1.0,
            f if lock_aspect else 1.0,
            f,
            note=f"Relief Z: {cur:.2f} → {target:.2f} m ({'🔒 uniform' if lock_aspect else 'Z-only'} ×{f:.4f})",
        )
    raise ValueError(f"Unknown axis '{axis}'; expected 'x', 'y', or 'z'.")


def recenter_and_zero_terrain(scan: ScannedTerrainData) -> None:
    """Recenter terrain XY around (0, 0) and zero elevation at the center."""
    cx = 0.5 * (scan.x_min_m + scan.x_max_m)
    cy = 0.5 * (scan.y_min_m + scan.y_max_m)
    scan.x_min_m -= cx
    scan.x_max_m -= cx
    scan.y_min_m -= cy
    scan.y_max_m -= cy
    scan.offset_x_m = 0.0
    scan.offset_y_m = 0.0
    scan.offset_z_m = 0.0
    if scan.z_grid:
        zg = np.asarray(scan.z_grid, dtype=np.float64)
        ny, nx = zg.shape
        zg = zg - float(zg[ny // 2, nx // 2])
        scan.z_grid = zg.tolist()


# ---------------------------------------------------------------------------
# 4. Automatic Fit Tent to Terrain (Scanned or Parametric Ground)
# ---------------------------------------------------------------------------

@dataclass
class TerrainFitOptions:
    """Configuration options for automatic stretch-tent terrain fitting."""

    eave_strategy: str = "level_horizon"  # "level_horizon", "follow_terrain", "hybrid_drainage"
    min_headroom_m: float = 2.25
    min_outer_pole_m: float = 1.85
    max_outer_pole_m: float = 4.60
    max_center_pole_m: float = 7.50
    auto_find_best_footprint: bool = False  # Shift/rotate scanned terrain to place flattest patch under tent
    auto_adjust_guy_offsets: bool = True
    snap_modular_poles: bool = True  # Round fitted pole heights to real 0.25 m modular 6005-T6 increments


@dataclass
class TerrainAutoFitResult:
    """Detailed engineering summary returned by `auto_fit_tent_to_terrain`."""

    eave_strategy: str
    terrain_relief_under_tent_m: float
    avg_slope_pct: float
    min_canopy_headroom_m: float
    mean_canopy_headroom_m: float
    center_poles_adjusted: int
    outer_poles_adjusted: int
    anchors_adjusted: int
    terrain_shift_xy_m: Tuple[float, float] = (0.0, 0.0)
    terrain_yaw_deg: float = 0.0
    pole_schedule: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    summary: str = ""


def _round_pole_height(h_m: float, lo: float, hi: float, modular: bool) -> float:
    clamped = max(lo, min(hi, float(h_m)))
    if modular:
        clamped = max(lo, min(hi, round(clamped / 0.25) * 0.25))
    return round(clamped, 2)


def _optimize_scanned_terrain_placement(
    config: Any,
    scan: ScannedTerrainData,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[float, float, float]:
    """Search `(offset_x, offset_y, yaw_deg)` so the flattest patch of a large scan sits beneath the tent."""
    tw = float(config.width_m) + 2.0 * float(config.guy_offset_m)
    tl = float(config.length_m) + 2.0 * float(config.guy_offset_m)
    sw, sl = scan.width_m, scan.length_m

    # Local sample grid across tent footprint
    gx = np.linspace(-0.48 * float(config.width_m), 0.48 * float(config.width_m), 7)
    gy = np.linspace(-0.48 * float(config.length_m), 0.48 * float(config.length_m), 7)
    XX, YY = np.meshgrid(gx, gy)
    sample_xy = np.column_stack([XX.ravel(), YY.ravel()])

    # Candidate offsets keeping the tent inside the scanned bounds
    margin_x = max(0.0, 0.5 * (sw - tw))
    margin_y = max(0.0, 0.5 * (sl - tl))
    ox_cands = np.linspace(-margin_x, margin_x, 5) if margin_x > 1.0 else np.array([scan.offset_x_m])
    oy_cands = np.linspace(-margin_y, margin_y, 5) if margin_y > 1.0 else np.array([scan.offset_y_m])
    yaw_cands = [0.0, 15.0, -15.0, 30.0, -30.0, 45.0, 90.0]

    best_score = 1.0e18
    best_pose = (float(scan.offset_x_m), float(scan.offset_y_m), float(scan.yaw_deg))
    orig_ox, orig_oy, orig_yaw = scan.offset_x_m, scan.offset_y_m, scan.yaw_deg

    for yaw in yaw_cands:
        for ox in ox_cands:
            for oy in oy_cands:
                scan.offset_x_m = float(ox)
                scan.offset_y_m = float(oy)
                scan.yaw_deg = float(yaw)
                zs = eval_scanned_z_array(sample_xy, scan)
                relief = float(np.max(zs) - np.min(zs))
                std_z = float(np.std(zs))
                # Gentle preference for minimal shift from user's current alignment when equally flat
                shift_pen = 0.012 * math.hypot(float(ox) - orig_ox, float(oy) - orig_oy) + 0.0005 * abs(yaw - orig_yaw)
                score = relief + 1.4 * std_z + shift_pen
                if score < best_score:
                    best_score = score
                    best_pose = (float(ox), float(oy), float(yaw))

    scan.offset_x_m, scan.offset_y_m, scan.yaw_deg = best_pose
    # Re-zero Z at tent center so pole elevations stay clean around Z=0
    z0_c = eval_scanned_z(0.0, 0.0, scan)
    scan.offset_z_m -= z0_c
    if progress_cb is not None:
        progress_cb(
            18,
            f"Best-fit footprint located on scan: shift=({best_pose[0]:+.1f}, {best_pose[1]:+.1f}) m, yaw={best_pose[2]:+.0f}°.",
        )
    return best_pose


def auto_fit_tent_to_terrain(
    config: Any,
    options: Optional[TerrainFitOptions] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Tuple[Any, TerrainAutoFitResult]:
    """Automatically fit a StretchTentConfig (pole heights, eaves, guy anchors, headroom) to its active terrain.

    Mutates ``config`` in place (updating internal pole heights, ``perimeter_overrides``,
    ``ground_anchor_overrides``, and optionally scanned terrain placement), runs the knitted
    stretch DR solver with closed-loop headroom verification, and returns ``(stretch_res, fit_res)``.
    """
    from .stretch_physics import eval_terrain_z, eval_terrain_z_array
    from .stretch_tent import solve_stretch_form_finding

    opt = options or TerrainFitOptions()
    terrain = getattr(config, "terrain", None)
    obstacles = list(getattr(config, "obstacles", None) or [])

    if progress_cb is not None:
        tmode = getattr(terrain, "mode", "flat") if terrain is not None else "flat"
        progress_cb(5, f"Analyzing 3D terrain ('{tmode}') under {config.width_m:.1f} × {config.length_m:.1f} m canopy...")

    # 1. Optional best-footprint search for scanned terrains
    shift_xy = (0.0, 0.0)
    yaw_applied = 0.0
    if terrain is not None and terrain.mode == "scanned" and terrain.scanned_terrain:
        scan_obj = _as_scan_obj(terrain.scanned_terrain)
        if scan_obj is not None:
            if opt.auto_find_best_footprint:
                ox, oy, yw = _optimize_scanned_terrain_placement(config, scan_obj, progress_cb=progress_cb)
                shift_xy = (ox, oy)
                yaw_applied = yw
                terrain.scanned_terrain = scan_obj.to_dict()
            else:
                shift_xy = (float(scan_obj.offset_x_m), float(scan_obj.offset_y_m))
                yaw_applied = float(scan_obj.yaw_deg)

    # 2. Sample ground surface under tent footprint to characterize relief & slope
    nx_s, ny_s = 13, 13
    xs = np.linspace(-0.5 * float(config.width_m), 0.5 * float(config.width_m), nx_s)
    ys = np.linspace(-0.5 * float(config.length_m), 0.5 * float(config.length_m), ny_s)
    XX, YY = np.meshgrid(xs, ys)
    grid_xy = np.column_stack([XX.ravel(), YY.ravel()])
    z_foot = eval_terrain_z_array(grid_xy, terrain, obstacles)
    z_min_t = float(np.min(z_foot))
    z_max_t = float(np.max(z_foot))
    z_med_t = float(np.median(z_foot))
    relief_m = max(0.0, z_max_t - z_min_t)

    # Estimate mean slope magnitude via finite differences on sampled grid
    zg_2d = z_foot.reshape((ny_s, nx_s))
    dx_s = max(float(xs[1] - xs[0]), 0.1)
    dy_s = max(float(ys[1] - ys[0]), 0.1)
    dz_dx = np.gradient(zg_2d, dx_s, axis=1)
    dz_dy = np.gradient(zg_2d, dy_s, axis=0)
    avg_slope_pct = float(np.mean(np.hypot(dz_dx, dz_dy))) * 100.0

    if progress_cb is not None:
        progress_cb(
            24,
            f"Footprint terrain: Z ∈ [{z_min_t:+.2f}, {z_max_t:+.2f}] m (relief {relief_m:.2f} m, avg slope {avg_slope_pct:.1f}%).",
        )

    # 3. Initial solve (fast) to locate all perimeter stations & nominal guy anchor vectors
    res_init = solve_stretch_form_finding(config, live_preview=True)
    side_pole_dicts = list((res_init.mesh.params or {}).get("side_poles") or [])

    # 4. Fit outer perimeter poles according to eave strategy
    eave_base = float(config.eave_height_m)
    outer_z_vals = []
    for sd in side_pole_dicts:
        outer_z_vals.append(eval_terrain_z(float(sd["x_m"]), float(sd["y_m"]), terrain, obstacles))
    z_eave_high = max(outer_z_vals) if outer_z_vals else z_max_t
    z_eave_med = float(np.median(outer_z_vals)) if outer_z_vals else z_med_t

    # Target absolute world elevation for level-horizon eaves: guarantees min_outer_pole_m on the uphill edge
    target_eave_world_z = max(z_eave_high + max(opt.min_outer_pole_m, eave_base - 0.35), z_eave_med + eave_base)

    outer_adjusted = 0
    pole_schedule: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for sd in side_pole_dicts:
        st_id = str(sd.get("station_id") or sd.get("pole_id") or "")
        if not st_id:
            continue
        sx, sy = float(sd["x_m"]), float(sd["y_m"])
        zg = eval_terrain_z(sx, sy, terrain, obstacles)
        if opt.eave_strategy == "level_horizon":
            h_raw = target_eave_world_z - zg
        elif opt.eave_strategy == "follow_terrain":
            # Keep uniform eave headroom parallel to ground without shrinking below walk-through clearance on raised steps
            h_raw = max(eave_base, opt.min_headroom_m + 0.15) + max(0.0, 0.25 * (z_med_t - zg))
        else:  # "hybrid_drainage"
            h_lvl = target_eave_world_z - zg
            h_raw = 0.55 * h_lvl + 0.45 * eave_base

        if h_raw > opt.max_outer_pole_m:
            warnings.append(
                f"Downhill station {st_id} clamped to max outer pole {opt.max_outer_pole_m:.2f} m (needed {h_raw:.2f} m for dead-level eave)."
            )
        h_fit = _round_pole_height(h_raw, opt.min_outer_pole_m, opt.max_outer_pole_m, opt.snap_modular_poles)
        ov = dict(config.perimeter_overrides.get(st_id) or {})
        ov["height_m"] = h_fit
        config.perimeter_overrides[st_id] = ov
        outer_adjusted += 1
        pole_schedule.append({
            "id": st_id,
            "role": "outer",
            "x_m": round(sx, 2),
            "y_m": round(sy, 2),
            "ground_z_m": round(zg, 2),
            "pole_height_m": h_fit,
            "top_z_m": round(zg + h_fit, 2),
        })

    if progress_cb is not None:
        progress_cb(
            42,
            f"Fitted {outer_adjusted} outer perimeter poles ({opt.eave_strategy.replace('_', ' ')} strategy).",
        )

    # 5. Fit internal King & Queen push-up poles to terrain + guarantee drainage crown above all eaves & bumps
    max_fitted_eave_world_z = max(
        (ps["top_z_m"] for ps in pole_schedule),
        default=(z_max_t + eave_base),
    )
    center_adjusted = 0
    for p in (config.poles or []):
        zg = eval_terrain_z(p.x_m, p.y_m, terrain, obstacles)
        # Local peak ground elevation within 3.2 m bay radius around this pole
        d_loc = np.hypot(grid_xy[:, 0] - p.x_m, grid_xy[:, 1] - p.y_m)
        local_peak_z = float(np.max(z_foot[d_loc <= 3.5])) if np.any(d_loc <= 3.5) else zg
        crown_rise = 2.05 if p.role == "king" else 1.15
        if opt.eave_strategy == "level_horizon":
            # Keep ridge crown comfortably above the highest fitted eave AND above local ground bumps
            target_top_z = max(
                max_fitted_eave_world_z + (1.65 if p.role == "king" else 0.90),
                local_peak_z + opt.min_headroom_m + (1.40 if p.role == "king" else 0.70),
            )
            h_raw = target_top_z - zg
        elif opt.eave_strategy == "follow_terrain":
            h_raw = max(float(p.height_m), eave_base + crown_rise, (local_peak_z - zg) + opt.min_headroom_m + 0.85)
        else:
            target_top_z = max(
                z_med_t + eave_base + crown_rise,
                0.55 * (max_fitted_eave_world_z + (1.45 if p.role == "king" else 0.80))
                + 0.45 * (zg + eave_base + crown_rise),
                local_peak_z + opt.min_headroom_m + 0.95,
            )
            h_raw = target_top_z - zg

        min_h = max(eave_base + 0.75, opt.min_headroom_m + 0.55)
        h_fit = _round_pole_height(h_raw, min_h, opt.max_center_pole_m, opt.snap_modular_poles)
        p.height_m = h_fit
        center_adjusted += 1
        pole_schedule.append({
            "id": p.pole_id,
            "role": p.role,
            "x_m": round(p.x_m, 2),
            "y_m": round(p.y_m, 2),
            "ground_z_m": round(zg, 2),
            "pole_height_m": h_fit,
            "top_z_m": round(zg + h_fit, 2),
        })

    if progress_cb is not None:
        progress_cb(
            56,
            f"Fitted {center_adjusted} internal King/Queen poles for ground contour & crown drainage.",
        )

    # 6. Slope-aware guy anchor offset optimization (keep guy angle safe on uphill & downhill ground!)
    anchors_adjusted = 0
    if opt.auto_adjust_guy_offsets:
        for ac in (res_init.anchor_checks or []):
            okey = str(getattr(ac, "override_key", "") or "")
            if not okey or ac.anchor_kind == "ground_tie" or ac.side == "coupled_seam":
                continue
            tx, ty, _ = ac.top_xyz_m
            st_id = str(getattr(ac, "station_id", "") or "")
            z_top_gnd = eval_terrain_z(tx, ty, terrain, obstacles)
            h_st = float((config.perimeter_overrides.get(st_id) or {}).get("height_m", eave_base))
            z_top = z_top_gnd + h_st

            gx0, gy0, _ = ac.ground_xyz_m
            dx_g, dy_g = gx0 - tx, gy0 - ty
            d0 = math.hypot(dx_g, dy_g)
            if d0 < 0.5:
                continue
            ux, uy = dx_g / d0, dy_g / d0

            # Test outward guy lengths from 1.4 m .. 4.2 m to target ~42° guy angle relative to local terrain!
            best_d = d0
            best_err = 1.0e9
            for cand_d in np.linspace(max(1.3, 0.7 * d0), min(4.5, 1.8 * d0), 9):
                cx_g = tx + ux * float(cand_d)
                cy_g = ty + uy * float(cand_d)
                z_anc = eval_terrain_z(cx_g, cy_g, terrain, obstacles)
                dz = z_top - z_anc
                if dz < 0.65:
                    # Steep uphill cliff: penalize near-horizontal guy lines strongly
                    ang_err = 90.0 + (0.65 - dz) * 40.0
                else:
                    ang_deg = math.degrees(math.atan2(dz, float(cand_d)))
                    ang_err = abs(ang_deg - 42.0) + 1.5 * abs(float(cand_d) - d0)
                if ang_err < best_err:
                    best_err = ang_err
                    best_d = float(cand_d)

            if abs(best_d - d0) > 0.18:
                nx_g = round(tx + ux * best_d, 3)
                ny_g = round(ty + uy * best_d, 3)
                config.ground_anchor_overrides[okey] = [nx_g, ny_g]
                anchors_adjusted += 1

    if progress_cb is not None:
        progress_cb(
            68,
            f"Adjusted {anchors_adjusted} slope-compensated guy anchors — running full Knitted DR equilibrium & headroom check...",
        )

    # 7. Closed-loop equilibrium & terrain headroom verification pass
    res_fit = solve_stretch_form_finding(
        config,
        progress_cb=(lambda p, m: progress_cb(68 + int(0.22 * p), m)) if progress_cb is not None else None,
    )

    def _measure_headroom(sres) -> Tuple[float, float, np.ndarray]:
        nodes = np.asarray(sres.mesh.nodes, dtype=np.float64)
        # Measure interior usable footprint headroom (inside 80% of width/length)
        in_mask = (
            (np.abs(nodes[:, 0]) <= 0.40 * float(config.width_m))
            & (np.abs(nodes[:, 1]) <= 0.40 * float(config.length_m))
        )
        if not np.any(in_mask):
            in_mask = np.ones(len(nodes), dtype=bool)
        z_g_all = eval_terrain_z_array(nodes[:, :2], terrain, obstacles)
        clr = nodes[:, 2] - z_g_all
        return float(np.min(clr[in_mask])), float(np.mean(clr[in_mask])), clr

    min_hr, mean_hr, clr_arr = _measure_headroom(res_fit)

    # If any high bump/terrace step underneath drops interior headroom below target,
    # lift nearest internal pole AND nearby perimeter outer poles (up to 2 closed-loop passes)!
    for pass_idx in range(2):
        if min_hr >= opt.min_headroom_m - 0.08:
            break
        deficit = (opt.min_headroom_m - min_hr) + 0.18
        nodes = np.asarray(res_fit.mesh.nodes, dtype=np.float64)
        in_idx = np.where(
            (np.abs(nodes[:, 0]) <= 0.40 * float(config.width_m))
            & (np.abs(nodes[:, 1]) <= 0.40 * float(config.length_m))
        )[0]
        if len(in_idx) == 0:
            break
        worst_i = int(in_idx[int(np.argmin(clr_arr[in_idx]))])
        wx_w, wy_w = float(nodes[worst_i, 0]), float(nodes[worst_i, 1])

        lifted_ids: List[str] = []
        if config.poles:
            nearest_p = min(config.poles, key=lambda p: math.hypot(p.x_m - wx_w, p.y_m - wy_w))
            nearest_p.height_m = _round_pole_height(
                nearest_p.height_m + deficit,
                2.5,
                opt.max_center_pole_m,
                opt.snap_modular_poles,
            )
            lifted_ids.append(f"{nearest_p.pole_id}→{nearest_p.height_m:.2f}m")

        for sd in side_pole_dicts:
            st_id = str(sd.get("station_id") or sd.get("pole_id") or "")
            if not st_id:
                continue
            d_sp = math.hypot(float(sd["x_m"]) - wx_w, float(sd["y_m"]) - wy_w)
            if d_sp <= 5.5:
                ov = dict(config.perimeter_overrides.get(st_id) or {})
                cur_h = float(ov.get("height_m", eave_base))
                wt = max(0.45, 1.0 - d_sp / 7.5)
                new_h = _round_pole_height(
                    cur_h + deficit * wt,
                    opt.min_outer_pole_m,
                    opt.max_outer_pole_m,
                    opt.snap_modular_poles,
                )
                if new_h > cur_h + 0.01:
                    ov["height_m"] = new_h
                    config.perimeter_overrides[st_id] = ov
                    lifted_ids.append(f"{st_id}→{new_h:.2f}m")

        if not lifted_ids:
            break
        if progress_cb is not None:
            progress_cb(
                90 + pass_idx * 4,
                f"Headroom bump pass {pass_idx + 1} ({min_hr:.2f} m < {opt.min_headroom_m:.2f} m) — lifting {', '.join(lifted_ids[:4])}...",
            )
        res_fit = solve_stretch_form_finding(config)
        min_hr, mean_hr, clr_arr = _measure_headroom(res_fit)

    if min_hr < opt.min_headroom_m - 0.15:
        warnings.append(f"Minimum interior headroom is {min_hr:.2f} m (below {opt.min_headroom_m:.2f} m target — consider taller center poles).")
    if getattr(res_fit, "ponding", None) is not None and not res_fit.ponding.safe:
        warnings.append(f"Rain ponding detected ({res_fit.ponding.pond_volume_liters:.0f} L) — increase crown pole height or pitch.")

    summary = (
        f"Auto-Fit ({opt.eave_strategy.replace('_', ' ')}): Relief={relief_m:.2f} m ({avg_slope_pct:.1f}% slope) | "
        f"Fitted {center_adjusted} center + {outer_adjusted} outer poles, {anchors_adjusted} guy anchors | "
        f"Headroom min={min_hr:.2f} m / avg={mean_hr:.2f} m"
    )
    if progress_cb is not None:
        progress_cb(100, summary)

    fit_res = TerrainAutoFitResult(
        eave_strategy=opt.eave_strategy,
        terrain_relief_under_tent_m=round(relief_m, 3),
        avg_slope_pct=round(avg_slope_pct, 2),
        min_canopy_headroom_m=round(min_hr, 3),
        mean_canopy_headroom_m=round(mean_hr, 3),
        center_poles_adjusted=center_adjusted,
        outer_poles_adjusted=outer_adjusted,
        anchors_adjusted=anchors_adjusted,
        terrain_shift_xy_m=(round(shift_xy[0], 2), round(shift_xy[1], 2)),
        terrain_yaw_deg=round(yaw_applied, 1),
        pole_schedule=pole_schedule,
        warnings=warnings,
        summary=summary,
    )
    return res_fit, fit_res
