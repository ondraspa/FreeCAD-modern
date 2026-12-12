# SPDX-License-Identifier: LGPL-2.1-or-later

"""Canonical data model and JSON serialization for tensile membrane structures."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


@dataclass
class CableChain:
    """Ordered polyline of mesh node indices representing a structural tension cable."""

    name: str
    node_indices: List[int]
    role: str = "edge"  # "edge", "ridge", "valley", "guy"
    cable_id: str = "cable_ss_10"
    target_tension_kn: float = 15.0
    target_sag_pct: float = 8.0
    is_sliding: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "node_indices": [int(i) for i in self.node_indices],
            "role": self.role,
            "cable_id": self.cable_id,
            "target_tension_kn": float(self.target_tension_kn),
            "target_sag_pct": float(self.target_sag_pct),
            "is_sliding": bool(self.is_sliding),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CableChain":
        return cls(
            name=str(data.get("name", "Cable")),
            node_indices=[int(i) for i in data.get("node_indices", [])],
            role=str(data.get("role", "edge")),
            cable_id=str(data.get("cable_id", "cable_ss_10")),
            target_tension_kn=float(data.get("target_tension_kn", 15.0)),
            target_sag_pct=float(data.get("target_sag_pct", 8.0)),
            is_sliding=bool(data.get("is_sliding", True)),
        )


@dataclass
class PoleChain:
    """Ordered polyline of nodes representing a mast, arch, bale ring, or flexible pole.

    For masts/arches/guy-stays that extend off the membrane mesh (e.g., ground base to
    mast head), `extra_coords_m` can store polyline coordinates directly in meters if
    `node_indices` is empty. When `node_indices` is non-empty, nodes are coupled directly
    to the membrane mesh (used for arches, bale rings, and bending-active hoop poles!).
    """

    name: str
    node_indices: List[int] = field(default_factory=list)
    extra_coords_m: List[Tuple[float, float, float]] = field(default_factory=list)
    role: str = "mast"  # "mast", "arch", "bale_ring", "bending_pole"
    pole_id: str = "steel_chs_139"
    is_bending_active: bool = False
    is_rigid_support: bool = False
    closed: bool = False
    rest_length_m: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "node_indices": [int(i) for i in self.node_indices],
            "extra_coords_m": [[float(c) for c in pt] for pt in self.extra_coords_m],
            "role": self.role,
            "pole_id": self.pole_id,
            "is_bending_active": bool(self.is_bending_active),
            "is_rigid_support": bool(self.is_rigid_support),
            "closed": bool(self.closed),
            "rest_length_m": float(self.rest_length_m),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PoleChain":
        return cls(
            name=str(data.get("name", "Pole")),
            node_indices=[int(i) for i in data.get("node_indices", [])],
            extra_coords_m=[tuple(float(c) for c in pt) for pt in data.get("extra_coords_m", [])],
            role=str(data.get("role", "mast")),
            pole_id=str(data.get("pole_id", "steel_chs_139")),
            is_bending_active=bool(data.get("is_bending_active", False)),
            is_rigid_support=bool(data.get("is_rigid_support", False)),
            closed=bool(data.get("closed", False)),
            rest_length_m=float(data.get("rest_length_m", 0.0)),
        )


@dataclass
class GuyCable:
    """External tie-down cable from a mast/corner point to a ground anchor (meters)."""

    name: str
    top_node: int
    anchor_xyz_m: Tuple[float, float, float]
    cable_id: str = "cable_ss_12"
    prestress_kn: float = 12.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "top_node": int(self.top_node),
            "anchor_xyz_m": [float(c) for c in self.anchor_xyz_m],
            "cable_id": self.cable_id,
            "prestress_kn": float(self.prestress_kn),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "GuyCable":
        return cls(
            name=str(data.get("name", "GuyCable")),
            top_node=int(data.get("top_node", 0)),
            anchor_xyz_m=tuple(float(c) for c in data.get("anchor_xyz_m", (0.0, 0.0, 0.0))),
            cable_id=str(data.get("cable_id", "cable_ss_12")),
            prestress_kn=float(data.get("prestress_kn", 12.0)),
        )


@dataclass
class TensileMesh:
    """Canonical SI-meter structural model of a tensile membrane & supporting system."""

    nodes: np.ndarray  # (N, 3) float64, meters
    triangles: np.ndarray  # (M, 3) int32
    fixed_nodes: List[int] = field(default_factory=list)
    warp_dirs: Optional[np.ndarray] = None  # (M, 3) float64 unit vector per triangle
    edge_cables: List[CableChain] = field(default_factory=list)
    poles: List[PoleChain] = field(default_factory=list)
    guy_cables: List[GuyCable] = field(default_factory=list)
    anchor_labels: Dict[int, str] = field(default_factory=dict)
    prestress_warp_kn_m: float = 3.0
    prestress_weft_kn_m: float = 3.0
    internal_pressure_pa: float = 0.0
    double_layer: bool = False
    material_id: str = "pvc_type3_1002"
    cable_id: str = "cable_ss_10"
    pole_id: str = "steel_chs_139"
    preset_type: str = "hypar"
    params: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.nodes = np.asarray(self.nodes, dtype=np.float64)
        self.triangles = np.asarray(self.triangles, dtype=np.int32)
        self.fixed_nodes = sorted({int(i) for i in self.fixed_nodes})
        if self.warp_dirs is None:
            self.warp_dirs = self.compute_default_warp_dirs()
        else:
            self.warp_dirs = np.asarray(self.warp_dirs, dtype=np.float64)

    def copy(self) -> "TensileMesh":
        return TensileMesh(
            nodes=self.nodes.copy(),
            triangles=self.triangles.copy(),
            fixed_nodes=list(self.fixed_nodes),
            warp_dirs=self.warp_dirs.copy() if self.warp_dirs is not None else None,
            edge_cables=[CableChain.from_dict(c.to_dict()) for c in self.edge_cables],
            poles=[PoleChain.from_dict(p.to_dict()) for p in self.poles],
            guy_cables=[GuyCable.from_dict(g.to_dict()) for g in self.guy_cables],
            anchor_labels=dict(self.anchor_labels),
            prestress_warp_kn_m=float(self.prestress_warp_kn_m),
            prestress_weft_kn_m=float(self.prestress_weft_kn_m),
            internal_pressure_pa=float(self.internal_pressure_pa),
            double_layer=bool(self.double_layer),
            material_id=self.material_id,
            cable_id=self.cable_id,
            pole_id=self.pole_id,
            preset_type=self.preset_type,
            params=dict(self.params),
        )

    def compute_default_warp_dirs(self) -> np.ndarray:
        """Project global X axis (or radial direction for conics) onto each triangle plane."""
        n_tri = len(self.triangles)
        if n_tri == 0:
            return np.zeros((0, 3), dtype=np.float64)
        p0 = self.nodes[self.triangles[:, 0]]
        p1 = self.nodes[self.triangles[:, 1]]
        p2 = self.nodes[self.triangles[:, 2]]
        normals = np.cross(p1 - p0, p2 - p0)
        n_len = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / np.maximum(n_len, 1.0e-12)

        ref = np.zeros_like(normals)
        ref[:, 0] = 1.0
        # Fallback to Y if normal nearly parallel to X
        parallel = np.abs(np.sum(normals * ref, axis=1)) > 0.92
        ref[parallel] = np.array([0.0, 1.0, 0.0])

        proj = ref - np.sum(ref * normals, axis=1, keepdims=True) * normals
        p_len = np.linalg.norm(proj, axis=1, keepdims=True)
        return proj / np.maximum(p_len, 1.0e-12)

    def triangle_areas_and_normals(self) -> Tuple[np.ndarray, np.ndarray]:
        """Return (areas_m2, unit_normals) for all triangles."""
        p0 = self.nodes[self.triangles[:, 0]]
        p1 = self.nodes[self.triangles[:, 1]]
        p2 = self.nodes[self.triangles[:, 2]]
        cross = np.cross(p1 - p0, p2 - p0)
        mag = np.linalg.norm(cross, axis=1)
        areas = 0.5 * mag
        normals = cross / np.maximum(mag[:, None], 1.0e-12)
        return areas, normals

    def unique_edges(self) -> np.ndarray:
        """Return sorted unique (i, j) undirected mesh edges as (E, 2) int32."""
        t = self.triangles
        edges = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        edges = np.sort(edges, axis=1)
        return np.unique(edges, axis=0)

    def boundary_edges(self) -> np.ndarray:
        """Return undirected edges referenced by exactly one triangle."""
        t = self.triangles
        edges = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        edges = np.sort(edges, axis=1)
        uniq, counts = np.unique(edges, axis=0, return_counts=True)
        return uniq[counts == 1]

    def total_area_m2(self) -> float:
        areas, _ = self.triangle_areas_and_normals()
        return float(np.sum(areas))

    def to_json(self) -> str:
        payload = {
            "nodes": np.round(self.nodes, 6).tolist(),
            "triangles": self.triangles.tolist(),
            "fixed_nodes": [int(i) for i in self.fixed_nodes],
            "warp_dirs": np.round(self.warp_dirs, 6).tolist() if self.warp_dirs is not None else [],
            "edge_cables": [c.to_dict() for c in self.edge_cables],
            "poles": [p.to_dict() for p in self.poles],
            "guy_cables": [g.to_dict() for g in self.guy_cables],
            "anchor_labels": {str(k): str(v) for k, v in self.anchor_labels.items()},
            "prestress_warp_kn_m": float(self.prestress_warp_kn_m),
            "prestress_weft_kn_m": float(self.prestress_weft_kn_m),
            "internal_pressure_pa": float(self.internal_pressure_pa),
            "double_layer": bool(self.double_layer),
            "material_id": self.material_id,
            "cable_id": self.cable_id,
            "pole_id": self.pole_id,
            "preset_type": self.preset_type,
            "params": self.params,
        }
        return json.dumps(payload)

    @classmethod
    def from_json(cls, text: str) -> "TensileMesh":
        data = json.loads(text)
        warp = data.get("warp_dirs") or None
        return cls(
            nodes=np.asarray(data["nodes"], dtype=np.float64),
            triangles=np.asarray(data["triangles"], dtype=np.int32),
            fixed_nodes=[int(i) for i in data.get("fixed_nodes", [])],
            warp_dirs=np.asarray(warp, dtype=np.float64) if warp else None,
            edge_cables=[CableChain.from_dict(c) for c in data.get("edge_cables", [])],
            poles=[PoleChain.from_dict(p) for p in data.get("poles", [])],
            guy_cables=[GuyCable.from_dict(g) for g in data.get("guy_cables", [])],
            anchor_labels={int(k): str(v) for k, v in data.get("anchor_labels", {}).items()},
            prestress_warp_kn_m=float(data.get("prestress_warp_kn_m", 3.0)),
            prestress_weft_kn_m=float(data.get("prestress_weft_kn_m", 3.0)),
            internal_pressure_pa=float(data.get("internal_pressure_pa", 0.0)),
            double_layer=bool(data.get("double_layer", False)),
            material_id=str(data.get("material_id", "pvc_type3_1002")),
            cable_id=str(data.get("cable_id", "cable_ss_10")),
            pole_id=str(data.get("pole_id", "steel_chs_139")),
            preset_type=str(data.get("preset_type", "hypar")),
            params=dict(data.get("params", {})),
        )
