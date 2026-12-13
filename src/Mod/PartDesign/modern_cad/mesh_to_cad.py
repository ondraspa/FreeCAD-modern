# SPDX-License-Identifier: LGPL-2.1-or-later

"""Phase 16.5 — Smart Mesh-to-CAD Solid Reverse Engineering Wizard (zero external mesh-module dependencies)."""

from __future__ import annotations

from collections import defaultdict, deque
import math
import os
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

import FreeCAD
import Part


def load_mesh_triangles(file_path: str) -> Tuple[np.ndarray, np.ndarray]:
    """Load triangles `(vertices [V,3], triangles [T,3])` from binary/ASCII STL, OBJ, or 3MF cleanly."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".3mf":
        from interop_modern.format_3mf import parse_3mf

        parts = parse_3mf(file_path)
        if not parts:
            raise ValueError("No mesh objects found in 3MF file.")
        v_all, t_all = [], []
        v_off = 0
        for p in parts:
            v = np.asarray(p["vertices"], dtype=np.float64)
            t = np.asarray(p["triangles"], dtype=np.int64)
            v_all.append(v)
            t_all.append(t + v_off)
            v_off += len(v)
        return np.vstack(v_all), np.vstack(t_all)

    if ext == ".obj":
        verts = []
        tris = []
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if s.startswith("v "):
                    parts = s.split()
                    if len(parts) >= 4:
                        verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
                elif s.startswith("f "):
                    toks = s.split()[1:]
                    idxs = [int(t.split("/")[0]) - 1 for t in toks]
                    for k in range(1, len(idxs) - 1):
                        tris.append([idxs[0], idxs[k], idxs[k + 1]])
        return np.asarray(verts, dtype=np.float64), np.asarray(tris, dtype=np.int64)

    if ext == ".stl":
        raw = open(file_path, "rb").read()
        if len(raw) >= 84:
            (tri_count,) = struct.unpack("<I", raw[80:84])
            expected = 84 + tri_count * 50
            if expected == len(raw) and tri_count > 0:
                verts = np.zeros((tri_count * 3, 3), dtype=np.float64)
                tris = np.arange(tri_count * 3, dtype=np.int64).reshape((tri_count, 3))
                off = 84
                for ti in range(tri_count):
                    # skip normal (12 bytes), read 9 float32 coords
                    vals = struct.unpack_from("<9f", raw, off + 12)
                    verts[3 * ti] = vals[0:3]
                    verts[3 * ti + 1] = vals[3:6]
                    verts[3 * ti + 2] = vals[6:9]
                    off += 50
                return verts, tris
        # ASCII STL fallback
        verts = []
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if s.lower().startswith("vertex "):
                    parts = s.split()
                    if len(parts) >= 4:
                        verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
        n_t = len(verts) // 3
        v_arr = np.asarray(verts[: n_t * 3], dtype=np.float64)
        t_arr = np.arange(n_t * 3, dtype=np.int64).reshape((n_t, 3))
        return v_arr, t_arr

    raise ValueError(f"Unsupported mesh file extension: {ext}")


def weld_and_clean_mesh(
    verts: np.ndarray,
    tris: np.ndarray,
    weld_tol: float = 1e-4,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, int]]:
    """Deduplicate coincident vertices and strip degenerate zero-area triangles."""
    if len(verts) == 0 or len(tris) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), {"welded_verts": 0, "removed_degenerate": 0}

    scale = 1.0 / max(weld_tol, 1e-6)
    key_map: Dict[Tuple[int, int, int], int] = {}
    new_verts: List[np.ndarray] = []
    old_to_new = np.zeros(len(verts), dtype=np.int64)

    for i, v in enumerate(verts):
        k = (int(round(v[0] * scale)), int(round(v[1] * scale)), int(round(v[2] * scale)))
        idx = key_map.get(k)
        if idx is None:
            idx = len(new_verts)
            key_map[k] = idx
            new_verts.append(v)
        old_to_new[i] = idx

    v_clean = np.asarray(new_verts, dtype=np.float64)
    mapped_tris = old_to_new[tris]
    valid_tris = []
    removed = 0
    for t in mapped_tris:
        i0, i1, i2 = int(t[0]), int(t[1]), int(t[2])
        if i0 == i1 or i1 == i2 or i2 == i0:
            removed += 1
            continue
        area2 = float(np.linalg.norm(np.cross(v_clean[i1] - v_clean[i0], v_clean[i2] - v_clean[i0])))
        if area2 < 1e-7:
            removed += 1
            continue
        valid_tris.append((i0, i1, i2))

    return (
        v_clean,
        np.asarray(valid_tris, dtype=np.int64) if valid_tris else np.zeros((0, 3), dtype=np.int64),
        {
            "original_verts": int(len(verts)),
            "welded_verts": int(len(v_clean)),
            "removed_degenerate": removed,
        },
    )


def segment_mesh_regions(
    verts: np.ndarray,
    tris: np.ndarray,
    angle_tol_deg: float = 12.0,
) -> Dict[str, Any]:
    """Segment triangles into planar regions and curved/cylindrical bands via normal-angle flood fill."""
    n_t = len(tris)
    if n_t == 0:
        return {"planar_regions": 0, "curved_regions": 0, "regions": []}

    p0 = verts[tris[:, 0]]
    p1 = verts[tris[:, 1]]
    p2 = verts[tris[:, 2]]
    raw_n = np.cross(p1 - p0, p2 - p0)
    lens = np.linalg.norm(raw_n, axis=1, keepdims=True)
    normals = raw_n / np.maximum(lens, 1e-12)
    centroids = (p0 + p1 + p2) / 3.0

    # Build triangle edge adjacency
    edge_tris: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    for ti, t in enumerate(tris):
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            ek = (a, b) if a < b else (b, a)
            edge_tris[ek].append(ti)

    adj: List[List[int]] = [[] for _ in range(n_t)]
    for t_list in edge_tris.values():
        if len(t_list) == 2:
            a, b = t_list
            adj[a].append(b)
            adj[b].append(a)

    cos_thresh = math.cos(math.radians(angle_tol_deg))
    visited = np.zeros(n_t, dtype=bool)
    regions: List[Dict[str, Any]] = []
    planar_count = 0
    curved_count = 0

    for seed in range(n_t):
        if visited[seed]:
            continue
        q = deque([seed])
        visited[seed] = True
        members = [seed]
        n_ref = normals[seed]
        while q:
            cur = q.popleft()
            for nb in adj[cur]:
                if not visited[nb] and float(np.dot(normals[cur], normals[nb])) >= cos_thresh:
                    visited[nb] = True
                    members.append(nb)
                    q.append(nb)

        mem_n = normals[members]
        avg_n = np.mean(mem_n, axis=0)
        avg_norm = float(np.linalg.norm(avg_n))
        is_planar = avg_norm > 0.992 and float(np.min(mem_n @ (avg_n / max(avg_norm, 1e-9)))) > 0.985
        if is_planar:
            planar_count += 1
            regions.append({"kind": "plane", "tri_indices": members, "normal": (avg_n / avg_norm).tolist()})
        else:
            curved_count += 1
            regions.append({"kind": "curved", "tri_indices": members, "centroid": np.mean(centroids[members], axis=0).tolist()})

    return {"planar_regions": planar_count, "curved_regions": curved_count, "regions": regions}


def convert_mesh_to_cad_solid(
    doc,
    source: str | object,
    sew_tolerance: float = 0.05,
    angle_tol_deg: float = 12.0,
    unify_coplanar: bool = True,
    name: str = "ConvertedSolid",
) -> Dict[str, Any]:
    """Convert an STL/OBJ/3MF mesh file OR faceted Part::Feature into a clean unified OCCT BREP solid."""
    if doc is None:
        raise ValueError("No active document.")

    if isinstance(source, str):
        raw_v, raw_t = load_mesh_triangles(source)
        base_name = os.path.splitext(os.path.basename(source))[0]
        if name == "ConvertedSolid":
            name = base_name
    elif hasattr(source, "Shape") and source.Shape and not source.Shape.isNull():
        verts_raw, tris_raw = source.Shape.tessellate(0.2)
        raw_v = np.array([(v.x, v.y, v.z) for v in verts_raw], dtype=np.float64)
        raw_t = np.asarray(tris_raw, dtype=np.int64)
        if name == "ConvertedSolid":
            name = f"{source.Name}_BREP"
    else:
        raise ValueError("Provide a mesh file path (.stl/.obj/.3mf) or a FreeCAD shape object.")

    verts, tris, clean_stats = weld_and_clean_mesh(raw_v, raw_t)
    if len(tris) == 0:
        raise ValueError("No valid triangles remaining after mesh cleanup.")

    seg = segment_mesh_regions(verts, tris, angle_tol_deg=angle_tol_deg)

    fc_pts = [FreeCAD.Vector(float(v[0]), float(v[1]), float(v[2])) for v in verts]
    tri_faces: List[Part.Face] = []
    for t in tris:
        try:
            poly = Part.makePolygon([fc_pts[int(t[0])], fc_pts[int(t[1])], fc_pts[int(t[2])], fc_pts[int(t[0])]])
            tri_faces.append(Part.Face(poly))
        except Exception:
            continue

    comp = Part.makeCompound(tri_faces)
    comp.sewShape(float(sew_tolerance))

    is_solid = False
    if comp.Shells:
        shell = comp.Shells[0]
        shape: Part.Shape = shell
        if shell.isClosed():
            try:
                solid = Part.makeSolid(shell)
                if solid.Volume < 0:
                    solid.reverse()
                if solid.isValid():
                    shape = solid
                    is_solid = True
            except Exception:
                pass
    else:
        shape = comp

    faces_before_unify = len(shape.Faces)
    if unify_coplanar:
        try:
            unified = shape.removeSplitter()
            if unified is not None and not unified.isNull() and len(unified.Faces) > 0:
                shape = unified
                is_solid = len(shape.Solids) > 0
        except Exception:
            pass

    safe_name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name)[:48] or "ConvertedSolid"
    if not safe_name[0].isalpha():
        safe_name = "M_" + safe_name

    obj = doc.addObject("Part::Feature", safe_name)
    obj.Label = f"{name} (Clean BREP)"
    obj.Shape = shape
    doc.recompute()

    return {
        "object": obj,
        "is_solid": is_solid,
        "triangles_in": int(len(tris)),
        "faces_before_unify": faces_before_unify,
        "faces_after_unify": len(shape.Faces),
        "planar_regions": seg["planar_regions"],
        "curved_regions": seg["curved_regions"],
        "volume_mm3": round(abs(float(shape.Volume)), 2) if is_solid else 0.0,
        "cleanup": clean_stats,
    }


def extract_cross_section_sketch(
    doc,
    target_obj,
    z_height_mm: Optional[float] = None,
    name: str = "MeshSectionSketch",
) -> Dict[str, Any]:
    """Slice a converted solid/mesh at `z_height_mm` (default mid-height) into an editable Sketcher profile."""
    if target_obj is None or not hasattr(target_obj, "Shape") or target_obj.Shape.isNull():
        raise ValueError("Select a solid or mesh shell to slice.")

    bb = target_obj.Shape.BoundBox
    z_val = 0.5 * (bb.ZMin + bb.ZMax) if z_height_mm is None else float(z_height_mm)
    wires = target_obj.Shape.slice(FreeCAD.Vector(0, 0, 1), z_val)
    if not wires:
        raise ValueError(f"No cross-section found at Z = {z_val:.2f} mm.")

    sketch = doc.addObject("Sketcher::SketchObject", name)
    sketch.Label = f"{target_obj.Label} Section (Z={z_val:.1f})"
    sketch.Placement = FreeCAD.Placement(FreeCAD.Vector(0, 0, z_val), FreeCAD.Rotation())

    edge_count = 0
    for w in wires:
        for e in w.Edges:
            if e.Length < 1e-4:
                continue
            p0 = e.Vertexes[0].Point
            p1 = e.Vertexes[-1].Point
            try:
                sketch.addGeometry(
                    Part.LineSegment(FreeCAD.Vector(p0.x, p0.y, 0.0), FreeCAD.Vector(p1.x, p1.y, 0.0)),
                    False,
                )
                edge_count += 1
            except Exception:
                pass
    doc.recompute()
    return {"sketch": sketch, "z_mm": z_val, "edge_count": edge_count, "wire_count": len(wires)}
