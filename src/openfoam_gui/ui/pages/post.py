"""Post-processing page: results inventory, coefficients summary, export/open tools."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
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

from openfoam_gui.casegen.forceparse import (
    find_fo_files,
    parse_force_coeffs_dat,
    summarize_postprocessing,
)
from openfoam_gui.casegen.logparse import parse_log_text
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.cards import StatTile


def time_directories(case: Path) -> list[tuple[str, float]]:
    entries: list[tuple[str, float]] = []
    try:
        for child in case.iterdir():
            if child.is_dir():
                try:
                    entries.append((child.name, float(child.name)))
                except ValueError:
                    continue
    except OSError:
        pass
    entries.sort(key=lambda item: item[1])
    return entries


def mean_tail(series: list[float], fraction: float = 0.1, min_samples: int = 5) -> float | None:
    if not series:
        return None
    n = max(min_samples, int(len(series) * fraction))
    tail = series[-n:]
    return sum(tail) / len(tail)


class PostPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Post-processing & Export",
            "Inspect written time directories and function-object output, export series, or open "
            "the case in ParaView. No data is fabricated — everything shown comes from the case on disk.",
        ))

        self.no_case = Banner("No case is open — create or open one first.", "warning")
        layout.addWidget(self.no_case)

        # ------------------------------------------------------- inventory
        inv = Card("Results inventory")
        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.tile_times = StatTile("Time directories")
        self.tile_latest = StatTile("Latest time")
        self.tile_fo = StatTile("Function objects")
        self.tile_cd = StatTile("Cd (mean, last 10%)")
        self.tile_cl = StatTile("Cl (mean, last 10%)")
        for tile in (self.tile_times, self.tile_latest, self.tile_fo, self.tile_cd, self.tile_cl):
            stats.addWidget(tile)
        inv.add_layout(stats)
        refresh_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh inventory")
        self.refresh_btn.clicked.connect(self.refresh)
        refresh_row.addWidget(self.refresh_btn)
        refresh_row.addStretch(1)
        inv.add_layout(refresh_row)
        layout.addWidget(inv)

        # ------------------------------------------------------- FO table
        fo_card = Card("Function-object output (postProcessing/)")
        self.fo_table = QTableWidget(0, 3)
        self.fo_table.setHorizontalHeaderLabels(["Function object", "File", "Data rows"])
        self.fo_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.fo_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.fo_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.fo_table.verticalHeader().setVisible(False)
        self.fo_table.setMinimumHeight(180)
        fo_card.add_widget(self.fo_table)
        layout.addWidget(fo_card)

        # ----------------------------------------------------------- export
        export_card = Card("Open & export")
        export_row = QHBoxLayout()
        self.paraview_btn = QPushButton("Open case in ParaView (paraFoam)")
        self.paraview_btn.setObjectName("primary")
        self.paraview_btn.clicked.connect(self._open_paraview)
        self.open_folder_btn = QPushButton("Open case folder")
        self.open_folder_btn.clicked.connect(self._open_folder)
        self.residuals_csv_btn = QPushButton("Export residuals CSV…")
        self.residuals_csv_btn.clicked.connect(self._export_residuals_csv)
        self.coeffs_csv_btn = QPushButton("Export force coefficients CSV…")
        self.coeffs_csv_btn.clicked.connect(self._export_coeffs_csv)
        self.reports_btn = QPushButton("📄 Reports: HTML report · dataset CSV · foamToVTK…")
        self.reports_btn.setToolTip(
            "Opens the Data & Reports page: one self-contained HTML report, "
            "CSV per run, dataset CSV for ML, foamToVTK conversion."
        )
        self.reports_btn.clicked.connect(lambda: self.ctx.signals.navigate_to.emit("reports"))
        for widget in (self.paraview_btn, self.open_folder_btn,
                       self.residuals_csv_btn, self.coeffs_csv_btn, self.reports_btn):
            export_row.addWidget(widget)
        export_row.addStretch(1)
        export_card.add_layout(export_row)
        self.action_status = Banner("", "info")
        export_card.add_widget(self.action_status)
        layout.addWidget(export_card)

        # -------------------------------------------------------- FEA/FSI
        fea_card = Card("FEA / FSI coupling — optional, explicit, not bundled")
        fea_text = QLabel(
            "OpenFOAM is a CFD code; structural FEM and fluid–structure interaction are out of "
            "scope of this application and are NOT silently approximated. Supported paths:\n\n"
            "• preCICE adapters (precice.org) couple OpenFOAM to CalculiX, FEniCS, deal.II, "
            "and commercial solvers (Abaqus, ANSYS, …) with a configured coupling interface — "
            "installed and configured entirely outside this GUI.\n"
            "• Foundation's solidDisplacement / solid tutorial modules solve a linear solid in "
            "OpenFOAM itself; they are not a replacement for a structural FEA code and are "
            "not exposed by this wizard.\n"
            "• Rigid-body motion (6-DoF) runs inside OpenFOAM itself; use the movingMesh "
            "tutorials as reference. No mesh motion is generated by this GUI yet.\n\n"
            "If you need load export for external FEA: force and moment data written by the "
            "forces/forceCoeffs function objects (CSV export above) can be mapped onto structural "
            "boundaries manually or scripted — documented in docs/FEA-FSI.md."
        )
        fea_text.setWordWrap(True)
        fea_text.setStyleSheet("font-size: 11px; color:#475569;")
        fea_card.add_widget(fea_text)
        layout.addWidget(fea_card)
        layout.addStretch(1)

        self.ctx.signals.case_changed.connect(self._on_case_changed)
        self.ctx.signals.job_finished.connect(lambda *_: self.refresh())
        self._on_case_changed(self.ctx.current_case)

    # -------------------------------------------------------------- helpers
    def _on_case_changed(self, path) -> None:
        self.no_case.setVisible(path is None)
        self.refresh()

    def _case(self):
        return self.ctx.current_case

    # --------------------------------------------------------------- refresh
    def refresh(self) -> None:
        case = self._case()
        if case is None:
            return
        times = time_directories(case)
        self.tile_times.set_value(str(len(times)))
        self.tile_latest.set_value(times[-1][0] if times else "—")

        summary = summarize_postprocessing(case)
        self.tile_fo.set_value(str(len(summary.function_objects)))

        self.fo_table.setRowCount(0)
        row = 0
        post_dir = case / "postProcessing"
        fo_dirs = sorted(post_dir.glob("*")) if post_dir.is_dir() else []
        for fo_dir in fo_dirs:
            for dat in sorted(fo_dir.rglob("*.dat")):
                try:
                    rows = sum(1 for line in dat.read_text(encoding="utf-8", errors="replace").splitlines()
                               if line.strip() and not line.lstrip().startswith("#"))
                except OSError:
                    rows = -1
                self.fo_table.insertRow(row)
                self.fo_table.setItem(row, 0, QTableWidgetItem(fo_dir.name))
                self.fo_table.setItem(row, 1, QTableWidgetItem(str(dat.relative_to(case / "postProcessing"))))
                self.fo_table.setItem(row, 2, QTableWidgetItem(str(rows)))
                row += 1

        # force coefficients tail-mean
        cd = cl = None
        for dat in find_fo_files(case, "forceCoeffs"):
            series = parse_force_coeffs_dat(dat)
            if "Cd" in series:
                cd = mean_tail(series["Cd"])
                cl = mean_tail(series.get("Cl", []))
                break
        self.tile_cd.set_value(f"{cd:.4f}" if cd is not None else "—")
        self.tile_cl.set_value(f"{cl:.4f}" if cl is not None else "—")

    # --------------------------------------------------------------- actions
    def _open_paraview(self) -> None:
        case = self._case()
        if case is None:
            return
        from openfoam_gui.core.commands import OpenFoamCommand

        det = self.ctx.detection
        para_tool = None
        if det is not None:
            para_tool = "paraFoam" if det.tools.get("paraFoam") else (
                "paraview" if det.tools.get("paraview") else None
            )
        if para_tool is None:
            self.action_status.set_text(
                "ParaView was not detected inside the target (paraFoam/paraview missing). "
                "It is installed as a dependency of the openfoam14 package; verify on the "
                "Environment page.",
                "warning",
            )
            return
        cmd = OpenFoamCommand(para_tool, [], case_dir=str(case))
        argv, cwd = cmd.argv_and_cwd(is_windows=self.ctx.is_windows_host(),
                                     wsl_distro=self.ctx.selected_distro)
        # launch detached so the GUI never blocks on the viewer
        import subprocess

        try:
            subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=not sys.platform.startswith("win"))
            self.action_status.set_text(f"Launched: {' '.join(argv)}", "success")
        except OSError as exc:
            self.action_status.set_text(f"Could not launch {para_tool}: {exc}", "danger")

    def _open_folder(self) -> None:
        case = self._case()
        if case is None:
            return
        path = str(case)
        if sys.platform.startswith(("win", "cygwin", "msys")) and path.startswith("/mnt/"):
            parts = path.split("/")
            if len(parts) > 2:
                path = parts[2].upper() + ":\\" + "\\".join(parts[3:])
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _export_residuals_csv(self) -> None:
        case = self._case()
        if case is None:
            return
        log = self.ctx.log_parser.result()
        if not log.steps:
            logs = sorted((case / "logs").glob("*.log"),
                          key=lambda p: p.stat().st_mtime, reverse=True) if (case / "logs").is_dir() else []
            if logs:
                log = parse_log_text(logs[0].read_text(encoding="utf-8", errors="replace"))
        if not log.steps:
            self.action_status.set_text("No solver data found to export (run the case first).", "warning")
            return
        default = str(case / "residuals.csv")
        chosen, _ = QFileDialog.getSaveFileName(self, "Export residuals CSV", default, "CSV (*.csv)")
        if not chosen:
            return
        fields = log.fields
        with open(chosen, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["time"] + [f"{f}_initial" for f in fields] + ["courant_max"])
            for step in log.steps:
                row = [step.time]
                row += [step.residuals[f].initial if f in step.residuals else "" for f in fields]
                row.append(step.courant_max if step.courant_max is not None else "")
                writer.writerow(row)
        self.action_status.set_text(f"Wrote {chosen}", "success")

    def _export_coeffs_csv(self) -> None:
        case = self._case()
        if case is None:
            return
        for dat in find_fo_files(case, "forceCoeffs"):
            series = parse_force_coeffs_dat(dat)
            if series:
                default = str(case / "forceCoeffs.csv")
                chosen, _ = QFileDialog.getSaveFileName(
                    self, "Export coefficients CSV", default, "CSV (*.csv)")
                if not chosen:
                    return
                names = list(series)
                length = max(len(v) for v in series.values())
                with open(chosen, "w", newline="", encoding="utf-8") as handle:
                    writer = csv.writer(handle)
                    writer.writerow(names)
                    for i in range(length):
                        writer.writerow([series[n][i] if i < len(series[n]) else "" for n in names])
                self.action_status.set_text(f"Wrote {chosen}", "success")
                return
        self.action_status.set_text(
            "No forceCoeffs output found — enable the forceCoeffs function object in Case Setup.",
            "warning",
        )
