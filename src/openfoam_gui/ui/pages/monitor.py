"""Monitor page: live and offline plots of residuals, Courant, forces, probes."""

from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen.forceparse import find_fo_files, parse_force_coeffs_dat
from openfoam_gui.casegen.logparse import parse_log_text
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.plots import LivePlotPanel


class MonitorPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._coeff_cache: dict[str, list[float]] = {}

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Live Monitor",
            "Residuals, max Courant number, force coefficients and continuity errors — "
            "parsed incrementally from the solver log and postProcessing/ while the case runs.",
        ))

        self.no_case = Banner("No case is open — create or open one first.", "warning")
        layout.addWidget(self.no_case)

        card = Card("Convergence & forces")
        toolbar = QHBoxLayout()
        self.live_checkbox = QCheckBox("Refresh live (1 s)")
        self.live_checkbox.setChecked(True)
        reload_btn = QPushButton("Reload data now")
        reload_btn.clicked.connect(self.refresh)
        png_btn = QPushButton("Export PNG…")
        png_btn.clicked.connect(self._export_png)
        csv_btn = QPushButton("Export coefficients CSV…")
        csv_btn.clicked.connect(self._export_csv)
        toolbar.addWidget(self.live_checkbox)
        toolbar.addWidget(reload_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(csv_btn)
        toolbar.addWidget(png_btn)
        card.add_layout(toolbar)

        self.status = QLabel("No data yet — start a run on the Run page, or press 'Reload data now'.")
        self.status.setStyleSheet("font-size: 11px; color:#64748b;")
        card.add_widget(self.status)

        self.plot = LivePlotPanel()
        self.plot.setMinimumHeight(430)
        card.add_widget(self.plot)
        layout.addWidget(card)

        log_card = Card("Solver-log summary")
        self.log_summary = QLabel("—")
        self.log_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.log_summary.setWordWrap(True)
        self.log_summary.setStyleSheet("font-family: monospace; font-size: 11px; color:#334155;")
        log_card.add_widget(self.log_summary)
        layout.addWidget(log_card)
        layout.addStretch(1)

        # subscribed events
        self.ctx.signals.case_changed.connect(self._on_case_changed)
        self.ctx.signals.job_finished.connect(self._on_job_finished)
        self._on_case_changed(self.ctx.current_case)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    # --------------------------------------------------------------- data
    def _on_case_changed(self, path) -> None:
        self.no_case.setVisible(path is None)
        self.refresh()

    def _on_job_finished(self, job_id: str, result) -> None:
        self.refresh()

    def _tick(self) -> None:
        if self.live_checkbox.isChecked() and (self.ctx.current_case is not None):
            self.refresh()

    def _load_log(self):
        log = self.ctx.log_parser.log
        if log.steps:
            return log
        # fall back to newest log file in the case
        case = self.ctx.current_case
        if case is None:
            return log
        logs = sorted((case / "logs").glob("*.log"),
                      key=lambda p: p.stat().st_mtime, reverse=True) if (case / "logs").is_dir() else []
        if logs:
            try:
                return parse_log_text(logs[0].read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
        return log

    def _load_coeffs(self):
        case = self.ctx.current_case
        if case is None:
            return {}
        for dat in find_fo_files(case, "forceCoeffs"):
            series = parse_force_coeffs_dat(dat)
            if series:
                return series
        return {}

    def refresh(self) -> None:
        log = self._load_log()
        coeffs = self._load_coeffs()
        self._coeff_cache = coeffs
        self.plot.update_from(log, coeffs or None)
        if log.steps:
            co = log.max_courant
            finals = log.final_residuals
            text = (f"iterations/timesteps parsed: {len(log.steps)}   ·   "
                    f"max Courant: {co:.3f}   ·   ended cleanly: {log.ended_ok}\n"
                    if co is not None else
                    f"iterations/timesteps parsed: {len(log.steps)}   ·   ended cleanly: {log.ended_ok}\n")
            if finals:
                text += "final residuals: " + ", ".join(f"{k} = {v:.3e}" for k, v in sorted(finals.items()))
            self.log_summary.setText(text)
            self.status.setText("Showing data from the solver log" +
                                (" and forceCoeffs files." if coeffs else " (no forceCoeffs files found)."))
        else:
            self.log_summary.setText("—")
            self.status.setText("No data yet — run the case, or load an existing log via 'Reload data now'.")

    # -------------------------------------------------------------- export
    def _export_png(self) -> None:
        default = str((self.ctx.current_case or Path(".")) / "convergence.png")
        chosen, _ = QFileDialog.getSaveFileName(self, "Export plots as PNG", default, "PNG image (*.png)")
        if chosen:
            self.plot.export_png(chosen)

    def _export_csv(self) -> None:
        case = self.ctx.current_case
        coeffs = self._coeff_cache or self._load_coeffs()
        if not coeffs:
            self.status.setText(
                "No force-coefficient series to export (enable the forceCoeffs function object).")
            return
        default = str((case or Path(".")) / "forceCoeffs.csv")
        chosen, _ = QFileDialog.getSaveFileName(self, "Export coefficients CSV", default, "CSV (*.csv)")
        if not chosen:
            return
        names = list(coeffs)
        length = max(len(v) for v in coeffs.values())
        with open(chosen, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(names)
            for i in range(length):
                writer.writerow([coeffs[name][i] if i < len(coeffs[name]) else "" for name in names])
        self.status.setText(f"Wrote {chosen}")
