# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI commands for the Tensile Membrane & Tent Engineering workbench."""

from __future__ import annotations

import os

import FreeCADGui

from .ui_panels import show_tensile_inspector


_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Resources", "icons")


def _icon(name: str) -> str:
    return os.path.join(_ICON_DIR, f"{name}.svg")


class _CmdTensileNewTent:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_NewTent"),
            "MenuText": "New Tent",
            "ToolTip": "Create a parametric tent or tensile membrane structure (Hypar, Conic, Arch, Pneumatic, Bending-Active, or Custom 3D Wire)",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.open_wizard()

    def IsActive(self):
        return True


class _CmdTensileFormFind:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_FormFind"),
            "MenuText": "Form-Find",
            "ToolTip": "Run hybrid Force Density Method (FDM) + Nonlinear Dynamic Relaxation (DR) form-finding",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.run_form_finding(show_curvature=False)

    def IsActive(self):
        return True


class _CmdTensileBuildCAD:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_BuildCAD"),
            "MenuText": "3D Steel & Poles",
            "ToolTip": "Rebuild 3D parametric CAD masts, arches, flexible poles, bale rings, cables & anchor plates",
        }

    def Activated(self):
        import json
        from tensile_core.cad_builder import (
            create_or_update_tensile_study,
            get_active_tensile_study,
            load_mesh_from_study,
        )
        from .progress_dialog import run_with_tensile_progress
        from .ui_panels import _is_stretch_study

        dock = show_tensile_inspector(True)
        study = get_active_tensile_study()
        if study is None:
            dock.create_quick_preset()
            return
        if _is_stretch_study(study):
            from tensile_core.stretch_tent import (
                StretchTentConfig,
                build_stretch_tent_scene,
                solve_stretch_form_finding,
            )

            cfg = StretchTentConfig.from_dict(json.loads(study.StretchConfigJSON))
            show_mesh = bool(getattr(study, "ShowCalculationMesh", False))

            def _rebuild_stretch(cb):
                res = solve_stretch_form_finding(cfg, progress_cb=lambda p, m: cb(int(0.84 * p), m))
                build_stretch_tent_scene(
                    study.Document,
                    cfg,
                    stretch_res=res,
                    study_name=study.Name,
                    show_calculation_mesh=show_mesh,
                    progress_cb=cb,
                )
                return res

            run_with_tensile_progress(
                "Rebuild 3D Freeform Stretch Rigging",
                _rebuild_stretch,
                parent=dock,
                subtitle=f"{cfg.width_m:.1f} × {cfg.length_m:.1f} m | {len(cfg.poles)} internal poles",
                auto_close=False,
                summary_fn=lambda r: f"Area={r.ff_result.surface_area_m2:.1f} m², Peak Strain={r.peak_stretch_pct:.1f}%",
            )
            dock.refresh()
            return

        mesh = load_mesh_from_study(study)
        if mesh is not None:
            def _rebuild_arch(cb):
                cb(20, f"Rebuilding 3D steel masts, arches, cables & anchor plates for {study.Label}...")
                create_or_update_tensile_study(
                    study.Document,
                    mesh,
                    study_name=study.Name,
                    build_cad_hardware=True,
                )
                cb(100, "3D structural CAD hardware rebuilt.")

            run_with_tensile_progress(
                "Rebuild 3D Steel & Pole Hardware",
                _rebuild_arch,
                parent=dock,
                auto_close=False,
            )
            dock.refresh()

    def IsActive(self):
        return True


class _CmdTensileCurvatureMap:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_CurvatureMap"),
            "MenuText": "Curvature Map",
            "ToolTip": "Visualize Gaussian curvature and detect flat or rainwater ponding zones",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.toggle_curvature_map()

    def IsActive(self):
        return True


class _CmdTensileRunFEA:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_RunFEA"),
            "MenuText": "Structural FEA",
            "ToolTip": "Run CalculiX *NLGEOM orthotropic membrane, cable, and mast/pole FEA with Eurocode 1 / ASCE 7 loads",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.run_structural_fea()

    def IsActive(self):
        return True


class _CmdTensileWindCFD:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_WindCFD"),
            "MenuText": "Wind CFD",
            "ToolTip": "Run 3D OpenFOAM wind-tunnel airflow around the tent canopy and couple Cp pressures into CalculiX FEA",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.run_wind_cfd_fea()

    def IsActive(self):
        return True


class _CmdTensileGeneratePatterns:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_GeneratePatterns"),
            "MenuText": "Cut Patterns",
            "ToolTip": "Slice geodesic/planar/radial seams, flatten panels with LSCM/ARAP, apply warp/weft compensation & nest onto fabric roll",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.run_patterning()

    def IsActive(self):
        return True


class _CmdTensileExportCNC:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_ExportCNC"),
            "MenuText": "Export CNC",
            "ToolTip": "Export 1:1 layered CNC plotter DXF/SVG patterns and steel/cable hardware cut-list pack",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock.export_cnc_pack()

    def IsActive(self):
        return True


class _CmdTensileWindCalculator:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_WindCalc"),
            "MenuText": "Wind / Snow Calc",
            "ToolTip": "Easy Country Wind & Snow Load Calculator for EU (EN 1991-1-4), Czech Republic (ČSN EN NA) & Spain (CTE DB-SE-AE)",
        }

    def Activated(self):
        from .wind_rigging_ui import WindSnowCalculatorDialog

        dlg = WindSnowCalculatorDialog(FreeCADGui.getMainWindow())
        dlg.exec()

    def IsActive(self):
        return True


class _CmdTensileRiggingBuilder:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_RiggingBuilder"),
            "MenuText": "Rigging & Stage Sim",
            "ToolTip": "Snap-together Tent Rigging Library (F34/F33 trusses, masts, turnbuckles, shackles, ballast) & Modular Truss Stage Simulator",
        }

    def Activated(self):
        from .wind_rigging_ui import RiggingStageBuilderDialog

        dlg = RiggingStageBuilderDialog(FreeCADGui.getMainWindow())
        dlg.exec()

    def IsActive(self):
        return True


class _CmdTensileComplianceReport:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_NormReport"),
            "MenuText": "Normative Report",
            "ToolTip": "Generate automated structural & ballast compliance dossier (HTML + PDF + JSON) for EU, CZ (ČSN EN), or ES (CTE DB-SE-AE)",
        }

    def Activated(self):
        from .wind_rigging_ui import ComplianceReportDialog

        dlg = ComplianceReportDialog(FreeCADGui.getMainWindow())
        dlg.exec()

    def IsActive(self):
        return True


class _CmdTensileStretchWorkspace:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_StretchTent"),
            "MenuText": "Stretch Tent Studio",
            "ToolTip": "Open the Freeform Stretch Tent Design Workspace (adjusted elastomeric mushroom-dome form-finding, 2D pole planner & authentic rigging kit)",
        }

    def Activated(self):
        from .stretch_tent_ui import show_stretch_tent_workspace

        show_stretch_tent_workspace(FreeCADGui.getMainWindow())

    def IsActive(self):
        return True


class _CmdTensileFormfinderStudio:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_FormfinderStudio"),
            "MenuText": "Formfinder Studio",
            "ToolTip": "Formfinder-style interactive parametric tensile membrane designer (drag high/low points, split edges, per-edge cable sag/beam/arch, smooth NURBS CAD without mesh clutter)",
        }

    def Activated(self):
        from .formfinder_studio_ui import FormfinderStudioDialog

        dlg = FormfinderStudioDialog(FreeCADGui.getMainWindow())
        dlg.show()

    def IsActive(self):
        return True


class _CmdTensileMesher:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_Mesher"),
            "MenuText": "Mesher (FEA / FEM / CFD)",
            "ToolTip": "On-demand analysis mesher for pure parametric NURBS membranes & stretch tents: prepares Tensile FEA, Modern FEM Workbench studies, Open Wind-Tunnel CFD, and Closed Interior CFD",
        }

    def Activated(self):
        from .tensile_mesher_ui import TensileMesherDialog

        dlg = TensileMesherDialog(FreeCADGui.getMainWindow())
        dlg.exec()

    def IsActive(self):
        return True


class _CmdTensileLiveRigDragger:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_StretchTent"),
            "MenuText": "Live 3D Dragger",
            "ToolTip": "Activate interactive 3D drag handles (Formfinder membrane control points OR Stretch tent poles, patches & ground anchors)",
        }

    def Activated(self):
        from tensile_core.cad_builder import get_active_tensile_study

        study = get_active_tensile_study()
        if study is not None and str(getattr(study, "TensileStudyType", "")) == "formfinder_membrane":
            from .formfinder_live_dragger import toggle_formfinder_3d_dragger

            toggle_formfinder_3d_dragger(study.Document, study)
            return

        try:
            from .stretch_live_dragger import start_stretch_live_rigging_session
            from .stretch_designer_dock import show_stretch_designer_dock

            if study is not None and bool(getattr(study, "StretchConfigJSON", "")):
                show_stretch_designer_dock(True)
                start_stretch_live_rigging_session()
                return
        except Exception:
            pass

        from .stretch_tent_ui import show_stretch_tent_workspace

        dlg = show_stretch_tent_workspace(FreeCADGui.getMainWindow())
        if hasattr(dlg, "toggle_3d_dragger"):
            dlg.toggle_3d_dragger(True)

    def IsActive(self):
        return True


class _CmdTensilePresetGallery:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_StretchTent"),
            "MenuText": "Tent Presets",
            "ToolTip": "Browse all 35 Freeform Stretch Tent, RHI SF50, Žižkov Custom Fit & Architectural Membrane presets",
        }

    def Activated(self):
        from .stretch_tent_ui import show_tent_preset_gallery

        show_tent_preset_gallery(FreeCADGui.getMainWindow())

    def IsActive(self):
        return True


class _CmdTensileInspector:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_Inspector"),
            "MenuText": "Membrane Studio",
            "ToolTip": "Open the docked Membrane Studio (Formfinder Velarias, K3-Tent Macros, Patterning & Mesher)",
        }

    def Activated(self):
        show_tensile_inspector(True)

    def IsActive(self):
        return True


class _CmdTensileK3TentMacro:
    def GetResources(self):
        return {
            "Pixmap": _icon("Tensile_K3TentMacro"),
            "MenuText": "K3-Tent Macros",
            "ToolTip": "Create European K3-Tent parametric structures (Clear-Span Keder Hall, Pagoda Peak, Curved Arcum Hall, Geodesic Dome)",
        }

    def Activated(self):
        dock = show_tensile_inspector(True)
        dock._build_k3_macro_quick()

    def IsActive(self):
        return True


class _CmdStretchDesignerDock:
    def GetResources(self):
        return {
            "Pixmap": _icon("Stretch_DesignerDock"),
            "MenuText": "Stretch Studio Dock",
            "ToolTip": "Show or focus the docked Freeform & RHI Stretch Tent Studio (drag-and-drop poles, Keder rails, sidewalls & CMT strips)",
        }

    def Activated(self):
        from .stretch_designer_dock import show_stretch_designer_dock

        show_stretch_designer_dock(True)

    def IsActive(self):
        return True


class _CmdStretchNewPreset:
    def GetResources(self):
        return {
            "Pixmap": _icon("StretchTent_Workbench"),
            "MenuText": "Build Preset Tent",
            "ToolTip": "Focus the Stretch Tent Preset browser & solve the active Freeform/RHI/F-Series/Custom-Fit tent in 3D",
        }

    def Activated(self):
        from .stretch_designer_dock import show_stretch_designer_dock

        dock = show_stretch_designer_dock(True)
        if dock is not None:
            dock._rebuild_3d_tent()

    def IsActive(self):
        return True


class _CmdStretchCustomFitPolygon:
    def GetResources(self):
        return {
            "Pixmap": _icon("Stretch_CustomFit"),
            "MenuText": "Custom Fit Polygon",
            "ToolTip": "Edit exact custom-fit trapezoid / 5-pt pentagon corner coordinates (mm) and 30×6 mm Black Keder wall edges",
        }

    def Activated(self):
        from .stretch_designer_dock import show_stretch_designer_dock

        dock = show_stretch_designer_dock(True)
        if dock is not None:
            dock._open_custom_poly_dialog()

    def IsActive(self):
        return True


class _CmdStretchConnectTent:
    def GetResources(self):
        return {
            "Pixmap": _icon("Stretch_ConnectTent"),
            "MenuText": "Connect 2nd Tent",
            "ToolTip": "Couple an adjacent Freeform stretch tent along East/West/North/South using Waterproof Half-Pipe Joining Gutter V3",
        }

    def Activated(self):
        from .stretch_designer_dock import show_stretch_designer_dock

        dock = show_stretch_designer_dock(True)
        if dock is not None:
            dock._apply_palette_action("connect_tent", 0.0, 0.0, "east")

    def IsActive(self):
        return True


class _CmdStretchCmtSheet:
    def GetResources(self):
        return {
            "Pixmap": _icon("Stretch_CmtSheet"),
            "MenuText": "2-Page CMT Sheet",
            "ToolTip": "Open & export 2-Page Freeform CMT Engineering Sheet (Dimensions, SKU BOM, and 1500 mm Welded Roll-Strip Layout)",
        }

    def Activated(self):
        from .stretch_designer_dock import show_stretch_designer_dock

        dock = show_stretch_designer_dock(True)
        if dock is not None:
            dock._open_cmt_dialog()

    def IsActive(self):
        return True


class _CmdGeoDomeStudioDock:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_StudioDock"),
            "MenuText": "Dome Studio Dock",
            "ToolTip": "Show or focus the docked Geodesic Dome Studio (Event Domes, Double-Layered Insulated Houses, Strut Maps & Thermal U-Value)",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        show_geodesic_designer_dock(True)

    def IsActive(self):
        return True


class _CmdGeoDomeNewPreset:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_Workbench"),
            "MenuText": "Build Dome",
            "ToolTip": "Solve & build the active Event or Double-Layered Residential Geodesic Dome in 3D with color-coded strut types",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        dock = show_geodesic_designer_dock(True)
        if dock is not None:
            dock.build_active_dome()

    def IsActive(self):
        return True


class _CmdGeoDomePartDrawings:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_Drawings"),
            "MenuText": "Part Drawings (4 Sheets)",
            "ToolTip": "Open the 4-Sheet Geodesic Dome Workshop Drawings (Assembly Map, Strut Lengths & Angles, Panel Patterns & Wall/Hub Section)",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        dock = show_geodesic_designer_dock(True)
        if dock is not None:
            dock.open_drawings_dialog(1)

    def IsActive(self):
        return True


class _CmdGeoDomeToggleCutaway:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_Cutaway"),
            "MenuText": "Toggle Cutaway",
            "ToolTip": "Toggle 90° 3D Section Cutaway to inspect double-layer inner/outer geodesic frames, insulation batts & mezzanine loft",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        dock = show_geodesic_designer_dock(True)
        if dock is not None:
            dock.toggle_cutaway()

    def IsActive(self):
        return True


class _CmdGeoDomeTechDrawSheet:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_TechDraw"),
            "MenuText": "TechDraw Sheets",
            "ToolTip": "Create 4 native FreeCAD TechDraw::DrawPage sheets containing all geodesic strut, panel, wall & hub output drawings",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        dock = show_geodesic_designer_dock(True)
        if dock is not None:
            dock.create_techdraw_sheets()

    def IsActive(self):
        return True


class _CmdGeoDomeExportPack:
    def GetResources(self):
        return {
            "Pixmap": _icon("GeodesicDome_ExportPack"),
            "MenuText": "Export Drawings & DXF",
            "ToolTip": "Export complete Geodesic Dome workshop package: 4 Blueprint SVGs, Printable HTML Book, 1:1 CNC DXF & CSV Cut-List BOM",
        }

    def Activated(self):
        from .geodesic_designer_dock import show_geodesic_designer_dock

        dock = show_geodesic_designer_dock(True)
        if dock is not None:
            dock.export_drawings_package()

    def IsActive(self):
        return True


def register_tensile_commands() -> None:
    """Register all Stretch Tent, Tensile Membrane & Geodesic Dome workbench GUI commands idempotently."""
    cmds = [
        ("Tensile_NewTent", _CmdTensileNewTent()),
        ("Tensile_FormfinderStudio", _CmdTensileFormfinderStudio()),
        ("Tensile_K3TentMacro", _CmdTensileK3TentMacro()),
        ("Tensile_PresetGallery", _CmdTensilePresetGallery()),
        ("Tensile_StretchWorkspace", _CmdTensileStretchWorkspace()),
        ("Tensile_LiveRigDragger", _CmdTensileLiveRigDragger()),
        ("Tensile_FormFind", _CmdTensileFormFind()),
        ("Tensile_BuildCAD", _CmdTensileBuildCAD()),
        ("Tensile_CurvatureMap", _CmdTensileCurvatureMap()),
        ("Tensile_Mesher", _CmdTensileMesher()),
        ("Tensile_WindCalculator", _CmdTensileWindCalculator()),
        ("Tensile_RiggingBuilder", _CmdTensileRiggingBuilder()),
        ("Tensile_RunFEA", _CmdTensileRunFEA()),
        ("Tensile_WindCFD", _CmdTensileWindCFD()),
        ("Tensile_GeneratePatterns", _CmdTensileGeneratePatterns()),
        ("Tensile_ExportCNC", _CmdTensileExportCNC()),
        ("Tensile_ComplianceReport", _CmdTensileComplianceReport()),
        ("Tensile_Inspector", _CmdTensileInspector()),
        ("Stretch_DesignerDock", _CmdStretchDesignerDock()),
        ("Stretch_NewPreset", _CmdStretchNewPreset()),
        ("Stretch_CustomFitPolygon", _CmdStretchCustomFitPolygon()),
        ("Stretch_ConnectTent", _CmdStretchConnectTent()),
        ("Stretch_CmtSheet", _CmdStretchCmtSheet()),
        ("GeoDome_StudioDock", _CmdGeoDomeStudioDock()),
        ("GeoDome_NewPreset", _CmdGeoDomeNewPreset()),
        ("GeoDome_PartDrawings", _CmdGeoDomePartDrawings()),
        ("GeoDome_ToggleCutaway", _CmdGeoDomeToggleCutaway()),
        ("GeoDome_TechDrawSheet", _CmdGeoDomeTechDrawSheet()),
        ("GeoDome_ExportPack", _CmdGeoDomeExportPack()),
    ]
    for name, instance in cmds:
        if name not in FreeCADGui.listCommands():
            FreeCADGui.addCommand(name, instance)
