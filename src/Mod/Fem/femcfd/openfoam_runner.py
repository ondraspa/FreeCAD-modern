# SPDX-License-Identifier: LGPL-2.1-or-later

"""End-to-end OpenFOAM CFD execution runner with residual & goal parsing."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
import subprocess
import tempfile
from typing import Callable, Dict, List, Optional, Tuple

from femmodern.solver_discovery import (
    detect_openfoam_env,
    ensure_configured_solvers,
    find_openfoam_tool,
    get_solver_health,
)
from .cfd_post import (
    CfdGoals,
    extract_cfd_goals_from_vtk,
    import_cfd_results_into_freecad,
)
from .fluid_domain import FluidDomainResult, read_patch_metadata
from .fluid_presets import get_fluid_preset
from .openfoam_case import (
    CfdStudyConfig,
    export_gmsh_cfd_script,
    fix_polymesh_wall_patch_types,
    write_openfoam_case,
)


@dataclass
class CfdRunSummary:
    """Complete result summary from an OpenFOAM + Gmsh CFD simulation."""

    case_dir: str
    flow_mode: str
    converged: bool
    iterations_completed: int = 0
    cell_count: int = 0
    final_residuals: Dict[str, float] = field(default_factory=dict)
    goals: CfdGoals = field(default_factory=CfdGoals)
    pipeline_object: object = None
    cut_plane_object: object = None
    streamlines_object: object = None
    diagnostics: str = ""


_RESIDUAL_RE = re.compile(
    r"Solving for (?P<field>\w+),\s*Initial residual = (?P<init>[0-9eE.+-]+)"
)
_TIME_RE = re.compile(r"^Time = (\d+)")
_CELLS_RE = re.compile(r"cells:\s+(\d+)")


def _run_tool(
    cmd: List[str],
    cwd: str,
    env: Dict[str, str],
    timeout: int = 180,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if log_cb is not None:
        log_cb(out)
    return proc.returncode, out


def run_openfoam_cfd_study(
    doc,
    fluid_obj,
    config: CfdStudyConfig,
    patch_faces: Optional[Dict[str, List[int]]] = None,
    case_dir: Optional[str] = None,
    import_results: bool = True,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> CfdRunSummary:
    """Mesh with Gmsh, convert via gmshToFoam, solve with simpleFoam, and post-process."""
    ensure_configured_solvers()
    health = get_solver_health()
    gmsh_bin = health["gmsh"].binary_path
    of_status = health["openfoam"]
    if not gmsh_bin:
        return CfdRunSummary(
            case_dir=case_dir or "",
            flow_mode=config.flow_mode,
            converged=False,
            diagnostics="Gmsh binary not found. Check Solver Health.",
        )
    if not of_status.available:
        return CfdRunSummary(
            case_dir=case_dir or "",
            flow_mode=config.flow_mode,
            converged=False,
            diagnostics=f"OpenFOAM not found. {of_status.install_hint}",
        )

    work_dir = case_dir or tempfile.mkdtemp(prefix=f"fc_cfd_{config.case_name}_")
    os.makedirs(work_dir, exist_ok=True)

    patches = patch_faces if patch_faces is not None else read_patch_metadata(fluid_obj)
    if not patches:
        raise ValueError("Fluid volume has no boundary patch metadata (inlet/outlet/walls).")

    # Build OpenFOAM runtime environment
    run_env = os.environ.copy()
    of_env = of_status.extra_env or detect_openfoam_env(of_status.binary_path)
    run_env.update(of_env)

    # Step 1: Write Gmsh script & generate 3D volume mesh scaled to meters
    if progress_cb:
        progress_cb("Meshing fluid volume with Gmsh...")
    geo_path, msh_path = export_gmsh_cfd_script(
        fluid_obj, patches, work_dir, mesh_quality=config.mesh_quality
    )
    rc, gmsh_out = _run_tool([gmsh_bin, "-", geo_path], cwd=work_dir, env=run_env, timeout=120)
    if rc != 0 or not os.path.isfile(msh_path):
        return CfdRunSummary(
            case_dir=work_dir,
            flow_mode=config.flow_mode,
            converged=False,
            diagnostics=f"Gmsh CFD meshing failed (rc={rc}): {gmsh_out[-400:]}",
        )

    # Step 2: Write OpenFOAM case dictionaries
    patch_names = list(patches.keys())
    if "walls" not in patch_names and sum(len(v) for v in patches.values()) < len(fluid_obj.Shape.Faces):
        patch_names.append("walls")
    write_openfoam_case(work_dir, config, patch_names)

    # Step 3: Convert Gmsh MSH2 -> OpenFOAM polyMesh
    if progress_cb:
        progress_cb("Converting mesh via gmshToFoam...")
    gmsh_to_foam = find_openfoam_tool("gmshToFoam")
    rc, g2f_out = _run_tool(
        [gmsh_to_foam, msh_path, "-case", work_dir], cwd=work_dir, env=run_env, timeout=120
    )
    if rc != 0:
        return CfdRunSummary(
            case_dir=work_dir,
            flow_mode=config.flow_mode,
            converged=False,
            diagnostics=f"gmshToFoam failed (rc={rc}): {g2f_out[-400:]}",
        )

    fix_polymesh_wall_patch_types(work_dir)

    # Step 4: checkMesh to count cells
    cell_count = 0
    check_mesh = find_openfoam_tool("checkMesh")
    if check_mesh:
        _, cm_out = _run_tool([check_mesh, "-case", work_dir], cwd=work_dir, env=run_env, timeout=60)
        m_cells = _CELLS_RE.search(cm_out)
        if m_cells:
            cell_count = int(m_cells.group(1))

    # Step 5: Run simpleFoam
    if progress_cb:
        progress_cb(f"Solving steady flow with simpleFoam ({cell_count:,} cells)...")
    simple_foam = of_status.binary_path
    rc, sf_out = _run_tool(
        [simple_foam, "-case", work_dir], cwd=work_dir, env=run_env, timeout=240
    )
    if rc != 0:
        return CfdRunSummary(
            case_dir=work_dir,
            flow_mode=config.flow_mode,
            converged=False,
            cell_count=cell_count,
            diagnostics=f"simpleFoam exited with rc={rc}: {sf_out[-500:]}",
        )

    # Parse residuals and completed iteration count
    last_time = 0
    final_res: Dict[str, float] = {}
    for line in sf_out.splitlines():
        tm = _TIME_RE.match(line.strip())
        if tm:
            last_time = int(tm.group(1))
        rm = _RESIDUAL_RE.search(line)
        if rm:
            final_res[rm.group("field")] = float(rm.group("init"))

    # Step 6: Export latest time step to VTK for native post-processing & goal integration
    if progress_cb:
        progress_cb("Exporting VTK fields & streamlines...")
    foam_to_vtk = find_openfoam_tool("foamToVTK")
    rc, vtk_out = _run_tool(
        [foam_to_vtk, "-latestTime", "-case", work_dir], cwd=work_dir, env=run_env, timeout=120
    )
    if rc != 0:
        return CfdRunSummary(
            case_dir=work_dir,
            flow_mode=config.flow_mode,
            converged=False,
            iterations_completed=last_time,
            cell_count=cell_count,
            final_residuals=final_res,
            diagnostics=f"foamToVTK failed (rc={rc}): {vtk_out[-400:]}",
        )

    fluid = get_fluid_preset(config.fluid_name)
    goals = extract_cfd_goals_from_vtk(
        work_dir,
        density_kg_m3=fluid.density_kg_m3,
        inlet_velocity_m_s=config.inlet_velocity_m_s,
        flow_direction=config.flow_direction,
        frontal_area_m2=config.frontal_area_m2,
    )

    pipeline = cut_obj = stream_obj = None
    if import_results and doc is not None:
        pipeline, cut_obj, stream_obj = import_cfd_results_into_freecad(
            doc,
            work_dir,
            density_kg_m3=fluid.density_kg_m3,
            fluid_obj=fluid_obj,
            create_streamlines=True,
            create_cut_plane=True,
            name_prefix=config.case_name,
        )

    return CfdRunSummary(
        case_dir=work_dir,
        flow_mode=config.flow_mode,
        converged=True,
        iterations_completed=last_time,
        cell_count=cell_count,
        final_residuals=final_res,
        goals=goals,
        pipeline_object=pipeline,
        cut_plane_object=cut_obj,
        streamlines_object=stream_obj,
        diagnostics=f"OpenFOAM converged in {last_time} iterations ({cell_count:,} cells).",
    )
