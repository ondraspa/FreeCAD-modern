# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI commands for the Universal Import/Export Hub (Phase 17)."""

from __future__ import annotations

import os

import FreeCADGui

from .ui_interop import show_import_doctor, show_interop_studio


_ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")


def _icon(name: str) -> str:
    path = os.path.join(_ICON_DIR, f"{name}.svg")
    return path if os.path.isfile(path) else "Std_Export"


class _CmdInteropStudio:
    def GetResources(self):
        return {
            "Pixmap": _icon("Interop_ExportPack"),
            "MenuText": "Export Studio",
            "ToolTip": "Universal Export & Interop Studio: Multi-Color 3MF, Send to Slicer, PBR GLB/USDZ, 1:1 DXF/SVG & Release Packs",
        }

    def Activated(self):
        show_interop_studio()

    def IsActive(self):
        return True


class _CmdSmartImportDoctor:
    def GetResources(self):
        return {
            "Pixmap": _icon("Interop_ImportDoctor"),
            "MenuText": "Import Doctor",
            "ToolTip": "Smart Import Doctor: diagnose units, Y-up/Z-up axis mismatch, STEP shell healing, 3MF & DWG",
        }

    def Activated(self):
        show_import_doctor()

    def IsActive(self):
        return True


def register_interop_commands() -> None:
    """Register Universal Interop Hub commands idempotently."""
    for name, cmd in (
        ("Interop_ExportStudio", _CmdInteropStudio()),
        ("Interop_ImportDoctor", _CmdSmartImportDoctor()),
    ):
        if name not in FreeCADGui.listCommands():
            FreeCADGui.addCommand(name, cmd)
