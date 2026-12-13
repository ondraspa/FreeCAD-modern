# SPDX-License-Identifier: LGPL-2.1-or-later

"""Live Two-Way Blender <-> FreeCAD Bridge package."""

from .bridge_server import (
    BlenderBridgeServer,
    QUALITY_DEFLECTIONS,
    get_bridge_server,
    start_bridge_server,
    stop_bridge_server,
)
from .installer import (
    discover_blender_installations,
    export_blender_addon_zip,
    install_blender_addon,
)
from .protocol import DEFAULT_HOST, DEFAULT_PORT, PROTOCOL_VERSION, rpc_call
from .subd_reconstruct import (
    reconstruct_context_mesh_shape,
    reconstruct_subd_to_nurbs_shape,
)

__all__ = [
    "BlenderBridgeServer",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "PROTOCOL_VERSION",
    "QUALITY_DEFLECTIONS",
    "discover_blender_installations",
    "export_blender_addon_zip",
    "get_bridge_server",
    "install_blender_addon",
    "reconstruct_context_mesh_shape",
    "reconstruct_subd_to_nurbs_shape",
    "rpc_call",
    "start_bridge_server",
    "stop_bridge_server",
]
