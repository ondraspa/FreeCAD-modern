# SPDX-License-Identifier: LGPL-2.1-or-later

"""OpenFOAM v1912–v2412 compatible CFD case writer and Gmsh patch-tagged mesher."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
import re
from typing import Dict, List, Optional, Tuple

from .fluid_domain import FluidDomainResult, read_patch_metadata
from .fluid_presets import FluidPreset, get_fluid_preset


@dataclass
class CfdStudyConfig:
    """User-friendly CFD study setup (solid-flow wizard parameters)."""

    case_name: str = "ModernCfdStudy"
    flow_mode: str = "closed"  # "closed" or "open"
    fluid_name: str = "Air (20 °C)"
    inlet_velocity_m_s: float = 5.0
    outlet_pressure_pa: float = 0.0
    turbulence_model: str = "kOmegaSST"  # "laminar" or "kOmegaSST"
    max_iterations: int = 120
    mesh_quality: int = 2  # 1 (fast/coarse) .. 5 (fine)
    flow_direction: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    frontal_area_m2: float = 0.001
    char_length_m: float = 0.05


def _foam_header(cls: str, location: str, obj: str) -> str:
    return (
        "FoamFile\n"
        "{\n"
        "    version     2.0;\n"
        "    format      ascii;\n"
        f"    class       {cls};\n"
        f'    location    "{location}";\n'
        f"    object      {obj};\n"
        "}\n\n"
    )


def _write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def export_gmsh_cfd_script(
    fluid_obj,
    patch_faces: Dict[str, List[int]],
    case_dir: str,
    mesh_quality: int = 2,
) -> Tuple[str, str]:
    """Export the fluid BREP and a Gmsh .geo script assigning Physical Surfaces & Volume.

    Automatically scales FreeCAD geometry from millimeters to SI meters
    (`Mesh.ScalingFactor = 0.001`) and targets MSH v2.2 ASCII for seamless
    `gmshToFoam` import across OpenFOAM v1912–v2412.
    """
    os.makedirs(case_dir, exist_ok=True)
    brep_path = os.path.join(case_dir, "fluid_domain.brep")
    geo_path = os.path.join(case_dir, "fluid_domain.geo")
    msh_path = os.path.join(case_dir, "fluid_domain.msh")

    fluid_obj.Shape.exportBrep(brep_path)

    bb = fluid_obj.Shape.BoundBox
    diag_mm = max(1.0, float(bb.DiagonalLength))
    pos_dims = [d for d in (bb.XLength, bb.YLength, bb.ZLength) if d > 1e-3]
    min_dim = min(pos_dims) if pos_dims else diag_mm * 0.25
    # Map quality 1..5 -> well-resolved pipe/duct cross-section & fast turnaround
    divisors = {1: 9.0, 2: 12.5, 3: 16.0, 4: 21.0, 5: 28.0}
    q = max(1, min(5, int(mesh_quality)))
    lc_max = min(diag_mm / divisors[q], min_dim / (3.2 + 0.8 * q))
    lc_min = max(0.4, lc_max * 0.30)

    lines = [
        'SetFactory("OpenCASCADE");',
        f'Merge "{brep_path.replace(os.sep, "/")}";',
        f"Mesh.CharacteristicLengthMin = {lc_min:.4f};",
        f"Mesh.CharacteristicLengthMax = {lc_max:.4f};",
        "Mesh.Algorithm = 6;",
        "Mesh.Algorithm3D = 1;",
        "Mesh.MshFileVersion = 2.2;",
        "Mesh.ScalingFactor = 0.001;",
        "Mesh.Optimize = 1;",
    ]

    # Collect all assigned faces and ensure any unlisted faces go to 'walls'
    n_faces = len(fluid_obj.Shape.Faces)
    assigned = set()
    normalized_patches: Dict[str, List[int]] = {}
    for pname, face_ids in patch_faces.items():
        clean = sorted({int(i) for i in face_ids if 1 <= int(i) <= n_faces})
        if clean:
            normalized_patches[pname] = clean
            assigned.update(clean)

    unassigned = [i for i in range(1, n_faces + 1) if i not in assigned]
    if unassigned:
        normalized_patches.setdefault("walls", []).extend(unassigned)

    for pname, face_ids in normalized_patches.items():
        id_str = ", ".join(str(i) for i in sorted(set(face_ids)))
        lines.append(f'Physical Surface("{pname}") = {{{id_str}}};')

    n_solids = max(1, len(fluid_obj.Shape.Solids))
    vol_str = ", ".join(str(i) for i in range(1, n_solids + 1))
    lines.append(f'Physical Volume("fluid") = {{{vol_str}}};')
    lines.append("Mesh 3;")
    lines.append(f'Save "{msh_path.replace(os.sep, "/")}";')

    _write_text(geo_path, "\n".join(lines) + "\n")
    return geo_path, msh_path


def write_openfoam_case(
    case_dir: str,
    config: CfdStudyConfig,
    patch_names: List[str],
) -> str:
    """Write a complete OpenFOAM v1912–v2412 steady incompressible CFD case."""
    fluid: FluidPreset = get_fluid_preset(config.fluid_name)
    vx, vy, vz = config.flow_direction
    vn = math.sqrt(vx * vx + vy * vy + vz * vz) or 1.0
    ux = config.inlet_velocity_m_s * (vx / vn)
    uy = config.inlet_velocity_m_s * (vy / vn)
    uz = config.inlet_velocity_m_s * (vz / vn)
    u_mag = max(1e-4, abs(config.inlet_velocity_m_s))

    # Turbulent inlet estimates (I = 5%, length scale = 0.07 * L_char)
    ti = 0.05
    k_in = max(1e-6, 1.5 * (u_mag * ti) ** 2)
    l_turb = max(1e-4, 0.07 * max(1e-3, config.char_length_m))
    omega_in = max(1e-3, math.sqrt(k_in) / ((0.09 ** 0.25) * l_turb))
    p_out_kin = float(config.outlet_pressure_pa) / max(1e-6, fluid.density_kg_m3)

    is_turb = config.turbulence_model.lower() != "laminar"
    wall_patches = [p for p in patch_names if p in ("walls", "body", "ground")]

    # --- 0/U ---
    u_bf = []
    for p in patch_names:
        if p == "inlet":
            if config.flow_mode == "closed":
                # Inward normal velocity works automatically for straight pipes, elbows, & manifolds
                u_bf.append(
                    f"    {p}\n    {{\n        type            surfaceNormalFixedValue;\n"
                    f"        refValue        uniform {-u_mag:.6g};\n    }}"
                )
            else:
                u_bf.append(
                    f"    {p}\n    {{\n        type            fixedValue;\n"
                    f"        value           uniform ({ux:.6g} {uy:.6g} {uz:.6g});\n    }}"
                )
        elif p == "outlet":
            u_bf.append(
                f"    {p}\n    {{\n        type            inletOutlet;\n"
                f"        inletValue      uniform (0 0 0);\n"
                f"        value           uniform ({ux:.6g} {uy:.6g} {uz:.6g});\n    }}"
            )
        elif p == "symmetry":
            u_bf.append(f"    {p}\n    {{\n        type            slip;\n    }}")
        else:
            u_bf.append(f"    {p}\n    {{\n        type            noSlip;\n    }}")

    _write_text(
        os.path.join(case_dir, "0", "U"),
        _foam_header("volVectorField", "0", "U")
        + "dimensions      [0 1 -1 0 0 0 0];\n\n"
        + f"internalField   uniform ({ux * 0.5:.6g} {uy * 0.5:.6g} {uz * 0.5:.6g});\n\n"
        + "boundaryField\n{\n"
        + "\n".join(u_bf)
        + "\n}\n",
    )

    # --- 0/p ---
    p_bf = []
    for p in patch_names:
        if p == "outlet":
            p_bf.append(
                f"    {p}\n    {{\n        type            fixedValue;\n"
                f"        value           uniform {p_out_kin:.6g};\n    }}"
            )
        else:
            p_bf.append(f"    {p}\n    {{\n        type            zeroGradient;\n    }}")

    _write_text(
        os.path.join(case_dir, "0", "p"),
        _foam_header("volScalarField", "0", "p")
        + "dimensions      [0 2 -2 0 0 0 0];\n\n"
        + f"internalField   uniform {p_out_kin:.6g};\n\n"
        + "boundaryField\n{\n"
        + "\n".join(p_bf)
        + "\n}\n",
    )

    if is_turb:
        # --- 0/k ---
        k_bf = []
        for p in patch_names:
            if p == "inlet":
                k_bf.append(
                    f"    {p}\n    {{\n        type            fixedValue;\n"
                    f"        value           uniform {k_in:.6g};\n    }}"
                )
            elif p in ("outlet", "symmetry"):
                k_bf.append(f"    {p}\n    {{\n        type            zeroGradient;\n    }}")
            else:
                k_bf.append(
                    f"    {p}\n    {{\n        type            kqRWallFunction;\n"
                    f"        value           uniform {k_in:.6g};\n    }}"
                )
        _write_text(
            os.path.join(case_dir, "0", "k"),
            _foam_header("volScalarField", "0", "k")
            + "dimensions      [0 2 -2 0 0 0 0];\n\n"
            + f"internalField   uniform {k_in:.6g};\n\n"
            + "boundaryField\n{\n"
            + "\n".join(k_bf)
            + "\n}\n",
        )

        # --- 0/omega ---
        o_bf = []
        for p in patch_names:
            if p == "inlet":
                o_bf.append(
                    f"    {p}\n    {{\n        type            fixedValue;\n"
                    f"        value           uniform {omega_in:.6g};\n    }}"
                )
            elif p in ("outlet", "symmetry"):
                o_bf.append(f"    {p}\n    {{\n        type            zeroGradient;\n    }}")
            else:
                o_bf.append(
                    f"    {p}\n    {{\n        type            omegaWallFunction;\n"
                    f"        value           uniform {omega_in:.6g};\n    }}"
                )
        _write_text(
            os.path.join(case_dir, "0", "omega"),
            _foam_header("volScalarField", "0", "omega")
            + "dimensions      [0 0 -1 0 0 0 0];\n\n"
            + f"internalField   uniform {omega_in:.6g};\n\n"
            + "boundaryField\n{\n"
            + "\n".join(o_bf)
            + "\n}\n",
        )

        # --- 0/nut ---
        n_bf = []
        for p in patch_names:
            if p in wall_patches:
                n_bf.append(
                    f"    {p}\n    {{\n        type            nutkWallFunction;\n"
                    f"        value           uniform 0;\n    }}"
                )
            else:
                n_bf.append(
                    f"    {p}\n    {{\n        type            calculated;\n"
                    f"        value           uniform 0;\n    }}"
                )
        _write_text(
            os.path.join(case_dir, "0", "nut"),
            _foam_header("volScalarField", "0", "nut")
            + "dimensions      [0 2 -1 0 0 0 0];\n\n"
            + "internalField   uniform 0;\n\n"
            + "boundaryField\n{\n"
            + "\n".join(n_bf)
            + "\n}\n",
        )

    # --- constant/transportProperties ---
    _write_text(
        os.path.join(case_dir, "constant", "transportProperties"),
        _foam_header("dictionary", "constant", "transportProperties")
        + "transportModel  Newtonian;\n\n"
        + f"nu              [0 2 -1 0 0 0 0] {fluid.kinematic_viscosity_m2_s:.6e};\n",
    )

    # --- constant/turbulenceProperties ---
    if is_turb:
        turb_body = (
            "simulationType  RAS;\n\n"
            "RAS\n"
            "{\n"
            "    RASModel        kOmegaSST;\n"
            "    turbulence      on;\n"
            "    printCoeffs     on;\n"
            "}\n"
        )
    else:
        turb_body = "simulationType  laminar;\n"
    _write_text(
        os.path.join(case_dir, "constant", "turbulenceProperties"),
        _foam_header("dictionary", "constant", "turbulenceProperties") + turb_body,
    )

    # --- system/controlDict ---
    max_it = max(20, int(config.max_iterations))
    func_block = ""
    if "body" in patch_names:
        func_block = (
            "\nfunctions\n"
            "{\n"
            "    forcesBody\n"
            "    {\n"
            "        type            forces;\n"
            '        libs            ("libforces.so");\n'
            "        writeControl    writeTime;\n"
            "        patches         (body);\n"
            "        rho             rhoInf;\n"
            f"        rhoInf          {fluid.density_kg_m3:.6g};\n"
            "        CofR            (0 0 0);\n"
            "    }\n"
            "}\n"
        )

    _write_text(
        os.path.join(case_dir, "system", "controlDict"),
        _foam_header("dictionary", "system", "controlDict")
        + "application     simpleFoam;\n"
        + "startFrom       startTime;\n"
        + "startTime       0;\n"
        + "stopAt          endTime;\n"
        + f"endTime         {max_it};\n"
        + "deltaT          1;\n"
        + "writeControl    timeStep;\n"
        + f"writeInterval   {max_it};\n"
        + "purgeWrite      2;\n"
        + "writeFormat     ascii;\n"
        + "writePrecision  6;\n"
        + "writeCompression off;\n"
        + "timeFormat      general;\n"
        + "timePrecision   6;\n"
        + "runTimeModifiable true;\n"
        + func_block,
    )

    # --- system/fvSchemes ---
    _write_text(
        os.path.join(case_dir, "system", "fvSchemes"),
        _foam_header("dictionary", "system", "fvSchemes")
        + "ddtSchemes\n{\n    default         steadyState;\n}\n\n"
        + "gradSchemes\n{\n    default         cellLimited Gauss linear 1;\n}\n\n"
        + "divSchemes\n"
        + "{\n"
        + "    default                         none;\n"
        + "    div(phi,U)                      bounded Gauss upwind;\n"
        + "    div(phi,k)                      bounded Gauss upwind;\n"
        + "    div(phi,omega)                  bounded Gauss upwind;\n"
        + "    div((nuEff*dev2(T(grad(U)))))   Gauss linear;\n"
        + "}\n\n"
        + "laplacianSchemes\n{\n    default         Gauss linear limited corrected 0.5;\n}\n\n"
        + "interpolationSchemes\n{\n    default         linear;\n}\n\n"
        + "snGradSchemes\n{\n    default         limited corrected 0.5;\n}\n\n"
        + "wallDist\n{\n    method          meshWave;\n}\n",
    )

    # --- system/fvSolution ---
    _write_text(
        os.path.join(case_dir, "system", "fvSolution"),
        _foam_header("dictionary", "system", "fvSolution")
        + "solvers\n"
        + "{\n"
        + "    p\n"
        + "    {\n"
        + "        solver          GAMG;\n"
        + "        smoother        GaussSeidel;\n"
        + "        tolerance       1e-6;\n"
        + "        relTol          0.05;\n"
        + "    }\n"
        + '    "(U|k|omega)"\n'
        + "    {\n"
        + "        solver          smoothSolver;\n"
        + "        smoother        symGaussSeidel;\n"
        + "        tolerance       1e-6;\n"
        + "        relTol          0.1;\n"
        + "    }\n"
        + "}\n\n"
        + "SIMPLE\n"
        + "{\n"
        + "    nNonOrthogonalCorrectors 1;\n"
        + "    consistent      yes;\n"
        + "    residualControl\n"
        + "    {\n"
        + "        p               1e-4;\n"
        + "        U               1e-4;\n"
        + '        "(k|omega)"     1e-4;\n'
        + "    }\n"
        + "}\n\n"
        + "relaxationFactors\n"
        + "{\n"
        + "    fields\n"
        + "    {\n"
        + "        p               0.3;\n"
        + "    }\n"
        + "    equations\n"
        + "    {\n"
        + "        U               0.7;\n"
        + "        k               0.6;\n"
        + "        omega           0.6;\n"
        + "    }\n"
        + "}\n",
    )

    return case_dir


def fix_polymesh_wall_patch_types(case_dir: str, wall_names: Tuple[str, ...] = ("walls", "body", "ground")) -> None:
    """Update `constant/polyMesh/boundary` so wall patches have `type wall;` for wall functions."""
    boundary_path = os.path.join(case_dir, "constant", "polyMesh", "boundary")
    if not os.path.isfile(boundary_path):
        return
    with open(boundary_path, "r", encoding="utf-8") as fh:
        text = fh.read()

    for wname in wall_names:
        pattern = re.compile(
            rf"(\b{re.escape(wname)}\s*\{{[^}}]*?\btype\s+)patch(\s*;)",
            re.MULTILINE | re.DOTALL,
        )
        text = pattern.sub(r"\1wall\2", text)
        # Also remove physicalType patch if present inside wall blocks
        pat_phys = re.compile(
            rf"(\b{re.escape(wname)}\s*\{{[^}}]*?\bphysicalType\s+)patch(\s*;)",
            re.MULTILINE | re.DOTALL,
        )
        text = pat_phys.sub(r"\1wall\2", text)

    with open(boundary_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
