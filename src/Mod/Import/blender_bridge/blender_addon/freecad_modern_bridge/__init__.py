# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-modern Live Two-Way Bridge — Blender 4.2+ Extension (also compatible with 3.6+)."""

from __future__ import annotations

import json
import math
import os
import socket
import struct
from typing import Any, Dict, List, Optional, Tuple

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from mathutils import Quaternion, Vector


bl_info = {
    "name": "FreeCAD-modern Live Bridge",
    "author": "FreeCAD Contributors",
    "version": (1, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar (N-Panel) > FreeCAD",
    "description": "Live two-way CAD bridge with exact OCCT normals, collection sync, refacet, and SubD-to-NURBS",
    "category": "Import-Export",
}

PROTOCOL_VERSION = 1
_LAST_SYNCED_REV: int = -1
_TIMER_REGISTERED: bool = False


# ---------------------------------------------------------------------------
# Framed TCP JSON + Binary Protocol (zero external dependencies)
# ---------------------------------------------------------------------------
def _send_frame(sock: socket.socket, header: Dict[str, Any], payload: bytes = b"") -> None:
    hdr_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    sock.sendall(struct.pack("<I", len(hdr_bytes)))
    sock.sendall(hdr_bytes)
    sock.sendall(struct.pack("<I", len(payload)))
    if payload:
        sock.sendall(payload)


def _recv_exact(sock: socket.socket, n_bytes: int) -> bytes:
    if n_bytes == 0:
        return b""
    chunks: List[bytes] = []
    remaining = n_bytes
    while remaining > 0:
        chunk = sock.recv(min(remaining, 65536))
        if not chunk:
            raise ConnectionError("Bridge connection closed prematurely.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _recv_frame(sock: socket.socket) -> Tuple[Dict[str, Any], bytes]:
    (hlen,) = struct.unpack("<I", _recv_exact(sock, 4))
    hdr = json.loads(_recv_exact(sock, hlen).decode("utf-8"))
    (plen,) = struct.unpack("<I", _recv_exact(sock, 4))
    payload = _recv_exact(sock, plen)
    return hdr, payload


def _rpc_call(
    command: str,
    params: Optional[Dict[str, Any]] = None,
    payload: bytes = b"",
    host: str = "127.0.0.1",
    port: int = 17420,
    timeout: float = 15.0,
) -> Tuple[Dict[str, Any], bytes]:
    req = {"protocol": PROTOCOL_VERSION, "cmd": command, "params": params or {}}
    with socket.create_connection((host, int(port)), timeout=timeout) as sock:
        sock.settimeout(timeout)
        _send_frame(sock, req, payload)
        return _recv_frame(sock)


# ---------------------------------------------------------------------------
# Blender Scene Sync Helpers (Exact Normals, Collections, Material Preservation)
# ---------------------------------------------------------------------------
def _ensure_collection(path: List[str], root_name: str = "FreeCAD") -> bpy.types.Collection:
    scene_root = bpy.context.scene.collection
    cur = bpy.data.collections.get(root_name)
    if cur is None:
        cur = bpy.data.collections.new(root_name)
        scene_root.children.link(cur)
    elif cur.name not in scene_root.children:
        scene_root.children.link(cur)

    for seg in path:
        if not seg:
            continue
        child = cur.children.get(seg)
        if child is None:
            child = bpy.data.collections.get(seg)
            if child is None:
                child = bpy.data.collections.new(seg)
            cur.children.link(child)
        cur = child
    return cur


def _get_or_create_pbr_material(mat_info: Dict[str, Any]) -> bpy.types.Material:
    name = str(mat_info.get("name") or "FreeCAD_Material")
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat

    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = None
    for node in nt.nodes:
        if node.type == "BSDF_PRINCIPLED":
            bsdf = node
            break
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")

    rgba = mat_info.get("base_color_rgba", [0.78, 0.80, 0.84, 1.0])
    bsdf.inputs["Base Color"].default_value = (
        float(rgba[0]),
        float(rgba[1]),
        float(rgba[2]),
        float(rgba[3]) if len(rgba) > 3 else 1.0,
    )
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = float(mat_info.get("metallic", 0.0))
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = float(mat_info.get("roughness", 0.45))
    if len(rgba) > 3 and float(rgba[3]) < 0.99 and "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = float(rgba[3])

    decal_path = str(mat_info.get("decal_image_path") or "")
    if decal_path and os.path.isfile(decal_path):
        try:
            img = bpy.data.images.load(decal_path, check_existing=True)
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        except Exception:
            pass
    return mat


def _build_mesh_from_descriptor(desc: Dict[str, Any], payload: bytes) -> bpy.types.Mesh:
    bufs = desc["buffers"]
    v_count = int(desc["vertex_count"])
    i_count = int(desc["index_count"])

    p_off, p_len = bufs["positions"]
    n_off, n_len = bufs["normals"]
    u_off, u_len = bufs["uvs"]
    i_off, i_len = bufs["indices"]

    pos_flat = struct.unpack_from(f"<{v_count * 3}f", payload, p_off)
    nrm_flat = struct.unpack_from(f"<{v_count * 3}f", payload, n_off)
    uv_flat = struct.unpack_from(f"<{v_count * 2}f", payload, u_off)
    idx_flat = struct.unpack_from(f"<{i_count}I", payload, i_off)

    verts = [(pos_flat[k], pos_flat[k + 1], pos_flat[k + 2]) for k in range(0, len(pos_flat), 3)]
    tris = [(idx_flat[k], idx_flat[k + 1], idx_flat[k + 2]) for k in range(0, len(idx_flat), 3)]

    mesh = bpy.data.meshes.new(name=f"{desc['label']}_Mesh")
    mesh.from_pydata(verts, [], tris)
    mesh.update()

    # Apply UV map
    if u_len > 0 and len(mesh.loops) > 0:
        uv_layer = mesh.uv_layers.new(name="UVMap")
        uv_data = uv_layer.data
        for li, loop in enumerate(mesh.loops):
            vi = loop.vertex_index
            uv_data[li].uv = (uv_flat[2 * vi], uv_flat[2 * vi + 1])

    # Apply exact OCCT analytical normals (artifact-free fillets in Cycles/EEVEE!)
    if n_len > 0 and len(mesh.polygons) > 0:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        if hasattr(mesh, "use_auto_smooth"):
            mesh.use_auto_smooth = True
        v_normals = [(nrm_flat[k], nrm_flat[k + 1], nrm_flat[k + 2]) for k in range(0, len(nrm_flat), 3)]
        try:
            mesh.normals_split_custom_set_from_vertices(v_normals)
        except Exception:
            loop_nrms = [v_normals[loop.vertex_index] for loop in mesh.loops]
            mesh.normals_split_custom_set(loop_nrms)
        mesh.update()
    return mesh


def _find_object_by_uuid(uuid: str) -> Optional[bpy.types.Object]:
    for obj in bpy.data.objects:
        if obj.get("freecad_uuid") == uuid:
            return obj
    return None


def _apply_scene_objects(objects_desc: List[Dict[str, Any]], payload: bytes) -> int:
    count = 0
    for desc in objects_desc:
        uid = str(desc["uuid"])
        label = str(desc.get("label") or desc.get("name") or "FreeCADPart")
        col_path = list(desc.get("collection_path") or [])
        target_col = _ensure_collection(col_path)

        new_mesh = _build_mesh_from_descriptor(desc, payload)
        existing = _find_object_by_uuid(uid)
        if existing is not None and existing.type == "MESH":
            # Non-destructive update: preserve existing Blender material slots, modifiers, animation, transforms!
            old_mesh = existing.data
            old_mats = list(old_mesh.materials) if old_mesh else []
            for m in old_mats:
                new_mesh.materials.append(m)
            if not old_mats:
                new_mesh.materials.append(_get_or_create_pbr_material(desc.get("material", {})))
            existing.data = new_mesh
            if old_mesh is not None and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
        else:
            new_mesh.materials.append(_get_or_create_pbr_material(desc.get("material", {})))
            obj = bpy.data.objects.new(label, new_mesh)
            obj["freecad_uuid"] = uid
            obj["freecad_name"] = str(desc.get("name", ""))
            target_col.objects.link(obj)
        count += 1
    return count


def _apply_camera(cam_info: Dict[str, Any]) -> None:
    if not cam_info or not cam_info.get("available"):
        return
    cam_obj = bpy.data.objects.get("FreeCAD_Camera")
    if cam_obj is None or cam_obj.type != "CAMERA":
        cam_data = bpy.data.cameras.new("FreeCAD_Camera")
        cam_obj = bpy.data.objects.new("FreeCAD_Camera", cam_data)
        _ensure_collection([]).objects.link(cam_obj)
    cam_data = cam_obj.data
    cam_data.type = "ORTHO" if cam_info.get("projection") == "ORTHO" else "PERSP"
    if cam_data.type == "ORTHO":
        cam_data.ortho_scale = float(cam_info.get("ortho_scale_m", 0.4))
    else:
        fov_rad = math.radians(max(10.0, min(140.0, float(cam_info.get("fov_deg", 45.0)))))
        cam_data.angle = fov_rad

    pos = cam_info.get("position_m", [0.35, -0.35, 0.25])
    rot = cam_info.get("rotation_xyzw", [0.0, 0.0, 0.0, 1.0])
    cam_obj.location = Vector((float(pos[0]), float(pos[1]), float(pos[2])))
    cam_obj.rotation_mode = "QUATERNION"
    # Coin3D quaternion is (x, y, z, w); Blender mathutils.Quaternion is (w, x, y, z)
    cam_obj.rotation_quaternion = Quaternion((float(rot[3]), float(rot[0]), float(rot[1]), float(rot[2])))
    bpy.context.scene.camera = cam_obj


# ---------------------------------------------------------------------------
# Live Auto-Sync Timer (0.3s lightweight poll)
# ---------------------------------------------------------------------------
def _live_sync_timer() -> Optional[float]:
    global _LAST_SYNCED_REV, _TIMER_REGISTERED
    scene = getattr(bpy.context, "scene", None)
    props = getattr(scene, "freecad_bridge", None) if scene else None
    if props is None or not props.live_sync:
        _TIMER_REGISTERED = False
        return None
    try:
        hdr, _ = _rpc_call("get_status", {}, host=props.host, port=props.port, timeout=1.0)
        if hdr.get("ok"):
            rev = int(hdr.get("revision", 0))
            if rev != _LAST_SYNCED_REV:
                sc_hdr, sc_bin = _rpc_call(
                    "get_scene",
                    {"quality": props.quality, "include_camera": props.sync_camera},
                    host=props.host,
                    port=props.port,
                    timeout=10.0,
                )
                if sc_hdr.get("ok"):
                    _apply_scene_objects(sc_hdr.get("objects", []), sc_bin)
                    if props.sync_camera and "camera" in sc_hdr:
                        _apply_camera(sc_hdr["camera"])
                    _LAST_SYNCED_REV = int(sc_hdr.get("revision", rev))
    except Exception:
        pass
    return 0.35


def _on_live_sync_toggled(self, _context):
    global _TIMER_REGISTERED
    if self.live_sync and not _TIMER_REGISTERED:
        _TIMER_REGISTERED = True
        bpy.app.timers.register(_live_sync_timer, first_interval=0.2)


# ---------------------------------------------------------------------------
# Properties, Operators, and Sidebar N-Panel
# ---------------------------------------------------------------------------
class FreeCADBridgeProps(bpy.types.PropertyGroup):
    host: StringProperty(name="Host", default="127.0.0.1")
    port: IntProperty(name="Port", default=17420, min=1024, max=65535)
    quality: EnumProperty(
        name="Quality",
        items=[
            ("draft", "Draft (0.40 mm)", "Fast coarse tessellation"),
            ("standard", "Standard (0.12 mm)", "Balanced CAD shading"),
            ("render", "Render (0.05 mm)", "Smooth hero curves"),
            ("hero", "Hero (0.02 mm)", "Ultra-fine close-up render"),
        ],
        default="standard",
    )
    live_sync: BoolProperty(
        name="Live Auto-Sync (0.3s)",
        default=False,
        update=_on_live_sync_toggled,
    )
    sync_camera: BoolProperty(name="Sync FreeCAD Camera", default=False)
    subd_levels: IntProperty(name="SubD NURBS Levels", default=2, min=1, max=2)


class FREECAD_OT_PullScene(bpy.types.Operator):
    bl_idname = "freecad_bridge.pull_scene"
    bl_label = "Pull / Sync from FreeCAD"
    bl_description = "Pull exact-normal CAD meshes & collections from FreeCAD-modern non-destructively"

    def execute(self, context):
        global _LAST_SYNCED_REV
        p = context.scene.freecad_bridge
        try:
            hdr, payload = _rpc_call(
                "get_scene",
                {"quality": p.quality, "include_camera": p.sync_camera},
                host=p.host,
                port=p.port,
            )
            if not hdr.get("ok"):
                self.report({"ERROR"}, str(hdr.get("error", "Bridge error")))
                return {"CANCELLED"}
            n = _apply_scene_objects(hdr.get("objects", []), payload)
            if p.sync_camera and "camera" in hdr:
                _apply_camera(hdr["camera"])
            _LAST_SYNCED_REV = int(hdr.get("revision", 0))
            self.report({"INFO"}, f"Synced {n} CAD object(s) from FreeCAD (rev {_LAST_SYNCED_REV}).")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"FreeCAD Bridge unreachable: {exc}")
            return {"CANCELLED"}


class FREECAD_OT_RefacetSelected(bpy.types.Operator):
    bl_idname = "freecad_bridge.refacet_selected"
    bl_label = "Refacet Selected"
    bl_description = "Ask FreeCAD-modern to re-tessellate the selected CAD object at chosen quality"

    quality: StringProperty(default="render")

    def execute(self, context):
        p = context.scene.freecad_bridge
        obj = context.active_object
        if obj is None or not obj.get("freecad_uuid"):
            self.report({"WARNING"}, "Select an object synced from FreeCAD first.")
            return {"CANCELLED"}
        try:
            hdr, payload = _rpc_call(
                "refacet_object",
                {"uuid": obj["freecad_uuid"], "quality": self.quality},
                host=p.host,
                port=p.port,
            )
            if not hdr.get("ok"):
                self.report({"ERROR"}, str(hdr.get("error", "Refacet error")))
                return {"CANCELLED"}
            _apply_scene_objects(hdr.get("objects", []), payload)
            self.report({"INFO"}, f"Refaceted '{obj.name}' at {self.quality} quality.")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Refacet failed: {exc}")
            return {"CANCELLED"}


class FREECAD_OT_SyncCamera(bpy.types.Operator):
    bl_idname = "freecad_bridge.sync_camera"
    bl_label = "Sync Viewport Camera"
    bl_description = "Match Blender's active render camera to FreeCAD's 3D viewport"

    def execute(self, context):
        p = context.scene.freecad_bridge
        try:
            hdr, _ = _rpc_call("get_camera", {}, host=p.host, port=p.port)
            if hdr.get("ok") and "camera" in hdr:
                _apply_camera(hdr["camera"])
                self.report({"INFO"}, "Synced camera from FreeCAD.")
                return {"FINISHED"}
            self.report({"WARNING"}, "FreeCAD camera unavailable.")
            return {"CANCELLED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Camera sync failed: {exc}")
            return {"CANCELLED"}


class FREECAD_OT_PushToFreeCAD(bpy.types.Operator):
    bl_idname = "freecad_bridge.push_to_freecad"
    bl_label = "Send Selected to FreeCAD"
    bl_description = "Send active Blender mesh or quad SubD cage back to FreeCAD-modern"

    mode: StringProperty(default="mesh")

    def execute(self, context):
        p = context.scene.freecad_bridge
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"WARNING"}, "Select a Mesh object to send to FreeCAD.")
            return {"CANCELLED"}

        mesh = obj.data
        mat_w = obj.matrix_world
        verts_flat: List[float] = []
        for v in mesh.vertices:
            wp = mat_w @ v.co
            verts_flat.extend([float(wp.x), float(wp.y), float(wp.z)])
        v_bytes = struct.pack(f"<{len(verts_flat)}f", *verts_flat)

        if self.mode == "subd_nurbs":
            face_sizes = [len(poly.vertices) for poly in mesh.polygons]
            flat_idx = [int(vi) for poly in mesh.polygons for vi in poly.vertices]
            i_bytes = struct.pack(f"<{len(flat_idx)}I", *flat_idx)
            params = {
                "name": obj.name,
                "mode": "subd_nurbs",
                "scale_to_mm": 1000.0,
                "subd_levels": int(p.subd_levels),
                "vertex_count": len(mesh.vertices),
                "face_sizes": face_sizes,
            }
        else:
            mesh.calc_loop_triangles()
            flat_idx = [int(vi) for tri in mesh.loop_triangles for vi in tri.vertices]
            i_bytes = struct.pack(f"<{len(flat_idx)}I", *flat_idx)
            params = {
                "name": obj.name,
                "mode": "mesh",
                "scale_to_mm": 1000.0,
                "vertex_count": len(mesh.vertices),
                "triangle_count": len(mesh.loop_triangles),
            }

        try:
            hdr, _ = _rpc_call(
                "push_mesh_to_freecad",
                params,
                payload=v_bytes + i_bytes,
                host=p.host,
                port=p.port,
                timeout=30.0,
            )
            if not hdr.get("ok"):
                self.report({"ERROR"}, str(hdr.get("error", "Push error")))
                return {"CANCELLED"}
            self.report({"INFO"}, f"Sent '{obj.name}' to FreeCAD as '{hdr.get('label')}'!")
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, f"Push to FreeCAD failed: {exc}")
            return {"CANCELLED"}


class FREECAD_PT_BridgePanel(bpy.types.Panel):
    bl_label = "FreeCAD-modern Bridge"
    bl_idname = "FREECAD_PT_bridge_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "FreeCAD"

    def draw(self, context):
        layout = self.layout
        p = context.scene.freecad_bridge

        box = layout.box()
        box.label(text="Connection")
        row = box.row(align=True)
        row.prop(p, "host", text="")
        row.prop(p, "port", text="")
        box.prop(p, "quality")
        box.prop(p, "live_sync")
        box.prop(p, "sync_camera")
        box.operator("freecad_bridge.pull_scene", icon="FILE_REFRESH")
        box.operator("freecad_bridge.sync_camera", icon="CAMERA_DATA")

        rbox = layout.box()
        rbox.label(text="Refacet Selected CAD Part")
        rrow = rbox.row(align=True)
        for q_key, q_lbl in (("draft", "Draft"), ("render", "Render"), ("hero", "Hero")):
            op = rrow.operator("freecad_bridge.refacet_selected", text=q_lbl)
            op.quality = q_key

        pbox = layout.box()
        pbox.label(text="Send Blender -> FreeCAD")
        pbox.prop(p, "subd_levels")
        op_m = pbox.operator("freecad_bridge.push_to_freecad", text="Send Context Mesh", icon="EXPORT")
        op_m.mode = "mesh"
        op_s = pbox.operator("freecad_bridge.push_to_freecad", text="Send SubD -> NURBS", icon="SURFACE_NSURFACE")
        op_s.mode = "subd_nurbs"


_CLASSES = (
    FreeCADBridgeProps,
    FREECAD_OT_PullScene,
    FREECAD_OT_RefacetSelected,
    FREECAD_OT_SyncCamera,
    FREECAD_OT_PushToFreeCAD,
    FREECAD_PT_BridgePanel,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.freecad_bridge = bpy.props.PointerProperty(type=FreeCADBridgeProps)


def unregister():
    global _TIMER_REGISTERED
    _TIMER_REGISTERED = False
    if hasattr(bpy.types.Scene, "freecad_bridge"):
        del bpy.types.Scene.freecad_bridge
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
