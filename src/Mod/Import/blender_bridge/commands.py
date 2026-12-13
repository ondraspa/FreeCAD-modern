# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD GUI command registration for the Live Two-Way Blender Bridge."""

from __future__ import annotations

import os

import FreeCADGui


def _icon_path(filename: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", filename)


class CmdBlenderBridgePanel:
    """Open the Live Two-Way Blender Bridge server & extension installer dialog."""

    def GetResources(self):
        return {
            "Pixmap": _icon_path("BlenderBridge_Live.svg"),
            "MenuText": "Live Blender Bridge...",
            "ToolTip": "Stream exact-normal CAD solids to Blender in real time or pull Blender meshes & SubD cages back to FreeCAD",
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .ui_blender import BlenderBridgeDialog

        dlg = BlenderBridgeDialog(FreeCADGui.getMainWindow())
        dlg.exec()


def register_blender_bridge_commands() -> None:
    """Register the BlenderBridge_Panel GUI command idempotently."""
    try:
        FreeCADGui.addCommand("BlenderBridge_Panel", CmdBlenderBridgePanel())
    except Exception:
        pass
