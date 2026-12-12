# SPDX-License-Identifier: LGPL-2.1-or-later

"""Headless Modern FEM study management, validation, CalculiX solve & reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import math
import os
import tempfile
from typing import Dict, List, Optional, Tuple

from .auto_contacts import (
    ContactPair,
    build_assembly_mesh_source,
    create_fem_constraints_for_pairs,
    detect_touching_face_pairs,
)
from .auto_mesh import AutoMeshMetrics, generate_auto_mesh
from .material_presets import (
    MaterialPreset,
    apply_material_preset,
    get_material_preset,
    resolve_material_for_object,
)
from .solver_discovery import ensure_configured_solvers, get_solver_health


STUDY_TYPE_LABELS = {
    "static": "Static Structural",
    "frequency": "Modal / Natural Frequency",
    "buckling": "Linear Buckling",
    "thermomech": "Steady Thermal-Mechanical",
}


@dataclass
class StudyReadinessItem:
    """Single traffic-light checklist row in the Modern FEM Study Inspector."""

    key: str
    label: str
    status: str  # "ok", "warn", "error"
    detail: str


@dataclass
class StudySummary:
    """Key engineering metrics extracted from a completed FEM solve."""

    study_name: str
    study_type: str
    converged: bool
    max_stress_mpa: float = 0.0
    yield_strength_mpa: float = 0.0
    min_fos: float = 0.0
    max_disp_mm: float = 0.0
    eigen_frequencies_hz: List[float] = field(default_factory=list)
    buckling_factors: List[float] = field(default_factory=list)
    node_count: int = 0
    element_count: int = 0
    max_stress_pos_mm: Optional[Tuple[float, float, float]] = None
    max_disp_pos_mm: Optional[Tuple[float, float, float]] = None
    result_object: object = None
    pipeline_object: object = None
    diagnostics: str = ""


def find_candidate_solids(doc) -> List[object]:
    """Return top-level solid CAD objects suitable for FEM meshing."""
    if doc is None:
        return []

    # Collect sub-features owned by PartDesign::Body so we don't duplicate them
    owned_by_body = set()
    for obj in doc.Objects:
        if obj.isDerivedFrom("PartDesign::Body"):
            for child in getattr(obj, "Group", ()):
                owned_by_body.add(child.Name)

    candidates: List[object] = []
    for obj in doc.Objects:
        if obj.Name in owned_by_body:
            continue
        if obj.isDerivedFrom("Fem::FemMeshObject") or obj.isDerivedFrom("Fem::Constraint"):
            continue
        if obj.isDerivedFrom("Sketcher::SketchObject"):
            continue
        if obj.TypeId.startswith("Fem::") or obj.TypeId.startswith("App::"):
            continue
        if obj.Name.startswith("SimAssemblyShape") or obj.Name.startswith("Cfd"):
            continue
        if not hasattr(obj, "Shape") or obj.Shape is None or obj.Shape.isNull():
            continue
        if not obj.Shape.Solids:
            continue
        # Respect visibility when GUI is active
        try:
            if hasattr(obj, "ViewObject") and obj.ViewObject is not None:
                if not obj.ViewObject.Visibility:
                    continue
        except Exception:
            pass
        candidates.append(obj)

    return candidates


def get_active_analysis(doc):
    """Return the active Fem::FemAnalysis object, or the first one in *doc*."""
    if doc is None:
        return None
    try:
        import FreeCAD

        if FreeCAD.GuiUp:
            import FemGui

            active = FemGui.getActiveAnalysis()
            if active is not None and active.Document == doc:
                return active
    except Exception:
        pass

    for obj in doc.Objects:
        if obj.isDerivedFrom("Fem::FemAnalysis"):
            return obj
    return None


def _ensure_study_metadata(analysis, study_type: str) -> None:
    if not hasattr(analysis, "ModernStudyType"):
        analysis.addProperty(
            "App::PropertyString",
            "ModernStudyType",
            "ModernFEM",
            "Modern FEM study category",
        )
    analysis.ModernStudyType = study_type
    if not hasattr(analysis, "ModernMeshQuality"):
        analysis.addProperty(
            "App::PropertyInteger",
            "ModernMeshQuality",
            "ModernFEM",
            "Auto-mesh quality level (1..5)",
        )
        analysis.ModernMeshQuality = 3


def create_modern_study(
    doc,
    study_type: str = "static",
    name: str = "",
    solids: Optional[List[object]] = None,
    material_name: Optional[str] = None,
    auto_contacts: bool = True,
    contact_type: str = "bonded",
    quality_level: int = 3,
    mesh_now: bool = False,
):
    """Create a fully wired CalculiX FEM study in one call."""
    import FreeCAD
    import ObjectsFem

    ensure_configured_solvers()

    stype = study_type if study_type in STUDY_TYPE_LABELS else "static"
    study_label = name.strip() if name else f"{STUDY_TYPE_LABELS[stype]} Study"
    safe_name = "".join(c if c.isalnum() else "_" for c in study_label) or "ModernFemStudy"

    analysis = ObjectsFem.makeAnalysis(doc, safe_name)
    analysis.Label = study_label
    _ensure_study_metadata(analysis, stype)
    analysis.ModernMeshQuality = max(1, min(5, int(quality_level)))

    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc, f"Solver_{safe_name}")
    solver.AnalysisType = stype
    if hasattr(solver, "GeometricalNonlinearity"):
        if isinstance(solver.GeometricalNonlinearity, bool):
            solver.GeometricalNonlinearity = False
        else:
            solver.GeometricalNonlinearity = "linear"
    solver.ThermoMechSteadyState = True
    if stype == "frequency":
        solver.EigenmodesCount = 6
        solver.EigenmodeLowLimit = 0.0
        solver.EigenmodeHighLimit = 1000000.0
    elif stype == "buckling":
        solver.BucklingFactors = 4
    analysis.addObject(solver)

    target_solids = list(solids) if solids is not None else find_candidate_solids(doc)

    # Sync engineering materials per solid (or single explicit material)
    if target_solids:
        groups: Dict[str, Tuple[MaterialPreset, List[object]]] = {}
        for solid in target_solids:
            preset = (
                get_material_preset(material_name)
                if material_name
                else resolve_material_for_object(solid)
            )
            if preset.name not in groups:
                groups[preset.name] = (preset, [])
            groups[preset.name][1].append(solid)

        for preset, grp_solids in groups.values():
            apply_material_preset(
                doc,
                analysis,
                preset,
                objects=grp_solids if len(groups) > 1 else None,
            )
    else:
        preset = get_material_preset(material_name or "Aluminum 6061-T6")
        apply_material_preset(doc, analysis, preset)

    # Assembly auto-contacts & mesh source
    mesh_source = None
    detected_pairs: List[ContactPair] = []
    if len(target_solids) > 1:
        if auto_contacts:
            detected_pairs = detect_touching_face_pairs(
                target_solids,
                tolerance_mm=0.08,
                default_type=contact_type,
            )
            if detected_pairs and contact_type != "bonded":
                create_fem_constraints_for_pairs(doc, analysis, detected_pairs)
        conformal = contact_type == "bonded"
        mesh_source = build_assembly_mesh_source(
            doc,
            target_solids,
            conformal=conformal,
            name=f"SimAssemblyShape_{analysis.Name}",
        )
        # If CompSolid fell back to Compound, add *TIE constraints for bonded pairs
        if detected_pairs and contact_type == "bonded" and mesh_source.TypeId == "Part::Compound":
            create_fem_constraints_for_pairs(doc, analysis, detected_pairs)
    elif len(target_solids) == 1:
        mesh_source = target_solids[0]

    if mesh_source is not None:
        if not hasattr(analysis, "ModernMeshSource"):
            analysis.addProperty(
                "App::PropertyLink",
                "ModernMeshSource",
                "ModernFEM",
                "Target geometry used for auto-meshing",
            )
        analysis.ModernMeshSource = mesh_source

    if mesh_now and mesh_source is not None:
        generate_auto_mesh(
            doc,
            analysis,
            mesh_source,
            quality_level=quality_level,
        )

    doc.recompute()

    if FreeCAD.GuiUp:
        try:
            import FemGui

            FemGui.setActiveAnalysis(analysis)
        except Exception:
            pass

    return analysis


def _get_analysis_members(analysis):
    materials = []
    fixtures = []
    loads = []
    contacts = []
    meshes = []
    solvers = []
    results = []

    for obj in getattr(analysis, "Group", ()):
        if obj.isDerivedFrom("App::MaterialObject"):
            materials.append(obj)
        elif obj.isDerivedFrom("Fem::FemMeshObject"):
            meshes.append(obj)
        elif obj.isDerivedFrom("Fem::FemSolverObject"):
            solvers.append(obj)
        elif obj.isDerivedFrom("Fem::FemResultObject"):
            results.append(obj)
        elif obj.TypeId in (
            "Fem::ConstraintFixed",
            "Fem::ConstraintDisplacement",
            "Fem::ConstraintPlaneRotation",
            "Fem::ConstraintSpring",
        ):
            fixtures.append(obj)
        elif obj.TypeId in ("Fem::ConstraintContact",) or getattr(
            getattr(obj, "Proxy", None), "Type", ""
        ) in ("Fem::ConstraintTie",):
            contacts.append(obj)
        elif obj.isDerivedFrom("Fem::Constraint"):
            loads.append(obj)

    return {
        "materials": materials,
        "fixtures": fixtures,
        "loads": loads,
        "contacts": contacts,
        "meshes": meshes,
        "solvers": solvers,
        "results": results,
    }


def validate_study_readiness(doc, analysis) -> List[StudyReadinessItem]:
    """Build traffic-light checklist for a Modern FEM study."""
    items: List[StudyReadinessItem] = []
    if analysis is None:
        return [
            StudyReadinessItem(
                "study",
                "Active Study",
                "error",
                "No FEM study found. Click New Study to start.",
            )
        ]

    m = _get_analysis_members(analysis)
    stype = getattr(analysis, "ModernStudyType", "static")
    if m["solvers"] and hasattr(m["solvers"][0], "AnalysisType"):
        stype = m["solvers"][0].AnalysisType

    # 1. Geometry
    solids = find_candidate_solids(doc)
    mesh_src = getattr(analysis, "ModernMeshSource", None)
    if mesh_src is not None or solids:
        n_solids = len(mesh_src.Shape.Solids) if (mesh_src and hasattr(mesh_src, "Shape")) else len(solids)
        items.append(
            StudyReadinessItem(
                "geometry",
                "Geometry",
                "ok",
                f"{n_solids} solid body(s) ready",
            )
        )
    else:
        items.append(
            StudyReadinessItem(
                "geometry",
                "Geometry",
                "error",
                "No 3D solid bodies in active document.",
            )
        )

    # 2. Materials
    if m["materials"]:
        names = ", ".join(mat.Label for mat in m["materials"][:2])
        items.append(StudyReadinessItem("material", "Material", "ok", names))
    else:
        items.append(
            StudyReadinessItem(
                "material",
                "Material",
                "error",
                "Assign at least one engineering material.",
            )
        )

    # 3. Fixtures / Supports
    if m["fixtures"]:
        items.append(
            StudyReadinessItem(
                "fixtures",
                "Fixtures",
                "ok",
                f"{len(m['fixtures'])} support constraint(s)",
            )
        )
    else:
        status = "warn" if stype == "frequency" else "error"
        detail = (
            "Free-free modal analysis (no fixed face)."
            if stype == "frequency"
            else "Add a Fixed or Displacement support to prevent rigid-body motion."
        )
        items.append(StudyReadinessItem("fixtures", "Fixtures", status, detail))

    # 4. Loads (not required for modal)
    if stype == "frequency":
        items.append(
            StudyReadinessItem("loads", "Loads", "ok", "Not required for modal frequency analysis")
        )
    elif m["loads"]:
        items.append(
            StudyReadinessItem("loads", "Loads", "ok", f"{len(m['loads'])} load(s) applied")
        )
    else:
        items.append(
            StudyReadinessItem(
                "loads",
                "Loads",
                "error",
                "Add a Force, Pressure, Gravity, or Thermal load.",
            )
        )

    # 5. Assembly Contacts (when multi-body)
    if len(solids) > 1:
        is_conformal = mesh_src is not None and "BooleanFragments" in getattr(mesh_src, "Name", "")
        if m["contacts"] or is_conformal:
            detail = (
                "Conformal shared-node CompSolid mesh"
                if is_conformal and not m["contacts"]
                else f"{len(m['contacts'])} contact/tie pair(s)"
            )
            items.append(StudyReadinessItem("contacts", "Assembly Contacts", "ok", detail))
        else:
            items.append(
                StudyReadinessItem(
                    "contacts",
                    "Assembly Contacts",
                    "warn",
                    "Multi-body assembly: click Auto-Contacts to bond/connect touching faces.",
                )
            )

    # 6. Mesh
    if m["meshes"] and m["meshes"][0].FemMesh.VolumeCount > 0:
        fm = m["meshes"][0].FemMesh
        items.append(
            StudyReadinessItem(
                "mesh",
                "Mesh",
                "ok",
                f"{fm.NodeCount:,} nodes, {fm.VolumeCount:,} elements",
            )
        )
    else:
        items.append(
            StudyReadinessItem(
                "mesh",
                "Mesh",
                "warn",
                "Will auto-mesh automatically when you click Run Study.",
            )
        )

    # 7. Solver
    health = get_solver_health()
    if health["calculix"].available and health["gmsh"].available:
        items.append(
            StudyReadinessItem(
                "solver",
                "Solvers",
                "ok",
                "CalculiX + Gmsh configured & ready",
            )
        )
    else:
        missing = [k for k in ("calculix", "gmsh") if not health[k].available]
        items.append(
            StudyReadinessItem(
                "solver",
                "Solvers",
                "error",
                f"Missing solver binary: {', '.join(missing)}",
            )
        )

    return items


def diagnose_ccx_failure(stdout: str, stderr: str = "") -> str:
    """Translate CalculiX solver output into actionable engineering guidance."""
    text = (stdout or "") + "\n" + (stderr or "")
    lower = text.lower()
    if "nonpositive jacobian" in lower:
        return (
            "Mesh contains distorted (non-positive Jacobian) elements. "
            "Increase Mesh Quality by +1 or add local refinement on thin fillets."
        )
    if "factorization" in lower or "zero pivot" in lower or "singular" in lower:
        return (
            "Model is under-constrained (rigid-body motion / zero pivot). "
            "Add a Fixed support or run Auto-Contacts to tie disconnected assembly parts."
        )
    if "without material" in lower or "*material" in lower and "error" in lower:
        return "Some mesh elements have no material assigned. Assign a default study material."
    if "too many cutbacks" in lower or "divergence" in lower:
        return (
            "Nonlinear contact/step did not converge. Check contact clearances, "
            "switch touching joints to Bonded (*TIE), or enable small-sliding contact."
        )
    if "error" in lower:
        for line in text.splitlines():
            if "*error" in line.lower():
                return line.strip()
    return "CalculiX solve finished without producing a result file. Check study setup."


def _extract_yield_strength_mpa(analysis) -> float:
    """Read minimum yield strength (MPa) across assigned FEM materials."""
    yields: List[float] = []
    for obj in getattr(analysis, "Group", ()):
        if obj.isDerivedFrom("App::MaterialObject"):
            mat = getattr(obj, "Material", {}) or {}
            raw = mat.get("YieldStrength", "")
            if raw:
                try:
                    import FreeCAD

                    qty = FreeCAD.Units.Quantity(str(raw))
                    val_mpa = float(qty.getValueAs("MPa"))
                    if val_mpa > 0.0:
                        yields.append(val_mpa)
                        continue
                except Exception:
                    pass
                try:
                    num = float(str(raw).split()[0])
                    if num > 0.0:
                        yields.append(num)
                except Exception:
                    pass
            name = mat.get("Name", "") or obj.Label
            preset = get_material_preset(name, default="Aluminum 6061-T6")
            yields.append(preset.yield_strength_mpa)
    return min(yields) if yields else 276.0


def _ensure_results_pipeline(doc, analysis, result_obj):
    """Create or update a native Fem::FemPostPipeline with a warp filter."""
    import FreeCAD
    import ObjectsFem

    # Remove old pipelines belonging to this analysis
    for obj in list(analysis.Group):
        if obj.isDerivedFrom("Fem::FemPostPipeline"):
            doc.removeObject(obj.Name)

    pipeline = ObjectsFem.makePostVtkResult(doc, [result_obj], name=f"Results_{analysis.Name}")
    analysis.addObject(pipeline)

    if FreeCAD.GuiUp:
        try:
            pipeline.ViewObject.DisplayMode = "Surface"
            available_fields = list(pipeline.ViewObject.getEnumerationsOfProperty("Field"))
            if "von Mises Stress" in available_fields:
                pipeline.ViewObject.Field = "von Mises Stress"
            elif "Displacement" in available_fields:
                pipeline.ViewObject.Field = "Displacement"
        except Exception:
            pass

    doc.recompute()
    return pipeline


def run_modern_fem_study(
    doc,
    analysis,
    auto_mesh_quality: Optional[int] = None,
    create_pipeline: bool = True,
) -> StudySummary:
    """Auto-mesh if needed, run CalculiX, extract KPIs & build VTK post pipeline."""
    import FreeCAD
    from femtools import ccxtools

    ensure_configured_solvers()

    m = _get_analysis_members(analysis)
    if not m["solvers"]:
        raise RuntimeError("Active study has no CalculiX solver object.")
    solver = m["solvers"][0]
    stype = getattr(solver, "AnalysisType", "static")

    # Ensure mesh exists and has volume elements (reuse existing mesh if empty)
    mesh_obj = m["meshes"][0] if m["meshes"] else None
    if mesh_obj is None or mesh_obj.FemMesh.VolumeCount == 0:
        mesh_src = (
            getattr(mesh_obj, "Shape", None)
            if mesh_obj is not None
            else getattr(analysis, "ModernMeshSource", None)
        )
        if mesh_src is None:
            solids = find_candidate_solids(doc)
            if not solids:
                raise RuntimeError("No 3D solid geometry available to mesh.")
            mesh_src = (
                solids[0]
                if len(solids) == 1
                else build_assembly_mesh_source(doc, solids, conformal=True)
            )
        q = (
            int(auto_mesh_quality)
            if auto_mesh_quality is not None
            else int(getattr(analysis, "ModernMeshQuality", 3))
        )
        metrics: AutoMeshMetrics = generate_auto_mesh(doc, analysis, mesh_src, quality_level=q)
        mesh_obj = metrics.mesh_object

    # Run CalculiX via FemToolsCcx in a clean temporary working directory
    fea = ccxtools.FemToolsCcx(analysis=analysis, solver=solver)
    fea.purge_results()
    fea.update_objects()
    work_dir = tempfile.mkdtemp(prefix=f"fc_modern_fem_{analysis.Name}_")
    fea.setup_working_dir(work_dir)
    fea.setup_ccx()

    prereq_msg = fea.check_prerequisites()
    if prereq_msg:
        return StudySummary(
            study_name=analysis.Label,
            study_type=stype,
            converged=False,
            diagnostics=f"Study prerequisites incomplete: {prereq_msg}",
        )

    fea.write_inp_file()
    if not fea.inp_file_name or not os.path.isfile(fea.inp_file_name):
        return StudySummary(
            study_name=analysis.Label,
            study_type=stype,
            converged=False,
            diagnostics="Failed to generate CalculiX .inp deck.",
        )

    ret = fea.ccx_run()
    stdout = getattr(fea, "ccx_stdout", "") or ""
    stderr = getattr(fea, "ccx_stderr", "") or ""
    if ret != 0:
        return StudySummary(
            study_name=analysis.Label,
            study_type=stype,
            converged=False,
            diagnostics=diagnose_ccx_failure(stdout, stderr),
        )

    fea.load_results()
    doc.recompute()

    # Collect result objects
    result_objs = [
        o for o in analysis.Group if o.isDerivedFrom("Fem::FemResultObject")
    ]
    if not result_objs:
        return StudySummary(
            study_name=analysis.Label,
            study_type=stype,
            converged=False,
            diagnostics=diagnose_ccx_failure(stdout, stderr),
        )

    primary_res = result_objs[0]
    yield_mpa = _extract_yield_strength_mpa(analysis)

    stresses = list(getattr(primary_res, "vonMises", []) or [])
    disp_mags = list(getattr(primary_res, "DisplacementLengths", []) or [])
    node_nums = list(getattr(primary_res, "NodeNumbers", []) or [])

    max_stress_mpa = max(stresses) if stresses else 0.0
    max_disp_mm = max(disp_mags) if disp_mags else 0.0
    min_fos = (yield_mpa / max_stress_mpa) if max_stress_mpa > 1e-6 else 99.0

    max_stress_pos = None
    max_disp_pos = None
    fm = mesh_obj.FemMesh
    if stresses and node_nums:
        idx_s = max(range(len(stresses)), key=lambda i: stresses[i])
        if idx_s < len(node_nums):
            vec = fm.getNodeById(node_nums[idx_s])
            max_stress_pos = (float(vec.x), float(vec.y), float(vec.z))
    if disp_mags and node_nums:
        idx_d = max(range(len(disp_mags)), key=lambda i: disp_mags[i])
        if idx_d < len(node_nums):
            vec = fm.getNodeById(node_nums[idx_d])
            max_disp_pos = (float(vec.x), float(vec.y), float(vec.z))

    eigen_freqs = sorted(
        float(r.EigenmodeFrequency)
        for r in result_objs
        if getattr(r, "Eigenmode", 0) > 0 and getattr(r, "EigenmodeFrequency", 0.0) > 0.0
    )

    pipeline = None
    if create_pipeline:
        try:
            pipeline = _ensure_results_pipeline(doc, analysis, primary_res)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Modern FEM pipeline creation skipped: {exc}\n")

    return StudySummary(
        study_name=analysis.Label,
        study_type=stype,
        converged=True,
        max_stress_mpa=float(max_stress_mpa),
        yield_strength_mpa=float(yield_mpa),
        min_fos=float(min_fos),
        max_disp_mm=float(max_disp_mm),
        eigen_frequencies_hz=eigen_freqs,
        node_count=int(fm.NodeCount),
        element_count=int(fm.VolumeCount),
        max_stress_pos_mm=max_stress_pos,
        max_disp_pos_mm=max_disp_pos,
        result_object=primary_res,
        pipeline_object=pipeline,
        diagnostics="Converged cleanly.",
    )


def export_study_report_html(
    summary: StudySummary,
    output_path: str,
    extra_kpis: Optional[Dict[str, str]] = None,
    screenshot_path: Optional[str] = None,
) -> str:
    """Write a self-contained HTML engineering report for a completed simulation."""
    fos_color = "#16a34a" if summary.min_fos >= 2.0 else ("#d97706" if summary.min_fos >= 1.2 else "#dc2626")
    rows = [
        ("Study Name", summary.study_name),
        ("Study Type", STUDY_TYPE_LABELS.get(summary.study_type, summary.study_type)),
        ("Status", "Converged" if summary.converged else f"Failed: {summary.diagnostics}"),
        ("Mesh", f"{summary.node_count:,} nodes / {summary.element_count:,} elements"),
        ("Peak von Mises Stress", f"{summary.max_stress_mpa:.2f} MPa"),
        ("Material Yield Strength", f"{summary.yield_strength_mpa:.1f} MPa"),
        ("Minimum Factor of Safety", f"<strong style='color:{fos_color}'>{summary.min_fos:.2f}</strong>"),
        ("Max Displacement", f"{summary.max_disp_mm:.4f} mm ({summary.max_disp_mm * 1000.0:.2f} µm)"),
    ]
    if summary.eigen_frequencies_hz:
        freq_str = ", ".join(f"{f:.1f} Hz" for f in summary.eigen_frequencies_hz[:6])
        rows.append(("Natural Frequencies", freq_str))
    if extra_kpis:
        for k, v in extra_kpis.items():
            rows.append((k, v))

    table_rows = "\n".join(
        f"<tr><th>{html.escape(str(k))}</th><td>{v if str(v).startswith('<') else html.escape(str(v))}</td></tr>"
        for k, v in rows
    )

    img_block = ""
    if screenshot_path and os.path.isfile(screenshot_path):
        img_block = f"<div class='img-box'><img src='file://{html.escape(screenshot_path)}' alt='Simulation Viewport'/></div>"

    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Simulation Report — {html.escape(summary.study_name)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
          background: #0f172a; color: #e2e8f0; margin: 0; padding: 32px; }}
  .card {{ max-width: 820px; margin: 0 auto; background: #1e293b; border-radius: 12px;
           padding: 28px; box-shadow: 0 10px 30px rgba(0,0,0,0.35); }}
  h1 {{ margin-top: 0; font-size: 22px; color: #f8fafc; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 16px; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #334155; }}
  th {{ color: #94a3b8; width: 38%; font-weight: 600; }}
  .img-box {{ margin-top: 20px; text-align: center; }}
  .img-box img {{ max-width: 100%; border-radius: 8px; border: 1px solid #334155; }}
</style>
</head>
<body>
<div class="card">
  <h1>Engineering Simulation Report — {html.escape(summary.study_name)}</h1>
  <table>{table_rows}</table>
  {img_block}
</div>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(doc_html)
    return output_path
