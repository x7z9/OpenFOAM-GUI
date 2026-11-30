"""Data & reports page.

  * CSV per run          — every time level, every residual + Courant + continuity;
                           forces.csv when force coefficients are in the log;
                           runtime.csv with execution time and final residuals.
  * Generate HTML report — one self-contained page for people (no dependencies).
  * Build dataset CSV    — one row per run + a long series file, ready for
    (ML)                   pandas / scikit-learn.
  * foamToVTK            — converts the case to VTK for ParaView.
Everything is computed from files on disk; missing pieces are reported missing.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import reports
from openfoam_gui.core.commands import OpenFoamCommand
from openfoam_gui.ui.widgets import Card, PageHeader


class ReportsPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._report_path: Path | None = None
        self._vtk_job_id: str | None = None

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Data & reports",
            "Numbers for spreadsheets, and one self-contained HTML page for people. "
            "All files are produced under <case>/reports/ (or <workspace>/.ml/).",
        ))

        self.case_label = QLabel()
        self.case_label.setStyleSheet("color:#475569; font-size:12px;")
        layout.addWidget(self.case_label)

        # ---------------------------------------------------------- exports
        exports = Card("Current case — exports",
                       "Reads <case>/logs/*.log written by the Run page (v14 solver logs).")
        row = QHBoxLayout()
        self.csv_button = QPushButton("CSV per run  (residuals + forces + runtime)")
        self.csv_button.setObjectName("primary")
        self.csv_button.clicked.connect(self._export_csvs)
        self.html_button = QPushButton("📄 Generate HTML report")
        self.html_button.clicked.connect(self._generate_html)
        self.open_html_button = QPushButton("Open report in browser")
        self.open_html_button.setEnabled(False)
        self.open_html_button.clicked.connect(self._open_report)
        row.addWidget(self.csv_button)
        row.addWidget(self.html_button)
        row.addWidget(self.open_html_button)
        row.addStretch(1)
        exports.add_layout(row)
        self.files_label = QLabel("")
        self.files_label.setWordWrap(True)
        self.files_label.setStyleSheet("color:#334155; font-size:12px;")
        exports.add_widget(self.files_label)
        layout.addWidget(exports)

        # ----------------------------------------------------------- vtk
        vtk = Card("foamToVTK (for ParaView)",
                   "Converts all time directories to VTK under <case>/VTK/. "
                   "Runs inside the same OpenFOAM target as your simulations.")
        vtk_row = QHBoxLayout()
        self.vtk_button = QPushButton("Run foamToVTK")
        self.vtk_button.clicked.connect(self._run_foam_to_vtk)
        vtk_row.addWidget(self.vtk_button)
        vtk_row.addStretch(1)
        vtk.add_layout(vtk_row)
        layout.addWidget(vtk)

        # ------------------------------------------------------- dataset
        ds = Card("Build dataset CSV (ML)",
                  "Scans every case in your workspace that has solver logs. "
                  "dataset-runs.csv: one row per run (mesh cells, early residuals at the "
                  "first 5 time levels, early Courant, execution time, final residuals). "
                  "dataset-series.csv: long per-time-level format.")
        ds_row = QHBoxLayout()
        self.dataset_button = QPushButton("Build dataset CSV (ML)")
        self.dataset_button.clicked.connect(self._build_dataset)
        ds_row.addWidget(self.dataset_button)
        ds_row.addStretch(1)
        ds.add_layout(ds_row)
        self.dataset_label = QLabel("")
        self.dataset_label.setWordWrap(True)
        self.dataset_label.setStyleSheet("color:#334155; font-size:12px;")
        ds.add_widget(self.dataset_label)
        layout.addWidget(ds)

        # ------------------------------------------------------------- log
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Output appears here…")
        self.log_box.setMaximumHeight(200)
        self.log_box.setVisible(False)
        layout.addWidget(self.log_box)
        layout.addStretch(1)

        self._refresh_case_label()
        self.ctx.signals.case_changed.connect(lambda *_: self._refresh_case_label())
        self.ctx.signals.job_line.connect(self._on_job_line)
        self.ctx.signals.job_finished.connect(self._on_vtk_finished)

    # ------------------------------------------------------------- helpers
    def _case(self) -> Path | None:
        case = self.ctx.current_case
        return Path(case) if case else None

    def _workspace(self) -> Path:
        return Path(self.ctx.settings.workspace)

    def _refresh_case_label(self):
        case = self._case()
        case_text = str(case) if case else "— none selected (open one in Case Setup)"
        self.case_label.setText(f"Current case: {case_text}")
        for widget in (self.csv_button, self.html_button, self.vtk_button):
            widget.setEnabled(case is not None)

    def _log(self, text: str):
        self.log_box.setVisible(True)
        self.log_box.appendPlainText(text.rstrip("\n"))

    # ------------------------------------------------------------- actions
    def _export_csvs(self):
        case = self._case()
        if case is None:
            return
        try:
            paths = reports.export_case_csvs(case)
        except Exception as exc:
            self._log(f"CSV export failed: {exc}")
            return
        if not paths:
            self._log("No solver log found in <case>/logs/ — run the case first, or check "
                      "the log directory. Nothing was written.")
            return
        self.files_label.setText("Written:\n" + "\n".join(f"  • {p}" for p in paths))
        self._log("CSV export complete:\n" + "\n".join(str(p) for p in paths))

    def _generate_html(self):
        case = self._case()
        if case is None:
            return
        try:
            path = reports.generate_html_report(case)
        except Exception as exc:
            self._log(f"Report generation failed: {exc}")
            return
        self._report_path = path
        self.open_html_button.setEnabled(True)
        self.files_label.setText(f"HTML report:\n  • {path}")
        self._log(f"HTML report written:\n{path}\n(one file, opens in any browser — no internet needed)")

    def _open_report(self):
        if self._report_path and self._report_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._report_path)))

    def _run_foam_to_vtk(self):
        case = self._case()
        if case is None:
            return
        cmd = OpenFoamCommand("foamToVTK", [], case_dir=str(case))
        argv, cwd = cmd.argv_and_cwd(
            is_windows=self.ctx.is_windows_host(),
            wsl_distro=self.ctx.selected_distro,
        )
        self._log(f"$ foamToVTK  (case: {case})")
        self._vtk_job_id = self.ctx.start_job("foamToVTK", argv, cwd=cwd, timeout_s=3600)

    def _on_job_line(self, job_id: str, line: str, stream: str) -> None:
        if job_id == self._vtk_job_id:
            self._log(line)

    def _on_vtk_finished(self, job_id: str, result) -> None:
        if job_id != self._vtk_job_id:
            return
        code = getattr(result, "returncode", "?")
        if code == 0:
            self._log(f"\n==> foamToVTK finished (exit 0). VTK files are under {self._case()}/VTK/")
        else:
            self._log(f"\n==> foamToVTK exited with code {code} — see the output above.")

    def _build_dataset(self):
        workspace = self._workspace()
        try:
            result = reports.build_ml_dataset(workspace)
        except Exception as exc:
            self._log(f"Dataset build failed: {exc}")
            return
        if result["n_runs"] == 0:
            self.dataset_label.setText(
                "No solver logs found in the workspace yet. Run a few cases first — "
                "they land in <workspace>/<case>/logs/."
            )
            return
        self.dataset_label.setText(
            f"Parsed {result['n_runs']} run(s) — {result['n_series_rows']} series rows, "
            f"fields: {', '.join(result['fields'])}.\n"
            f"  • {result['runs_csv']}\n  • {result['series_csv']}\n"
            "Open with pandas (pd.read_csv) or use the Predict page to train on them."
        )
        self._log("Dataset build complete.")
