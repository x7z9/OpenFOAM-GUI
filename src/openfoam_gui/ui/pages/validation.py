"""Validation page: run the case validator and present findings."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen.validator import (
    SEVERITY_ERROR,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    validate_case,
)
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

LEVEL_COLORS = {
    SEVERITY_ERROR: "#b91c1c",
    SEVERITY_WARNING: "#b45309",
    SEVERITY_INFO: "#0e7490",
}


class ValidationPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._report = None

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Validation",
            "Static case checks: structure, dictionary syntax, dimensions, boundary-condition and "
            "patch consistency, pressure anchoring, numerics cross-checks — plus mesh quality and "
            "solver-log evidence when available.",
        ))

        self.no_case = Banner("No case is open — create or open one first.", "warning")
        layout.addWidget(self.no_case)

        card = Card("Checks")
        options = QHBoxLayout()
        self.include_log = QCheckBox("Include solver-log evidence (logs/) if present")
        self.include_log.setChecked(True)
        options.addWidget(self.include_log)
        options.addStretch(1)
        card.add_layout(options)

        buttons = QHBoxLayout()
        self.run_btn = QPushButton("Run all checks")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self._run_checks)
        self.export_btn = QPushButton("Export report (.txt)")
        self.export_btn.clicked.connect(self._export)
        buttons.addWidget(self.run_btn)
        buttons.addWidget(self.export_btn)
        buttons.addStretch(1)
        card.add_layout(buttons)

        self.verdict_banner = Banner("Checks not run yet.", "info")
        card.add_widget(self.verdict_banner)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Severity", "Code", "Finding", "Hint"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(280)
        card.add_widget(self.table)

        self.summary = QLabel("")
        self.summary.setStyleSheet("font-size: 12px; color:#475569;")
        card.add_widget(self.summary)
        layout.addWidget(card)

        guidance = Card("What is checked",
                        "Everything runs locally on the files in the case directory — no solver is executed.")
        text = QLabel(
            "Structure — all required dictionaries exist (controlDict, fvSchemes, fvSolution,\n"
            "blockMeshDict, physicalProperties, 0/U, 0/p)\n"
            "Dictionaries — FoamFile header, balanced braces, parseable entries\n"
            "controlDict — solver = incompressibleFluid (v14), sane start/end/deltaT/writeInterval\n"
            "fvSchemes ↔ fvSolution — steadyState↔SIMPLE, transient↔PIMPLE, required div schemes\n"
            "                       (k-ε→epsilon, k-ω→omega, v2f→v2, SA→nuTilda, cubic→nonlinearStress)\n"
            "Physical properties — viscosityModel present, ν > 0\n"
            "Fields — dimensions ([velocity], [kinematicPressure], …), fixedValue requires value,\n"
            "patch sets identical across all 0/ fields and present in blockMeshDict,\n"
            "empty patches are empty in every field (2-D consistency), pressure anchor\n"
            "(pRefCell/pRefValue or a fixedValue p patch) for closed domains\n"
            "Mesh (checkMesh evidence) — cells, non-orthogonality (< 60 good / < 70 max),\n"
            "skewness (< 2 good / < 4 max), aspect ratio\n"
            "Solver log (optional) — Courant > 1, residuals not converged, missing End marker"
        )
        text.setWordWrap(True)
        text.setStyleSheet("font-size: 11px; color:#475569; font-family: monospace;")
        guidance.add_widget(text)
        layout.addWidget(guidance)
        layout.addStretch(1)

        self.ctx.signals.case_changed.connect(self._on_case_changed)
        self.ctx.signals.mesh_quality_changed.connect(self._on_mesh_changed)
        self._on_case_changed(self.ctx.current_case)

    def _on_case_changed(self, path) -> None:
        self.no_case.setVisible(path is None)

    def _on_mesh_changed(self, quality) -> None:
        self.summary.setText(
            self.summary.text() + "\n(incl. mesh evidence from the last checkMesh run)"
            if quality else self.summary.text()
        )

    def _log_evidence(self):
        if not self.include_log.isChecked():
            return None
        case = self.ctx.current_case
        if case is None:
            return None
        # use in-memory parser if it saw output, else try the newest log file
        if self.ctx.log_parser.log.steps:
            return self.ctx.log_parser.log
        logs = case / "logs"
        candidates = sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True) \
            if logs.is_dir() else []
        if candidates:
            from openfoam_gui.casegen.logparse import parse_log_text
            try:
                return parse_log_text(candidates[0].read_text(encoding="utf-8", errors="replace"))
            except OSError:
                return None
        return None

    def _run_checks(self) -> None:
        case = self.ctx.current_case
        if case is None or not (case / "system" / "controlDict").is_file():
            self.verdict_banner.set_text("Open a valid case first.", "warning")
            return
        log = self._log_evidence()
        report = validate_case(case, mesh=self.ctx.mesh_quality, log=log)
        self._report = report
        self.ctx.last_validation = report
        self.ctx.signals.validation_done.emit(report)
        self.ctx.signals.status_message.emit(f"Validation: {report.verdict}")

        self.table.setRowCount(len(report.findings))
        for row, finding in enumerate(report.findings):
            sev = QTableWidgetItem(finding.level.upper())
            sev.setForeground(Qt.GlobalColor.white)
            from PySide6.QtGui import QBrush, QColor
            sev.setBackground(QBrush(QColor(LEVEL_COLORS.get(finding.level, "#64748b"))))
            code = QTableWidgetItem(finding.code)
            msg = QTableWidgetItem(finding.message)
            msg.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            hint = QTableWidgetItem(finding.hint)
            self.table.setItem(row, 0, sev)
            self.table.setItem(row, 1, code)
            self.table.setItem(row, 2, msg)
            self.table.setItem(row, 3, hint)
        self.table.resizeRowsToContents()

        if report.errors:
            self.verdict_banner.set_text(report.verdict, "danger")
        elif report.warnings:
            self.verdict_banner.set_text(report.verdict, "warning")
        else:
            self.verdict_banner.set_text(report.verdict, "success")

        mesh_note = ""
        if self.ctx.mesh_quality is not None:
            q = self.ctx.mesh_quality
            mesh_note = (f" Mesh evidence: cells={q.n_cells}, max non-orth={q.max_non_orthogonality}, "
                         f"skewness={q.max_skewness}, aspect={q.max_aspect_ratio}.")
        self.summary.setText(
            f"{len(report.findings)} finding(s): {len(report.errors)} error(s), "
            f"{len(report.warnings)} warning(s), {len(report.infos)} info." + mesh_note
        )

    def _export(self) -> None:
        if self._report is None:
            self.verdict_banner.set_text("Run the checks first.", "warning")
            return
        default = str((self.ctx.current_case or Path(".")) / "validation-report.txt")
        chosen, _ = QFileDialog.getSaveFileName(self, "Export validation report", default,
                                                "Text files (*.txt)")
        if not chosen:
            return
        lines = [f"OpenFOAM GUI validation report — {self._report.case_dir}",
                 f"Verdict: {self._report.verdict}", ""]
        for finding in self._report.findings:
            lines.append(str(finding))
            if finding.hint:
                lines.append(f"      hint: {finding.hint}")
        try:
            Path(chosen).write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError as exc:
            self.verdict_banner.set_text(f"Could not write report: {exc}", "danger")
