# SPDX-License-Identifier: LGPL-2.1-or-later

"""Clean 1:1 layered 2D Fabrication DXF / SVG exporter (arcs, circles, closed loops) + DWG auto-discovery."""

from __future__ import annotations

import math
import os
import platform
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple


_FAB_LAYERS = [
    ("CUT_OUTER", 1),  # red
    ("CUT_INNER", 3),  # green
    ("BEND_UP", 5),  # blue
    ("BEND_DOWN", 6),  # magenta
    ("ETCH", 4),  # cyan
    ("TEXT_MARK", 2),  # yellow
]


def _project_point_2d(pt, origin, u_axis, v_axis) -> Tuple[float, float]:
    d = pt - origin
    return (float(d.dot(u_axis)), float(d.dot(v_axis)))


def _face_local_frame(face):
    import FreeCAD

    n = face.normalAt(0.5, 0.5)
    n.normalize()
    ref = FreeCAD.Vector(1.0, 0.0, 0.0)
    if abs(n.dot(ref)) > 0.9:
        ref = FreeCAD.Vector(0.0, 1.0, 0.0)
    u = ref - n * ref.dot(n)
    u.normalize()
    v = n.cross(u)
    v.normalize()
    return face.CenterOfMass, u, v, n


def _extract_2d_entities(source_obj, projection_normal=None) -> Dict[str, List[Dict[str, object]]]:
    """Extract clean analytical 2D curves (CIRCLE, ARC, LINE, POLYLINE) grouped by fabrication layer."""
    import FreeCAD
    import Part

    shape = source_obj.Shape if hasattr(source_obj, "Shape") else source_obj
    if shape is None or shape.isNull():
        raise ValueError("No valid CAD geometry provided for 2D fabrication export.")

    origin = FreeCAD.Vector(0.0, 0.0, 0.0)
    u_ax = FreeCAD.Vector(1.0, 0.0, 0.0)
    v_ax = FreeCAD.Vector(0.0, 1.0, 0.0)
    n_ax = FreeCAD.Vector(0.0, 0.0, 1.0)

    # Choose best projection frame: planar face normal if single face, else largest planar face or XY!
    target_faces = []
    if isinstance(shape, Part.Face):
        target_faces = [shape]
        if isinstance(shape.Surface, Part.Plane):
            origin, u_ax, v_ax, n_ax = _face_local_frame(shape)
    elif getattr(shape, "Faces", None):
        planar_faces = [f for f in shape.Faces if isinstance(f.Surface, Part.Plane)]
        if planar_faces:
            best_f = max(planar_faces, key=lambda f: f.Area)
            origin, u_ax, v_ax, n_ax = _face_local_frame(best_f)
            # Include coplanar faces on the same plane if it's a flat plate / sheet-metal unfold
            target_faces = [
                f
                for f in planar_faces
                if abs(abs(f.normalAt(0.5, 0.5).dot(n_ax)) - 1.0) < 1e-3
                and abs((f.CenterOfMass - origin).dot(n_ax)) < 0.05
            ]

    if projection_normal is not None:
        n_ax = FreeCAD.Vector(*projection_normal)
        n_ax.normalize()
        ref = FreeCAD.Vector(1.0, 0.0, 0.0) if abs(n_ax.x) < 0.9 else FreeCAD.Vector(0.0, 1.0, 0.0)
        u_ax = ref - n_ax * ref.dot(n_ax)
        u_ax.normalize()
        v_ax = n_ax.cross(u_ax)

    entities: Dict[str, List[Dict[str, object]]] = {lname: [] for lname, _ in _FAB_LAYERS}

    def _emit_edge(edge, layer: str) -> None:
        curve = getattr(edge, "Curve", None)
        if isinstance(curve, Part.Circle) and abs(abs(curve.Axis.dot(n_ax)) - 1.0) < 1e-2:
            cx, cy = _project_point_2d(curve.Center, origin, u_ax, v_ax)
            r = float(curve.Radius)
            if edge.isClosed():
                entities[layer].append({"type": "CIRCLE", "cx": cx, "cy": cy, "r": r})
                return
            p0 = _project_point_2d(edge.valueAt(edge.FirstParameter), origin, u_ax, v_ax)
            pm = _project_point_2d(edge.valueAt(0.5 * (edge.FirstParameter + edge.LastParameter)), origin, u_ax, v_ax)
            p1 = _project_point_2d(edge.valueAt(edge.LastParameter), origin, u_ax, v_ax)
            a0 = math.degrees(math.atan2(p0[1] - cy, p0[0] - cx)) % 360.0
            am = math.degrees(math.atan2(pm[1] - cy, pm[0] - cx)) % 360.0
            a1 = math.degrees(math.atan2(p1[1] - cy, p1[0] - cx)) % 360.0
            # Ensure CCW DXF arc sweep contains midpoint am
            ccw_sweep = (a1 - a0) % 360.0
            mid_off = (am - a0) % 360.0
            if mid_off > ccw_sweep:
                a0, a1 = a1, a0
            entities[layer].append({"type": "ARC", "cx": cx, "cy": cy, "r": r, "a0": a0, "a1": a1})
            return

        if isinstance(curve, Part.Line):
            p0 = _project_point_2d(edge.valueAt(edge.FirstParameter), origin, u_ax, v_ax)
            p1 = _project_point_2d(edge.valueAt(edge.LastParameter), origin, u_ax, v_ax)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-4:
                entities[layer].append({"type": "LINE", "p0": p0, "p1": p1})
            return

        # Spline / ellipse / projected 3D edge -> smooth polyline
        pts3 = edge.discretize(Deflection=0.05)
        pts2 = [_project_point_2d(p, origin, u_ax, v_ax) for p in pts3]
        if len(pts2) >= 2:
            entities[layer].append({"type": "POLYLINE", "pts": pts2, "closed": bool(edge.isClosed())})

    if target_faces:
        for face in target_faces:
            outer_w = face.OuterWire
            for wire in face.Wires:
                layer = "CUT_OUTER" if wire.isSame(outer_w) else "CUT_INNER"
                for edge in wire.Edges:
                    _emit_edge(edge, layer)
    else:
        # Sketch or wire/edge collection
        for edge in getattr(shape, "Edges", []):
            _emit_edge(edge, "CUT_OUTER")

    # Optional sheet-metal bend line metadata attached on object (from Phase 16.6!)
    bend_json = getattr(source_obj, "SheetMetalBendLinesJson", "")
    if bend_json:
        import json

        try:
            for b in json.loads(bend_json):
                layer = "BEND_UP" if b.get("direction", "up") == "up" else "BEND_DOWN"
                entities[layer].append({"type": "LINE", "p0": tuple(b["p0"]), "p1": tuple(b["p1"])})
        except Exception:
            pass

    return entities


def _merge_collinear_lines(items: List[Dict[str, object]], tol: float = 1e-3) -> List[Dict[str, object]]:
    """Merge touching collinear LINE segments on the same layer to eliminate micro-fragments."""
    lines = [e for e in items if e["type"] == "LINE"]
    others = [e for e in items if e["type"] != "LINE"]
    merged = True
    while merged and len(lines) > 1:
        merged = False
        for i in range(len(lines)):
            a0, a1 = lines[i]["p0"], lines[i]["p1"]
            da = (a1[0] - a0[0], a1[1] - a0[1])
            la = math.hypot(da[0], da[1])
            if la < tol:
                continue
            ua = (da[0] / la, da[1] / la)
            for j in range(i + 1, len(lines)):
                b0, b1 = lines[j]["p0"], lines[j]["p1"]
                db = (b1[0] - b0[0], b1[1] - b0[1])
                lb = math.hypot(db[0], db[1])
                if lb < tol:
                    continue
                ub = (db[0] / lb, db[1] / lb)
                # Parallel check
                if abs(ua[0] * ub[1] - ua[1] * ub[0]) > 1e-3:
                    continue
                # Touching endpoint check
                new_seg = None
                if math.hypot(a1[0] - b0[0], a1[1] - b0[1]) < tol:
                    new_seg = (a0, b1)
                elif math.hypot(a1[0] - b1[0], a1[1] - b1[1]) < tol:
                    new_seg = (a0, b0)
                elif math.hypot(a0[0] - b0[0], a0[1] - b0[1]) < tol:
                    new_seg = (a1, b1)
                elif math.hypot(a0[0] - b1[0], a0[1] - b1[1]) < tol:
                    new_seg = (a1, b0)
                if new_seg is not None:
                    lines[i] = {"type": "LINE", "p0": new_seg[0], "p1": new_seg[1]}
                    lines.pop(j)
                    merged = True
                    break
            if merged:
                break
    return others + lines


def export_clean_2d_dxf(source_obj, output_path: str, projection_normal=None) -> Dict[str, object]:
    """Export clean 1:1 millimeter layered fabrication DXF (true CIRCLE/ARC + merged LINEs)."""
    entities_by_layer = _extract_2d_entities(source_obj, projection_normal=projection_normal)
    for lname in list(entities_by_layer.keys()):
        entities_by_layer[lname] = _merge_collinear_lines(entities_by_layer[lname])

    dxf: List[str] = [
        "0", "SECTION", "2", "HEADER",
        "9", "$INSUNITS", "70", "4",
        "0", "ENDSEC",
        "0", "SECTION", "2", "TABLES",
        "0", "TABLE", "2", "LAYER", "70", str(len(_FAB_LAYERS)),
    ]
    for lname, aci in _FAB_LAYERS:
        dxf.extend(["0", "LAYER", "2", lname, "70", "0", "62", str(aci), "6", "CONTINUOUS"])
    dxf.extend(["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"])

    total_ent = 0
    xs: List[float] = []
    ys: List[float] = []

    for lname, ents in entities_by_layer.items():
        for e in ents:
            et = e["type"]
            total_ent += 1
            if et == "CIRCLE":
                cx, cy, r = e["cx"], e["cy"], e["r"]
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
                dxf.extend([
                    "0", "CIRCLE", "8", lname,
                    "10", f"{cx:.4f}", "20", f"{cy:.4f}", "30", "0.0",
                    "40", f"{r:.4f}",
                ])
            elif et == "ARC":
                cx, cy, r = e["cx"], e["cy"], e["r"]
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
                dxf.extend([
                    "0", "ARC", "8", lname,
                    "10", f"{cx:.4f}", "20", f"{cy:.4f}", "30", "0.0",
                    "40", f"{r:.4f}",
                    "50", f"{e['a0']:.4f}", "51", f"{e['a1']:.4f}",
                ])
            elif et == "LINE":
                p0, p1 = e["p0"], e["p1"]
                xs.extend([p0[0], p1[0]])
                ys.extend([p0[1], p1[1]])
                dxf.extend([
                    "0", "LINE", "8", lname,
                    "10", f"{p0[0]:.4f}", "20", f"{p0[1]:.4f}", "30", "0.0",
                    "11", f"{p1[0]:.4f}", "21", f"{p1[1]:.4f}", "31", "0.0",
                ])
            elif et == "POLYLINE":
                pts = e["pts"]
                for px, py in pts:
                    xs.append(px)
                    ys.append(py)
                dxf.extend(["0", "POLYLINE", "8", lname, "66", "1", "70", "1" if e["closed"] else "0"])
                for px, py in pts:
                    dxf.extend(["0", "VERTEX", "8", lname, "10", f"{px:.4f}", "20", f"{py:.4f}", "30", "0.0"])
                dxf.extend(["0", "SEQEND", "8", lname])

    dxf.extend(["0", "ENDSEC", "0", "EOF"])
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(dxf) + "\n")

    w_mm = (max(xs) - min(xs)) if xs else 0.0
    h_mm = (max(ys) - min(ys)) if ys else 0.0
    return {
        "path": output_path,
        "entity_count": total_ent,
        "width_mm": round(w_mm, 3),
        "height_mm": round(h_mm, 3),
        "layers": [k for k, v in entities_by_layer.items() if v],
    }


def export_clean_2d_svg(source_obj, output_path: str, projection_normal=None) -> Dict[str, object]:
    """Export 1:1 millimeter layered fabrication SVG (LightBurn / laser / waterjet ready)."""
    entities_by_layer = _extract_2d_entities(source_obj, projection_normal=projection_normal)
    for lname in list(entities_by_layer.keys()):
        entities_by_layer[lname] = _merge_collinear_lines(entities_by_layer[lname])

    xs: List[float] = []
    ys: List[float] = []
    for ents in entities_by_layer.values():
        for e in ents:
            if e["type"] in ("CIRCLE", "ARC"):
                xs.extend([e["cx"] - e["r"], e["cx"] + e["r"]])
                ys.extend([e["cy"] - e["r"], e["cy"] + e["r"]])
            elif e["type"] == "LINE":
                xs.extend([e["p0"][0], e["p1"][0]])
                ys.extend([e["p0"][1], e["p1"][1]])
            elif e["type"] == "POLYLINE":
                for px, py in e["pts"]:
                    xs.append(px)
                    ys.append(py)

    min_x, max_x = (min(xs), max(xs)) if xs else (0.0, 100.0)
    min_y, max_y = (min(ys), max(ys)) if ys else (0.0, 100.0)
    pad = 5.0
    w = max(1.0, (max_x - min_x) + 2.0 * pad)
    h = max(1.0, (max_y - min_y) + 2.0 * pad)

    def _tx(x: float) -> float:
        return (x - min_x) + pad

    def _ty(y: float) -> float:
        return (max_y - y) + pad

    layer_colors = {
        "CUT_OUTER": ("#dc2626", ""),
        "CUT_INNER": ("#16a34a", ""),
        "BEND_UP": ("#2563eb", ' stroke-dasharray="4,2"'),
        "BEND_DOWN": ("#9333ea", ' stroke-dasharray="2,2"'),
        "ETCH": ("#0891b2", ""),
        "TEXT_MARK": ("#ca8a04", ""),
    }

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" viewBox="0 0 {w:.3f} {h:.3f}">'
    ]
    total_ent = 0
    for lname, ents in entities_by_layer.items():
        if not ents:
            continue
        stroke, dash = layer_colors.get(lname, ("#000000", ""))
        svg.append(f'  <g id="{lname}" fill="none" stroke="{stroke}" stroke-width="0.25"{dash}>')
        for e in ents:
            total_ent += 1
            et = e["type"]
            if et == "CIRCLE":
                svg.append(f'    <circle cx="{_tx(e["cx"]):.3f}" cy="{_ty(e["cy"]):.3f}" r="{e["r"]:.3f}" />')
            elif et == "ARC":
                a0 = math.radians(e["a0"])
                a1 = math.radians(e["a1"])
                r = e["r"]
                x0, y0 = _tx(e["cx"] + r * math.cos(a0)), _ty(e["cy"] + r * math.sin(a0))
                x1, y1 = _tx(e["cx"] + r * math.cos(a1)), _ty(e["cy"] + r * math.sin(a1))
                sweep_deg = (e["a1"] - e["a0"]) % 360.0
                large = 1 if sweep_deg > 180.0 else 0
                # SVG Y-down flips CCW into sweep-flag=0
                svg.append(f'    <path d="M {x0:.3f} {y0:.3f} A {r:.3f} {r:.3f} 0 {large} 0 {x1:.3f} {y1:.3f}" />')
            elif et == "LINE":
                p0, p1 = e["p0"], e["p1"]
                svg.append(
                    f'    <line x1="{_tx(p0[0]):.3f}" y1="{_ty(p0[1]):.3f}" '
                    f'x2="{_tx(p1[0]):.3f}" y2="{_ty(p1[1]):.3f}" />'
                )
            elif et == "POLYLINE":
                pstr = " ".join(f"{_tx(px):.3f},{_ty(py):.3f}" for px, py in e["pts"])
                tag = "polygon" if e["closed"] else "polyline"
                svg.append(f'    <{tag} points="{pstr}" />')
        svg.append("  </g>")
    svg.append("</svg>\n")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(svg))
    return {
        "path": output_path,
        "entity_count": total_ent,
        "width_mm": round(max_x - min_x, 3),
        "height_mm": round(max_y - min_y, 3),
    }


# ----------------------------------------------------------------------
# Direct DWG Import / Export Auto-Discovery (LibreDWG / ODA File Converter)
# ----------------------------------------------------------------------
def discover_dwg_converters() -> Dict[str, str]:
    """Auto-discover installed LibreDWG (`dwg2dxf`/`dxf2dwg`) or ODA File Converter."""
    found: Dict[str, str] = {}
    for tool in ("dwg2dxf", "dxf2dwg", "ODAFileConverter"):
        p = shutil.which(tool)
        if p:
            found[tool] = p
    if "ODAFileConverter" not in found:
        candidates = [
            "/usr/bin/ODAFileConverter",
            "/usr/local/bin/ODAFileConverter",
            "/Applications/ODAFileConverter.app/Contents/MacOS/ODAFileConverter",
        ]
        if platform.system() == "Windows":
            pf = os.environ.get("ProgramFiles", r"C:\Program Files")
            candidates.append(os.path.join(pf, "ODA", "ODAFileConverter", "ODAFileConverter.exe"))
        for c in candidates:
            if os.path.isfile(c):
                found["ODAFileConverter"] = c
                break
    return found


def convert_dwg_to_dxf(dwg_path: str, output_dxf_path: str) -> str:
    """Convert DWG -> DXF using auto-discovered LibreDWG or ODA File Converter."""
    tools = discover_dwg_converters()
    if "dwg2dxf" in tools:
        subprocess.run([tools["dwg2dxf"], "-o", output_dxf_path, dwg_path], check=True, capture_output=True)
        return output_dxf_path
    if "ODAFileConverter" in tools:
        in_dir = os.path.dirname(os.path.abspath(dwg_path))
        out_dir = os.path.dirname(os.path.abspath(output_dxf_path))
        subprocess.run(
            [tools["ODAFileConverter"], in_dir, out_dir, "ACAD2018", "DXF", "0", "1", os.path.basename(dwg_path)],
            check=True,
            capture_output=True,
        )
        produced = os.path.join(out_dir, os.path.splitext(os.path.basename(dwg_path))[0] + ".dxf")
        if os.path.isfile(produced) and produced != output_dxf_path:
            shutil.move(produced, output_dxf_path)
        return output_dxf_path
    raise RuntimeError(
        "No DWG converter found. Install GNU LibreDWG (`sudo apt install libredwg-tools`) "
        "or ODA File Converter to enable direct DWG import/export."
    )


def convert_dxf_to_dwg(dxf_path: str, output_dwg_path: str) -> str:
    """Convert DXF -> DWG using auto-discovered LibreDWG or ODA File Converter."""
    tools = discover_dwg_converters()
    if "dxf2dwg" in tools:
        subprocess.run([tools["dxf2dwg"], "-o", output_dwg_path, dxf_path], check=True, capture_output=True)
        return output_dwg_path
    if "ODAFileConverter" in tools:
        in_dir = os.path.dirname(os.path.abspath(dxf_path))
        out_dir = os.path.dirname(os.path.abspath(output_dwg_path))
        subprocess.run(
            [tools["ODAFileConverter"], in_dir, out_dir, "ACAD2018", "DWG", "0", "1", os.path.basename(dxf_path)],
            check=True,
            capture_output=True,
        )
        produced = os.path.join(out_dir, os.path.splitext(os.path.basename(dxf_path))[0] + ".dwg")
        if os.path.isfile(produced) and produced != output_dwg_path:
            shutil.move(produced, output_dwg_path)
        return output_dwg_path
    raise RuntimeError(
        "No DWG converter found. Install GNU LibreDWG (`sudo apt install libredwg-tools`) "
        "or ODA File Converter to enable direct DWG export."
    )
