"""Shared application context: settings, environment state, jobs, signals."""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from openfoam_gui import __version__
from openfoam_gui.casegen.logparse import LogParser
from openfoam_gui.casegen.meshcheck import MeshQuality
from openfoam_gui.casegen.spec import CaseConfig
from openfoam_gui.core.openfoam import DetectionReport, TargetEnvironment
from openfoam_gui.core.settings import Settings, SettingsStore, add_recent_case
from openfoam_gui.core.workspace import ensure_workspace, list_cases
from openfoam_gui.ui.jobbridge import JobBridge, StreamingJob


class ContextSignals(QObject):
    environment_changed = Signal(object)  # DetectionReport | None
    case_changed = Signal(object)  # Path | None
    config_changed = Signal(object)  # CaseConfig | None
    mesh_quality_changed = Signal(object)  # MeshQuality | None
    log_changed = Signal()
    job_started = Signal(str, str)  # job_id, description
    job_finished = Signal(str, object)  # job_id, ProcessResult
    job_line = Signal(str, str, str)  # job_id, line, stream
    status_message = Signal(str)
    navigate_to = Signal(str)  # page key, e.g. 'models'
    validation_done = Signal(object)  # ValidationReport


@dataclass
class ShellTarget:
    """How to execute OpenFOAM commands (native Linux or Windows→WSL2)."""

    kind: str  # 'linux' | 'wsl'
    wsl_distro: str | None = None

    def to_target(self, bashrc: str = "/opt/openfoam14/etc/bashrc") -> TargetEnvironment:
        return TargetEnvironment(kind=self.kind, distro=self.wsl_distro, bashrc=bashrc)


class AppContext:
    def __init__(self, settings_store: SettingsStore | None = None):
        self.settings_store = settings_store or SettingsStore()
        self.settings: Settings = self.settings_store.load()
        from openfoam_gui.core.platform_info import host_platform

        self.host = host_platform()
        self.signals = ContextSignals()
        self.bridge = JobBridge()
        self.bridge.finished.connect(self._on_bridge_finished)

        # Notification centre: persisted history + a single publish point. Every
        # feature that reports an outcome (provisioning, runs, WSL repair,
        # imports) goes through this, so nothing can silently "succeed".
        from openfoam_gui.core.notifications import NotificationCenter, history_path

        self.notifications = NotificationCenter(history_path())
        self.notifications.load()

        self.detection: DetectionReport | None = None
        self.selected_distro: str | None = None  # Windows: chosen WSL distro
        self.mesh_quality: MeshQuality | None = None
        self.current_case: Path | None = None
        self.case_config: CaseConfig | None = None
        self.log_parser = LogParser()
        self.last_log_path: Path | None = None
        self.last_run_result = None
        self.last_validation = None
        self.last_paraview_launched = False
        self._jobs: dict[str, StreamingJob] = {}
        self._job_counter = 0
        self._cases_cache: list[Path] | None = None

    # -------------------------------------------------------- notifications
    def notify(self, title: str, body: str = "", level: str = "info",
               source: str = "", action_label: str = "",
               action=None, collapse: bool = True):
        """Publish a user-facing event. See core.notifications for the rules."""
        return self.notifications.notify(
            title, body=body, level=level, source=source,
            action_label=action_label, action=action, collapse=collapse,
        )

    # ------------------------------------------------------------ settings
    def save_settings(self) -> None:
        self.settings_store.save(self.settings)

    def workspace(self) -> Path:
        return ensure_workspace(self.settings.workspace)

    def known_cases(self, refresh: bool = False) -> list[Path]:
        if self._cases_cache is None or refresh:
            self._cases_cache = list_cases(self.settings.workspace)
        return self._cases_cache

    def is_windows_host(self) -> bool:
        return bool(getattr(self.host, "is_windows", False))

    # ------------------------------------------------------------- target
    def shell_target(self) -> ShellTarget:
        if self.is_windows_host():
            return ShellTarget("wsl", self.selected_distro)
        return ShellTarget("linux", None)

    def target_environment(self) -> TargetEnvironment:
        return self.shell_target().to_target()

    def environment_ready(self) -> bool:
        return bool(
            self.detection
            and self.detection.v14_ok
            and not self.detection.missing_tools
        )

    # --------------------------------------------------------------- jobs
    def start_job(
        self,
        description: str,
        argv: list[str],
        *,
        cwd: str | None = None,
        timeout_s: float | None = None,
        log_file: str | None = None,
        stdin_text: str | None = None,
    ) -> str:
        self._job_counter += 1
        job_id = f"job{self._job_counter}"
        job = StreamingJob(job_id, description)
        job.line.connect(self._on_job_line)
        job.finished.connect(self._on_streaming_finished)
        self._jobs[job_id] = job

        from openfoam_gui.core.runner import JobOptions

        class _LogTap:
            """tee job output into a log file when configured."""

            def __init__(self, path):
                self.handle = open(path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 — lifetime managed by close()


            def write(self, line, stream):
                with contextlib.suppress(ValueError, OSError):
                    self.handle.write(f"[{stream}] {line}\n")

            def close(self):
                with contextlib.suppress(OSError):
                    self.handle.close()

        self.signals.job_started.emit(job_id, description)
        options = JobOptions(timeout_s=timeout_s, cwd=cwd, stdin_text=stdin_text)
        job.start(argv, options)
        if log_file:
            # tees are appended by _on_job_line via _log_taps
            self._log_taps = getattr(self, "_log_taps", {})
            self._log_taps[job_id] = _LogTap(log_file)
        return job_id

    def job_description(self, job_id: str) -> str:
        job = self._jobs.get(job_id)
        return job.description if job else job_id

    def cancel_job(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job:
            job.cancel()

    def is_job_running(self) -> bool:
        return any(job.process and job.process.is_running() for job in self._jobs.values())

    # ------------------------------------------------------------ internals
    def _on_streaming_finished(self, job_id: str, result) -> None:
        tap = getattr(self, "_log_taps", {}).pop(job_id, None)
        if tap:
            tap.close()
        self.last_run_result = result
        self._jobs.pop(job_id, None)
        self.signals.job_finished.emit(job_id, result)

    def _on_bridge_finished(self, job_id: str, result) -> None:
        self.signals.job_finished.emit(job_id, result)

    def _on_job_line(self, job_id: str, line: str, stream: str) -> None:
        # tap file logging
        taps = getattr(self, "_log_taps", {})
        tap = taps.get(job_id)
        if tap:
            tap.write(line, stream)
        # feed the incremental solver-log parser when line looks like solver output
        with contextlib.suppress(Exception):
            # the incremental log parser is best effort; never break a run
            self.log_parser.feed(line)
        self.signals.job_line.emit(job_id, line, stream)

    # ---------------------------------------------------------------- case
    def set_case(self, path: Path | None) -> None:
        self.current_case = path
        if path is not None:
            self.settings = add_recent_case(self.settings, str(path))
            self.save_settings()
        self._cases_cache = None
        self.signals.case_changed.emit(path)

    def set_config(self, cfg) -> None:
        self.case_config = cfg
        self.signals.config_changed.emit(cfg)

    def set_detection(self, report) -> None:
        self.detection = report
        self.signals.environment_changed.emit(report)

    def load_case_config(self, case_dir: Path):
        from openfoam_gui.casegen.generator import load_case_config

        cfg = load_case_config(case_dir)
        if cfg is not None:
            self.case_config = cfg
            self.signals.config_changed.emit(cfg)
        return cfg

    def write_run_log_path(self, case_dir: Path) -> Path:
        logs = case_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        return logs / f"openfoam-gui-{stamp}.log"

    def export_json(self, path, obj) -> None:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(obj, handle, indent=2, default=str)

    @staticmethod
    def version() -> str:
        return __version__
