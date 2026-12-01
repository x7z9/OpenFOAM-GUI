"""Post-processing page: results inventory, coefficients summary, export/open tools."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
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


WORKFLOW_SHOTS = [
    ("environment", "Step 1 — Environment & Runtime"),
    ("case", "Step 2 — Case Setup"),
    ("mesh", "Step 3 — Geometry & Mesh"),
    ("models", "Step 4 — Models & Boundary Conditions"),
    ("validation", "Step 5 — Validation"),
    ("run", "Step 6 — Run"),
    ("monitor", "Step 7 — Monitor"),
    ("post", "Step 8 — Post-processing & Export"),
]


class ProjectReportMixin:
    """Complete-project-report download: session extras + step screenshots."""

    def _report_extras(self) -> dict[str, list[tuple[str, str]]]:
        ctx = self.ctx
        rows: list[tuple[str, str]] = []

        try:
            env_ready = bool(ctx.environment_ready())
        except Exception:
            env_ready = False
        rows.append((
            "Environment",
            "ready — OpenFOAM Foundation v14 verified" if env_ready
            else "not verified in this session",
        ))

        cfg = getattr(ctx, "case_config", None)
        if cfg is not None:
            rows.append((
                "Case configuration",
                f"{cfg.name} · {cfg.simulation_type} · {cfg.ras_model} · "
                f"{'steady' if cfg.run.steady else 'transient'} · "
                f"endTime {cfg.run.end_time:g} · deltaT {cfg.run.delta_t:g} · "
                f"writeInterval {cfg.run.write_interval} · "
                f"fluid ν {cfg.nu():.3g} m²/s",
            ))
        else:
            rows.append(("Case configuration", "not loaded this session"))

        mq = getattr(ctx, "mesh_quality", None)
        if mq is not None:
            rows.append((
                "Mesh (checkMesh)",
                f"cells {mq.n_cells} · points {mq.n_points} · faces {mq.n_faces} · "
                f"max non-orthogonality {mq.max_non_orthogonality} · "
                f"max skewness {mq.max_skewness} · mesh_ok {mq.mesh_ok}",
            ))
        else:
            rows.append(("Mesh (checkMesh)", "not checked this session"))

        vr = getattr(ctx, "last_validation", None)
        rows.append(("Validation", vr.verdict if vr is not None else "not run this session"))

        rr = getattr(ctx, "last_run_result", None)
        if rr is not None:
            rows.append((
                "Last run",
                f"succeeded {rr.succeeded} · returncode {rr.returncode} · "
                f"duration {rr.duration_s:.1f} s",
            ))
        else:
            rows.append(("Last run", "not run this session"))

        log = getattr(getattr(ctx, "log_parser", None), "log", None)
        steps = len(getattr(log, "steps", []) or [])
        rows.append((
            "Monitor",
            f"{steps} time levels parsed by the live monitor" if steps
            else "no monitor data this session",
        ))
        return {"OpenFOAM GUI session (captured at report time)": rows}

    def _capture_step_screenshots(self) -> tuple[list[tuple[str, bytes]], list[str]]:
        """Grab the main window on each workflow step. Returns (shots, missing)."""
        window = self.window()
        pages = getattr(window, "pages", None)
        navigate = getattr(window, "navigate_to", None)
        if not isinstance(pages, dict) or not callable(navigate):
            return [], ["all steps — main window not accessible from this widget"]

        current_key = None
        try:
            stack = getattr(window, "stack", None)
            if stack is not None:
                current = stack.currentWidget()
                current_key = next((key for key, page in pages.items() if page is current), None)
        except Exception:
            current_key = None

        shots: list[tuple[str, bytes]] = []
        missing: list[str] = []
        for key, caption in WORKFLOW_SHOTS:
            try:
                navigate(key)
                QApplication.processEvents()
                QApplication.processEvents()
                pixmap = window.grab()
                if pixmap.isNull():
                    missing.append(caption)
                    continue
                buffer = QBuffer()
                buffer.open(QBuffer.OpenModeFlag.WriteOnly)
                pixmap.save(buffer, "PNG")
                shots.append((caption, bytes(buffer.data())))
                buffer.close()
            except Exception as exc:
                missing.append(f"{caption} ({exc})")
        try:
            navigate(current_key or "post")
            QApplication.processEvents()
        except Exception:  # noqa: S110 — restoring the previous page is best-effort
            pass
        return shots, missing

    def _download_complete_report(self) -> None:
        case = self.ctx.current_case
        if case is None:
            self.project_status.set_text("No case is open — create or open one first.", "warning")
            return
        default_dir = Path(case) / "reports"
        try:
            default_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            default_dir = Path(case)
        suggestion = str(default_dir / f"{Path(case).name}-complete-report.html")
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save complete project report", suggestion, "HTML files (*.html)")
        if not chosen:
            return
        self.project_status.set_text("Building report — capturing screenshots…", "info")
        shots, missing = self._capture_step_screenshots()
        notes = [f"Screenshot not captured: {item}" for item in missing]
        try:
            from openfoam_gui.core import project_report

            out = project_report.write_project_report(
                Path(case),
                Path(chosen),
                extras=self._report_extras(),
                screenshots=shots,
                notes=notes,
            )
        except Exception as exc:
            self.project_status.set_text(f"Report failed: {exc}", "danger")
            return
        try:
            size_kb = out.stat().st_size / 1024.0
            size_note = f"{size_kb:.0f} KB"
        except OSError:
            size_note = "size unknown"
        shots_note = f"{len(shots)} screenshots" if shots else "no screenshots"
        self.project_status.set_text(
            f"Saved {size_note} · {shots_note} → {out}", "success")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))


class PostPage(ProjectReportMixin, QScrollArea):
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

        # ------------------------------------- complete project report
        project_card = Card("Complete project report")
        project_desc = QLabel(
            "One self-contained HTML download with the whole project — input details, "
            "main parameters, the OpenFOAM case structure with property types, boundary "
            "conditions, mesh summary, residual/force charts, a full file inventory and "
            "screenshots of all eight workflow steps. Opens in any browser, prints to PDF "
            "cleanly, needs no network."
        )
        project_desc.setWordWrap(True)
        project_desc.setStyleSheet("font-size: 11px; color:#475569;")
        project_card.add_widget(project_desc)
        project_row = QHBoxLayout()
        self.project_report_btn = QPushButton("📄 Download complete project report (HTML)…")
        self.project_report_btn.setObjectName("primary")
        self.project_report_btn.setToolTip(
            "Builds one self-contained HTML file: inputs, parameters, case structure, "
            "boundary conditions, mesh, results, file inventory and screenshots of every step."
        )
        self.project_report_btn.clicked.connect(self._download_complete_report)
        project_row.addWidget(self.project_report_btn)
        project_row.addStretch(1)
        project_card.add_layout(project_row)
        self.project_status = Banner("", "info")
        project_card.add_widget(self.project_status)
        layout.addWidget(project_card)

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

