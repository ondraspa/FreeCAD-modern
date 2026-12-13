# SPDX-License-Identifier: LGPL-2.1-or-later

"""Live Two-Way Blender <-> FreeCAD local TCP bridge server with exact CAD normals & live sync."""

from __future__ import annotations

import math
import socketserver
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

import FreeCAD

from interop_modern.normal_tessellator import (
    TessellatedPart,
    collect_exportable_objects,
    tessellate_document_objects,
)

from .protocol import DEFAULT_HOST, DEFAULT_PORT, PROTOCOL_VERSION, recv_frame, send_frame
from .subd_reconstruct import reconstruct_context_mesh_shape, reconstruct_subd_to_nurbs_shape


QUALITY_DEFLECTIONS: Dict[str, float] = {
    "draft": 0.40,
    "standard": 0.12,
    "render": 0.03,
    "hero": 0.008,
}


def _pack_parts_binary(parts: List[TessellatedPart]) -> Tuple[List[Dict[str, Any]], bytes]:
    """Pack tessellated CAD parts into Z-up meters binary buffers + JSON descriptors."""
    descriptors: List[Dict[str, Any]] = []
    chunks: List[bytes] = []
    byte_offset = 0

    for part in parts:
        # Both FreeCAD and Blender are Z-up! Scale mm -> meters (0.001x)
        pos_m = np.ascontiguousarray(part.positions_mm.astype(np.float32) * np.float32(0.001))
        nrm = np.ascontiguousarray(part.normals.astype(np.float32))
        uvs = np.ascontiguousarray(part.uvs.astype(np.float32))
        idx = np.ascontiguousarray(part.indices.astype(np.uint32))

        b_pos = pos_m.tobytes()
        b_nrm = nrm.tobytes()
        b_uvs = uvs.tobytes()
        b_idx = idx.tobytes()

        pos_off = byte_offset
        byte_offset += len(b_pos)
        nrm_off = byte_offset
        byte_offset += len(b_nrm)
        uvs_off = byte_offset
        byte_offset += len(b_uvs)
        idx_off = byte_offset
        byte_offset += len(b_idx)

        chunks.extend([b_pos, b_nrm, b_uvs, b_idx])

        descriptors.append(
            {
                "uuid": part.uuid,
                "name": part.object_name,
                "label": part.label,
                "collection_path": list(part.collection_path),
                "vertex_count": int(len(pos_m)),
                "index_count": int(len(idx)),
                "buffers": {
                    "positions": [pos_off, len(b_pos)],
                    "normals": [nrm_off, len(b_nrm)],
                    "uvs": [uvs_off, len(b_uvs)],
                    "indices": [idx_off, len(b_idx)],
                },
                "material": {
                    "name": part.material.name,
                    "base_color_rgba": list(part.material.base_color_rgba),
                    "metallic": float(part.material.metallic),
                    "roughness": float(part.material.roughness),
                    "decal_image_path": part.material.decal_image_path,
                },
            }
        )

    return descriptors, b"".join(chunks)


def _read_active_camera() -> Dict[str, Any]:
    """Read active FreeCAD 3D viewport camera pose in meters (Z-up) when GUI is available."""
    default_cam = {
        "available": False,
        "projection": "PERSP",
        "position_m": [0.35, -0.35, 0.25],
        "rotation_xyzw": [0.35, 0.15, 0.35, 0.85],
        "fov_deg": 45.0,
        "ortho_scale_m": 0.4,
    }
    if not getattr(FreeCAD, "GuiUp", False):
        return default_cam
    try:
        import FreeCADGui

        doc_gui = FreeCADGui.ActiveDocument
        if doc_gui is None or doc_gui.ActiveView is None:
            return default_cam
        view = doc_gui.ActiveView
        cam = view.getCameraNode()
        if cam is None:
            return default_cam
        pos = cam.position.getValue().getValue()
        rot = cam.orientation.getValue().getValue()  # (qx, qy, qz, qw)
        proj = "ORTHO" if "Orthographic" in str(cam.getTypeId().getName()) else "PERSP"
        fov_deg = 45.0
        ortho_scale_m = 0.4
        if hasattr(cam, "heightAngle"):
            fov_deg = math.degrees(float(cam.heightAngle.getValue()))
        if hasattr(cam, "height"):
            ortho_scale_m = float(cam.height.getValue()) * 0.001
        return {
            "available": True,
            "projection": proj,
            "position_m": [float(pos[0]) * 0.001, float(pos[1]) * 0.001, float(pos[2]) * 0.001],
            "rotation_xyzw": [float(rot[0]), float(rot[1]), float(rot[2]), float(rot[3])],
            "fov_deg": round(fov_deg, 2),
            "ortho_scale_m": round(ortho_scale_m, 4),
        }
    except Exception:
        return default_cam


class _BridgeDocumentObserver:
    """Watches FreeCAD document recomputes to bump the bridge revision for live Blender sync."""

    def __init__(self, server: "BlenderBridgeServer"):
        self._server = server

    def slotRecomputedDocument(self, _doc):
        if self._server.live_sync:
            self._server.bump_revision()

    def slotCreatedObject(self, _obj):
        if self._server.live_sync:
            self._server.bump_revision()

    def slotDeletedObject(self, _obj):
        if self._server.live_sync:
            self._server.bump_revision()

    def slotChangedObject(self, _obj, prop):
        if self._server.live_sync and prop in ("Shape", "Placement", "Label", "ModernMaterialName", "DecalImagePath"):
            self._server.bump_revision()


class _ThreadedTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class BlenderBridgeServer:
    """Localhost TCP framed JSON+binary server connecting FreeCAD-modern and Blender."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.host = host
        self.requested_port = int(port)
        self.bound_port: int = int(port)
        self.live_sync: bool = True
        self.default_deflection: float = QUALITY_DEFLECTIONS["standard"]
        self._revision: int = 1
        self._last_sync_ts: float = 0.0
        self._pull_count: int = 0
        self._push_count: int = 0
        self._lock = threading.RLock()
        self._tcp_server: Optional[_ThreadedTCPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._observer: Optional[_BridgeDocumentObserver] = None
        self._on_activity: Optional[Callable[[str], None]] = None

    @property
    def is_running(self) -> bool:
        return self._tcp_server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    def bump_revision(self) -> int:
        with self._lock:
            self._revision += 1
            return self._revision

    def set_activity_callback(self, cb: Optional[Callable[[str], None]]) -> None:
        self._on_activity = cb

    def _notify(self, msg: str) -> None:
        cb = self._on_activity
        if cb is not None:
            try:
                cb(msg)
            except Exception:
                pass

    def _run_on_main_thread(self, fn: Callable[[], Any]) -> Any:
        """Execute a FreeCAD document operation safely on the Qt main thread when GUI is up."""
        if not getattr(FreeCAD, "GuiUp", False):
            with self._lock:
                return fn()

        try:
            from PySide import QtCore

            app = QtCore.QCoreApplication.instance()
            if app is None or QtCore.QThread.currentThread() == app.thread():
                with self._lock:
                    return fn()

            done = threading.Event()
            box: Dict[str, Any] = {}

            def _invoke():
                try:
                    with self._lock:
                        box["result"] = fn()
                except Exception as exc:
                    box["error"] = exc
                finally:
                    done.set()

            QtCore.QTimer.singleShot(0, app, _invoke)
            if not done.wait(timeout=20.0):
                raise TimeoutError("Timed out waiting for FreeCAD main thread.")
            if "error" in box:
                raise box["error"]
            return box.get("result")
        except Exception:
            with self._lock:
                return fn()

    def start(self) -> Tuple[str, int]:
        """Start the TCP bridge server on `(host, requested_port)` and return `(host, bound_port)`."""
        if self.is_running:
            return self.host, self.bound_port

        bridge_ref = self

        class _RequestHandler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    self.request.settimeout(30.0)
                    req, payload = recv_frame(self.request)
                    resp_hdr, resp_payload = bridge_ref._dispatch(req, payload)
                    send_frame(self.request, resp_hdr, resp_payload)
                except Exception as exc:
                    try:
                        send_frame(self.request, {"ok": False, "error": str(exc)}, b"")
                    except Exception:
                        pass

        self._tcp_server = _ThreadedTCPServer((self.host, self.requested_port), _RequestHandler)
        self.bound_port = int(self._tcp_server.server_address[1])
        self._thread = threading.Thread(
            target=self._tcp_server.serve_forever,
            kwargs={"poll_interval": 0.15},
            name=f"FreeCADBlenderBridge-{self.bound_port}",
            daemon=True,
        )
        self._thread.start()

        try:
            self._observer = _BridgeDocumentObserver(self)
            FreeCAD.addDocumentObserver(self._observer)
        except Exception:
            self._observer = None

        self._notify(f"Listening on {self.host}:{self.bound_port}")
        return self.host, self.bound_port

    def stop(self) -> None:
        """Stop the TCP bridge server and detach document observer."""
        if self._observer is not None:
            try:
                FreeCAD.removeDocumentObserver(self._observer)
            except Exception:
                pass
            self._observer = None

        srv = self._tcp_server
        self._tcp_server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._notify("Stopped")

    def stats(self) -> Dict[str, Any]:
        return {
            "running": self.is_running,
            "host": self.host,
            "port": self.bound_port,
            "revision": self.revision,
            "live_sync": self.live_sync,
            "pull_count": self._pull_count,
            "push_count": self._push_count,
            "last_sync_ts": self._last_sync_ts,
        }

    def _dispatch(self, req: Dict[str, Any], payload: bytes) -> Tuple[Dict[str, Any], bytes]:
        cmd = str(req.get("cmd", "")).strip()
        params = req.get("params", {}) or {}

        if cmd == "ping":
            doc = FreeCAD.ActiveDocument
            objs = collect_exportable_objects(doc) if doc else []
            return (
                {
                    "ok": True,
                    "protocol": PROTOCOL_VERSION,
                    "freecad_version": ".".join(str(x) for x in FreeCAD.Version()[:3]),
                    "document": doc.Name if doc else "",
                    "revision": self.revision,
                    "object_count": len(objs),
                    "live_sync": self.live_sync,
                },
                b"",
            )

        if cmd == "get_status":
            doc = FreeCAD.ActiveDocument
            return (
                {
                    "ok": True,
                    "revision": self.revision,
                    "document": doc.Name if doc else "",
                    "live_sync": self.live_sync,
                },
                b"",
            )

        if cmd == "get_camera":
            cam = self._run_on_main_thread(_read_active_camera)
            return {"ok": True, "camera": cam}, b""

        if cmd == "get_scene":
            return self._handle_get_scene(params)

        if cmd == "refacet_object":
            return self._handle_refacet_object(params)

        if cmd == "push_mesh_to_freecad":
            return self._handle_push_mesh(params, payload)

        return {"ok": False, "error": f"Unknown command: {cmd}"}, b""

    def _resolve_deflection(self, params: Dict[str, Any]) -> float:
        if "linear_deflection" in params and params["linear_deflection"] is not None:
            return max(0.005, float(params["linear_deflection"]))
        quality = str(params.get("quality", "")).lower()
        if quality in QUALITY_DEFLECTIONS:
            return QUALITY_DEFLECTIONS[quality]
        return self.default_deflection

    def _handle_get_scene(self, params: Dict[str, Any]) -> Tuple[Dict[str, Any], bytes]:
        deflection = self._resolve_deflection(params)
        include_cam = bool(params.get("include_camera", True))
        filter_uuids = set(params.get("object_uuids") or [])

        def _work():
            doc = FreeCAD.ActiveDocument
            if doc is None:
                return "", [], _read_active_camera() if include_cam else None
            objs = collect_exportable_objects(doc)
            parts = tessellate_document_objects(objs, linear_deflection=deflection)
            if filter_uuids:
                parts = [p for p in parts if p.uuid in filter_uuids]
            cam = _read_active_camera() if include_cam else None
            return doc.Name, parts, cam

        doc_name, parts, cam = self._run_on_main_thread(_work)
        descriptors, bin_data = _pack_parts_binary(parts)
        self._pull_count += 1
        self._last_sync_ts = time.time()
        self._notify(f"Synced {len(descriptors)} part(s) to Blender (deflection={deflection:.2f} mm)")

        hdr: Dict[str, Any] = {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "document": doc_name,
            "revision": self.revision,
            "deflection_mm": deflection,
            "objects": descriptors,
        }
        if cam is not None:
            hdr["camera"] = cam
        return hdr, bin_data

    def _handle_refacet_object(self, params: Dict[str, Any]) -> Tuple[Dict[str, Any], bytes]:
        target_uuid = str(params.get("uuid", "")).strip()
        if not target_uuid:
            return {"ok": False, "error": "Missing object 'uuid' parameter."}, b""
        deflection = self._resolve_deflection(params)

        def _work():
            doc = FreeCAD.ActiveDocument
            if doc is None:
                raise ValueError("No active FreeCAD document.")
            objs = collect_exportable_objects(doc)
            doc_uid = str(getattr(doc, "Uid", "doc"))
            matched = None
            for obj in objs:
                if f"{doc_uid}:{obj.Name}" == target_uuid or obj.Name == target_uuid:
                    matched = obj
                    break
            if matched is None:
                raise KeyError(f"Object UUID not found in active document: {target_uuid}")
            parts = tessellate_document_objects([matched], linear_deflection=deflection)
            return parts

        parts = self._run_on_main_thread(_work)
        descriptors, bin_data = _pack_parts_binary(parts)
        self._pull_count += 1
        self._last_sync_ts = time.time()
        self._notify(f"Refaceted {target_uuid} at {deflection:.3f} mm")
        return {
            "ok": True,
            "revision": self.revision,
            "deflection_mm": deflection,
            "objects": descriptors,
        }, bin_data

    def _handle_push_mesh(self, params: Dict[str, Any], payload: bytes) -> Tuple[Dict[str, Any], bytes]:
        name = str(params.get("name", "BlenderImport") or "BlenderImport")
        mode = str(params.get("mode", "mesh")).lower()
        scale_to_mm = float(params.get("scale_to_mm", 1000.0))
        subd_levels = int(params.get("subd_levels", 2))
        v_count = int(params.get("vertex_count", 0))
        face_sizes = params.get("face_sizes")
        t_count = int(params.get("triangle_count", 0))

        if v_count <= 0:
            return {"ok": False, "error": "Empty vertex buffer."}, b""

        v_bytes = v_count * 3 * 4
        if len(payload) < v_bytes:
            return {"ok": False, "error": "Truncated vertex payload."}, b""

        verts = np.frombuffer(payload[:v_bytes], dtype=np.float32).reshape((v_count, 3))
        idx_arr = np.frombuffer(payload[v_bytes:], dtype=np.uint32)

        def _work():
            doc = FreeCAD.ActiveDocument
            if doc is None:
                doc = FreeCAD.newDocument("BlenderPull")

            safe_name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name)[:48] or "BlenderImport"
            if not safe_name[0].isalpha():
                safe_name = "B_" + safe_name

            if mode == "subd_nurbs":
                if face_sizes:
                    faces: List[List[int]] = []
                    cursor = 0
                    for sz in face_sizes:
                        s = int(sz)
                        faces.append([int(x) for x in idx_arr[cursor : cursor + s]])
                        cursor += s
                else:
                    if len(idx_arr) % 4 == 0 and len(idx_arr) > 0:
                        faces = idx_arr.reshape((-1, 4)).tolist()
                    else:
                        faces = idx_arr.reshape((-1, 3)).tolist()
                shape, meta = reconstruct_subd_to_nurbs_shape(
                    verts, faces, subd_levels=subd_levels, scale_to_mm=scale_to_mm
                )
            else:
                if t_count > 0:
                    tris = idx_arr[: t_count * 3].reshape((t_count, 3))
                else:
                    tris = idx_arr.reshape((-1, 3))
                shape, meta = reconstruct_context_mesh_shape(verts, tris, scale_to_mm=scale_to_mm)

            # Update existing pulled object if same Blender label exists, else create new
            obj = doc.addObject("Part::Feature", safe_name)
            obj.Label = f"{name} ({'NURBS' if mode == 'subd_nurbs' else 'Context Mesh'})"
            obj.Shape = shape
            doc.recompute()
            return obj.Name, obj.Label, meta

        obj_name, obj_label, meta = self._run_on_main_thread(_work)
        self._push_count += 1
        self._last_sync_ts = time.time()
        self._notify(f"Pulled '{obj_label}' from Blender ({mode})")
        return {
            "ok": True,
            "object_name": obj_name,
            "label": obj_label,
            "mode": mode,
            "meta": meta,
        }, b""


_SINGLETON_SERVER: Optional[BlenderBridgeServer] = None


def get_bridge_server() -> BlenderBridgeServer:
    global _SINGLETON_SERVER
    if _SINGLETON_SERVER is None:
        _SINGLETON_SERVER = BlenderBridgeServer()
    return _SINGLETON_SERVER


def start_bridge_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> Tuple[str, int]:
    srv = get_bridge_server()
    if srv.is_running and (srv.host != host or srv.requested_port != port):
        srv.stop()
    srv.host = host
    srv.requested_port = int(port)
    return srv.start()


def stop_bridge_server() -> None:
    if _SINGLETON_SERVER is not None:
        _SINGLETON_SERVER.stop()
