# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCADGui command registrations for all Phase 16 Core CAD Accelerators."""

from __future__ import annotations

import os

import FreeCAD
import FreeCADGui


def _icon(name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", name)


class _ModernCadDialogCommand:
    def __init__(self, icon_file: str, menu_text: str, tooltip: str, launcher, needs_doc: bool = False):
        self._icon = icon_file
        self._menu = menu_text
        self._tip = tooltip
        self._launcher = launcher
        self._needs_doc = needs_doc

    def GetResources(self):
        return {
            "Pixmap": _icon(self._icon),
            "MenuText": self._menu,
            "ToolTip": self._tip,
        }

    def IsActive(self):
        return (FreeCAD.ActiveDocument is not None) if self._needs_doc else True

    def Activated(self):
        dlg = self._launcher()
        dlg.exec()


def register_modern_cad_commands() -> None:
    """Register all Phase 16 & Phase 23 CAD accelerator and DFM commands idempotently."""
    from .ui_dialogs import (
        BoltedConnectionDialog,
        DfmAnalyzerDialog,
        DirectEditDialog,
        MeshToCadDialog,
        PowerTransmissionDialog,
        SheetMetalDialog,
        Sketch3DTubeDialog,
        SmartFeatureDialog,
        SurfaceDecalDialog,
        ThreadsFastenersDialog,
        WeldmentFrameDialog,
    )

    specs = [
        ("PartDesign_SmartExtrude", "Modern_SmartExtrude.svg", "Smart Extrude", "Unified Extrude auto-creating Body and inferring Join, Cut, or New Body", lambda: SmartFeatureDialog("extrude"), False),
        ("PartDesign_SmartRevolve", "Modern_SmartRevolve.svg", "Smart Revolve", "Unified Revolve auto-creating Body and inferring Revolution or Groove", lambda: SmartFeatureDialog("revolve"), False),
        ("Part_DirectDeleteFace", "Modern_DeleteFace.svg", "Delete Face & Heal", "Remove holes, bosses, or fillets on imported STEP solids and heal analytical surfaces", lambda: DirectEditDialog("delete"), False),
        ("Part_DirectOffsetFace", "Modern_OffsetFace.svg", "Offset Face", "Directly push/pull planar faces or resize cylindrical holes on neutral solids", lambda: DirectEditDialog("offset"), False),
        ("Part_DirectSplitBody", "Modern_SplitBody.svg", "Split Body", "Slice a solid body into two independent solids across a plane", lambda: DirectEditDialog("split"), False),
        ("Part_Sketch3D", "Modern_Sketch3D.svg", "3D Sketch", "Create parametric 3D polyline, bent-arc, or B-Spline paths in 3D space", lambda: Sketch3DTubeDialog(0), False),
        ("Part_TubeFrameSweep", "Modern_TubeSweep.svg", "Tube Sweep", "Sweep round, square, or rectangular hollow structural tubes along a 3D path", lambda: Sketch3DTubeDialog(1), False),
        ("PartDesign_SheetMetalTools", "Modern_SheetMetal.svg", "Sheet Metal", "Base flange, bent edge flanges, K-factor presets, and 1-click flat-pattern DXF", lambda: SheetMetalDialog(), False),
        ("Part_WeldmentFrame", "Modern_WeldmentFrame.svg", "Weldments", "Build structural steel & T-slot aluminum frames with 45° miters, corner gussets, baseplates & stock-bar Saw Cut-List", lambda: WeldmentFrameDialog(), False),
        ("PartDesign_BoltedConnection", "Modern_BoltedConnection.svg", "Bolted Joint", "Generate multi-part clearance/counterbore/blind-tap Hole Series, auto-sized ISO bolt/washer/nut stacks, and VDI 2230 torque & slip safety checks", lambda: BoltedConnectionDialog(), False),
        ("PartDesign_PowerTransmission", "Modern_PowerTransmission.svg", "Gears / Belt", "Design involute spur, helical & planetary gears, GT2/HTD timing pulleys & 3D belts with DIN 6885 keyways and ISO 6336 stress checks", lambda: PowerTransmissionDialog(), False),
        ("PartDesign_ThreadTool", "Modern_ThreadTool.svg", "Threads", "Apply lightweight cosmetic threads (for Drawing callouts) or physical 3D-print helical threads", lambda: ThreadsFastenersDialog(1), False),
        ("PartDesign_FastenerLibrary", "Modern_Fasteners.svg", "Fasteners", "Insert built-in ISO/DIN/ANSI screws, bolts, nuts, washers, dowel pins & bearings", lambda: ThreadsFastenersDialog(0), False),
        ("Part_MeshToCadWizard", "Modern_MeshToCad.svg", "Mesh to CAD", "Convert STL/OBJ/3MF meshes into unified OCCT BREP solids & cross-section sketches", lambda: MeshToCadDialog(), False),
        ("Part_SurfaceDecal", "Modern_SurfaceDecal.svg", "Surface Decal", "Project PNG/SVG logos & labels onto planar or cylindrical faces (persisted to GLB/Blender)", lambda: SurfaceDecalDialog(), False),
        ("Part_DfmAnalyzer", "Modern_DfmAnalyzer.svg", "DFM Check", "Analyze Draft Angle, Undercuts, Ray-Cast Wall Thickness & 3D-Print Overhangs with live 3D overlays", lambda: DfmAnalyzerDialog(), False),
    ]

    for cmd_id, icon_file, title, tip, launcher, needs_doc in specs:
        try:
            FreeCADGui.addCommand(cmd_id, _ModernCadDialogCommand(icon_file, title, tip, launcher, needs_doc))
        except Exception:
            pass
