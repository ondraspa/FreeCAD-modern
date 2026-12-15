# SPDX-License-Identifier: LGPL-2.1-or-later

"""Reusable Verbose Calculation Monitor with Progress Bar for Tensile Workbench Solvers."""

from __future__ import annotations

import time
import traceback
from typing import Any, Callable, Optional

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtGui, QtWidgets


_ACTIVE_PROGRESS_DLG: Optional["TensileProgressDialog"] = None


class TensileProgressDialog(QtWidgets.QDialog):
    """Non-modal verbose solver log console with live progress bar and elapsed timer."""

    def __init__(self, parent=None):
        super().__init__(parent or (FreeCADGui.getMainWindow() if FreeCAD.GuiUp else None))
        self.setObjectName("TensileProgressDialog")
        self.setWindowTitle("Tensile Calculation Monitor")
        self.setWindowFlag(QtCore.Qt.Window, True)
        self.setModal(False)
        self.setMinimumSize(640, 400)
        self.resize(740, 460)

        self._t0: float = time.perf_counter()
        self._last_pump: float = 0.0
        self._running: bool = False
        self._cancelled: bool = False
        self._auto_close_timer = QtCore.QTimer(self)
        self._auto_close_timer.setSingleShot(True)
        self._auto_close_timer.timeout.connect(self.hide)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        self.title_lbl = QtWidgets.QLabel("<b>Tensile Calculation Monitor</b>")
        self.title_lbl.setStyleSheet("font-size:14px;")
        self.title_lbl.setWordWrap(True)
        root.addWidget(self.title_lbl)

        self.stage_lbl = QtWidgets.QLabel("Initializing...")
        self.stage_lbl.setWordWrap(True)
        self.stage_lbl.setStyleSheet("font-weight:bold;color:#38bdf8;font-size:12px;")
        root.addWidget(self.stage_lbl)

        bar_row = QtWidgets.QHBoxLayout()
        bar_row.setSpacing(8)
        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setMinimumHeight(22)
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                border: 1px solid #475569;
                border-radius: 5px;
                background: #1e293b;
                color: #f8fafc;
                text-align: center;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #0284c7;
                border-radius: 4px;
            }
            """
        )
        self.elapsed_lbl = QtWidgets.QLabel("0.00 s")
        self.elapsed_lbl.setMinimumWidth(68)
        self.elapsed_lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.elapsed_lbl.setStyleSheet("font-family:monospace;font-weight:bold;")
        bar_row.addWidget(self.progress_bar, 1)
        bar_row.addWidget(self.elapsed_lbl)
        root.addLayout(bar_row)

        self.log_view = QtWidgets.QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QtWidgets.QPlainTextEdit.WidgetWidth)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        mono.setPointSize(max(9, mono.pointSize()))
        self.log_view.setFont(mono)
        self.log_view.setStyleSheet(
            """
            QPlainTextEdit {
                background: #0b1120;
                color: #e2e8f0;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 6px;
            }
            """
        )
        root.addWidget(self.log_view, 1)

        foot = QtWidgets.QHBoxLayout()
        foot.setSpacing(6)
        self.auto_close_chk = QtWidgets.QCheckBox("Auto-close when complete")
        self.auto_close_chk.setChecked(False)
        self.btn_copy = QtWidgets.QPushButton("Copy Log")
        self.btn_copy.clicked.connect(self._copy_log)
        self.btn_clear = QtWidgets.QPushButton("Clear")
        self.btn_clear.clicked.connect(self.log_view.clear)
        self.btn_close = QtWidgets.QPushButton("Close")
        self.btn_close.clicked.connect(self.hide)

        foot.addWidget(self.auto_close_chk)
        foot.addStretch(1)
        foot.addWidget(self.btn_copy)
        foot.addWidget(self.btn_clear)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def start_run(
        self,
        title: str,
        subtitle: str = "",
        auto_close: bool = False,
        clear_previous: bool = False,
    ) -> None:
        self._auto_close_timer.stop()
        self._t0 = time.perf_counter()
        self._last_pump = 0.0
        self._running = True
        self._cancelled = False
        self.auto_close_chk.setChecked(bool(auto_close))
        self.setWindowTitle(f"Tensile — {title}")
        hdr = f"<b>{title}</b>"
        if subtitle:
            hdr += f"<br><span style='color:#94a3b8;font-size:11px'>{subtitle}</span>"
        self.title_lbl.setText(hdr)
        self.stage_lbl.setStyleSheet("font-weight:bold;color:#38bdf8;font-size:12px;")
        self.stage_lbl.setText("Starting calculation...")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setStyleSheet(
            """
            QProgressBar {
                border: 1px solid #475569;
                border-radius: 5px;
                background: #1e293b;
                color: #f8fafc;
                text-align: center;
                font-weight: bold;
            }
            QProgressBar::chunk {
                background-color: #0284c7;
                border-radius: 4px;
            }
            """
        )
        self.elapsed_lbl.setText("0.00 s")
        self.btn_close.setEnabled(False)
        if clear_previous:
            self.log_view.clear()
        elif self.log_view.document().characterCount() > 1:
            self.log_view.appendPlainText("")
        self.log_view.appendPlainText(f"=== {title} ===")
        if subtitle:
            self.log_view.appendPlainText(f"    {subtitle}")
        self.show()
        self.raise_()
        QtWidgets.QApplication.processEvents()

    def report(self, pct: int, message: str) -> None:
        """Update progress bar (0..100, or <0 for indeterminate) and append timestamped verbose line."""
        dt = time.perf_counter() - self._t0
        self.elapsed_lbl.setText(f"{dt:.2f} s")

        if pct < 0:
            if self.progress_bar.maximum() != 0:
                self.progress_bar.setRange(0, 0)
            pct_tag = "..."
        else:
            if self.progress_bar.maximum() == 0:
                self.progress_bar.setRange(0, 100)
            clamped = max(0, min(100, int(pct)))
            self.progress_bar.setValue(clamped)
            pct_tag = f"{clamped:3d}%"

        clean_msg = str(message).rstrip()
        if clean_msg:
            first_line = clean_msg.splitlines()[0]
            self.stage_lbl.setText(first_line)
            for line in clean_msg.splitlines():
                self.log_view.appendPlainText(f"[{dt:6.2f}s] [{pct_tag}] {line}")
            sb = self.log_view.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

        now = time.perf_counter()
        if (now - self._last_pump) >= 0.025 or pct in (0, 100):
            self._last_pump = now
            QtWidgets.QApplication.processEvents()

    def finish(self, summary: str, ok: bool = True) -> None:
        self._running = False
        dt = time.perf_counter() - self._t0
        self.elapsed_lbl.setText(f"{dt:.2f} s")
        if self.progress_bar.maximum() == 0:
            self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100 if ok else max(5, self.progress_bar.value()))
        chunk_col = "#16a34a" if ok else "#dc2626"
        self.progress_bar.setStyleSheet(
            f"""
            QProgressBar {{
                border: 1px solid #475569;
                border-radius: 5px;
                background: #1e293b;
                color: #f8fafc;
                text-align: center;
                font-weight: bold;
            }}
            QProgressBar::chunk {{
                background-color: {chunk_col};
                border-radius: 4px;
            }}
            """
        )
        if ok:
            self.stage_lbl.setStyleSheet("font-weight:bold;color:#22c55e;font-size:12px;")
            self.stage_lbl.setText(f"Completed in {dt:.2f} s — {summary}")
            self.log_view.appendPlainText(f"[{dt:6.2f}s] [100%] DONE: {summary}")
        else:
            self.stage_lbl.setStyleSheet("font-weight:bold;color:#f87171;font-size:12px;")
            self.stage_lbl.setText(f"Failed after {dt:.2f} s — {summary}")
            self.log_view.appendPlainText(f"[{dt:6.2f}s] [ERR ] {summary}")
        sb = self.log_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
        self.btn_close.setEnabled(True)
        QtWidgets.QApplication.processEvents()
        if ok and self.auto_close_chk.isChecked():
            self._auto_close_timer.start(650)

    def _copy_log(self) -> None:
        cb = QtWidgets.QApplication.clipboard()
        if cb is not None:
            cb.setText(self.log_view.toPlainText())


def get_tensile_progress_dialog(parent=None) -> Optional[TensileProgressDialog]:
    """Return the singleton TensileProgressDialog when FreeCAD GUI is active, else None."""
    global _ACTIVE_PROGRESS_DLG
    if not FreeCAD.GuiUp:
        return None
    if _ACTIVE_PROGRESS_DLG is not None:
        try:
            _ACTIVE_PROGRESS_DLG.isVisible()
            return _ACTIVE_PROGRESS_DLG
        except RuntimeError:
            _ACTIVE_PROGRESS_DLG = None
    _ACTIVE_PROGRESS_DLG = TensileProgressDialog(parent or FreeCADGui.getMainWindow())
    return _ACTIVE_PROGRESS_DLG


def run_with_tensile_progress(
    title: str,
    task_fn: Callable[[Callable[[int, str], None]], Any],
    parent=None,
    subtitle: str = "",
    auto_close: bool = False,
    clear_previous: bool = False,
    summary_fn: Optional[Callable[[Any], str]] = None,
) -> Any:
    """Execute `task_fn(progress_cb)` with a live verbose progress dialog in GUI mode.

    In headless FreeCADCmd mode (`FreeCAD.GuiUp == False`), runs directly with a no-op callback.
    """
    dlg = get_tensile_progress_dialog(parent)
    if dlg is None:
        return task_fn(lambda _pct, _msg: None)

    dlg.start_run(title=title, subtitle=subtitle, auto_close=auto_close, clear_previous=clear_previous)
    try:
        result = task_fn(dlg.report)
        summary = summary_fn(result) if summary_fn is not None else "Calculation finished."
        dlg.finish(summary, ok=True)
        return result
    except Exception as exc:
        dlg.report(max(5, dlg.progress_bar.value()), traceback.format_exc().strip())
        dlg.finish(str(exc), ok=False)
        raise
