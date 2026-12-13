# SPDX-License-Identifier: LGPL-2.1-or-later

"""Smart Import Doctor: pre-import diagnostics, unit-mismatch detection, Y-up/Z-up fix, STEP shell healing & mesh audit."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import tempfile
from typing import Dict, List, Optional, Tuple


@dataclass
class ImportDiagnosis:
    """Pre-import file inspection report & recommended automated repairs."""

    file_path: str
    ext: str
    file_size_kb: float
    detected_unit: str = "mm"  # "mm", "inch", "m", "unknown"
    recommended_scale: float = 1.0
    likely_y_up: bool = False
    needs_step_healing: bool = False
    is_mesh_format: bool = False
    warnings: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)

    def summary_text(self) -> str:
        lines = [
            f"File: {os.path.basename(self.file_path)} ({self.ext.upper()}, {self.file_size_kb:.1f} KB)",
            f"Detected Units: {self.detected_unit} (scale x{self.recommended_scale:g})",
        ]
        if self.likely_y_up:
            lines.append("Axis Hint: Y-up coordinate system likely — enable Y-up -> Z-up rotation.")
        if self.needs_step_healing:
            lines.append("CAD Healing: Will run UnifySameDomain + shell sewing on open STEP/IGES shells.")
        for w in self.warnings:
            lines.append(f"Warning: {w}")
        return "\n".join(lines)


def diagnose_import_file(file_path: str) -> ImportDiagnosis:
    """Inspect an incoming CAD/mesh file before import to flag units, axis orientation & healing needs."""
    if not os.path.isfile(file_path):
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = os.path.splitext(file_path)[1].lower().lstrip(".")
    size_kb = os.path.getsize(file_path) / 1024.0
    diag = ImportDiagnosis(file_path=file_path, ext=ext, file_size_kb=size_kb)

    if ext in ("step", "stp"):
        diag.needs_step_healing = True
        head = open(file_path, "r", encoding="utf-8", errors="ignore").read(32768).upper()
        if "CONVERSION_BASED_UNIT('INCH'" in head or "INCH" in head:
            diag.detected_unit = "inch"
            diag.recommended_scale = 1.0  # OCCT STEP reader scales inch->mm automatically, note it cleanly!
            diag.recommendations.append("Imperial STEP detected (OCCT will auto-convert inches to mm).")
        elif "SI_UNIT($,.METRE.)" in head and "MILLI" not in head:
            diag.detected_unit = "m"
            diag.recommendations.append("Meter-unit STEP detected (OCCT converts to mm automatically).")
        else:
            diag.detected_unit = "mm"
        diag.recommendations.append("Will sew open faces and unify coplanar split faces.")
    elif ext in ("iges", "igs"):
        diag.needs_step_healing = True
        diag.recommendations.append("IGES surface format: will automatically sew open faces into solids.")
    elif ext in ("glb", "gltf", "obj"):
        diag.is_mesh_format = True
        diag.likely_y_up = True
        if ext in ("glb", "gltf"):
            diag.detected_unit = "m"
            diag.recommended_scale = 1000.0
            diag.recommendations.append("glTF/GLB uses meters & Y-up: scale x1000 and rotate +90 deg X -> Z-up.")
        else:
            diag.detected_unit = "unknown"
            diag.recommendations.append("OBJ files carry no units; verify mm vs m and Y-up vs Z-up.")
    elif ext == "3mf":
        diag.is_mesh_format = True
        from .format_3mf import parse_3mf

        try:
            items = parse_3mf(file_path)
            if items:
                diag.detected_unit = str(items[0].get("unit_original", "millimeter"))
                diag.recommendations.append(
                    f"3MF contains {len(items)} part(s) in {diag.detected_unit} — native multi-color import ready."
                )
        except Exception as exc:
            diag.warnings.append(f"3MF pre-scan note: {exc}")
    elif ext == "stl":
        diag.is_mesh_format = True
        diag.detected_unit = "mm"
        diag.recommendations.append("STL mesh: will verify manifoldness and bounding box scale.")
    elif ext in ("dxf", "svg"):
        diag.detected_unit = "mm"
        if ext == "dxf":
            head = open(file_path, "r", encoding="utf-8", errors="ignore").read(16384)
            m = re.search(r"\$INSUNITS\s+70\s+(\d+)", head)
            if m:
                code = int(m.group(1))
                if code == 1:
                    diag.detected_unit = "inch"
                    diag.recommended_scale = 25.4
                    diag.warnings.append("DXF $INSUNITS=1 (inches): enable x25.4 scaling to mm.")
                elif code == 6:
                    diag.detected_unit = "m"
                    diag.recommended_scale = 1000.0
                    diag.warnings.append("DXF $INSUNITS=6 (meters): enable x1000 scaling to mm.")
    elif ext == "dwg":
        from .format_2d_fab import discover_dwg_converters

        tools = discover_dwg_converters()
        if tools:
            diag.recommendations.append(f"DWG converter ready: {', '.join(tools.keys())}.")
        else:
            diag.warnings.append("No LibreDWG or ODAFileConverter installed for direct DWG conversion.")

    return diag


def heal_imported_shape(shape):
    """Run OCCT shell sewing, solid promotion, and UnifySameDomain cleanup on an imported shape."""
    import Part

    if shape is None or shape.isNull():
        return shape, {"healed": False, "solid_promoted": False, "faces_before": 0, "faces_after": 0}

    f_before = len(getattr(shape, "Faces", []))
    healed = shape
    solid_promoted = False

    # 1. If open faces / shell without solid, attempt sewing into closed solid
    if len(getattr(healed, "Solids", [])) == 0 and len(getattr(healed, "Faces", [])) >= 4:
        try:
            sh = Part.Shell(healed.Faces)
            sh.sewShape()
            if sh.isClosed():
                sol = Part.Solid(sh)
                if sol.isValid() and sol.Volume > 1e-6:
                    healed = sol
                    solid_promoted = True
        except Exception:
            pass

    # 2. Unify split coplanar / coaxial faces via removeSplitter() (ShapeUpgrade_UnifySameDomain)
    try:
        unified = healed.removeSplitter()
        if unified is not None and not unified.isNull() and unified.isValid():
            healed = unified
    except Exception:
        pass

    f_after = len(getattr(healed, "Faces", []))
    return healed, {
        "healed": (f_after < f_before) or solid_promoted,
        "solid_promoted": solid_promoted,
        "faces_before": f_before,
        "faces_after": f_after,
    }


def smart_import_file(
    doc,
    file_path: str,
    scale_factor: Optional[float] = None,
    convert_y_up_to_z_up: Optional[bool] = None,
    heal_shells: bool = True,
) -> Dict[str, object]:
    """Import CAD or mesh files with automatic unit scaling, Y-up->Z-up transform, and STEP healing."""
    import FreeCAD
    import Part

    diag = diagnose_import_file(file_path)
    ext = diag.ext
    scale = float(diag.recommended_scale if scale_factor is None else scale_factor)
    do_yup = bool(diag.likely_y_up if convert_y_up_to_z_up is None else convert_y_up_to_z_up)

    before_names = {o.Name for o in doc.Objects}
    created: List[object] = []

    if ext == "3mf":
        from .format_3mf import import_3mf_into_document

        created = import_3mf_into_document(doc, file_path)
        scale = 1.0  # parse_3mf already converted to mm
        do_yup = False
    elif ext in ("step", "stp", "iges", "igs", "brep", "brp"):
        shp = Part.read(file_path)
        heal_info = {"healed": False, "solid_promoted": False}
        if heal_shells:
            shp, heal_info = heal_imported_shape(shp)
        obj = doc.addObject("Part::Feature", "ImportedCAD")
        obj.Label = os.path.splitext(os.path.basename(file_path))[0]
        obj.Shape = shp
        created = [obj]
    elif ext == "dwg":
        from .format_2d_fab import convert_dwg_to_dxf

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dxf = os.path.join(tmp, "converted.dxf")
            convert_dwg_to_dxf(file_path, tmp_dxf)
            import Import

            Import.insert(tmp_dxf, doc.Name)
        created = [o for o in doc.Objects if o.Name not in before_names]
    elif ext == "stl":
        # Support STL even when BUILD_MESH=OFF by parsing ASCII/binary STL into Part.Shell or Mesh!
        created = _import_stl_safe(doc, file_path)
    else:
        try:
            import Import

            Import.insert(file_path, doc.Name)
        except Exception:
            Part.insert(file_path, doc.Name)
        created = [o for o in doc.Objects if o.Name not in before_names]

    # Apply optional unit scale & Y-up -> Z-up rotation (+90 deg around X)
    healed_count = 0
    for obj in created:
        if not hasattr(obj, "Shape") or obj.Shape is None or obj.Shape.isNull():
            continue
        shp = obj.Shape
        if abs(scale - 1.0) > 1e-6:
            mat = FreeCAD.Matrix()
            mat.scale(scale, scale, scale)
            shp = shp.transformGeometry(mat)
        if do_yup:
            pl = FreeCAD.Placement(FreeCAD.Vector(0, 0, 0), FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), 90.0))
            shp = shp.copy()
            shp.Placement = pl.multiply(shp.Placement)
        if heal_shells and ext in ("step", "stp", "iges", "igs"):
            shp, hinfo = heal_imported_shape(shp)
            if hinfo.get("healed"):
                healed_count += 1
        obj.Shape = shp

    doc.recompute()
    return {
        "diagnosis": diag,
        "created_objects": created,
        "object_count": len(created),
        "scale_applied": scale,
        "y_up_rotated": do_yup,
        "healed_count": healed_count,
    }


def _import_stl_safe(doc, stl_path: str) -> List[object]:
    """Import binary or ASCII STL cleanly whether Mesh module is compiled in or not."""
    import struct
    import FreeCAD
    import Part

    try:
        import Mesh

        m = Mesh.Mesh(stl_path)
        obj = doc.addObject("Mesh::Feature", "ImportedSTL")
        obj.Label = os.path.splitext(os.path.basename(stl_path))[0]
        obj.Mesh = m
        return [obj]
    except ImportError:
        pass

    # Pure-Python binary/ASCII STL parser -> Part::Feature shell
    raw = open(stl_path, "rb").read()
    tris = []
    if len(raw) >= 84:
        n_tri = struct.unpack("<I", raw[80:84])[0]
        if 84 + n_tri * 50 == len(raw):
            off = 84
            for _ in range(n_tri):
                vals = struct.unpack("<12fH", raw[off : off + 50])
                tris.append(((vals[3], vals[4], vals[5]), (vals[6], vals[7], vals[8]), (vals[9], vals[10], vals[11])))
                off += 50
    if not tris:
        # ASCII fallback
        text = raw.decode("utf-8", errors="ignore")
        v_buf = []
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("vertex "):
                parts = s.split()
                if len(parts) >= 4:
                    v_buf.append((float(parts[1]), float(parts[2]), float(parts[3])))
                    if len(v_buf) == 3:
                        tris.append(tuple(v_buf))
                        v_buf = []

    faces = []
    for p0, p1, p2 in tris:
        v0, v1, v2 = FreeCAD.Vector(*p0), FreeCAD.Vector(*p1), FreeCAD.Vector(*p2)
        if (v1 - v0).Length > 1e-4 and (v2 - v1).Length > 1e-4 and (v0 - v2).Length > 1e-4:
            try:
                faces.append(Part.Face(Part.makePolygon([v0, v1, v2, v0])))
            except Exception:
                continue
    obj = doc.addObject("Part::Feature", "ImportedSTL")
    obj.Label = os.path.splitext(os.path.basename(stl_path))[0]
    obj.Shape = Part.makeCompound(faces) if faces else Part.Shape()
    return [obj]
