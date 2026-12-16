# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI Workbench registration for the Tensile Membrane & Tent Engineering module."""

import os

import FreeCAD
import FreeCADGui


class TensileWorkbench(FreeCADGui.Workbench):
    """Architectural tent & tensile membrane engineering workbench."""

    MenuText = "Tensile"
    ToolTip = "Tent & Tensile Membrane Engineering: Form-Finding, Nonlinear FEA, Wind CFD & CNC Cutting Patterns"

    def __init__(self):
        mod_dir = os.path.join(FreeCAD.getHomePath(), "Mod", "Tensile")
        self.Icon = os.path.join(mod_dir, "Resources", "icons", "Tensile_Workbench.svg")

    def Initialize(self):
        from tensile_gui.commands import register_tensile_commands

        register_tensile_commands()

        design_cmds = [
            "Tensile_NewTent",
            "Tensile_FormfinderStudio",
            "Tensile_PresetGallery",
            "Tensile_StretchWorkspace",
            "Tensile_LiveRigDragger",
            "Tensile_FormFind",
            "Tensile_BuildCAD",
            "Tensile_RiggingBuilder",
            "Tensile_CurvatureMap",
        ]
        sim_cmds = [
            "Tensile_Mesher",
            "Tensile_WindCalculator",
            "Tensile_RunFEA",
            "Tensile_WindCFD",
        ]
        fab_cmds = [
            "Tensile_GeneratePatterns",
            "Tensile_ExportCNC",
            "Tensile_ComplianceReport",
            "Tensile_Inspector",
        ]
        self.appendToolbar("Tensile Design", design_cmds)
        self.appendToolbar("Tensile Analysis", sim_cmds)
        self.appendToolbar("Tensile Fabrication", fab_cmds)
        self.appendMenu("&Tensile", design_cmds + ["Separator"] + sim_cmds + ["Separator"] + fab_cmds)

    def Activated(self):
        try:
            from tensile_gui.ui_panels import show_tensile_inspector

            show_tensile_inspector(True)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Tensile inspector open failed: {exc}\n")

    def Deactivated(self):
        try:
            from tensile_gui.ui_panels import hide_tensile_inspector

            hide_tensile_inspector()
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(TensileWorkbench())
