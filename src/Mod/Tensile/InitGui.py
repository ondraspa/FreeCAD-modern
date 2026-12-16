# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI Workbench registration for the Tensile Membrane & Tent Engineering module."""

import os

import FreeCAD
import FreeCADGui


class TensileWorkbench(FreeCADGui.Workbench):
    """Architectural tent & tensile membrane engineering workbench."""

    MenuText = "Membrane (K3 / Formfinder)"
    ToolTip = (
        "Architectural Tensile Membrane & K3-Tent Workbench: "
        "Formfinder Velarias, K3 Clear-Span Halls/Pagodas/Arcum/Domes, Geodesic Patterning, Mesher -> FEA/CFD"
    )

    def __init__(self):
        mod_dir = os.path.join(FreeCAD.getHomePath(), "Mod", "Tensile")
        self.Icon = os.path.join(mod_dir, "Resources", "icons", "Tensile_Workbench.svg")

    def Initialize(self):
        from tensile_gui.commands import register_tensile_commands

        register_tensile_commands()

        design_cmds = [
            "Tensile_FormfinderStudio",
            "Tensile_K3TentMacro",
            "Tensile_NewTent",
            "Tensile_PresetGallery",
            "Tensile_LiveRigDragger",
            "Tensile_FormFind",
            "Tensile_BuildCAD",
            "Tensile_RiggingBuilder",
            "Tensile_CurvatureMap",
            "Tensile_StretchWorkspace",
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
            from tensile_gui.stretch_designer_dock import hide_stretch_designer_dock

            hide_stretch_designer_dock()
        except Exception:
            pass
        try:
            from tensile_gui.geodesic_designer_dock import hide_geodesic_designer_dock

            hide_geodesic_designer_dock()
        except Exception:
            pass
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


class StretchTentWorkbench(FreeCADGui.Workbench):
    """Dedicated Freeform & RHI Stretch Tent Designer Workbench."""

    MenuText = "Stretch Tent"
    ToolTip = (
        "Freeform & RHI Stretch Tent Designer (Drag-and-Drop Rigging, "
        "Custom Fit Polygons, 1500 mm CMT Strips, Joining Gutters & EN 13782 Tent Book)"
    )

    def __init__(self):
        mod_dir = os.path.join(FreeCAD.getHomePath(), "Mod", "Tensile")
        self.Icon = os.path.join(mod_dir, "Resources", "icons", "StretchTent_Workbench.svg")

    def Initialize(self):
        from tensile_gui.commands import register_tensile_commands

        register_tensile_commands()
        self.appendToolbar(
            "Stretch Tent Studio",
            [
                "Stretch_DesignerDock",
                "Stretch_NewPreset",
                "Stretch_CustomFitPolygon",
                "Stretch_ConnectTent",
                "Tensile_LiveRigDragger",
                "Tensile_BuildCAD",
                "Stretch_CmtSheet",
                "Tensile_WindCalculator",
                "Tensile_ComplianceReport",
                "Tensile_Mesher",
                "Tensile_RunFEA",
                "Tensile_WindCFD",
                "Tensile_StretchWorkspace",
            ],
        )
        self.appendMenu(
            "Stretch Tent",
            [
                "Stretch_DesignerDock",
                "Stretch_NewPreset",
                "Stretch_CustomFitPolygon",
                "Stretch_ConnectTent",
                "Stretch_CmtSheet",
                "Tensile_LiveRigDragger",
                "Tensile_BuildCAD",
                "Tensile_PresetGallery",
                "Tensile_WindCalculator",
                "Tensile_ComplianceReport",
                "Tensile_Mesher",
                "Tensile_RunFEA",
                "Tensile_WindCFD",
                "Tensile_StretchWorkspace",
            ],
        )

    def Activated(self):
        try:
            from tensile_gui.ui_panels import hide_tensile_inspector

            hide_tensile_inspector()
        except Exception:
            pass
        try:
            from tensile_gui.geodesic_designer_dock import hide_geodesic_designer_dock

            hide_geodesic_designer_dock()
        except Exception:
            pass
        try:
            from tensile_gui.stretch_designer_dock import show_stretch_designer_dock

            show_stretch_designer_dock(True)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Stretch Tent designer dock open failed: {exc}\n")

    def Deactivated(self):
        try:
            from tensile_gui.stretch_designer_dock import hide_stretch_designer_dock

            hide_stretch_designer_dock()
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


class GeodesicDomeWorkbench(FreeCADGui.Workbench):
    """Dedicated Geodesic Dome Engineering Workbench (Event Domes & Double-Layered Insulated Dome Houses)."""

    MenuText = "Geodesic Dome"
    ToolTip = (
        "Geodesic Dome Designer (1V–6V Class I/Kruschke/Triacon/Honeycomb): "
        "Temporary Event Domes, Double-Layered Super-Insulated Dome Houses, "
        "4-Sheet Strut/Panel/Wall/Hub Drawings, 1:1 CNC DXF, TechDraw & Wind/FEA/CFD"
    )

    def __init__(self):
        mod_dir = os.path.join(FreeCAD.getHomePath(), "Mod", "Tensile")
        self.Icon = os.path.join(mod_dir, "Resources", "icons", "GeodesicDome_Workbench.svg")

    def Initialize(self):
        from tensile_gui.commands import register_tensile_commands

        register_tensile_commands()
        self.appendToolbar(
            "Geodesic Dome Studio",
            [
                "GeoDome_StudioDock",
                "GeoDome_NewPreset",
                "GeoDome_ToggleCutaway",
                "GeoDome_PartDrawings",
                "GeoDome_TechDrawSheet",
                "GeoDome_ExportPack",
                "Tensile_WindCalculator",
                "Tensile_Mesher",
                "Tensile_RunFEA",
                "Tensile_WindCFD",
                "Tensile_ComplianceReport",
            ],
        )
        self.appendMenu(
            "Geodesic Dome",
            [
                "GeoDome_StudioDock",
                "GeoDome_NewPreset",
                "GeoDome_ToggleCutaway",
                "Separator",
                "GeoDome_PartDrawings",
                "GeoDome_TechDrawSheet",
                "GeoDome_ExportPack",
                "Separator",
                "Tensile_WindCalculator",
                "Tensile_Mesher",
                "Tensile_RunFEA",
                "Tensile_WindCFD",
                "Tensile_ComplianceReport",
            ],
        )

    def Activated(self):
        try:
            from tensile_gui.ui_panels import hide_tensile_inspector

            hide_tensile_inspector()
        except Exception:
            pass
        try:
            from tensile_gui.stretch_designer_dock import hide_stretch_designer_dock

            hide_stretch_designer_dock()
        except Exception:
            pass
        try:
            from tensile_gui.geodesic_designer_dock import show_geodesic_designer_dock

            show_geodesic_designer_dock(True)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"Geodesic Dome studio dock open failed: {exc}\n")

    def Deactivated(self):
        try:
            from tensile_gui.geodesic_designer_dock import hide_geodesic_designer_dock

            hide_geodesic_designer_dock()
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


FreeCADGui.addWorkbench(TensileWorkbench())
FreeCADGui.addWorkbench(StretchTentWorkbench())
FreeCADGui.addWorkbench(GeodesicDomeWorkbench())
