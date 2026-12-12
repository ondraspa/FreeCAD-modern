# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI commands for the Modern Fluids / CFD ribbon tab."""

from __future__ import annotations

import FreeCAD
import FreeCADGui

from .ui_panels import show_cfd_inspector


class _CmdCfdNewStudy:
    def GetResources(self):
        return {
            "Pixmap": "FEM_EquationFlow",
            "MenuText": "Flow Wizard",
            "ToolTip": "Open the Modern Open & Closed Fluids / CFD Inspector",
        }

    def IsActive(self):
        return True

    def Activated(self):
        show_cfd_inspector()


class _CmdCfdCreateLids:
    def GetResources(self):
        return {
            "Pixmap": "FEM_MeshShape",
            "MenuText": "Create Lids",
            "ToolTip": "Auto-create planar lids closing openings for Closed / Internal Flow",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_create_lids()


class _CmdCfdExtractFluid:
    def GetResources(self):
        return {
            "Pixmap": "FEM_MaterialFluid",
            "MenuText": "Extract Fluid",
            "ToolTip": "Extract watertight internal negative fluid cavity from hollow CAD + lids",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_extract_internal()


class _CmdCfdWindTunnel:
    def GetResources(self):
        return {
            "Pixmap": "FEM_MeshBox",
            "MenuText": "Wind Tunnel",
            "ToolTip": "Auto-generate an Open / External aerodynamic wind-tunnel fluid domain",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_create_wind_tunnel()


class _CmdCfdMeshAndSolve:
    def GetResources(self):
        return {
            "Pixmap": "FEM_SolverRun",
            "MenuText": "Run CFD",
            "ToolTip": "Mesh fluid domain with Gmsh, run OpenFOAM, and plot streamlines & velocity",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_mesh_and_solve()


class _CmdCfdStreamlines:
    def GetResources(self):
        return {
            "Pixmap": "FEM_PostFilterGlyph",
            "MenuText": "Streamlines",
            "ToolTip": "Toggle 3D CFD Flow Streamlines in viewport",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_toggle_streamlines()


class _CmdCfdCutPlane:
    def GetResources(self):
        return {
            "Pixmap": "FEM_PostFilterCutFunction",
            "MenuText": "Cut-Plane",
            "ToolTip": "Toggle CFD Velocity / Pressure Cut-Plane in viewport",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_cfd_inspector()
        dock.action_toggle_cutplane()


def register_commands():
    """Register all Modern CFD commands with FreeCADGui."""
    commands = {
        "FEM_CfdNewStudy": _CmdCfdNewStudy(),
        "FEM_CfdCreateLids": _CmdCfdCreateLids(),
        "FEM_CfdExtractFluid": _CmdCfdExtractFluid(),
        "FEM_CfdWindTunnel": _CmdCfdWindTunnel(),
        "FEM_CfdMeshAndSolve": _CmdCfdMeshAndSolve(),
        "FEM_CfdStreamlines": _CmdCfdStreamlines(),
        "FEM_CfdCutPlane": _CmdCfdCutPlane(),
    }
    for name, cmd in commands.items():
        if name not in FreeCADGui.listCommands():
            FreeCADGui.addCommand(name, cmd)


register_commands()
