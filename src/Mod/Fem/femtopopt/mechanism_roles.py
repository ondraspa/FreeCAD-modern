# SPDX-License-Identifier: LGPL-2.1-or-later

"""Semantic multi-body mechanism role tagging, 3D overlays & interface auto-wiring.

Enables loading any multi-part mechanism assembly (such as a monolithic piezo
amplifier) and assigning engineering roles directly on parts or faces:
  - Piezo Actuator
  - Locked / Ground
  - Preload Spring
  - Multiplier / Design Domain
  - Stylus / Output Tip
  - Keep-In (Preserve)
  - Keep-Out (Void)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from typing import Dict, List, Optional, Tuple

from femmodern.auto_contacts import ContactPair, detect_touching_face_pairs
from .piezo_model import normalize_vec3


ROLE_DEFINITIONS: Dict[str, Dict[str, object]] = {
    "piezo_actuator": {
        "label": "Piezo Actuator",
        "color": (0.15, 0.55, 0.98),
        "transparency": 0,
        "badge_hex": "#2563eb",
    },
    "locked_support": {
        "label": "Locked / Ground",
        "color": (0.28, 0.31, 0.37),
        "transparency": 0,
        "badge_hex": "#475569",
    },
    "preload_spring": {
        "label": "Preload Spring",
        "color": (0.96, 0.65, 0.14),
        "transparency": 0,
        "badge_hex": "#d97706",
    },
    "design_domain": {
        "label": "Multiplier / Design Domain",
        "color": (0.12, 0.72, 0.66),
        "transparency": 30,
        "badge_hex": "#0d9488",
    },
    "stylus_output": {
        "label": "Stylus / Output Tip",
        "color": (0.13, 0.77, 0.37),
        "transparency": 0,
        "badge_hex": "#16a34a",
    },
    "keep_in": {
        "label": "Keep-In (Preserve)",
        "color": (0.45, 0.38, 0.95),
        "transparency": 10,
        "badge_hex": "#6366f1",
    },
    "keep_out": {
        "label": "Keep-Out (Void)",
        "color": (0.90, 0.25, 0.25),
        "transparency": 55,
        "badge_hex": "#dc2626",
    },
}


@dataclass
class RoleAssignment:
    """A single semantic role bound to a FreeCAD object (and optional sub-faces)."""

    role: str
    object_name: str
    sub_elements: List[str] = field(default_factory=list)
    axis: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    free_stroke_um: float = 40.0
    blocking_force_n: float = 800.0
    preload_force_n: float = 120.0
    stiffness_n_mm: float = 8.0
    target_gain: float = 5.0
    output_stiffness_n_mm: float = 0.5
    volume_fraction: float = 0.40
    min_feature_mm: float = 1.5
    material_name: str = "Titanium Ti-6Al-4V"
    mode_25d: bool = True
    penalize_parasitic: bool = True


@dataclass
class MechanismInterface:
    """Detected contact interface between two semantic mechanism components."""

    role_a: str
    obj_a: str
    face_a: str
    role_b: str
    obj_b: str
    face_b: str
    gap_mm: float
    overlap_area_mm2: float
    coupling: str = "bonded"


def create_mechanism_study(doc, name: str = "ReverseTopologyStudy"):
    """Create (or retrieve) a persistent Reverse Topology study container in *doc*."""
    existing = get_active_mechanism_study(doc)
    if existing is not None and name == "ReverseTopologyStudy":
        return existing

    obj = doc.addObject("App::DocumentObjectGroup", name)
    obj.Label = "Reverse Topology Study"
    obj.addProperty(
        "App::PropertyString",
        "RoleAssignmentsJson",
        "ReverseTopology",
        "Serialized semantic role assignments",
    )
    obj.RoleAssignmentsJson = "[]"
    obj.addProperty(
        "App::PropertyString",
        "ObjectiveMode",
        "ReverseTopology",
        "Optimization goal: compliant_gain or min_compliance",
    )
    obj.ObjectiveMode = "compliant_gain"
    obj.addProperty(
        "App::PropertyFloat",
        "TargetVolumeFraction",
        "ReverseTopology",
        "Target material volume fraction (0.15..0.85)",
    )
    obj.TargetVolumeFraction = 0.40
    obj.addProperty(
        "App::PropertyFloat",
        "MinFeatureSizeMm",
        "ReverseTopology",
        "Minimum flexure/member width for density filter (mm)",
    )
    obj.MinFeatureSizeMm = 1.8
    obj.addProperty(
        "App::PropertyString",
        "DomainMaterial",
        "ReverseTopology",
        "Material preset for the optimized monolithic domain",
    )
    obj.DomainMaterial = "Titanium Ti-6Al-4V"
    obj.addProperty(
        "App::PropertyBool",
        "Mode25D",
        "ReverseTopology",
        "Extrude-constant 2.5D monolithic / Wire-EDM manufacturing constraint",
    )
    obj.Mode25D = True
    obj.addProperty(
        "App::PropertyString",
        "LastScorecardJson",
        "ReverseTopology",
        "Latest baseline or post-optimization scorecard",
    )
    obj.LastScorecardJson = "{}"
    doc.recompute()
    return obj


def get_active_mechanism_study(doc):
    """Return the first Reverse Topology study in *doc*, if any."""
    if doc is None:
        return None
    for obj in doc.Objects:
        if hasattr(obj, "RoleAssignmentsJson"):
            return obj
    return None


def load_role_assignments(study) -> List[RoleAssignment]:
    """Deserialize role assignments from *study*."""
    if study is None or not hasattr(study, "RoleAssignmentsJson"):
        return []
    try:
        raw = json.loads(study.RoleAssignmentsJson or "[]")
    except Exception:
        return []
    result: List[RoleAssignment] = []
    for entry in raw:
        axis = tuple(entry.get("axis", (1.0, 0.0, 0.0)))
        entry = dict(entry)
        entry["axis"] = (float(axis[0]), float(axis[1]), float(axis[2]))
        result.append(RoleAssignment(**entry))
    return result


def save_role_assignments(study, assignments: List[RoleAssignment]) -> None:
    """Serialize role assignments onto *study*."""
    data = [asdict(a) for a in assignments]
    study.RoleAssignmentsJson = json.dumps(data, indent=2)


def infer_primary_axis(obj, sub_elements: Optional[List[str]] = None, shortest: bool = False) -> Tuple[float, float, float]:
    """Infer a natural axis from selected face normal or solid bounding box."""
    if obj is None or not hasattr(obj, "Shape") or obj.Shape.isNull():
        return (1.0, 0.0, 0.0)
    if sub_elements:
        try:
            sub = obj.Shape.getElement(sub_elements[0])
            if hasattr(sub, "normalAt"):
                n = sub.normalAt(0.5, 0.5)
                return normalize_vec3((n.x, n.y, n.z))
        except Exception:
            pass
    bb = obj.Shape.BoundBox
    dims = [(bb.XLength, (1.0, 0.0, 0.0)), (bb.YLength, (0.0, 1.0, 0.0)), (bb.ZLength, (0.0, 0.0, 1.0))]
    dims.sort(key=lambda t: t[0], reverse=not shortest)
    return dims[0][1]


def assign_role(
    doc,
    study,
    role: str,
    obj,
    sub_elements: Optional[List[str]] = None,
    **kwargs,
) -> RoleAssignment:
    """Assign a semantic role to *obj* (and optional faces), updating 3D overlays."""
    if role not in ROLE_DEFINITIONS:
        raise ValueError(f"Unknown mechanism role: {role}")
    if obj is None:
        raise ValueError("Target FreeCAD object cannot be None.")

    subs = list(sub_elements or [])
    assignments = load_role_assignments(study)

    # Replace existing assignment for the exact same (obj, sub_elements) pair
    assignments = [
        a
        for a in assignments
        if not (a.object_name == obj.Name and a.sub_elements == subs)
    ]

    default_axis = infer_primary_axis(
        obj,
        sub_elements=subs,
        shortest=(role == "design_domain"),
    )
    axis = normalize_vec3(kwargs.pop("axis", default_axis))

    item = RoleAssignment(
        role=role,
        object_name=obj.Name,
        sub_elements=subs,
        axis=axis,
        **kwargs,
    )
    assignments.append(item)
    save_role_assignments(study, assignments)
    apply_role_visual_overlays(doc, study)
    return item


def remove_role(doc, study, index: int) -> None:
    """Delete a role assignment by index."""
    assignments = load_role_assignments(study)
    if 0 <= index < len(assignments):
        assignments.pop(index)
        save_role_assignments(study, assignments)
        apply_role_visual_overlays(doc, study)


def _make_arrow_shape(origin, direction, length_mm: float = 10.0):
    """Build a crisp 3D arrow solid (shaft cylinder + tip cone) for role glyphs."""
    import FreeCAD
    import Part

    dx, dy, dz = normalize_vec3(direction)
    dir_vec = FreeCAD.Vector(dx, dy, dz)
    orig = FreeCAD.Vector(*origin)
    shaft_len = max(2.0, length_mm * 0.68)
    cone_len = max(1.5, length_mm * 0.32)
    r_shaft = max(0.35, length_mm * 0.065)
    r_cone = r_shaft * 2.2

    shaft = Part.makeCylinder(r_shaft, shaft_len, orig, dir_vec)
    tip_base = orig + dir_vec * shaft_len
    cone = Part.makeCone(r_cone, 0.05, cone_len, tip_base, dir_vec)
    return Part.makeCompound([shaft, cone])


def apply_role_visual_overlays(doc, study) -> None:
    """Apply color-coded 3D shading and force/stroke direction arrows in GUI mode."""
    import FreeCAD

    assignments = load_role_assignments(study)
    if not FreeCAD.GuiUp:
        return

    # Color-code assigned solids
    for item in assignments:
        obj = doc.getObject(item.object_name)
        if obj is None or getattr(obj, "ViewObject", None) is None:
            continue
        meta = ROLE_DEFINITIONS[item.role]
        try:
            vo = obj.ViewObject
            color = meta["color"]
            if hasattr(vo, "ShapeColor"):
                vo.ShapeColor = color
            if hasattr(vo, "ShapeAppearance"):
                try:
                    mat = FreeCAD.Material()
                    mat.DiffuseColor = color
                    vo.ShapeAppearance = (mat,)
                except Exception:
                    pass
            if hasattr(vo, "Transparency") and not item.sub_elements:
                vo.Transparency = int(meta["transparency"])
        except Exception:
            pass

    # Rebuild directional glyph overlays for piezo, preload, and stylus roles
    glyph_name = f"{study.Name}_RoleGlyphs"
    old_glyph = doc.getObject(glyph_name)
    if old_glyph is not None:
        doc.removeObject(old_glyph.Name)

    import Part

    arrow_shapes = []
    for item in assignments:
        if item.role not in ("piezo_actuator", "preload_spring", "stylus_output"):
            continue
        obj = doc.getObject(item.object_name)
        if obj is None or not hasattr(obj, "Shape") or obj.Shape.isNull():
            continue
        bb = obj.Shape.BoundBox
        center = (bb.Center.x, bb.Center.y, bb.Center.z)
        length = max(6.0, min(20.0, float(bb.DiagonalLength) * 0.45))
        if item.sub_elements:
            try:
                sub = obj.Shape.getElement(item.sub_elements[0])
                c = sub.CenterOfMass
                center = (c.x, c.y, c.z)
            except Exception:
                pass
        try:
            arrow_shapes.append(_make_arrow_shape(center, item.axis, length_mm=length))
        except Exception:
            pass

    if arrow_shapes:
        glyph = doc.addObject("Part::Feature", glyph_name)
        glyph.Label = "Role Direction Glyphs"
        glyph.Shape = Part.makeCompound(arrow_shapes)
        study.addObject(glyph)
        try:
            glyph.ViewObject.ShapeColor = (0.98, 0.80, 0.15)
            glyph.ViewObject.DisplayMode = "Shaded"
        except Exception:
            pass
    doc.recompute()


def detect_mechanism_interfaces(doc, study, tolerance_mm: float = 0.25) -> List[MechanismInterface]:
    """Auto-detect contacting face pairs between all role-tagged bodies."""
    assignments = load_role_assignments(study)
    obj_role_map: Dict[str, str] = {}
    solids = []
    seen = set()
    for a in assignments:
        obj = doc.getObject(a.object_name)
        if obj is not None and obj.Name not in seen and hasattr(obj, "Shape") and not obj.Shape.isNull():
            seen.add(obj.Name)
            solids.append(obj)
            obj_role_map[obj.Name] = a.role

    pairs: List[ContactPair] = detect_touching_face_pairs(
        solids,
        tolerance_mm=tolerance_mm,
        min_overlap_area_mm2=0.1,
        default_type="bonded",
    )
    interfaces: List[MechanismInterface] = []
    for p in pairs:
        role_a = obj_role_map.get(p.obj_a.Name, "unknown")
        role_b = obj_role_map.get(p.obj_b.Name, "unknown")
        coupling = "preload_spring" if "preload_spring" in (role_a, role_b) else "bonded"
        interfaces.append(
            MechanismInterface(
                role_a=role_a,
                obj_a=p.obj_a.Name,
                face_a=p.face_a,
                role_b=role_b,
                obj_b=p.obj_b.Name,
                face_b=p.face_b,
                gap_mm=p.gap_mm,
                overlap_area_mm2=p.overlap_area_mm2,
                coupling=coupling,
            )
        )
    return interfaces


def create_demo_piezo_amplifier_doc(doc=None):
    """Build a realistic multi-part monolithic piezo-amplifier assembly (`mono1` fixture).

    Layout (X = piezo push axis, Y = amplified stylus output axis, Z = 8 mm plate thickness):
      - BaseMount (Locked / Ground):      X in [-10,  0], Y in [0, 32], Z in [0, 8]
      - PiezoActuator (Piezo Stack):      X in [  0, 18], Y in [4, 14], Z in [0, 8]
      - PreloadSpring (In front of piezo):X in [ 18, 22], Y in [4, 14], Z in [0, 8]
      - MultiplierBlank (Design Domain):  X in [  0, 60], Y in [0, 36], Z in [0, 8]
          with the piezo+preload pocket cut out so the blank wraps cleanly around it!
      - StylusTip (Output Tip):           X in [ 50, 60], Y in [36, 48], Z in [0, 8]

    Returns (doc, study, parts_dict).
    """
    import FreeCAD
    import Part

    if doc is None:
        doc = FreeCAD.newDocument("Mono1_PiezoAmplifier")

    thick = 8.0

    # 1. Grounded frame block on left (Locked)
    base_obj = doc.addObject("Part::Feature", "BaseFrame")
    base_obj.Label = "Base Frame (Ground)"
    base_obj.Shape = Part.makeBox(10.0, 36.0, thick, FreeCAD.Vector(-10.0, 0.0, 0.0))

    # 2. Piezo stack actuator
    piezo_obj = doc.addObject("Part::Feature", "PiezoActuator")
    piezo_obj.Label = "Piezo Actuator Stack"
    piezo_obj.Shape = Part.makeBox(18.0, 10.0, thick, FreeCAD.Vector(0.0, 4.0, 0.0))

    # 3. Preload spring pad directly in front of piezo
    preload_obj = doc.addObject("Part::Feature", "PreloadSpring")
    preload_obj.Label = "Preload Spring Flexure"
    preload_obj.Shape = Part.makeBox(4.0, 10.0, thick, FreeCAD.Vector(18.0, 4.0, 0.0))

    # 4. Monolithic Multiplier Design Domain (blank plate with piezo pocket cutout)
    outer_plate = Part.makeBox(60.0, 36.0, thick, FreeCAD.Vector(0.0, 0.0, 0.0))
    piezo_pocket = Part.makeBox(22.0, 10.0, thick, FreeCAD.Vector(0.0, 4.0, 0.0))
    mult_obj = doc.addObject("Part::Feature", "MultiplierDomain")
    mult_obj.Label = "Multiplier Flexure Blank"
    mult_obj.Shape = outer_plate.cut(piezo_pocket)

    # 5. Output Stylus tip on top-right of the multiplier
    stylus_obj = doc.addObject("Part::Feature", "StylusTip")
    stylus_obj.Label = "Output Stylus Tip"
    stylus_obj.Shape = Part.makeBox(10.0, 12.0, thick, FreeCAD.Vector(50.0, 36.0, 0.0))

    doc.recompute()

    study = create_mechanism_study(doc, "ReverseTopologyStudy")
    assign_role(
        doc,
        study,
        "locked_support",
        base_obj,
        axis=(-1.0, 0.0, 0.0),
    )
    assign_role(
        doc,
        study,
        "piezo_actuator",
        piezo_obj,
        axis=(1.0, 0.0, 0.0),
        free_stroke_um=40.0,
        blocking_force_n=800.0,
        preload_force_n=120.0,
    )
    assign_role(
        doc,
        study,
        "preload_spring",
        preload_obj,
        axis=(1.0, 0.0, 0.0),
        preload_force_n=120.0,
        stiffness_n_mm=10.0,
    )
    assign_role(
        doc,
        study,
        "design_domain",
        mult_obj,
        axis=(0.0, 0.0, 1.0),
        volume_fraction=0.38,
        min_feature_mm=2.2,
        material_name="Titanium Ti-6Al-4V",
        mode_25d=True,
    )
    assign_role(
        doc,
        study,
        "stylus_output",
        stylus_obj,
        axis=(0.0, 1.0, 0.0),
        target_gain=5.0,
        output_stiffness_n_mm=0.4,
        penalize_parasitic=True,
    )

    doc.recompute()
    parts = {
        "base": base_obj,
        "piezo": piezo_obj,
        "preload": preload_obj,
        "multiplier": mult_obj,
        "stylus": stylus_obj,
    }
    return doc, study, parts
