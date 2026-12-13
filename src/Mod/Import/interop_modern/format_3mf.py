# SPDX-License-Identifier: LGPL-2.1-or-later

"""Zero-dependency native multi-color 3MF Core + Materials writer/reader & 1-Click Send to Slicer."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile

import numpy as np

from .normal_tessellator import (
    TessellatedPart,
    collect_exportable_objects,
    tessellate_document_objects,
)


_NS_CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"


def _rgba_to_hex(rgba: Tuple[float, float, float, float]) -> str:
    r = max(0, min(255, int(round(rgba[0] * 255.0))))
    g = max(0, min(255, int(round(rgba[1] * 255.0))))
    b = max(0, min(255, int(round(rgba[2] * 255.0))))
    a = max(0, min(255, int(round(rgba[3] * 255.0))))
    return f"#{r:02X}{g:02X}{b:02X}{a:02X}"


def _hex_to_rgba(hex_str: str) -> Tuple[float, float, float, float]:
    s = (hex_str or "#CCCCCCFF").strip().lstrip("#")
    if len(s) == 6:
        s = s + "FF"
    if len(s) != 8:
        return (0.78, 0.80, 0.84, 1.0)
    return (
        int(s[0:2], 16) / 255.0,
        int(s[2:4], 16) / 255.0,
        int(s[4:6], 16) / 255.0,
        int(s[6:8], 16) / 255.0,
    )


def export_3mf(
    objects: List[object],
    output_path: str,
    linear_deflection: float = 0.08,
    angular_deflection: float = 0.25,
) -> Dict[str, object]:
    """Export FreeCAD objects to multi-body, multi-color 3MF (mm units, preserved names & colors)."""
    parts = tessellate_document_objects(
        objects,
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
    )
    if not parts:
        raise ValueError("No exportable solid/shell geometry found for 3MF export.")

    return write_parts_to_3mf(parts, output_path)


def write_parts_to_3mf(parts: List[TessellatedPart], output_path: str) -> Dict[str, object]:
    """Write pre-tessellated multi-color parts into a standard 3MF archive."""
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Types xmlns="{_NS_CT}">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />\n'
        "</Types>\n"
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<Relationships xmlns="{_NS_REL}">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" />\n'
        "</Relationships>\n"
    )

    # Deduplicate base materials
    mat_entries: List[Tuple[str, str]] = []  # (name, hex_rgba)
    part_mat_idx: List[int] = []
    mat_lookup: Dict[Tuple[str, str], int] = {}
    for p in parts:
        key = (p.material.name, _rgba_to_hex(p.material.base_color_rgba))
        if key not in mat_lookup:
            mat_lookup[key] = len(mat_entries)
            mat_entries.append(key)
        part_mat_idx.append(mat_lookup[key])

    model_lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{_NS_CORE}">',
        '  <metadata name="Application">FreeCAD-modern</metadata>',
        "  <resources>",
        '    <basematerials id="1">',
    ]
    for mname, mhex in mat_entries:
        safe_m = mname.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
        model_lines.append(f'      <base name="{safe_m}" displaycolor="{mhex}" />')
    model_lines.append("    </basematerials>")

    total_tris = 0
    obj_ids: List[int] = []
    for idx_p, part in enumerate(parts):
        oid = idx_p + 2
        obj_ids.append(oid)
        pidx = part_mat_idx[idx_p]
        safe_lbl = part.label.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
        model_lines.append(
            f'    <object id="{oid}" name="{safe_lbl}" type="model" pid="1" pindex="{pidx}">'
        )
        model_lines.append("      <mesh>")
        model_lines.append("        <vertices>")
        for x, y, z in part.positions_mm:
            model_lines.append(f'          <vertex x="{float(x):.5f}" y="{float(y):.5f}" z="{float(z):.5f}" />')
        model_lines.append("        </vertices>")
        model_lines.append("        <triangles>")
        tris = part.indices.reshape(-1, 3)
        total_tris += len(tris)
        for v1, v2, v3 in tris:
            model_lines.append(f'          <triangle v1="{int(v1)}" v2="{int(v2)}" v3="{int(v3)}" />')
        model_lines.append("        </triangles>")
        model_lines.append("      </mesh>")
        model_lines.append("    </object>")

    model_lines.append("  </resources>")
    model_lines.append("  <build>")
    for oid in obj_ids:
        model_lines.append(f'    <item objectid="{oid}" />')
    model_lines.append("  </build>")
    model_lines.append("</model>\n")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", "\n".join(model_lines))

    return {
        "path": output_path,
        "part_count": len(parts),
        "triangle_count": total_tris,
        "material_count": len(mat_entries),
        "bytes": os.path.getsize(output_path),
    }


def parse_3mf(path: str) -> List[Dict[str, object]]:
    """Parse a 3MF archive into list of dicts with name, vertices_mm, triangles, color_rgba, unit_scale."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"3MF file not found: {path}")

    unit_scales = {
        "micron": 0.001,
        "millimeter": 1.0,
        "centimeter": 10.0,
        "inch": 25.4,
        "foot": 304.8,
        "meter": 1000.0,
    }

    with zipfile.ZipFile(path, "r") as zf:
        model_names = [n for n in zf.namelist() if n.lower().endswith(".model")]
        if not model_names:
            raise ValueError("Invalid 3MF archive: no .model XML found.")
        xml_bytes = zf.read(model_names[0])

    root = ET.fromstring(xml_bytes)
    unit_str = (root.attrib.get("unit", "millimeter") or "millimeter").lower()
    scale = unit_scales.get(unit_str, 1.0)

    # Strip namespace helper
    def _tag(el) -> str:
        return el.tag.split("}")[-1] if "}" in el.tag else el.tag

    # Collect basematerials
    base_mats: Dict[str, List[Tuple[str, Tuple[float, float, float, float]]]] = {}
    objects_out: List[Dict[str, object]] = []

    for elem in root.iter():
        if _tag(elem) == "basematerials":
            bid = elem.attrib.get("id", "1")
            entries = []
            for child in elem:
                if _tag(child) == "base":
                    entries.append(
                        (child.attrib.get("name", "Mat"), _hex_to_rgba(child.attrib.get("displaycolor", "#CCCCCCFF")))
                    )
            base_mats[bid] = entries

    for elem in root.iter():
        if _tag(elem) != "object":
            continue
        oid = elem.attrib.get("id", "0")
        name = elem.attrib.get("name", f"Part_{oid}")
        pid = elem.attrib.get("pid", "")
        pindex = int(elem.attrib.get("pindex", "0") or 0)
        rgba = (0.78, 0.80, 0.84, 1.0)
        mat_name = ""
        if pid in base_mats and 0 <= pindex < len(base_mats[pid]):
            mat_name, rgba = base_mats[pid][pindex]

        verts: List[Tuple[float, float, float]] = []
        tris: List[Tuple[int, int, int]] = []
        for sub in elem.iter():
            t = _tag(sub)
            if t == "vertex":
                verts.append(
                    (
                        float(sub.attrib["x"]) * scale,
                        float(sub.attrib["y"]) * scale,
                        float(sub.attrib["z"]) * scale,
                    )
                )
            elif t == "triangle":
                tris.append((int(sub.attrib["v1"]), int(sub.attrib["v2"]), int(sub.attrib["v3"])))

        if verts and tris:
            objects_out.append(
                {
                    "id": oid,
                    "name": name,
                    "material_name": mat_name,
                    "color_rgba": rgba,
                    "vertices_mm": np.asarray(verts, dtype=np.float64),
                    "triangles": np.asarray(tris, dtype=np.int32),
                    "unit_original": unit_str,
                }
            )
    return objects_out


def import_3mf_into_document(doc, path: str) -> List[object]:
    """Import a 3MF file into a FreeCAD document preserving multi-part names & colors."""
    import FreeCAD
    import Part

    parsed = parse_3mf(path)
    created: List[object] = []
    for idx, item in enumerate(parsed, start=1):
        verts = item["vertices_mm"]
        tris = item["triangles"]
        safe_name = f"Import3MF_{idx}"
        obj = None
        # Prefer Mesh::Feature if Mesh module is built, otherwise clean Part::Feature compound shell
        try:
            import Mesh

            facets = [
                [tuple(verts[a]), tuple(verts[b]), tuple(verts[c])]
                for a, b, c in tris
            ]
            obj = doc.addObject("Mesh::Feature", safe_name)
            obj.Mesh = Mesh.Mesh(facets)
        except ImportError:
            faces = []
            for a, b, c in tris:
                p0 = FreeCAD.Vector(*verts[a])
                p1 = FreeCAD.Vector(*verts[b])
                p2 = FreeCAD.Vector(*verts[c])
                if (p1 - p0).Length < 1e-4 or (p2 - p1).Length < 1e-4 or (p0 - p2).Length < 1e-4:
                    continue
                try:
                    faces.append(Part.Face(Part.makePolygon([p0, p1, p2, p0])))
                except Exception:
                    continue
            obj = doc.addObject("Part::Feature", safe_name)
            try:
                shell = Part.Shell(faces)
                obj.Shape = Part.Solid(shell) if shell.isClosed() else shell
            except Exception:
                obj.Shape = Part.makeCompound(faces) if faces else Part.Shape()

        obj.Label = str(item["name"])
        if item.get("material_name"):
            obj.addProperty("App::PropertyString", "ModernMaterialName", "Appearance", "")
            obj.ModernMaterialName = str(item["material_name"])
        if FreeCAD.GuiUp and getattr(obj, "ViewObject", None) is not None:
            try:
                r, g, b, a = item["color_rgba"]
                obj.ViewObject.ShapeColor = (r, g, b)
                obj.ViewObject.Transparency = int(round((1.0 - a) * 100.0))
            except Exception:
                pass
        created.append(obj)

    doc.recompute()
    return created


# FreeCAD file-format handler entry points (used by FreeCAD.addImportType / addExportType)
def open(filename: str):
    import FreeCAD

    doc = FreeCAD.newDocument(os.path.splitext(os.path.basename(filename))[0])
    import_3mf_into_document(doc, filename)
    return doc


def insert(filename: str, docname: str):
    import FreeCAD

    doc = FreeCAD.getDocument(docname) if docname in FreeCAD.listDocuments() else FreeCAD.newDocument(docname)
    import_3mf_into_document(doc, filename)
    return doc


def export(export_list: List[object], filename: str):
    export_3mf(export_list, filename)


# ----------------------------------------------------------------------
# 1-Click Send to Slicer Auto-Discovery
# ----------------------------------------------------------------------
_SLICER_CANDIDATES: List[Tuple[str, List[str]]] = [
    ("OrcaSlicer", ["orca-slicer", "OrcaSlicer", "orcaslicer"]),
    ("PrusaSlicer", ["prusa-slicer", "PrusaSlicer", "prusaslicer"]),
    ("Bambu Studio", ["bambu-studio", "BambuStudio", "bambustudio"]),
    ("UltiMaker Cura", ["cura", "Cura", "UltiMaker-Cura"]),
    ("SuperSlicer", ["superslicer", "SuperSlicer"]),
]


def discover_installed_slicers() -> List[Dict[str, str]]:
    """Auto-detect installed 3D printing slicers on Linux, macOS, or Windows."""
    found: List[Dict[str, str]] = []
    sys_name = platform.system()
    extra_dirs = []
    if sys_name == "Darwin":
        extra_dirs = ["/Applications"]
    elif sys_name == "Windows":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        extra_dirs = [
            os.path.join(pf, "OrcaSlicer"),
            os.path.join(pf, "Prusa3D", "PrusaSlicer"),
            os.path.join(pf, "Bambu Studio"),
            os.path.join(pf, "UltiMaker Cura"),
        ]

    for display, bins in _SLICER_CANDIDATES:
        resolved = ""
        for b in bins:
            w = shutil.which(b)
            if w:
                resolved = w
                break
            if sys_name == "Darwin":
                app_bin = f"/Applications/{b}.app/Contents/MacOS/{b}"
                if os.path.isfile(app_bin):
                    resolved = app_bin
                    break
            for d in extra_dirs:
                cand = os.path.join(d, f"{b}.exe" if sys_name == "Windows" else b)
                if os.path.isfile(cand):
                    resolved = cand
                    break
            if resolved:
                break
        if resolved:
            found.append({"name": display, "binary": resolved})
    return found


def send_to_slicer(
    objects: List[object],
    slicer_binary: Optional[str] = None,
    linear_deflection: float = 0.05,
    launch: bool = True,
) -> Dict[str, object]:
    """Export selected CAD parts to a temporary multi-color 3MF and launch the chosen slicer."""
    tmp_dir = tempfile.mkdtemp(prefix="fc_slicer_")
    out_3mf = os.path.join(tmp_dir, "freecad_print_plate.3mf")
    info = export_3mf(objects, out_3mf, linear_deflection=linear_deflection)

    chosen = slicer_binary or ""
    if not chosen:
        slicers = discover_installed_slicers()
        if slicers:
            chosen = slicers[0]["binary"]

    launched = False
    if launch and chosen and os.path.isfile(chosen):
        subprocess.Popen([chosen, out_3mf], start_new_session=True)
        launched = True

    info["slicer_binary"] = chosen
    info["launched"] = launched
    return info
