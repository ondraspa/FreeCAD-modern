# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI commands for the Modern FEM workflow."""

from __future__ import annotations

import FreeCAD
import FreeCADGui
from PySide import QtWidgets

from .auto_contacts import create_fem_constraints_for_pairs, detect_touching_face_pairs
from .auto_mesh import generate_auto_mesh
from .study_manager import (
    find_candidate_solids,
    get_active_analysis,
    run_modern_fem_study,
)
from .ui_panels import (
    NewStudyWizardDialog,
    SolverHealthDialog,
    show_results_hud,
    show_study_inspector,
)


class _CmdModernNewStudy:
    def GetResources(self):
        return {
            "Pixmap": "FEM_Analysis",
            "MenuText": "New Study Wizard",
            "ToolTip": "Create a Modern Structural, Modal, Buckling, or Thermal Study",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        dlg = NewStudyWizardDialog()
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            analysis = dlg.create_study_in_active_doc()
            if analysis is not None:
                show_study_inspector()


class _CmdModernStudyInspector:
    def GetResources(self):
        return {
            "Pixmap": "FEM_SolverControl",
            "MenuText": "Study Inspector",
            "ToolTip": "Toggle the Traffic-Light Simulation Study Inspector",
        }

    def IsActive(self):
        return True

    def Activated(self):
        show_study_inspector()


class _CmdModernAutoContacts:
    def GetResources(self):
        return {
            "Pixmap": "FEM_ConstraintTie",
            "MenuText": "Auto-Contacts",
            "ToolTip": "Automatically detect touching faces between assembly parts and create Tie/Contact pairs",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        analysis = get_active_analysis(doc)
        if analysis is None:
            show_study_inspector()
            return
        solids = find_candidate_solids(doc)
        pairs = detect_touching_face_pairs(solids, tolerance_mm=0.08, default_type="bonded")
        if pairs:
            create_fem_constraints_for_pairs(doc, analysis, pairs)
            doc.recompute()
            FreeCAD.Console.PrintMessage(
                f"Modern FEM: Created {len(pairs)} bonded assembly contact pair(s).\n"
            )
        else:
            FreeCAD.Console.PrintMessage(
                "Modern FEM: No contacting face pairs detected across distinct solids.\n"
            )
        show_study_inspector()


class _CmdModernAutoMesh:
    def GetResources(self):
        return {
            "Pixmap": "FEM_MeshGmshFromShape",
            "MenuText": "Auto-Mesh",
            "ToolTip": "Generate an automatically sized Gmsh solid mesh",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        analysis = get_active_analysis(doc)
        if analysis is None:
            show_study_inspector()
            return
        mesh_src = getattr(analysis, "ModernMeshSource", None)
        if mesh_src is None:
            solids = find_candidate_solids(doc)
            if not solids:
                return
            mesh_src = solids[0]
        q = int(getattr(analysis, "ModernMeshQuality", 3))
        metrics = generate_auto_mesh(doc, analysis, mesh_src, quality_level=q)
        FreeCAD.Console.PrintMessage(
            f"Modern FEM: Auto-mesh generated ({metrics.node_count} nodes, {metrics.volume_count} elements).\n"
        )
        show_study_inspector()


class _CmdModernQuickSolve:
    def GetResources(self):
        return {
            "Pixmap": "FEM_SolverRun",
            "MenuText": "Run Study",
            "ToolTip": "Auto-mesh if needed, solve with CalculiX, and show the Results HUD",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        doc = FreeCAD.ActiveDocument
        analysis = get_active_analysis(doc)
        if analysis is None:
            show_study_inspector()
            return
        summary = run_modern_fem_study(doc, analysis)
        dock = show_study_inspector()
        dock._last_summary = summary
        if summary.converged:
            show_results_hud(summary)
        else:
            QtWidgets.QMessageBox.warning(
                FreeCADGui.getMainWindow(), "Simulation Diagnostics", summary.diagnostics
            )


class _CmdModernResultsHud:
    def GetResources(self):
        return {
            "Pixmap": "FEM_ResultShow",
            "MenuText": "Results HUD",
            "ToolTip": "Show the in-viewport Stress, Safety Factor & Deformation HUD",
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        show_results_hud()


class _CmdModernSolverHealth:
    def GetResources(self):
        return {
            "Pixmap": "preferences-fem",
            "MenuText": "Solvers",
            "ToolTip": "Inspect and auto-configure CalculiX, Gmsh, OpenFOAM & ElmerFEM",
        }

    def IsActive(self):
        return True

    def Activated(self):
        dlg = SolverHealthDialog()
        dlg.exec()


def register_commands():
    """Register all Modern FEM commands with FreeCADGui."""
    commands = {
        "FEM_ModernNewStudy": _CmdModernNewStudy(),
        "FEM_ModernStudyInspector": _CmdModernStudyInspector(),
        "FEM_ModernAutoContacts": _CmdModernAutoContacts(),
        "FEM_ModernAutoMesh": _CmdModernAutoMesh(),
        "FEM_ModernQuickSolve": _CmdModernQuickSolve(),
        "FEM_ModernResultsHud": _CmdModernResultsHud(),
        "FEM_ModernSolverHealth": _CmdModernSolverHealth(),
    }
    for name, cmd in commands.items():
        if name not in FreeCADGui.listCommands():
            FreeCADGui.addCommand(name, cmd)


register_commands()
