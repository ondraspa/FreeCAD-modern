# SPDX-License-Identifier: LGPL-2.1-or-later

"""Framed binary+JSON TCP protocol for the Live Two-Way Blender <-> FreeCAD Bridge."""

from __future__ import annotations

import json
import socket
import struct
from typing import Any, Dict, Tuple


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 17420
PROTOCOL_VERSION = 1


def send_frame(sock: socket.socket, header: Dict[str, Any], payload: bytes = b"") -> None:
    """Send a framed message: [u32 json_len][json_utf8][u32 payload_len][payload_bytes]."""
    hdr_bytes = json.dumps(header, separators=(",", ":")).encode("utf-8")
    sock.sendall(struct.pack("<I", len(hdr_bytes)))
    sock.sendall(hdr_bytes)
    sock.sendall(struct.pack("<I", len(payload)))
    if payload:
        sock.sendall(payload)


def _recv_exact(sock: socket.socket, n_bytes: int) -> bytes:
    if n_bytes == 0:
        return b""
    chunks = []
    remaining = n_bytes
    while remaining > 0:
        chunk = sock.recv(min(remaining, 65536))
        if not chunk:
            raise ConnectionError("Socket closed prematurely while reading framed message.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def recv_frame(sock: socket.socket) -> Tuple[Dict[str, Any], bytes]:
    """Receive one framed message and return (header_dict, payload_bytes)."""
    raw_hlen = _recv_exact(sock, 4)
    (hlen,) = struct.unpack("<I", raw_hlen)
    if hlen > 64 * 1024 * 1024:
        raise ValueError(f"Frame header too large: {hlen}")
    hdr = json.loads(_recv_exact(sock, hlen).decode("utf-8"))

    raw_plen = _recv_exact(sock, 4)
    (plen,) = struct.unpack("<I", raw_plen)
    if plen > 512 * 1024 * 1024:
        raise ValueError(f"Frame payload too large: {plen}")
    payload = _recv_exact(sock, plen)
    return hdr, payload


def rpc_call(
    command: str,
    params: Dict[str, Any] | None = None,
    payload: bytes = b"",
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout: float = 15.0,
) -> Tuple[Dict[str, Any], bytes]:
    """Client helper: open TCP connection, send framed command, return (response_header, payload)."""
    req = {"protocol": PROTOCOL_VERSION, "cmd": command, "params": params or {}}
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        send_frame(sock, req, payload)
        return recv_frame(sock)
