# SPDX-License-Identifier: LGPL-2.1-or-later

"""1-Click Multi-Format Manufacturing & Visual Release Pack exporter (STEP + 3MF + GLB + USDZ + DXF + SVG + BOM)."""

from __future__ import annotations

import csv
import datetime
import json
import os
from typing import Dict, List, Optional
import zipfile

from .format_2d_fab import export_clean_2d_dxf, export_clean_2d_svg
from .format_3mf import export_3mf
from .format_gltf_usdz import export_glb, export_usdz
from .normal_tessellator import collect_exportable_objects, extract_pbr_material


RELEASE_PRESETS: Dict[str, List[str]] = {
    "full_manufacturing": ["step", "3mf", "glb", "usdz", "dxf", "svg", "bom"],
    "3d_printing": ["3mf", "step", "bom"],
    "cnc_laser_shop": ["step", "dxf", "svg", "bom"],
    "visual_ar_blender": ["glb", "usdz", "step"],
}


def export_bom_csv(objects: List[object], output_path: str) -> str:
    """Export clean part-level engineering BOM CSV with volume, bounding box & mass."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Item", "Object Name", "Label", "Material", "BBox X (mm)", "BBox Y (mm)", "BBox Z (mm)", "Volume (cm3)", "Est Mass (g)"])
        for idx, obj in enumerate(objects, start=1):
            shp = getattr(obj, "Shape", None)
            if shp is None or shp.isNull():
                continue
            bb = shp.BoundBox
            vol_cm3 = float(getattr(shp, "Volume", 0.0)) * 1.0e-3
            dens = float(getattr(obj, "ModernDensityKgM3", 0.0) or 2700.0)
            mass_g = vol_cm3 * (dens * 1.0e-3)
            mat = extract_pbr_material(obj)
            w.writerow([
                idx,
                obj.Name,
                obj.Label,
                mat.name,
                f"{bb.XLength:.2f}",
                f"{bb.YLength:.2f}",
                f"{bb.ZLength:.2f}",
                f"{vol_cm3:.3f}",
                f"{mass_g:.2f}",
            ])
    return output_path


def export_release_pack(
    doc,
    output_dir: str,
    objects: Optional[List[object]] = None,
    formats: Optional[List[str]] = None,
    preset: str = "full_manufacturing",
    create_zip: bool = True,
    linear_deflection: float = 0.08,
) -> Dict[str, object]:
    """Export a bundled multi-format engineering release pack with manifest JSON and optional ZIP."""
    import Part

    targets = collect_exportable_objects(doc, objects)
    if not targets:
        raise ValueError("No exportable solid/shell objects found in document.")

    fmts = [f.lower() for f in (formats if formats is not None else RELEASE_PRESETS.get(preset, RELEASE_PRESETS["full_manufacturing"]))]
    base_name = (getattr(doc, "Label", None) or getattr(doc, "Name", "ReleasePack")).replace(" ", "_")
    os.makedirs(output_dir, exist_ok=True)

    exported_files: Dict[str, str] = {}
    errors: Dict[str, str] = {}

    if "step" in fmts:
        try:
            step_path = os.path.join(output_dir, f"{base_name}.step")
            Part.export(targets, step_path)
            exported_files["step"] = step_path
        except Exception as exc:
            errors["step"] = str(exc)

    if "3mf" in fmts:
        try:
            p_3mf = os.path.join(output_dir, f"{base_name}.3mf")
            export_3mf(targets, p_3mf, linear_deflection=linear_deflection)
            exported_files["3mf"] = p_3mf
        except Exception as exc:
            errors["3mf"] = str(exc)

    if "glb" in fmts:
        try:
            p_glb = os.path.join(output_dir, f"{base_name}.glb")
            export_glb(targets, p_glb, linear_deflection=linear_deflection)
            exported_files["glb"] = p_glb
        except Exception as exc:
            errors["glb"] = str(exc)

    if "usdz" in fmts:
        try:
            p_usdz = os.path.join(output_dir, f"{base_name}.usdz")
            export_usdz(targets, p_usdz, linear_deflection=linear_deflection)
            exported_files["usdz"] = p_usdz
        except Exception as exc:
            errors["usdz"] = str(exc)

    if "dxf" in fmts:
        try:
            p_dxf = os.path.join(output_dir, f"{base_name}_1to1.dxf")
            export_clean_2d_dxf(targets[0], p_dxf)
            exported_files["dxf"] = p_dxf
        except Exception as exc:
            errors["dxf"] = str(exc)

    if "svg" in fmts:
        try:
            p_svg = os.path.join(output_dir, f"{base_name}_1to1.svg")
            export_clean_2d_svg(targets[0], p_svg)
            exported_files["svg"] = p_svg
        except Exception as exc:
            errors["svg"] = str(exc)

    if "bom" in fmts:
        try:
            p_bom = os.path.join(output_dir, f"{base_name}_BOM.csv")
            export_bom_csv(targets, p_bom)
            exported_files["bom"] = p_bom
        except Exception as exc:
            errors["bom"] = str(exc)

    manifest = {
        "project": base_name,
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "object_count": len(targets),
        "objects": [o.Label for o in targets],
        "files": {k: os.path.basename(v) for k, v in exported_files.items()},
        "errors": errors,
    }
    manifest_path = os.path.join(output_dir, "release_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    exported_files["manifest"] = manifest_path

    zip_path = ""
    if create_zip:
        zip_path = os.path.join(output_dir, f"{base_name}_ReleasePack.zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fpath in exported_files.values():
                if os.path.isfile(fpath):
                    zf.write(fpath, arcname=os.path.basename(fpath))

    return {
        "output_dir": output_dir,
        "files": exported_files,
        "zip_path": zip_path,
        "errors": errors,
        "object_count": len(targets),
    }
