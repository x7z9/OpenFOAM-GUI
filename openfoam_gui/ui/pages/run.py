"""Run page: serial/parallel execution with live output, cancel and timeout."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen.validator import validate_case
from openfoam_gui.core.commands import OpenFoamCommand
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.console import ConsoleWidget


def _notify(ctx, title: str, body: str, level: str, source: str = "",
            action_label: str = "", action=None) -> None:
    """Publish a run event when the context supports notifications."""
    notify = getattr(ctx, "notify", None)
    if callable(notify):
        notify(title, body, level, source=source,
               action_label=action_label, action=action)


class RunPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._job_id: str | None = None
        self._step = ""
        self._steps: list[tuple[str, str, list[str]]] = []  # label, tool, args
        self._step_index = 0

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(12)

        layout.addWidget(PageHeader(
            "Run",
            "Execute the case with the Foundation v14 toolchain. Pre-flight validation runs "
            "first; mesh presence is checked; output streams live; cancellation is always "
            "available.",
        ))

        self.no_case = Banner("No case is open — create or open one first.", "warning")
        layout.addWidget(self.no_case)

        # ------------------------------------------------------- run config
        config_card = Card("Execution")
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(10)
        self.cores = QSpinBox()
        self.cores.setRange(1, 64)
        self.cores.setValue(self.ctx.settings.default_cores)
        self.cores.setToolTip(
            "1 = serial foamRun. > 1 = decomposePar, mpirun -np N foamRun -parallel, then reconstructPar")
        form.addRow("Processor subdomains", self.cores)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(1, 168)
        self.timeout_spin.setValue(max(1, self.ctx.settings.job_timeout_s // 3600))
        self.timeout_spin.setSuffix(" h")
        form.addRow("Hard timeout per step", self.timeout_spin)
        self.force_decompose = QCheckBox("Force decomposePar (-force) to overwrite processor dirs")
        self.force_decompose.setChecked(True)
        form.addRow(self.force_decompose)
        self.run_anyway = QCheckBox("Run despite pre-flight validation errors (not recommended)")
        form.addRow(self.run_anyway)
        config_card.add_layout(form)

        button_row = QHBoxLayout()
        self.start_btn = QPushButton("Start run")
        self.start_btn.setObjectName("success")
        self.start_btn.clicked.connect(self._start)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        self.monitor_btn = QPushButton("Open live monitor →")
        self.monitor_btn.setObjectName("link")
        self.monitor_btn.clicked.connect(lambda: self.ctx.signals.navigate_to.emit("monitor"))
        button_row.addWidget(self.start_btn)
        button_row.addWidget(self.cancel_btn)
        button_row.addStretch(1)
        button_row.addWidget(self.monitor_btn)
        config_card.add_layout(button_row)
        self.run_banner = Banner("", "info")
        config_card.add_widget(self.run_banner)
        self.step_label = QLabel("")
        self.step_label.setStyleSheet("font-size: 11px; color:#64748b; font-family: monospace;")
        config_card.add_widget(self.step_label)
        layout.addWidget(config_card)

        # ------------------------------------------------------------ console
        console_card = Card("Solver output (live)")
        self.console = ConsoleWidget()
        self.console.setMinimumHeight(180)
        tools_row = QHBoxLayout()
        tools_row.addStretch(1)
        self.wrap_toggle = QCheckBox("Wrap lines")
        self.wrap_toggle.toggled.connect(
            lambda v: self.console.setLineWrapMode(
                QPlainTextEdit.LineWrapMode.WidgetWidth if v else QPlainTextEdit.LineWrapMode.NoWrap))
        self.autoscroll = QCheckBox("Auto-scroll")
        self.autoscroll.setChecked(True)
        self.autoscroll.toggled.connect(self.console.set_auto_scroll)
        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(self.console.copy_all)
        save_btn = QPushButton("Save log…")
        save_btn.clicked.connect(self._save_log)
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self.console.clear)
        for w in (self.wrap_toggle, self.autoscroll, copy_btn, save_btn, clear_btn):
            tools_row.addWidget(w)
        console_card.add_layout(tools_row)
        console_card.add_widget(self.console, 1)
        layout.addWidget(console_card, 1)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet("font-size: 12px; color:#334155;")
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.summary_label)

        self.ctx.signals.job_line.connect(self._on_job_line)
        self.ctx.signals.job_finished.connect(self._on_job_finished)
        self.ctx.signals.case_changed.connect(self._on_case_changed)
        self._on_case_changed(self.ctx.current_case)

    # -------------------------------------------------------------- helpers
    def _on_case_changed(self, path) -> None:
        self.no_case.setVisible(path is None)

    def _preflight(self, case: Path) -> tuple[bool, str]:
        problems: list[str] = []
        mesh_points = case / "constant" / "polyMesh" / "points"
        processor_dirs = list(case.glob("processor*/constant/polyMesh/points"))
        if not mesh_points.is_file() and not processor_dirs:
            problems.append(
                "No mesh found (constant/polyMesh/points missing). Run blockMesh on the "
                "Geometry & Mesh page first."
            )
        report = validate_case(case, mesh=self.ctx.mesh_quality)
        errors = [f.message for f in report.errors]
        if errors:
            problems.append(f"Validation reports {len(errors)} error(s):\n  - " + "\n  - ".join(errors[:8]))
        return (not problems, "\n\n".join(problems))

    def _command(self, tool: str, args: list[str], case: Path):
        cmd = OpenFoamCommand(tool, args, case_dir=str(case))
        return cmd.argv_and_cwd(is_windows=self.ctx.is_windows_host(),
                                wsl_distro=self.ctx.selected_distro)

    # --------------------------------------------------------------- start
    def _start(self) -> None:
        case = self.ctx.current_case
        if case is None or not case.is_dir():
            self.run_banner.set_text("Open a case first.", "warning")
            return

        ok, problems = self._preflight(case)
        if not ok and not self.run_anyway.isChecked():
            self.run_banner.set_text(
                "Pre-flight checks failed — resolve them, or tick 'Run despite errors'.\n\n" + problems,
                "danger",
            )
            return
        if not ok:
            self.console.append_system("PRE-FLIGHT PROBLEMS OVERRIDDEN BY USER:\n" + problems)

        if self.ctx.is_windows_host() and not self.ctx.selected_distro:
            self.run_banner.set_text(
                "No WSL2 distro is selected — pick one on the Environment page.", "warning"
            )
            return

        n = self.cores.value()
        if n > 1:
            if not self._mpi_available(case):
                self.run_banner.set_text(
                    "mpirun was not detected inside the target. Parallel runs need OpenMPI "
                    "(Foundation package dependency) — check the Environment page.",
                    "danger",
                )
                return
            decomp_args = ["-force"] if self.force_decompose.isChecked() else []
            self._steps = [
                ("decomposePar", "decomposePar", decomp_args),
                (f"mpirun -np {n} foamRun -parallel", "mpirun",
                 ["-np", str(n), "foamRun", "-parallel"]),
                ("reconstructPar", "reconstructPar", []),
            ]
        else:
            self._steps = [("foamRun", "foamRun", [])]
        self._step_index = 0

        # fresh log for this run
        self.ctx.log_parser = type(self.ctx.log_parser)()
        self.console.append_system(f"Run started — case: {case}")
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.summary_label.setText("")
        self._launch_step(case)

    def _mpi_available(self, case: Path) -> bool:
        det = self.ctx.detection
        if det is None:
            return True  # be permissive; the mpirun error will surface in console
        return bool(det.tools.get("mpirun"))

    def _launch_step(self, case: Path) -> None:
        label, tool, args = self._steps[self._step_index]
        self._step = label
        self.step_label.setText(f"step {self._step_index + 1}/{len(self._steps)}: {label}")
        self.console.append_system(f"$ {label}")
        argv, cwd = self._command(tool, args, case)
        log_path = self.ctx.write_run_log_path(case) if self._step_index == 0 else None
        self._job_id = self.ctx.start_job(
            label, argv, cwd=cwd,
            timeout_s=self.timeout_spin.value() * 3600,
            log_file=str(log_path) if log_path else None,
        )
        self.ctx.last_log_path = log_path
        self.run_banner.set_text(f"Running {label} …", "info")

    # --------------------------------------------------------------- finish
    def _on_job_line(self, job_id: str, line: str, stream: str) -> None:
        if job_id == self._job_id:
            self.console.append_line(line, stream)

    def _on_job_finished(self, job_id: str, result) -> None:
        if job_id != self._job_id:
            return
        case = self.ctx.current_case
        rc = getattr(result, "returncode", None)
        timed_out = getattr(result, "timed_out", False)
        cancelled = getattr(result, "cancelled", False)
        duration = getattr(result, "duration_s", 0.0)
        ok = getattr(result, "succeeded", False)

        if not ok:
            self._finish_cleanup()
            reason = "timed out" if timed_out else ("cancelled by user" if cancelled else f"exit code {rc}")
            tail = (getattr(result, "stdout", "") or "")[-3000:]
            self.run_banner.set_text(
                f"Step '{self._step}' {reason}. Last output:\n{tail.strip()[:1500]}",
                "danger",
            )
            self.console.append_system(f"✗ step failed: {self._step} ({reason})")
            self.summary_label.setText(f"Run ended: {self._step} {reason}.")
            _notify(
                self.ctx, f"Run failed: {self._step}",
                f"{reason}. The case is unchanged; open Run to retry or read the console.",
                "error", source="run",
                action_label="Open Run", action=lambda: self.ctx.signals.navigate_to.emit("run"),
            )
            return

        self.console.append_system(f"✓ {self._step} completed in {duration:.1f}s")
        self._step_index += 1
        if self._step_index < len(self._steps):
            self._launch_step(case)  # chain next step
            return

        self._finish_cleanup()
        log = self.ctx.log_parser.result()
        co = log.max_courant
        finals = log.final_residuals
        residual_note = ", ".join(f"{k}={v:.2e}" for k, v in sorted(finals.items())) or "n/a"
        self.run_banner.set_text(
            f"Run completed. Steps: {len(self._steps)}. Max Courant: "
            f"{co:.2f} — final residuals: {residual_note}. Open the Monitor page for plots."
            if co is not None else
            f"Run completed. Steps: {len(self._steps)}. Final residuals: {residual_note}.",
            "success",
        )
        _notify(
            self.ctx, "Solver run finished",
            f"{len(self._steps)} step(s) completed in {duration:.0f}s."
            + (f" Max Courant {co:.2f}." if co is not None else ""),
            "success", source="run",
            action_label="Open Monitor",
            action=lambda: self.ctx.signals.navigate_to.emit("monitor"),
        )
        self.summary_label.setText(
            f"Case: {case}\nLog: {self.ctx.last_log_path}\n"
            f"Iterations parsed: {len(log.steps)}  ·  ended cleanly: {log.ended_ok}  ·  "
            f"execution time: {log.execution_time_s if log.execution_time_s is not None else 'n/a'} s"
        )

    def _finish_cleanup(self) -> None:
        self._job_id = None
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.step_label.setText("")

    def _cancel(self) -> None:
        if self._job_id:
            self.ctx.cancel_job(self._job_id)
            self.console.append_system(
                "Cancel requested — the process will receive SIGTERM, then SIGKILL if needed.")

    def _save_log(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        default = str((self.ctx.current_case or Path(".")) / "run-console.log")
        chosen, _ = QFileDialog.getSaveFileName(self, "Save console log", default, "Text files (*.log)")
        if chosen:
            self.console.save_to(chosen)
