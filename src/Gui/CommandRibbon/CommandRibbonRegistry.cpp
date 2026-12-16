// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2026 FreeCAD Contributors                               *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation; either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>

#include "CommandRibbonRegistry.h"

namespace Gui
{

CommandRibbonRegistry& CommandRibbonRegistry::instance()
{
    static CommandRibbonRegistry registry;
    return registry;
}

void CommandRibbonRegistry::registerTab(const RibbonTabDef& tab)
{
    static const std::vector<std::pair<std::string_view, std::string_view>> kConciseLabels {
        {"Drawing_MakeDrawingFromPart", "Make Drawing"},
        {"Drawing_NewSheet", "New Sheet"},
        {"Drawing_UpdateDrawing", "Update"},
        {"Drawing_SheetProperties", "Sheet Props"},
        {"TechDraw_ToggleFrame", "Frames"},
        {"Drawing_InsertView", "Model View"},
        {"Drawing_ProjectedView", "Projected"},
        {"Drawing_AuxiliaryView", "Auxiliary"},
        {"Drawing_SectionView", "Section"},
        {"Drawing_DetailView", "Detail"},
        {"Drawing_BreakView", "Break"},
        {"Drawing_CropView", "Crop"},
        {"Drawing_ToggleShadedView", "Shaded"},
        {"Drawing_BreakAlignment", "Break Align"},
        {"Drawing_RestoreAlignment", "Restore Align"},
        {"TechDraw_ExtensionLockUnlockView", "Lock View"},
        {"TechDraw_ShowAll", "Show All"},
    };

    RibbonTabDef normalized = tab;
    for (auto& group : normalized.groups) {
        for (auto& cmd : group.commands) {
            if (cmd.label.empty()) {
                for (const auto& [cid, shortLbl] : kConciseLabels) {
                    if (cmd.commandName == cid) {
                        cmd.label = std::string(shortLbl);
                        break;
                    }
                }
            }
        }
    }

    auto it = std::find_if(m_tabs.begin(), m_tabs.end(), [&normalized](const RibbonTabDef& existing) {
        return existing.id == normalized.id;
    });
    if (it != m_tabs.end()) {
        *it = std::move(normalized);
    }
    else {
        m_tabs.push_back(std::move(normalized));
    }
}

void CommandRibbonRegistry::unregisterTab(const std::string& tabId)
{
    std::erase_if(m_tabs, [&tabId](const RibbonTabDef& tab) { return tab.id == tabId; });
}

void CommandRibbonRegistry::registerContext(const RibbonContextDef& context)
{
    auto it = std::find_if(
        m_contexts.begin(),
        m_contexts.end(),
        [&context](const RibbonContextDef& existing) { return existing.id == context.id; }
    );
    if (it != m_contexts.end()) {
        *it = context;
    }
    else {
        m_contexts.push_back(context);
    }
}

void CommandRibbonRegistry::unregisterContext(const std::string& contextId)
{
    std::erase_if(m_contexts, [&contextId](const RibbonContextDef& ctx) {
        return ctx.id == contextId;
    });
}

void CommandRibbonRegistry::clear()
{
    m_tabs.clear();
    m_contexts.clear();
    m_defaultsRegistered = false;
}

void CommandRibbonRegistry::ensureDefaultsRegistered()
{
    if (!m_defaultsRegistered) {
        registerDefaultContexts();
    }
}

void CommandRibbonRegistry::registerDefaultContexts()
{
    m_defaultsRegistered = true;

    using enum RibbonButtonSize;

    // PartDesign Features tab
    registerTab(RibbonTabDef {
        .id = "part_features",
        .title = "Features",
        .workbenchName = "PartDesignWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "part_create",
                .title = "Create",
                .commands = {
                    {"PartDesign_NewSketch", Large, "Sketch"},
                    {"PartDesign_SmartExtrude", Large, "Smart Extrude"},
                    {"PartDesign_Pad", Compact, "Pad"},
                    {"PartDesign_Revolution", Compact, "Revolve"},
                    {"PartDesign_SmartRevolve", Compact, "Rev+"},
                    {"PartDesign_AdditiveLoft", Compact, "Loft"},
                    {"PartDesign_AdditivePipe", Compact, "Sweep"},
                    {"PartDesign_AdditiveHelix", Compact, "Helix"},
                },
            },
            RibbonGroupDef {
                .id = "part_cut",
                .title = "Cut",
                .commands = {
                    {"PartDesign_Pocket", Large, "Pocket"},
                    {"PartDesign_Hole", Large, "Hole"},
                    {"PartDesign_Groove", Large, "Groove"},
                    {"PartDesign_SubtractiveLoft", Compact, "Sub Loft"},
                    {"PartDesign_SubtractivePipe", Compact, "Sub Pipe"},
                    {"PartDesign_SubtractiveHelix", Compact, "Sub Helix"},
                },
            },
            RibbonGroupDef {
                .id = "part_dressup",
                .title = "Modify",
                .commands = {
                    {"PartDesign_Fillet", Large, "Fillet"},
                    {"PartDesign_Chamfer", Large, "Chamfer"},
                    {"PartDesign_Draft", Compact, "Draft"},
                    {"PartDesign_Thickness", Compact, "Shell"},
                    {"PartDesign_Boolean", Compact, "Boolean"},
                },
            },
            RibbonGroupDef {
                .id = "part_pattern",
                .title = "Pattern",
                .commands = {
                    {"PartDesign_Mirrored", Large, "Mirror"},
                    {"PartDesign_LinearPattern", Compact, "Linear"},
                    {"PartDesign_PolarPattern", Compact, "Polar"},
                    {"PartDesign_MultiTransform", Compact, "Multi"},
                },
            },
            RibbonGroupDef {
                .id = "part_body",
                .title = "Body",
                .commands = {
                    {"PartDesign_Body", Large, "Body"},
                    {"PartDesign_SubShapeBinder", Compact, "Binder"},
                    {"PartDesign_Clone", Compact, "Clone"},
                    {"PartDesign_ToggleInstant3D", Compact, "Instant3D"},
                },
            },
        },
    });

    // Sketcher tab
    registerTab(RibbonTabDef {
        .id = "sketch_tools",
        .title = "Sketch",
        .workbenchName = "SketcherWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "sketch_session",
                .title = "Sketch",
                .commands = {
                    {"PartDesign_NewSketch", Large, "New"},
                    {"Sketcher_LeaveSketch", Large, "Close"},
                },
            },
            RibbonGroupDef {
                .id = "sketch_draw",
                .title = "Draw",
                .commands = {
                    {"Sketcher_CompLine", Large, "Line"},
                    {"Sketcher_CompCreateRectangles", Large, "Rect"},
                    {"Sketcher_CompCreateConic", Large, "Circle"},
                    {"Sketcher_CompCreateArc", Large, "Arc"},
                    {"Sketcher_CreatePoint", Compact, "Point"},
                    {"Sketcher_ToggleConstruction", Compact, "Construct"},
                    {"Sketcher_ToggleShadedContours", Compact, "Shaded"},
                    {"Sketcher_ToggleGapDiagnostics", Compact, "Gaps"},
                },
            },
            RibbonGroupDef {
                .id = "sketch_modify",
                .title = "Modify",
                .commands = {
                    {"Sketcher_Trimming", Large, "Trim"},
                    {"Sketcher_ConvertEntities", Large, "Convert"},
                    {"Sketcher_Extend", Compact, "Extend"},
                    {"Sketcher_Offset", Compact, "Offset"},
                    {"Sketcher_Symmetry", Compact, "Mirror"},
                    {"Sketcher_LinearPattern", Compact, "Linear"},
                    {"Sketcher_CircularPattern", Compact, "Circular"},
                    {"Sketcher_Projection", Compact, "External"},
                },
            },
            RibbonGroupDef {
                .id = "sketch_constraints",
                .title = "Constraints",
                .commands = {
                    {"Sketcher_Dimension", Large, "Dim"},
                    {"Sketcher_ConstrainCoincidentUnified", Large, "Coincident"},
                    {"Sketcher_ConstrainHorVer", Compact, "Hor/Ver"},
                    {"Sketcher_ConstrainParallel", Compact, "Parallel"},
                    {"Sketcher_ConstrainPerpendicular", Compact, "Perp"},
                    {"Sketcher_ConstrainTangent", Compact, "Tangent"},
                    {"Sketcher_ConstrainEqual", Compact, "Equal"},
                    {"Sketcher_ConstrainSymmetric", Compact, "Symm"},
                },
            },
        },
    });

    // Reference Geometry / Datums & Direct/3D/Hardware Accelerators tab
    registerTab(RibbonTabDef {
        .id = "reference_geometry",
        .title = "Reference",
        .workbenchName = "PartDesignWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "ref_datums",
                .title = "Datums",
                .commands = {
                    {"Part_DatumPlane", Large, "Plane"},
                    {"Part_DatumLine", Large, "Line"},
                    {"Part_DatumPoint", Large, "Point"},
                    {"Part_CoordinateSystem", Large, "LCS"},
                },
            },
            RibbonGroupDef {
                .id = "ref_primitives",
                .title = "Binders",
                .commands = {
                    {"PartDesign_ShapeBinder", Large, "Binder"},
                    {"PartDesign_SubShapeBinder", Compact, "Sub-Binder"},
                    {"PartDesign_CompPrimitiveAdditive", Compact, "Add Prim."},
                    {"PartDesign_CompPrimitiveSubtractive", Compact, "Cut Prim."},
                },
            },
            RibbonGroupDef {
                .id = "ref_direct_edit",
                .title = "Direct Edit",
                .commands = {
                    {"Part_DirectDeleteFace", Large, "Delete Face"},
                    {"Part_DirectOffsetFace", Compact, "Offset Face"},
                    {"Part_DirectSplitBody", Compact, "Split Body"},
                },
            },
            RibbonGroupDef {
                .id = "ref_3d_sheet",
                .title = "3D & Sheet",
                .commands = {
                    {"Part_Sketch3D", Large, "3D Sketch"},
                    {"Part_TubeFrameSweep", Compact, "Tube Sweep"},
                    {"PartDesign_SheetMetalTools", Compact, "Sheet Metal"},
                    {"Part_WeldmentFrame", Compact, "Weldments"},
                },
            },
            RibbonGroupDef {
                .id = "ref_hardware_mesh",
                .title = "Hardware & Mesh",
                .commands = {
                    {"PartDesign_BoltedConnection", Large, "Bolted Joint"},
                    {"PartDesign_PowerTransmission", Large, "Gears / Belt"},
                    {"PartDesign_FastenerLibrary", Large, "Fasteners"},
                    {"PartDesign_ThreadTool", Compact, "Threads"},
                    {"Part_MeshToCadWizard", Compact, "Mesh to CAD"},
                    {"Part_SurfaceDecal", Compact, "Decal"},
                },
            },
        },
    });

    // Assembly tab
    registerTab(RibbonTabDef {
        .id = "assembly_tools",
        .title = "Assembly",
        .workbenchName = "AssemblyWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "asm_components",
                .title = "Components",
                .commands = {
                    {"Assembly_CreateAssembly", Large, "Assembly"},
                    {"Assembly_Insert", Large, "Insert"},
                    {"PartDesign_BoltedConnection", Large, "Bolted Joint"},
                    {"PartDesign_PowerTransmission", Large, "Gears / Belt"},
                    {"Assembly_ToggleGrounded", Compact, "Ground"},
                    {"Assembly_SolveAssembly", Compact, "Solve"},
                    {"Assembly_Replicate", Compact, "Replicate"},
                },
            },
            RibbonGroupDef {
                .id = "asm_joints",
                .title = "Mates",
                .commands = {
                    {"Assembly_SmartMate", Large, "Smart Mate"},
                    {"Assembly_ViewMates", Large, "View Mates"},
                    {"Assembly_CreateJointFixed", Compact, "Fixed"},
                    {"Assembly_CreateJointRevolute", Compact, "Revolute"},
                    {"Assembly_CreateJointCylindrical", Compact, "Cylindrical"},
                    {"Assembly_CreateJointSlider", Compact, "Slider"},
                    {"Assembly_CreateJointDistance", Compact, "Distance"},
                    {"Assembly_WidthMate", Compact, "Width"},
                },
            },
            RibbonGroupDef {
                .id = "asm_docs",
                .title = "Evaluate & Docs",
                .commands = {
                    {"Assembly_InterferenceDetection", Large, "Interference"},
                    {"Assembly_CreateView", Large, "Explode"},
                    {"Assembly_ExplodeScrub", Compact, "Scrub"},
                    {"Assembly_CreateBom", Compact, "BOM"},
                    {"Assembly_CreateSimulation", Compact, "Motion"},
                },
            },
        },
    });

    // FEM Analysis tab (Modern Parts & Assemblies workflow: Study, Fixtures & Loads, Mesh, Solve, Results)
    registerTab(RibbonTabDef {
        .id = "fem_analysis",
        .title = "FEM",
        .workbenchName = "FemWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "fem_study",
                .title = "Study",
                .commands = {
                    {"FEM_ModernNewStudy", Large, "New"},
                    {"FEM_ModernStudyInspector", Large, "Inspector"},
                    {"FEM_MaterialSolid", Compact, "Material"},
                    {"FEM_ModernAutoContacts", Compact, "Contacts"},
                    {"FEM_ModernSolverHealth", Compact, "Solvers"},
                },
            },
            RibbonGroupDef {
                .id = "fem_loads",
                .title = "Fixtures & Loads",
                .commands = {
                    {"FEM_ConstraintFixed", Large, "Fixed"},
                    {"FEM_ConstraintForce", Large, "Force"},
                    {"FEM_ConstraintPressure", Large, "Pressure"},
                    {"FEM_ConstraintDisplacement", Compact, "Displace"},
                    {"FEM_ConstraintContact", Compact, "Contact"},
                    {"FEM_ConstraintTie", Compact, "Tie"},
                    {"FEM_ConstraintSelfWeight", Compact, "Gravity"},
                    {"FEM_ConstraintTemperature", Compact, "Temp."},
                    {"FEM_ConstraintHeatflux", Compact, "Heat Flux"},
                },
            },
            RibbonGroupDef {
                .id = "fem_mesh",
                .title = "Mesh",
                .commands = {
                    {"FEM_ModernAutoMesh", Large, "Auto-Mesh"},
                    {"FEM_MeshGmshFromShape", Large, "Gmsh"},
                    {"FEM_MeshRegion", Compact, "Region"},
                    {"FEM_MeshGroup", Compact, "Group"},
                    {"FEM_MeshNetgenFromShape", Compact, "Netgen"},
                },
            },
            RibbonGroupDef {
                .id = "fem_solve",
                .title = "Solve",
                .commands = {
                    {"FEM_ModernQuickSolve", Large, "Run"},
                    {"FEM_SolverRun", Compact, "CCX"},
                    {"FEM_CompSolvers", Compact, "Solver"},
                    {"FEM_SolverControl", Compact, "Control"},
                },
            },
            RibbonGroupDef {
                .id = "fem_results",
                .title = "Results",
                .commands = {
                    {"FEM_ModernResultsHud", Large, "Results"},
                    {"FEM_PostPipelineFromResult", Large, "Pipeline"},
                    {"FEM_PostFilterWarp", Compact, "Warp"},
                    {"FEM_PostFilterContours", Compact, "Contours"},
                    {"FEM_ResultsPurge", Compact, "Purge"},
                },
            },
        },
    });

    // Fluids / CFD tab (Open & Closed Flow Simulation via OpenFOAM + Gmsh + VTK)
    registerTab(RibbonTabDef {
        .id = "fem_fluids",
        .title = "Fluids",
        .workbenchName = "FemWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "cfd_study",
                .title = "Flow Study",
                .commands = {
                    {"FEM_CfdNewStudy", Large, "Flow Wizard"},
                    {"FEM_MaterialFluid", Large, "Fluid"},
                    {"FEM_ModernSolverHealth", Compact, "Solvers"},
                },
            },
            RibbonGroupDef {
                .id = "cfd_closed",
                .title = "Closed Flow",
                .commands = {
                    {"FEM_CfdCreateLids", Large, "Create Lids"},
                    {"FEM_CfdExtractFluid", Large, "Extract Fluid"},
                },
            },
            RibbonGroupDef {
                .id = "cfd_open",
                .title = "Open Flow",
                .commands = {
                    {"FEM_CfdWindTunnel", Large, "Wind Tunnel"},
                    {"FEM_MeshBoundaryLayer", Compact, "Bnd. Layer"},
                },
            },
            RibbonGroupDef {
                .id = "cfd_bcs",
                .title = "Boundaries",
                .commands = {
                    {"FEM_ConstraintFlowVelocity", Large, "Inlet"},
                    {"FEM_ConstraintPressure", Large, "Outlet"},
                    {"FEM_ConstraintFluidBoundary", Compact, "Wall"},
                    {"FEM_ConstraintTemperature", Compact, "Thermal"},
                },
            },
            RibbonGroupDef {
                .id = "cfd_solve",
                .title = "Solve & View",
                .commands = {
                    {"FEM_CfdMeshAndSolve", Large, "Run CFD"},
                    {"FEM_CfdStreamlines", Large, "Streamlines"},
                    {"FEM_CfdCutPlane", Compact, "Cut-Plane"},
                },
            },
        },
    });

    // Reverse Topology & Compliant Mechanism tab
    registerTab(RibbonTabDef {
        .id = "fem_topology",
        .title = "Topology",
        .workbenchName = "FemWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "topopt_study",
                .title = "Study",
                .commands = {
                    {"FEM_TopOptNewStudy", Large, "New Study"},
                    {"FEM_TopOptRoleInspector", Large, "Inspector"},
                },
            },
            RibbonGroupDef {
                .id = "topopt_roles",
                .title = "Mechanism Roles",
                .commands = {
                    {"FEM_TopOptTagPiezo", Large, "Piezo"},
                    {"FEM_TopOptTagLocked", Large, "Locked"},
                    {"FEM_TopOptTagPreload", Large, "Preload"},
                    {"FEM_TopOptTagDomain", Large, "Multiplier"},
                    {"FEM_TopOptTagStylus", Large, "Stylus"},
                },
            },
            RibbonGroupDef {
                .id = "topopt_synthesize",
                .title = "Synthesize",
                .commands = {
                    {"FEM_TopOptEvaluate", Large, "Evaluate"},
                    {"FEM_TopOptRun", Large, "Optimize"},
                    {"FEM_TopOptExportCad", Large, "Export CAD"},
                },
            },
        },
    });

    // Drawing entry tab shown in 3D workflow contexts; clicking it activates DrawingWorkbench
    // (or TechDrawWorkbench fallback) and expands into Drawing's View Layout & Annotation tabs.
    registerTab(RibbonTabDef {
        .id = "drawing_entry",
        .title = "Drawing",
        .workbenchName = "DrawingWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "drw_entry_sheet",
                .title = "Sheet",
                .commands = {
                    {"Drawing_NewSheet", Large},
                    {"TechDraw_NewPage", Large},
                },
            },
        },
    });

    // Drawing View Layout tab (overridable by Drawing workbench module)
    registerTab(RibbonTabDef {
        .id = "drawing_views",
        .title = "View Layout",
        .workbenchName = "TechDrawWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "drw_sheet",
                .title = "Sheet",
                .commands = {
                    {"TechDraw_NewPage", Large},
                    {"TechDraw_RedrawPage", Large},
                    {"TechDraw_FillTemplateFields", Compact},
                },
            },
            RibbonGroupDef {
                .id = "drw_views",
                .title = "Views",
                .commands = {
                    {"TechDraw_View", Large},
                    {"TechDraw_ProjectionGroup", Large},
                    {"TechDraw_SectionGroup", Large},
                    {"TechDraw_DetailView", Large},
                    {"TechDraw_BrokenView", Compact},
                    {"TechDraw_ActiveView", Compact},
                },
            },
            RibbonGroupDef {
                .id = "drw_export",
                .title = "Export",
                .commands = {
                    {"TechDraw_ExportPagePDF", Large},
                    {"TechDraw_ExportPageDXF", Compact},
                    {"TechDraw_ExportPageSVG", Compact},
                    {"TechDraw_PrintAll", Compact},
                },
            },
        },
    });

    // Drawing Annotation tab
    registerTab(RibbonTabDef {
        .id = "drawing_annotations",
        .title = "Annotation",
        .workbenchName = "TechDrawWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "drw_dims",
                .title = "Dimensions",
                .commands = {
                    {"TechDraw_Dimension", Large},
                    {"TechDraw_Balloon", Large},
                    {"TechDraw_DimensionRepair", Compact},
                },
            },
            RibbonGroupDef {
                .id = "drw_symbols",
                .title = "Notes & Symbols",
                .commands = {
                    {"TechDraw_RichTextAnnotation", Large},
                    {"TechDraw_LeaderLine", Large},
                    {"TechDraw_CenterLineGroup", Compact},
                    {"TechDraw_WeldSymbol", Compact},
                    {"TechDraw_SurfaceFinishSymbols", Compact},
                    {"TechDraw_HoleShaftFit", Compact},
                },
            },
            RibbonGroupDef {
                .id = "drw_tables",
                .title = "Tables & Hatch",
                .commands = {
                    {"TechDraw_SpreadsheetView", Large},
                    {"TechDraw_Hatch", Compact},
                    {"TechDraw_GeometricHatch", Compact},
                    {"TechDraw_ToggleFrame", Compact},
                },
            },
        },
    });

    // Evaluate / Inspect tab (available across contexts)
    registerTab(RibbonTabDef {
        .id = "evaluate_tools",
        .title = "Evaluate",
        .workbenchName = "",
        .groups = {
            RibbonGroupDef {
                .id = "eval_measure",
                .title = "Inspect",
                .commands = {
                    {"Std_Measure", Large, "Measure"},
                    {"Std_MassProperties", Large, "Mass Props"},
                    {"Std_ToggleClipPlane", Large, "Section"},
                    {"Part_DfmAnalyzer", Compact, "DFM Check"},
                    {"Part_RepairReferences", Compact, "Diagnostics"},
                    {"Std_ToggleSelectionFilterBar", Compact, "Sel. Filter"},
                    {"Std_ToggleCenterOfMass", Compact, "Center of Mass"},
                    {"Std_ToggleAppearancesPanel", Compact, "Appearances"},
                    {"Std_DrawStyle", Compact, "Draw Style"},
                },
            },
            RibbonGroupDef {
                .id = "eval_history",
                .title = "History",
                .commands = {
                    {"PartDesign_RollbackStepBack", Compact},
                    {"PartDesign_RollbackStepForward", Compact},
                    {"PartDesign_RollbackToEnd", Compact},
                },
            },
            RibbonGroupDef {
                .id = "eval_visibility",
                .title = "Display",
                .commands = {
                    {"Std_ToggleVisibility", Large, "Hide/Show"},
                    {"Std_AlignToSelection", Large, "Normal To"},
                    {"Std_ViewIsometric", Compact, "Isometric"},
                    {"Std_OrthographicCamera", Compact, "Orthographic"},
                    {"Std_PerspectiveCamera", Compact, "Perspective"},
                },
            },
            RibbonGroupDef {
                .id = "eval_interop",
                .title = "Interop",
                .commands = {
                    {"Interop_ExportStudio", Large, "Export Pack"},
                    {"Interop_ImportDoctor", Compact, "Import Doctor"},
                    {"BlenderBridge_Panel", Compact, "Blender Live"},
                },
            },
        },
    });

    // Register primary adapted CAD contexts with a unified, spatially stable tab order:
    // Part creation (Features, Sketch, Reference) -> Assembly -> FEM -> Drawing -> Evaluate.
    const std::vector<std::string> primaryTabs = primary3DTabIds();

    registerContext(RibbonContextDef {
        .id = "part_context",
        .matchWorkbench = "PartDesignWorkbench",
        .tabIds = primaryTabs,
        .defaultTabId = "part_features",
    });

    registerContext(RibbonContextDef {
        .id = "sketch_context",
        .matchWorkbench = "SketcherWorkbench",
        .tabIds = primaryTabs,
        .defaultTabId = "sketch_tools",
    });

    registerContext(RibbonContextDef {
        .id = "assembly_context",
        .matchWorkbench = "AssemblyWorkbench",
        .tabIds = primaryTabs,
        .defaultTabId = "assembly_tools",
    });

    registerContext(RibbonContextDef {
        .id = "fem_context",
        .matchWorkbench = "FemWorkbench",
        .tabIds = {
            "part_features",
            "sketch_tools",
            "reference_geometry",
            "assembly_tools",
            "fem_analysis",
            "fem_fluids",
            "fem_topology",
            "drawing_entry",
            "evaluate_tools",
        },
        .defaultTabId = "fem_analysis",
    });

    // Contextual Tensile Membrane & Tent Engineering tab (shown when TensileWorkbench is active
    // or when the active document contains a Tensile study; otherwise Tensile stays in "+ More").
    registerTab(RibbonTabDef {
        .id = "tensile_design",
        .title = "Membrane",
        .workbenchName = "TensileWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "tensile_setup",
                .title = "Formfinder & K3-Tent",
                .commands = {
                    {"Tensile_FormfinderStudio", Large, "Formfinder"},
                    {"Tensile_K3TentMacro", Large, "K3-Tent"},
                    {"Tensile_NewTent", Large, "New Tent"},
                    {"Tensile_PresetGallery", Large, "Presets"},
                    {"Tensile_LiveRigDragger", Large, "Live 3D Drag"},
                    {"Tensile_Inspector", Large, "Studio Dock"},
                    {"Tensile_BuildCAD", Large, "3D Frame"},
                    {"Tensile_RiggingBuilder", Large, "Rigging Sim"},
                },
            },
            RibbonGroupDef {
                .id = "tensile_ff",
                .title = "Form-Find",
                .commands = {
                    {"Tensile_FormFind", Large, "Form-Find"},
                    {"Tensile_CurvatureMap", Large, "Curvature"},
                },
            },
            RibbonGroupDef {
                .id = "tensile_analysis",
                .title = "Mesher, Wind & FEA",
                .commands = {
                    {"Tensile_Mesher", Large, "Mesher"},
                    {"Tensile_WindCalculator", Large, "Wind / Snow"},
                    {"Tensile_RunFEA", Large, "NLGEOM FEA"},
                    {"Tensile_WindCFD", Large, "Wind CFD"},
                },
            },
            RibbonGroupDef {
                .id = "tensile_fab",
                .title = "K3 CNC & Norm Report",
                .commands = {
                    {"Tensile_GeneratePatterns", Large, "Patterns"},
                    {"Tensile_ExportCNC", Large, "Export CNC"},
                    {"Tensile_ComplianceReport", Large, "Norm Report"},
                },
            },
        },
    });

    registerTab(RibbonTabDef {
        .id = "stretch_tent_design",
        .title = "Stretch Tent",
        .workbenchName = "StretchTentWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "stretch_design",
                .title = "Design & Fit",
                .commands = {
                    {"Stretch_DesignerDock", Large, "Studio Dock"},
                    {"Stretch_NewPreset", Large, "Build Tent"},
                    {"Stretch_CustomFitPolygon", Large, "Custom Fit"},
                    {"Stretch_ConnectTent", Large, "Connect 2nd"},
                    {"Tensile_PresetGallery", Large, "All Presets"},
                },
            },
            RibbonGroupDef {
                .id = "stretch_rigging",
                .title = "Rigging & Terrain",
                .commands = {
                    {"Tensile_LiveRigDragger", Large, "Live 3D Drag"},
                    {"Tensile_BuildCAD", Large, "Rebuild 3D"},
                    {"Tensile_StretchWorkspace", Large, "Analyzer Win"},
                },
            },
            RibbonGroupDef {
                .id = "stretch_cmt_eng",
                .title = "CMT & Normatives",
                .commands = {
                    {"Stretch_CmtSheet", Large, "CMT Sheet"},
                    {"Tensile_WindCalculator", Large, "Wind / Snow"},
                    {"Tensile_ComplianceReport", Large, "Tent Book"},
                },
            },
            RibbonGroupDef {
                .id = "stretch_sim",
                .title = "Mesher & FEA/CFD",
                .commands = {
                    {"Tensile_Mesher", Large, "Mesher"},
                    {"Tensile_RunFEA", Large, "NLGEOM FEA"},
                    {"Tensile_WindCFD", Large, "Wind CFD"},
                    {"Tensile_CurvatureMap", Large, "Knit / Curv"},
                },
            },
        },
    });

    registerTab(RibbonTabDef {
        .id = "geodesic_dome_design",
        .title = "Geodesic Dome",
        .workbenchName = "GeodesicDomeWorkbench",
        .groups = {
            RibbonGroupDef {
                .id = "geodome_design",
                .title = "Dome Studio & Presets",
                .commands = {
                    {"GeoDome_StudioDock", Large, "Studio Dock"},
                    {"GeoDome_NewPreset", Large, "Build Dome"},
                    {"GeoDome_ToggleCutaway", Large, "Cutaway"},
                },
            },
            RibbonGroupDef {
                .id = "geodome_drawings",
                .title = "Part Drawings & CNC",
                .commands = {
                    {"GeoDome_PartDrawings", Large, "Part Drawings"},
                    {"GeoDome_TechDrawSheet", Large, "TechDraw"},
                    {"GeoDome_ExportPack", Large, "Export DXF/CSV"},
                },
            },
            RibbonGroupDef {
                .id = "geodome_analysis",
                .title = "Wind, FEA & CFD",
                .commands = {
                    {"Tensile_WindCalculator", Large, "Wind / Snow"},
                    {"Tensile_Mesher", Large, "Mesher"},
                    {"Tensile_RunFEA", Large, "NLGEOM FEA"},
                    {"Tensile_WindCFD", Large, "Wind CFD"},
                    {"Tensile_ComplianceReport", Large, "Norm Report"},
                },
            },
        },
    });

    registerContext(RibbonContextDef {
        .id = "geodesic_dome_context",
        .matchWorkbench = "GeodesicDomeWorkbench",
        .tabIds = {
            "geodesic_dome_design",
            "part_features",
            "sketch_tools",
            "reference_geometry",
            "assembly_tools",
            "fem_analysis",
            "drawing_entry",
            "stretch_tent_design",
            "tensile_design",
            "evaluate_tools",
        },
        .defaultTabId = "geodesic_dome_design",
    });

    registerContext(RibbonContextDef {
        .id = "stretch_tent_context",
        .matchWorkbench = "StretchTentWorkbench",
        .tabIds = {
            "stretch_tent_design",
            "part_features",
            "sketch_tools",
            "reference_geometry",
            "assembly_tools",
            "fem_analysis",
            "drawing_entry",
            "tensile_design",
            "geodesic_dome_design",
            "evaluate_tools",
        },
        .defaultTabId = "stretch_tent_design",
    });

    registerContext(RibbonContextDef {
        .id = "tensile_context",
        .matchWorkbench = "TensileWorkbench",
        .tabIds = {
            "tensile_design",
            "part_features",
            "sketch_tools",
            "reference_geometry",
            "assembly_tools",
            "fem_analysis",
            "drawing_entry",
            "stretch_tent_design",
            "geodesic_dome_design",
            "evaluate_tools",
        },
        .defaultTabId = "tensile_design",
    });

    registerContext(RibbonContextDef {
        .id = "techdraw_context",
        .matchWorkbench = "TechDrawWorkbench",
        .tabIds = {
            "part_features",
            "sketch_tools",
            "reference_geometry",
            "assembly_tools",
            "fem_analysis",
            "drawing_views",
            "drawing_annotations",
            "evaluate_tools",
        },
        .defaultTabId = "drawing_views",
    });
}

const RibbonContextDef* CommandRibbonRegistry::findContextForWorkbench(
    const std::string& workbenchName
) const
{
    auto it = std::find_if(
        m_contexts.begin(),
        m_contexts.end(),
        [&workbenchName](const RibbonContextDef& ctx) { return ctx.matchWorkbench == workbenchName; }
    );
    return it != m_contexts.end() ? &(*it) : nullptr;
}

bool CommandRibbonRegistry::hasContext(const std::string& workbenchName) const
{
    return findContextForWorkbench(workbenchName) != nullptr;
}

bool CommandRibbonRegistry::isAdaptedWorkbench(const std::string& workbenchName) const
{
    return workbenchName == "PartDesignWorkbench" || workbenchName == "SketcherWorkbench"
        || workbenchName == "AssemblyWorkbench" || workbenchName == "FemWorkbench"
        || workbenchName == "DrawingWorkbench";
}

std::vector<std::string> CommandRibbonRegistry::primary3DTabIds() const
{
    return {
        "part_features",
        "sketch_tools",
        "reference_geometry",
        "assembly_tools",
        "fem_analysis",
        "drawing_entry",
        "evaluate_tools",
    };
}

const RibbonTabDef* CommandRibbonRegistry::findTab(const std::string& tabId) const
{
    auto it = std::find_if(m_tabs.begin(), m_tabs.end(), [&tabId](const RibbonTabDef& tab) {
        return tab.id == tabId;
    });
    return it != m_tabs.end() ? &(*it) : nullptr;
}

std::vector<RibbonTabDef> CommandRibbonRegistry::resolveTabsForContext(
    const std::string& workbenchName,
    bool inSketchEdit,
    bool isDrawingView
) const
{
    const RibbonContextDef* ctx = nullptr;

    if (isDrawingView) {
        ctx = findContextForWorkbench("DrawingWorkbench");
        if (!ctx) {
            ctx = findContextForWorkbench("TechDrawWorkbench");
        }
    }
    if (!ctx) {
        ctx = findContextForWorkbench(workbenchName);
    }

    std::vector<RibbonTabDef> resolved;
    if (!ctx) {
        if (inSketchEdit) {
            if (const auto* sketchTab = findTab("sketch_tools")) {
                resolved.push_back(*sketchTab);
            }
        }
        return resolved;
    }

    for (const auto& tabId : ctx->tabIds) {
        if (const auto* tab = findTab(tabId)) {
            resolved.push_back(*tab);
        }
    }

    if (inSketchEdit) {
        bool hasSketch = std::any_of(
            resolved.begin(),
            resolved.end(),
            [](const RibbonTabDef& tab) { return tab.id == "sketch_tools"; }
        );
        if (!hasSketch) {
            if (const auto* sketchTab = findTab("sketch_tools")) {
                resolved.insert(resolved.begin(), *sketchTab);
            }
        }
    }

    return resolved;
}

std::string CommandRibbonRegistry::resolveActiveTabId(
    const std::string& workbenchName,
    bool inSketchEdit,
    bool isDrawingView
) const
{
    if (inSketchEdit && findTab("sketch_tools")) {
        return "sketch_tools";
    }

    if (isDrawingView) {
        if (const auto* drawingCtx = findContextForWorkbench("DrawingWorkbench")) {
            return drawingCtx->defaultTabId;
        }
        if (const auto* tdCtx = findContextForWorkbench("TechDrawWorkbench")) {
            return tdCtx->defaultTabId;
        }
    }

    if (const auto* ctx = findContextForWorkbench(workbenchName)) {
        return ctx->defaultTabId;
    }

    return {};
}

}  // namespace Gui
