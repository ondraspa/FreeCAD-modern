# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI commands for the Reverse Topology & Compliant Mechanism tab."""

from __future__ import annotations

import FreeCAD
import FreeCADGui

from .mechanism_roles import create_demo_piezo_amplifier_doc, create_mechanism_study
from .ui_panels import show_topopt_inspector


class _CmdTopOptRoleInspector:
    def GetResources(self):
        return {
            "Pixmap": "FEM_EquationDeformation",
            "MenuText": "Role Inspector",
            "ToolTip": "Open the Reverse Topology & Compliant Mechanism Role Inspector",
        }

    def IsActive(self):
        return True

    def Activated(self):
        show_topopt_inspector()


class _CmdTopOptNewStudy:
    def GetResources(self):
        return {
            "Pixmap": "FEM_Analysis",
            "MenuText": "New Topology Study",
            "ToolTip": "Create a Reverse Topology Study (or load the piezo amplifier demo if document is empty)",
        }

    def IsActive(self):
        return True

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        if doc is None or not doc.Objects:
            create_demo_piezo_amplifier_doc(doc)
        else:
            create_mechanism_study(doc)
        show_topopt_inspector()


class _CmdTopOptTagRole:
    def __init__(self, role_key: str, pixmap: str, menu_text: str, tooltip: str):
        self._role_key = role_key
        self._pixmap = pixmap
        self._menu_text = menu_text
        self._tooltip = tooltip

    def GetResources(self):
        return {
            "Pixmap": self._pixmap,
            "MenuText": self._menu_text,
            "ToolTip": self._tooltip,
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_topopt_inspector()
        dock.tag_current_selection(self._role_key)


class _CmdTopOptEvaluate:
    def GetResources(self):
        return {
            "Pixmap": "FEM_ResultShow",
            "MenuText": "Evaluate Baseline",
            "ToolTip": "Run 3D CalculiX baseline mechanism scorecard (Stroke, Gain, Stress, FoS)",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_topopt_inspector()
        dock.run_baseline_evaluation()


class _CmdTopOptRun:
    def GetResources(self):
        return {
            "Pixmap": "FEM_SolverRun",
            "MenuText": "Run Topology",
            "ToolTip": "Run Reverse Topology SIMP synthesis for maximum stylus gain or stiffness",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_topopt_inspector()
        dock.run_optimization()


class _CmdTopOptExportCad:
    def GetResources(self):
        return {
            "Pixmap": "FEM_FEMMesh2Mesh",
            "MenuText": "Export CAD",
            "ToolTip": "Reconstruct smooth 2.5D Sketch + Solid and validate in CalculiX",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dock = show_topopt_inspector()
        dock.export_and_validate_cad()


def register_commands():
    """Register all Reverse Topology commands with FreeCADGui."""
    commands = {
        "FEM_TopOptNewStudy": _CmdTopOptNewStudy(),
        "FEM_TopOptRoleInspector": _CmdTopOptRoleInspector(),
        "FEM_TopOptTagPiezo": _CmdTopOptTagRole(
            "piezo_actuator",
            "FEM_ConstraintDisplacement",
            "Tag Piezo",
            "Assign selected 3D part/face as Piezo Actuator",
        ),
        "FEM_TopOptTagLocked": _CmdTopOptTagRole(
            "locked_support",
            "FEM_ConstraintFixed",
            "Tag Locked",
            "Assign selected 3D part/face as Locked / Ground support",
        ),
        "FEM_TopOptTagPreload": _CmdTopOptTagRole(
            "preload_spring",
            "FEM_ConstraintSpring",
            "Tag Preload",
            "Assign selected 3D part/face as Preload Spring",
        ),
        "FEM_TopOptTagDomain": _CmdTopOptTagRole(
            "design_domain",
            "FEM_MeshShape",
            "Tag Domain",
            "Assign selected 3D part as Multiplier / Design Domain",
        ),
        "FEM_TopOptTagStylus": _CmdTopOptTagRole(
            "stylus_output",
            "FEM_ConstraintForce",
            "Tag Stylus",
            "Assign selected 3D part/face as Stylus / Output Tip",
        ),
        "FEM_TopOptEvaluate": _CmdTopOptEvaluate(),
        "FEM_TopOptRun": _CmdTopOptRun(),
        "FEM_TopOptExportCad": _CmdTopOptExportCad(),
    }
    for name, cmd in commands.items():
        if name not in FreeCADGui.listCommands():
            FreeCADGui.addCommand(name, cmd)


register_commands()
