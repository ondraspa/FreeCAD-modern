# SPDX-License-Identifier: LGPL-2.1-or-later

"""Zero-configuration discovery and health checks for FEM and CFD solvers.

Automatically locates bundled or system CalculiX (ccx), Gmsh, OpenFOAM, and
optional ElmerFEM binaries across Linux (.deb / Pixi / apt / ESI / Foundation),
Windows (Pixi / LibPack / WSL2 / MSYS2), and macOS (Pixi / Homebrew), and
populates FreeCAD's FEM preference paths when unset or stale.
"""

from __future__ import annotations

from dataclasses import dataclass
import glob
import os
import platform
import shutil
import subprocess
import sys
from typing import Dict, List, Optional


@dataclass
class SolverStatus:
    """Health report entry for a single simulation solver or mesher."""

    id: str
    display_name: str
    role: str
    available: bool
    binary_path: str = ""
    version: str = ""
    extra_env: Dict[str, str] | None = None
    install_hint: str = ""


def _candidate_bin_dirs() -> List[str]:
    """Return prioritized directories where bundled solver binaries may live."""
    dirs: List[str] = []

    # 1. Directory next to the running Python/FreeCAD executable (Pixi / .deb / AppImage)
    for base in (os.path.dirname(sys.executable), os.path.dirname(os.path.realpath(sys.executable))):
        if base and os.path.isdir(base):
            dirs.append(base)
            parent_bin = os.path.join(os.path.dirname(base), "bin")
            if os.path.isdir(parent_bin):
                dirs.append(parent_bin)

    try:
        import FreeCAD

        home_dir = FreeCAD.getHomePath()
        for sub in ("bin", os.path.join("..", "bin")):
            cand = os.path.normpath(os.path.join(home_dir, sub))
            if os.path.isdir(cand):
                dirs.append(cand)
    except Exception:
        pass

    # 2. Known packaging & Pixi global locations
    user_home = os.path.expanduser("~")
    known = [
        "/opt/freecad-modern/bin",
        os.path.join(user_home, ".pixi", "envs", "openfoam", "bin"),
        os.path.join(user_home, ".pixi", "bin"),
        "/usr/local/bin",
        "/usr/bin",
    ]
    for path in known:
        if os.path.isdir(path):
            dirs.append(path)

    # 3. Standard Linux / macOS OpenFOAM installations (ESI & Foundation)
    for pattern in (
        "/usr/lib/openfoam/openfoam*/platforms/*/bin",
        "/opt/openfoam*/platforms/*/bin",
        "/opt/OpenFOAM/OpenFOAM-*/platforms/*/bin",
        os.path.join(user_home, "OpenFOAM", "OpenFOAM-*", "platforms", "*", "bin"),
    ):
        for match in sorted(glob.glob(pattern), reverse=True):
            if os.path.isdir(match):
                dirs.append(match)

    # Deduplicate preserving order
    seen = set()
    unique: List[str] = []
    for d in dirs:
        norm = os.path.normpath(d)
        if norm not in seen:
            seen.add(norm)
            unique.append(norm)
    return unique


def _find_executable(names: List[str], preferred: str = "") -> str:
    """Locate an executable by preferred path, bundled dirs, or PATH."""
    if preferred and os.path.isfile(preferred) and os.access(preferred, os.X_OK):
        return preferred

    search_dirs = _candidate_bin_dirs()
    is_win = platform.system() == "Windows"

    for name in names:
        candidates = [name, f"{name}.exe"] if is_win and not name.endswith(".exe") else [name]
        for directory in search_dirs:
            for cand in candidates:
                full = os.path.join(directory, cand)
                if os.path.isfile(full) and os.access(full, os.X_OK):
                    return full
        found = shutil.which(name)
        if found:
            return found

    return ""


def _probe_version(binary: str, args: List[str], env: Optional[Dict[str, str]] = None) -> str:
    """Run a quick version check and return the first informative line."""
    if not binary:
        return ""
    try:
        proc_env = os.environ.copy()
        if env:
            proc_env.update(env)
        proc = subprocess.run(
            [binary] + args,
            capture_output=True,
            text=True,
            timeout=5,
            env=proc_env,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        for line in combined.splitlines():
            stripped = line.strip()
            if stripped:
                return stripped[:120]
    except Exception:
        pass
    return ""


def detect_openfoam_env(simple_foam_path: str) -> Dict[str, str]:
    """Infer OpenFOAM runtime environment variables (WM_PROJECT_DIR, FOAM_ETC, etc.)."""
    env: Dict[str, str] = {}
    if not simple_foam_path:
        return env

    real_bin = os.path.realpath(simple_foam_path)
    bin_dir = os.path.dirname(real_bin)

    # Conda-forge / Pixi / Debian OpenFOAM layouts
    prefix = os.path.dirname(bin_dir)
    etc_candidates = [
        os.path.join(prefix, "etc"),
        os.path.join(prefix, "envs", "openfoam", "etc"),
        os.path.join(prefix, "etc", "openfoam"),
        os.path.join(prefix, "share", "openfoam", "etc"),
        os.path.join(os.path.dirname(os.path.dirname(bin_dir)), "etc"),
        "/usr/share/openfoam/etc",
    ]
    etc_candidates.extend(sorted(glob.glob("/usr/lib/openfoam/openfoam*/etc"), reverse=True))
    for etc_candidate in etc_candidates:
        if os.path.isdir(etc_candidate) and os.path.isfile(
            os.path.join(etc_candidate, "controlDict")
        ):
            env["FOAM_ETC"] = etc_candidate
            env["WM_PROJECT_DIR"] = os.path.dirname(etc_candidate)
            break

    # ESI/Foundation standard layout: <root>/platforms/<arch>/bin/simpleFoam
    if "WM_PROJECT_DIR" not in env:
        parts = real_bin.split(os.sep)
        if "platforms" in parts:
            idx = parts.index("platforms")
            root = os.sep.join(parts[:idx]) or os.sep
            etc_dir = os.path.join(root, "etc")
            if os.path.isdir(etc_dir):
                env["WM_PROJECT_DIR"] = root
                env["FOAM_ETC"] = etc_dir

    # Ensure bin_dir is first on PATH when invoking sub-utilities
    existing_path = os.environ.get("PATH", "")
    if bin_dir not in existing_path.split(os.pathsep):
        env["PATH"] = bin_dir + os.pathsep + existing_path

    # Ensure OpenFOAM shared libraries are found for Pixi / conda-forge installs
    lib_candidates = [
        os.path.join(prefix, "lib"),
        os.path.join(prefix, "lib", "openfoam"),
    ]
    if "WM_PROJECT_DIR" in env:
        for pat in (
            os.path.join(env["WM_PROJECT_DIR"], "platforms", "*", "lib"),
            os.path.join(env["WM_PROJECT_DIR"], "platforms", "*", "lib", "dummy"),
        ):
            lib_candidates.extend(glob.glob(pat))

    valid_libs = [p for p in lib_candidates if os.path.isdir(p)]
    if valid_libs and platform.system() == "Linux":
        existing_ld = os.environ.get("LD_LIBRARY_PATH", "")
        parts_ld = [p for p in existing_ld.split(os.pathsep) if p]
        for libp in reversed(valid_libs):
            if libp not in parts_ld:
                parts_ld.insert(0, libp)
        env["LD_LIBRARY_PATH"] = os.pathsep.join(parts_ld)

    return env


def get_solver_health() -> Dict[str, SolverStatus]:
    """Probe all simulation solvers and return a structured health report."""
    prefs_ccx = prefs_gmsh = prefs_of = prefs_elmer = None
    try:
        import FreeCAD

        prefs_ccx = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Ccx")
        prefs_gmsh = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Gmsh")
        prefs_of = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/OpenFOAM")
        prefs_elmer = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Elmer")
    except Exception:
        pass

    ccx_pref = prefs_ccx.GetString("ccxBinaryPath", "") if prefs_ccx else ""
    gmsh_pref = prefs_gmsh.GetString("gmshBinaryPath", "") if prefs_gmsh else ""
    of_pref = prefs_of.GetString("simpleFoamBinaryPath", "") if prefs_of else ""
    elmer_pref = prefs_elmer.GetString("elmerBinaryPath", "") if prefs_elmer else ""

    ccx_path = _find_executable(["ccx", "ccx_2.23", "ccx_2.22", "ccx_2.21"], ccx_pref)
    gmsh_path = _find_executable(["gmsh"], gmsh_pref)
    of_path = _find_executable(["simpleFoam", "foamRun"], of_pref)
    elmer_path = _find_executable(["ElmerSolver"], elmer_pref)

    of_env = detect_openfoam_env(of_path) if of_path else {}

    statuses: Dict[str, SolverStatus] = {
        "calculix": SolverStatus(
            id="calculix",
            display_name="CalculiX (ccx)",
            role="Structural, Assembly Contact, Modal, Buckling & Thermal FEA",
            available=bool(ccx_path),
            binary_path=ccx_path,
            version=_probe_version(ccx_path, ["-v"]) if ccx_path else "",
            install_hint="Install via conda-forge (`calculix`) or `sudo apt install calculix-ccx`.",
        ),
        "gmsh": SolverStatus(
            id="gmsh",
            display_name="Gmsh",
            role="3D Solid, Assembly & Boundary-Layer CAD Mesher",
            available=bool(gmsh_path),
            binary_path=gmsh_path,
            version=_probe_version(gmsh_path, ["--version"]) if gmsh_path else "",
            install_hint="Install via conda-forge (`gmsh`) or `sudo apt install gmsh`.",
        ),
        "openfoam": SolverStatus(
            id="openfoam",
            display_name="OpenFOAM",
            role="Open (External) & Closed (Internal) Turbulent/Thermal Fluid CFD",
            available=bool(of_path),
            binary_path=of_path,
            version=_probe_version(of_path, ["-help"], env=of_env) if of_path else "",
            extra_env=of_env,
            install_hint=(
                "Ubuntu/Mint: `sudo apt install openfoam` or `pixi global install openfoam`. "
                "Windows: install ESI OpenFOAM (MinGW/WSL2)."
            ),
        ),
        "elmer": SolverStatus(
            id="elmer",
            display_name="ElmerFEM (Optional)",
            role="Coupled Multiphysics (Direct Piezo Voltage PDE, Electromagnetics)",
            available=bool(elmer_path),
            binary_path=elmer_path,
            version=_probe_version(elmer_path, ["--version"]) if elmer_path else "",
            install_hint="Optional: install ElmerFEM from elmerfem.org for direct EM/piezo PDE coupling.",
        ),
    }
    return statuses


def ensure_configured_solvers(force: bool = False) -> Dict[str, SolverStatus]:
    """Auto-discover solvers and write valid paths to FreeCAD FEM preferences."""
    statuses = get_solver_health()
    try:
        import FreeCAD

        cpu_count = max(1, os.cpu_count() or 2)

        ccx = statuses["calculix"]
        if ccx.available:
            grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Ccx")
            current = grp.GetString("ccxBinaryPath", "")
            if force or not current or not os.path.isfile(current):
                grp.SetString("ccxBinaryPath", ccx.binary_path)
            if grp.GetInt("UseNumberOfCores", 0) <= 0:
                grp.SetInt("UseNumberOfCores", cpu_count)

        gmsh = statuses["gmsh"]
        if gmsh.available:
            grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Gmsh")
            current = grp.GetString("gmshBinaryPath", "")
            if force or not current or not os.path.isfile(current):
                grp.SetString("gmshBinaryPath", gmsh.binary_path)
            if grp.GetInt("UseNumberOfCores", 0) <= 0:
                grp.SetInt("UseNumberOfCores", cpu_count)

        of = statuses["openfoam"]
        if of.available:
            grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/OpenFOAM")
            current = grp.GetString("simpleFoamBinaryPath", "")
            if force or not current or not os.path.isfile(current):
                grp.SetString("simpleFoamBinaryPath", of.binary_path)
            if of.extra_env and "WM_PROJECT_DIR" in of.extra_env:
                grp.SetString("openfoamRoot", of.extra_env["WM_PROJECT_DIR"])
            if grp.GetInt("UseNumberOfCores", 0) <= 0:
                grp.SetInt("UseNumberOfCores", cpu_count)

        elmer = statuses["elmer"]
        if elmer.available:
            grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/Elmer")
            current = grp.GetString("elmerBinaryPath", "")
            if force or not current or not os.path.isfile(current):
                grp.SetString("elmerBinaryPath", elmer.binary_path)
    except Exception:
        pass
    return statuses


def find_openfoam_tool(tool_name: str) -> str:
    """Locate a specific OpenFOAM CLI utility (e.g. blockMesh, gmshToFoam, foamToVTK)."""
    of = get_solver_health().get("openfoam")
    if of and of.available and of.binary_path:
        sibling = os.path.join(os.path.dirname(os.path.realpath(of.binary_path)), tool_name)
        if os.path.isfile(sibling) and os.access(sibling, os.X_OK):
            return sibling
    return _find_executable([tool_name])
