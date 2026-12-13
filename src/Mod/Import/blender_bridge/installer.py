# SPDX-License-Identifier: LGPL-2.1-or-later

"""Auto-discovery, 1-click installation, and ZIP packaging for the bundled Blender 4.2+ Extension."""

from __future__ import annotations

import os
import platform
import shutil
import zipfile
from typing import Dict, List, Optional


ADDON_ID = "freecad_modern_bridge"


def get_bundled_addon_dir() -> str:
    """Return absolute path to the bundled `freecad_modern_bridge` Blender extension folder."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_addon", ADDON_ID)


def discover_blender_installations() -> List[Dict[str, str]]:
    """Locate local Blender user extension/addon directories across Linux, macOS, and Windows."""
    sys_name = platform.system()
    roots: List[str] = []
    if sys_name == "Linux":
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        roots.append(os.path.join(xdg, "blender"))
    elif sys_name == "Darwin":
        roots.append(os.path.expanduser("~/Library/Application Support/Blender"))
    elif sys_name == "Windows":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            roots.append(os.path.join(appdata, "Blender Foundation", "Blender"))

    found: List[Dict[str, str]] = []
    seen = set()
    for root in roots:
        if not os.path.isdir(root):
            continue
        for ver in sorted(os.listdir(root), reverse=True):
            ver_dir = os.path.join(root, ver)
            if not os.path.isdir(ver_dir):
                continue
            parts = ver.split(".")
            if len(parts) < 2 or not parts[0].isdigit():
                continue
            major, minor = int(parts[0]), int(parts[1]) if parts[1].isdigit() else 0
            if (major, minor) >= (4, 2):
                target = os.path.join(ver_dir, "extensions", "user_default")
                kind = "extension"
            else:
                target = os.path.join(ver_dir, "scripts", "addons")
                kind = "legacy_addon"
            if target not in seen:
                seen.add(target)
                found.append({"version": ver, "kind": kind, "target_dir": target})

    blender_bin = shutil.which("blender")
    if blender_bin and not found:
        # Offer default Blender 4.2 user_default extension path even before first Blender launch
        default_root = roots[0] if roots else os.path.expanduser("~/.config/blender")
        found.append(
            {
                "version": "4.2 (default)",
                "kind": "extension",
                "target_dir": os.path.join(default_root, "4.2", "extensions", "user_default"),
                "binary": blender_bin,
            }
        )
    return found


def install_blender_addon(target_dir: Optional[str] = None) -> Dict[str, str]:
    """Install the bundled `freecad_modern_bridge` extension into Blender's extensions/addons folder."""
    src_dir = get_bundled_addon_dir()
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"Bundled Blender extension folder missing: {src_dir}")

    if not target_dir:
        installs = discover_blender_installations()
        if not installs:
            raise FileNotFoundError(
                "No local Blender config directory detected. Use 'Export Add-on .zip' and install from disk in Blender."
            )
        target_dir = installs[0]["target_dir"]

    os.makedirs(target_dir, exist_ok=True)
    dest_dir = os.path.join(target_dir, ADDON_ID)
    if os.path.isdir(dest_dir):
        shutil.rmtree(dest_dir)
    shutil.copytree(src_dir, dest_dir)
    return {"installed_path": dest_dir, "target_dir": target_dir, "addon_id": ADDON_ID}


def export_blender_addon_zip(zip_path: str) -> Dict[str, object]:
    """Package `freecad_modern_bridge` as a standalone Blender 4.2+ / 3.6+ installable ZIP archive."""
    src_dir = get_bundled_addon_dir()
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"Bundled Blender extension folder missing: {src_dir}")

    out_dir = os.path.dirname(os.path.abspath(zip_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    archived: List[str] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _dirs, files in os.walk(src_dir):
            for fname in sorted(files):
                if fname.endswith(".pyc") or "__pycache__" in root:
                    continue
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, os.path.dirname(src_dir))
                zf.write(full, rel)
                archived.append(rel)

    return {"zip_path": zip_path, "files": archived, "bytes": os.path.getsize(zip_path)}
