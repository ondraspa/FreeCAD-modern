# SPDX-License-Identifier: LGPL-2.1-or-later

"""Enhanced glTF 2.0 / GLB and Apple/Blender-compliant USD / USDZ exporters with exact OCCT normals & PBR swatches."""

from __future__ import annotations

import json
import os
import struct
from typing import Dict, List, Optional, Tuple
import zipfile

import numpy as np

from .normal_tessellator import TessellatedPart, tessellate_document_objects


def _pad4(data: bytes, pad_byte: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else data + pad_byte * (4 - rem)


def _z_up_mm_to_y_up_m(pts_mm: np.ndarray) -> np.ndarray:
    """Convert FreeCAD Z-up millimeters to glTF/USD Y-up meters: (x, y, z) -> (x/1000, z/1000, -y/1000)."""
    out = np.empty_like(pts_mm, dtype=np.float32)
    out[:, 0] = pts_mm[:, 0] * 0.001
    out[:, 1] = pts_mm[:, 2] * 0.001
    out[:, 2] = -pts_mm[:, 1] * 0.001
    return out


def _z_up_dir_to_y_up(nrms: np.ndarray) -> np.ndarray:
    """Rotate unit normals from Z-up to Y-up: (nx, ny, nz) -> (nx, nz, -ny)."""
    out = np.empty_like(nrms, dtype=np.float32)
    out[:, 0] = nrms[:, 0]
    out[:, 1] = nrms[:, 2]
    out[:, 2] = -nrms[:, 1]
    lens = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.maximum(lens, 1.0e-8)


def export_glb(
    objects: List[object],
    output_path: str,
    linear_deflection: float = 0.10,
    angular_deflection: float = 0.30,
) -> Dict[str, object]:
    """Export FreeCAD objects to binary glTF 2.0 (.glb) with exact OCCT analytical normals, PBR & decals."""
    parts = tessellate_document_objects(
        objects,
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
    )
    if not parts:
        raise ValueError("No exportable solid/shell geometry found for glTF/GLB export.")
    return write_parts_to_glb(parts, output_path)


def write_parts_to_glb(parts: List[TessellatedPart], output_path: str) -> Dict[str, object]:
    """Pack TessellatedPart list into a self-contained binary glTF 2.0 (.glb) file."""
    bin_chunks: List[bytes] = []
    bin_offset = 0

    buffer_views: List[Dict[str, object]] = []
    accessors: List[Dict[str, object]] = []
    materials: List[Dict[str, object]] = []
    images: List[Dict[str, object]] = []
    textures: List[Dict[str, object]] = []
    meshes: List[Dict[str, object]] = []
    nodes: List[Dict[str, object]] = []
    root_children: List[int] = []

    def _append_buffer(raw: bytes, target: Optional[int] = None) -> int:
        nonlocal bin_offset
        padded = _pad4(raw, b"\x00")
        bv: Dict[str, object] = {
            "buffer": 0,
            "byteOffset": bin_offset,
            "byteLength": len(raw),
        }
        if target is not None:
            bv["target"] = target
        bv_idx = len(buffer_views)
        buffer_views.append(bv)
        bin_chunks.append(padded)
        bin_offset += len(padded)
        return bv_idx

    # Optional decal image embedding cache
    img_cache: Dict[str, int] = {}
    total_tris = 0

    for part in parts:
        pos_m = _z_up_mm_to_y_up_m(part.positions_mm)
        nrm_y = _z_up_dir_to_y_up(part.normals)
        uvs = part.uvs.astype(np.float32)
        idx = part.indices.astype(np.uint32)
        total_tris += len(idx) // 3

        bv_pos = _append_buffer(pos_m.tobytes(), target=34962)  # ARRAY_BUFFER
        bv_nrm = _append_buffer(nrm_y.tobytes(), target=34962)
        bv_uv = _append_buffer(uvs.tobytes(), target=34962)
        bv_idx = _append_buffer(idx.tobytes(), target=34963)  # ELEMENT_ARRAY_BUFFER

        acc_pos = len(accessors)
        accessors.append(
            {
                "bufferView": bv_pos,
                "componentType": 5126,  # FLOAT
                "count": len(pos_m),
                "type": "VEC3",
                "min": [float(v) for v in np.min(pos_m, axis=0)],
                "max": [float(v) for v in np.max(pos_m, axis=0)],
            }
        )
        acc_nrm = len(accessors)
        accessors.append(
            {
                "bufferView": bv_nrm,
                "componentType": 5126,
                "count": len(nrm_y),
                "type": "VEC3",
            }
        )
        acc_uv = len(accessors)
        accessors.append(
            {
                "bufferView": bv_uv,
                "componentType": 5126,
                "count": len(uvs),
                "type": "VEC2",
            }
        )
        acc_idx = len(accessors)
        accessors.append(
            {
                "bufferView": bv_idx,
                "componentType": 5125,  # UNSIGNED_INT
                "count": len(idx),
                "type": "SCALAR",
                "min": [int(np.min(idx))],
                "max": [int(np.max(idx))],
            }
        )

        # PBR Material (with optional embedded PNG/JPEG decal texture!)
        mat_info = part.material
        pbr: Dict[str, object] = {
            "baseColorFactor": [float(c) for c in mat_info.base_color_rgba],
            "metallicFactor": float(mat_info.metallic),
            "roughnessFactor": float(mat_info.roughness),
        }
        if mat_info.decal_image_path and os.path.isfile(mat_info.decal_image_path):
            dpath = mat_info.decal_image_path
            if dpath not in img_cache:
                raw_img = open(dpath, "rb").read()
                mime = "image/jpeg" if dpath.lower().endswith((".jpg", ".jpeg")) else "image/png"
                bv_img = _append_buffer(raw_img)
                img_idx = len(images)
                images.append({"bufferView": bv_img, "mimeType": mime})
                tex_idx = len(textures)
                textures.append({"source": img_idx})
                img_cache[dpath] = tex_idx
            pbr["baseColorTexture"] = {"index": img_cache[dpath]}

        mat_def: Dict[str, object] = {
            "name": mat_info.name,
            "pbrMetallicRoughness": pbr,
            "doubleSided": True,
        }
        if mat_info.base_color_rgba[3] < 0.99:
            mat_def["alphaMode"] = "BLEND"

        mat_idx = len(materials)
        materials.append(mat_def)

        mesh_idx = len(meshes)
        meshes.append(
            {
                "name": part.label,
                "primitives": [
                    {
                        "attributes": {
                            "POSITION": acc_pos,
                            "NORMAL": acc_nrm,
                            "TEXCOORD_0": acc_uv,
                        },
                        "indices": acc_idx,
                        "material": mat_idx,
                    }
                ],
            }
        )

        node_idx = len(nodes)
        nodes.append(
            {
                "name": part.label,
                "mesh": mesh_idx,
                "extras": {
                    "freecad_name": part.object_name,
                    "freecad_uuid": part.uuid,
                    "collection_path": part.collection_path,
                },
            }
        )
        root_children.append(node_idx)

    bin_blob = b"".join(bin_chunks)
    gltf: Dict[str, object] = {
        "asset": {
            "version": "2.0",
            "generator": "FreeCAD-modern Interop Hub (Exact OCCT Normals)",
        },
        "scene": 0,
        "scenes": [{"name": "FreeCADScene", "nodes": root_children}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_blob)}],
    }
    if images:
        gltf["images"] = images
    if textures:
        gltf["textures"] = textures

    json_bytes = _pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), b" ")
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "wb") as fh:
        # GLB Header: magic="glTF", version=2, total_length
        fh.write(struct.pack("<4sII", b"glTF", 2, total_len))
        # JSON Chunk
        fh.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        fh.write(json_bytes)
        # BIN Chunk
        fh.write(struct.pack("<II", len(bin_blob), 0x004E4942))
        fh.write(bin_blob)

    return {
        "path": output_path,
        "part_count": len(parts),
        "triangle_count": total_tris,
        "bytes": os.path.getsize(output_path),
    }


def _safe_usd_ident(name: str, fallback: str = "Part") -> str:
    clean = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in (name or fallback))
    if not clean or clean[0].isdigit():
        clean = f"P_{clean}"
    return clean


def build_usda_text(parts: List[TessellatedPart]) -> str:
    """Build valid Pixar USD ASCII (.usda) with Y-up meters, exact normals & UsdPreviewSurface PBR."""
    lines: List[str] = [
        "#usda 1.0",
        "(",
        '    defaultPrim = "FreeCADRoot"',
        "    metersPerUnit = 1",
        '    upAxis = "Y"',
        ")",
        "",
        'def Xform "FreeCADRoot"',
        "{",
        '    def Scope "Materials"',
        "    {",
    ]

    mat_names: List[str] = []
    for idx_p, part in enumerate(parts):
        m_id = _safe_usd_ident(f"Mat_{idx_p}_{part.material.name}")
        mat_names.append(m_id)
        r, g, b, a = part.material.base_color_rgba
        lines.extend(
            [
                f'        def Material "{m_id}"',
                "        {",
                f'            token outputs:surface.connect = </FreeCADRoot/Materials/{m_id}/PBRShader.outputs:surface>',
                '            def Shader "PBRShader"',
                "            {",
                '                uniform token info:id = "UsdPreviewSurface"',
                f"                color3f inputs:diffuseColor = ({r:.4f}, {g:.4f}, {b:.4f})",
                f"                float inputs:metallic = {part.material.metallic:.3f}",
                f"                float inputs:roughness = {part.material.roughness:.3f}",
                f"                float inputs:opacity = {a:.3f}",
                "                token outputs:surface",
                "            }",
                "        }",
            ]
        )
    lines.append("    }")

    for idx_p, part in enumerate(parts):
        mesh_id = _safe_usd_ident(f"{part.label}_{idx_p}")
        pos_m = _z_up_mm_to_y_up_m(part.positions_mm)
        nrm_y = _z_up_dir_to_y_up(part.normals)
        idx = part.indices.astype(np.int64)
        n_tris = len(idx) // 3

        pts_str = ", ".join(f"({p[0]:.5f}, {p[1]:.5f}, {p[2]:.5f})" for p in pos_m)
        nrm_str = ", ".join(f"({n[0]:.5f}, {n[1]:.5f}, {n[2]:.5f})" for n in nrm_y)
        cnt_str = ", ".join(["3"] * n_tris)
        idx_str = ", ".join(str(int(i)) for i in idx)

        lines.extend(
            [
                f'    def Mesh "{mesh_id}" (',
                '        prepend apiSchemas = ["MaterialBindingAPI"]',
                "    )",
                "    {",
                f"        rel material:binding = </FreeCADRoot/Materials/{mat_names[idx_p]}>",
                f"        int[] faceVertexCounts = [{cnt_str}]",
                f"        int[] faceVertexIndices = [{idx_str}]",
                f"        point3f[] points = [{pts_str}]",
                f'        normal3f[] normals = [{nrm_str}] (',
                '            interpolation = "vertex"',
                "        )",
                '        uniform token subdivisionScheme = "none"',
                "    }",
            ]
        )

    lines.append("}")
    return "\n".join(lines) + "\n"


def _write_aligned_usdz(usda_bytes: bytes, output_path: str, entry_name: str = "scene.usda") -> None:
    """Write a specification-compliant uncompressed USDZ archive with 64-byte data alignment."""
    # Compute exact extra-field padding so the local file payload starts on a 64-byte boundary
    # ZIP local header = 30 bytes + len(filename) + len(extra)
    name_bytes = entry_name.encode("utf-8")
    header_base = 30 + len(name_bytes)
    pad_needed = (64 - (header_base % 64)) % 64
    if 0 < pad_needed < 4:
        pad_needed += 64
    extra = b""
    if pad_needed >= 4:
        # Custom ZIP extra field ID 0x1986 (Apple USDZ alignment header) + data length + zeros
        extra = struct.pack("<HH", 0x1986, pad_needed - 4) + (b"\x00" * (pad_needed - 4))

    zi = zipfile.ZipInfo(entry_name)
    zi.compress_type = zipfile.ZIP_STORED
    zi.extra = extra

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr(zi, usda_bytes)


def export_usdz(
    objects: List[object],
    output_path: str,
    linear_deflection: float = 0.10,
    angular_deflection: float = 0.30,
) -> Dict[str, object]:
    """Export FreeCAD objects to .usdz (64-byte aligned package) or plain .usda."""
    parts = tessellate_document_objects(
        objects,
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
    )
    if not parts:
        raise ValueError("No exportable solid/shell geometry found for USD/USDZ export.")

    usda_text = build_usda_text(parts)
    usda_bytes = usda_text.encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    if output_path.lower().endswith(".usda") or output_path.lower().endswith(".usd"):
        with open(output_path, "wb") as fh:
            fh.write(usda_bytes)
    else:
        _write_aligned_usdz(usda_bytes, output_path, entry_name="scene.usda")

    total_tris = sum(len(p.indices) // 3 for p in parts)
    return {
        "path": output_path,
        "part_count": len(parts),
        "triangle_count": total_tris,
        "bytes": os.path.getsize(output_path),
    }


# FreeCAD file-format export handler entry points for .usdz / .usda
def export(export_list: List[object], filename: str):
    if filename.lower().endswith((".glb", ".gltf")):
        export_glb(export_list, filename)
    else:
        export_usdz(export_list, filename)
