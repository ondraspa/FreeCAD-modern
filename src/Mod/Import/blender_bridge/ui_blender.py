# SPDX-License-Identifier: LGPL-2.1-or-later

"""Qt GUI control dialog for the Live Two-Way Blender <-> FreeCAD Bridge."""

from __future__ import annotations

import os
from typing import Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

from .bridge_server import (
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
from .protocol import DEFAULT_HOST, DEFAULT_PORT


class BlenderBridgeDialog(QtWidgets.QDialog):
    """Manage the local TCP Live Blender Bridge server and 1-click Blender 4.2+ Extension installation."""

    def __init__(self, parent=None):
        super().__init__(parent or FreeCADGui.getMainWindow())
        self.setObjectName("BlenderBridgeDialog")
        self.setWindowTitle("Live Blender Bridge")
        self.setMinimumWidth(520)
        self._build_ui()
        self._refresh_status()

        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(800)
        self._poll_timer.timeout.connect(self._refresh_status)
        self._poll_timer.start()

    def closeEvent(self, event):
        self._poll_timer.stop()
        super().closeEvent(event)

    def _build_ui(self):
        self.setStyleSheet(
            """
            #BlenderBridgeDialog QGroupBox {
                margin-top: 16px;
                padding: 8px;
            }
            #BlenderBridgeDialog QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 6px;
                top: 0px;
                padding: 0 3px;
            }
            """
        )
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        hdr = QtWidgets.QLabel(
            "<b>Live Two-Way Blender &harr; FreeCAD Bridge</b><br>"
            "<span style='color:#94a3b8'>Stream exact OCCT analytical normals, PBR materials, and collections "
            "to Blender non-destructively — or pull Blender context meshes &amp; SubD cages back as OCCT NURBS.</span>"
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        # 1. Server controls
        srv_box = QtWidgets.QGroupBox("Local Bridge Server")
        sf = QtWidgets.QFormLayout(srv_box)

        self.status_badge = QtWidgets.QLabel()
        sf.addRow("Status:", self.status_badge)

        addr_row = QtWidgets.QHBoxLayout()
        self.host_edit = QtWidgets.QLineEdit(DEFAULT_HOST)
        self.port_spin = QtWidgets.QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(DEFAULT_PORT)
        addr_row.addWidget(self.host_edit, 2)
        addr_row.addWidget(QtWidgets.QLabel(":"))
        addr_row.addWidget(self.port_spin, 1)
        sf.addRow("Endpoint:", addr_row)

        self.quality_combo = QtWidgets.QComboBox()
        self.quality_combo.addItem("Draft (0.40 mm — fastest live preview)", "draft")
        self.quality_combo.addItem("Standard CAD (0.12 mm — smooth fillets)", "standard")
        self.quality_combo.addItem("Render (0.05 mm — high-detail Cycles/EEVEE)", "render")
        self.quality_combo.addItem("Hero (0.02 mm — ultra-fine macro)", "hero")
        self.quality_combo.setCurrentIndex(1)
        self.quality_combo.currentIndexChanged.connect(self._apply_quality)
        sf.addRow("Default Quality:", self.quality_combo)

        self.live_sync_chk = QtWidgets.QCheckBox("Auto-bump sync revision on FreeCAD recompute (<300 ms live link)")
        self.live_sync_chk.setChecked(True)
        self.live_sync_chk.toggled.connect(self._toggle_live_sync)
        sf.addRow("Live Sync:", self.live_sync_chk)

        btn_row = QtWidgets.QHBoxLayout()
        self.start_stop_btn = QtWidgets.QPushButton("Start Bridge Server")
        self.start_stop_btn.clicked.connect(self._toggle_server)
        self.push_now_btn = QtWidgets.QPushButton("Push Update Now")
        self.push_now_btn.clicked.connect(self._bump_revision)
        btn_row.addWidget(self.start_stop_btn)
        btn_row.addWidget(self.push_now_btn)
        sf.addRow("", btn_row)

        layout.addWidget(srv_box)

        # 2. 1-Click Blender Extension Installer
        inst_box = QtWidgets.QGroupBox("Blender 4.2+ Extension && Add-on Installer")
        il = QtWidgets.QVBoxLayout(inst_box)

        self._installs = discover_blender_installations()
        self.target_combo = QtWidgets.QComboBox()
        if self._installs:
            for item in self._installs:
                self.target_combo.addItem(
                    f"Blender {item['version']} ({item['kind']}) — {item['target_dir']}",
                    item["target_dir"],
                )
        else:
            self.target_combo.addItem("No local Blender config detected (use Export .zip below)", "")
        il.addWidget(self.target_combo)

        inst_btns = QtWidgets.QHBoxLayout()
        self.install_btn = QtWidgets.QPushButton("1-Click Install to Blender")
        self.install_btn.setEnabled(bool(self._installs))
        self.install_btn.clicked.connect(self._install_addon)
        self.export_zip_btn = QtWidgets.QPushButton("Export Add-on .zip...")
        self.export_zip_btn.clicked.connect(self._export_zip)
        inst_btns.addWidget(self.install_btn)
        inst_btns.addWidget(self.export_zip_btn)
        il.addLayout(inst_btns)

        layout.addWidget(inst_box)

        # 3. Workflow summary
        info_box = QtWidgets.QGroupBox("Two-Way Capabilities")
        iv = QtWidgets.QVBoxLayout(info_box)
        info_lbl = QtWidgets.QLabel(
            "• <b>FreeCAD &rarr; Blender</b>: Exact OCCT split normals, Z-up meters (0.001&times;), "
            "Collections mirroring, non-destructive UUID shader/modifier preservation, on-demand Refacet, Camera Sync.<br>"
            "• <b>Blender &rarr; FreeCAD</b>: Pull sculpted/terrain context meshes (m &rarr; mm) or convert "
            "quad SubD control cages directly into stitched OCCT B-Spline NURBS solids."
        )
        info_lbl.setWordWrap(True)
        iv.addWidget(info_lbl)
        layout.addWidget(info_box)

        self.msg_lbl = QtWidgets.QLabel("Ready. Click 'Start Bridge Server', then open Blender's 3D View > N-Panel > FreeCAD.")
        self.msg_lbl.setWordWrap(True)
        layout.addWidget(self.msg_lbl)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        btns.rejected.connect(self.close)
        layout.addWidget(btns)

    def _refresh_status(self):
        srv = get_bridge_server()
        st = srv.stats()
        if st["running"]:
            self.status_badge.setText(
                f"<b style='color:#22c55e'>● RUNNING</b> on {st['host']}:{st['port']} "
                f"(rev {st['revision']} | pulls: {st['pull_count']} | pushes: {st['push_count']})"
            )
            self.start_stop_btn.setText("Stop Bridge Server")
            self.host_edit.setEnabled(False)
            self.port_spin.setEnabled(False)
            self.push_now_btn.setEnabled(True)
        else:
            self.status_badge.setText("<b style='color:#94a3b8'>○ STOPPED</b>")
            self.start_stop_btn.setText("Start Bridge Server")
            self.host_edit.setEnabled(True)
            self.port_spin.setEnabled(True)
            self.push_now_btn.setEnabled(False)

    def _toggle_server(self):
        srv = get_bridge_server()
        try:
            if srv.is_running:
                stop_bridge_server()
                self.msg_lbl.setText("Bridge server stopped.")
            else:
                srv.live_sync = self.live_sync_chk.isChecked()
                self._apply_quality()
                host, port = start_bridge_server(self.host_edit.text().strip() or DEFAULT_HOST, self.port_spin.value())
                self.msg_lbl.setText(f"Bridge listening on {host}:{port}. Ready for Blender connections!")
        except Exception as exc:
            self.msg_lbl.setText(f"Server error: {exc}")
        self._refresh_status()

    def _apply_quality(self):
        srv = get_bridge_server()
        key = str(self.quality_combo.currentData() or "standard")
        srv.default_deflection = QUALITY_DEFLECTIONS.get(key, 0.12)

    def _toggle_live_sync(self, checked: bool):
        get_bridge_server().live_sync = bool(checked)

    def _bump_revision(self):
        rev = get_bridge_server().bump_revision()
        self.msg_lbl.setText(f"Signaled live update to Blender (revision {rev}).")
        self._refresh_status()

    def _install_addon(self):
        target = str(self.target_combo.currentData() or "")
        try:
            res = install_blender_addon(target or None)
            self.msg_lbl.setText(
                f"Installed '{res['addon_id']}' to {res['installed_path']}. Enable it in Blender Preferences > Extensions."
            )
        except Exception as exc:
            self.msg_lbl.setText(f"Install error: {exc}")

    def _export_zip(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Blender Bridge Extension ZIP", "freecad_modern_bridge.zip", "ZIP Archive (*.zip)"
        )
        if not path:
            return
        try:
            res = export_blender_addon_zip(path)
            self.msg_lbl.setText(
                f"Exported {os.path.basename(str(res['zip_path']))} ({len(res['files'])} files, {int(res['bytes']) // 1024 + 1} KB)."
            )
        except Exception as exc:
            self.msg_lbl.setText(f"ZIP export error: {exc}")
