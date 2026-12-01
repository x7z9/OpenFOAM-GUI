"""Environment & Runtime page: detect / install / verify OpenFOAM Foundation v14."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import provision
from openfoam_gui.core.openfoam import (
    TargetEnvironment,
    detect,
    official_install_steps,
    sudo_noninteractive_works,
)
from openfoam_gui.core.wsl import list_distros
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.cards import StatTile

REFERENCE_URLS = {
    "Ubuntu install": "https://openfoam.org/download/14-ubuntu/",
    "Windows / WSL2": "https://openfoam.org/download/windows/",
    "OpenFOAM v14": "https://openfoam.org/version/14/",
}


class EnvironmentPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 10, 22, 10)
        layout.setSpacing(8)

        layout.addWidget(PageHeader(
            "Environment & Runtime",
            "Detect, install and verify the official OpenFOAM Foundation v14 — "
            "native Linux, or WSL2 + Ubuntu on Windows.",
        ))

        # ---------------------------------------------------------- host card
        host_card = Card("Execution target")
        host_form = QHBoxLayout()
        host_form.setHorizontalSpacing(14)
        host_form.setVerticalSpacing(6)
        caption_style = (
            "font-size: 11px; color:#64748b; letter-spacing: 0.04em;"
            " text-transform: uppercase;"
        )
        host_caption = QLabel("Host platform")
        host_caption.setStyleSheet(caption_style)
        self.host_value = QLabel(f"{ctx.host.detail} ({ctx.host.release})")
        self.host_value.setStyleSheet("color:#0f172a; font-weight:600;")
        target_caption = QLabel("OpenFOAM target")
        target_caption.setStyleSheet(caption_style)
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(220)
        refresh_btn = QPushButton("Refresh distros")
        refresh_btn.setToolTip("Re-enumerate WSL distributions (Windows only)")
        refresh_btn.clicked.connect(self._populate_distros)
        host_form.addWidget(host_caption)
        host_form.addWidget(self.host_value)
        host_form.addSpacing(10)
        host_form.addWidget(target_caption)
        host_form.addWidget(self.target_combo, 1)
        if ctx.is_windows_host():
            host_form.addWidget(refresh_btn)
        host_card.add_layout(host_form)

        self.wsl_help = QLabel(
            "No WSL2 Ubuntu distribution found. The Foundation's supported Windows route is:  "
            "open an elevated Command Prompt and run  wsl --install -d Ubuntu-24.04  — then install "
            "OpenFOAM 14 inside Ubuntu (see below). WSL version must be 2 (check with  wsl -l -v )."
        )
        self.wsl_help.setWordWrap(True)
        self.wsl_help.setStyleSheet("color:#92400e; background:#fffbeb; border:1px solid #fde68a; "
                                    "border-radius:8px; padding:10px; font-size:12px;")
        self.wsl_help.setVisible(False)
        host_card.add_widget(self.wsl_help)

        self.wsl_install_button = QPushButton(
            "Install WSL2 + Ubuntu 24.04 automatically (admin rights, one reboot)")
        self.wsl_install_button.setObjectName("primary")
        self.wsl_install_button.setToolTip(
            "Runs the official 'wsl --install -d Ubuntu-24.04' under elevation (UAC prompt). "
            "Enables WSL2 + Virtual Machine Platform, installs the kernel and the distro — "
            "nothing downloads manually. Reopen the app after the reboot: OpenFOAM installs itself."
        )
        self.wsl_install_button.clicked.connect(self._start_wsl_install)
        self.wsl_install_button.setVisible(False)
        host_card.add_widget(self.wsl_install_button)
        layout.addWidget(host_card)

        # ------------------------------------------------------ detection card
        detect_card = Card("OpenFOAM Foundation v14 — verification",
                           "Verifies /opt/openfoam14/etc/bashrc · "
                           "WM_PROJECT_VERSION = 14 · probes shown verbatim.")
        self.detect_button = QPushButton("Detect OpenFOAM 14")
        self.detect_button.setObjectName("primary")
        self.detect_button.clicked.connect(self._run_detection)
        detect_row = QHBoxLayout()
        detect_row.addWidget(self.detect_button)
        detect_row.addStretch(1)
        detect_card.add_layout(detect_row)

        self.verdict_banner = Banner("", "info")
        detect_card.add_widget(self.verdict_banner)

        facts = QGridLayout()
        facts.setHorizontalSpacing(24)
        facts.setVerticalSpacing(8)
        self.tile_version = StatTile("WM_PROJECT_VERSION")
        self.tile_os = StatTile("Platform")
        self.tile_cores = StatTile("CPU cores")
        self.tile_bashrc = StatTile("bashrc")
        for i, tile in enumerate((self.tile_version, self.tile_os, self.tile_cores, self.tile_bashrc)):
            facts.addWidget(tile, 0, i)
        detect_card.add_layout(facts)

        self.tools_table = QTableWidget(0, 2)
        self.tools_table.setHorizontalHeaderLabels(["Tool", "Resolved path"])
        self.tools_table.verticalHeader().setVisible(False)
        self.tools_table.horizontalHeader().setStretchLastSection(True)
        self.tools_table.setMinimumHeight(96)
        self.tools_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        detect_card.add_widget(self.tools_table, 1)

        self.issues_box = QPlainTextEdit()
        self.issues_box.setReadOnly(True)
        self.issues_box.setPlaceholderText("Issues will appear here…")
        self.issues_box.setMaximumHeight(120)
        self.issues_box.setVisible(False)
        detect_card.add_widget(self.issues_box)

        self.probes_box = QPlainTextEdit()
        self.probes_box.setReadOnly(True)
        self.probes_box.setPlaceholderText("Raw probe transcripts (shown verbatim)…")
        self.probes_box.setMaximumHeight(140)
        self.probes_box.setVisible(False)
        detect_card.add_widget(self.probes_box)
        layout.addWidget(detect_card, 1)

        # -------------------------------------------------------- install card
        self.install_card = Card(
            "Install OpenFOAM 14 (official Foundation packages)",
            "Exact commands from openfoam.org — refuses anything else; sudo only with your approval.",
        )
        steps = official_install_steps()
        steps_text = "\n".join(f"{i + 1}. {step.title}\n     {step.command}" for i, step in enumerate(steps))
        self.steps_view = QPlainTextEdit()
        self.steps_view.setReadOnly(True)
        self.steps_view.setPlainText(steps_text)
        mono = QFont("DejaVu Sans Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSizeF(9.5)
        self.steps_view.setFont(mono)
        # no scrollbars — the full official command list is always visible
        self.steps_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.steps_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        doc_lines = steps_text.count("\n") + 1
        self.steps_view.setFixedHeight(doc_lines * 15 + 14)
        self.install_card.add_widget(self.steps_view)

        install_row = QHBoxLayout()
        self.copy_button = QPushButton("Copy all commands")
        self.copy_button.clicked.connect(self._copy_steps)
        self.install_button = QPushButton("Install with sudo (non-interactive)")
        self.install_button.setObjectName("primary")
        self.install_button.setToolTip(
            "Runs the steps with sudo -n. Requires passwordless sudo (sudo configuration); "
            "otherwise copy the commands into a terminal and run them there."
        )
        self.install_button.clicked.connect(self._run_install)
        self.install_log = QPlainTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setMaximumHeight(160)
        self.install_log.setVisible(False)
        install_row.addWidget(self.copy_button)
        install_row.addWidget(self.install_button)
        install_row.addStretch(1)
        self.install_card.add_layout(install_row)
        self.install_card.add_widget(self.install_log)
        layout.addWidget(self.install_card)

        # ----------------------------------------------------------- references
        refs_row = QHBoxLayout()
        refs_row.setContentsMargins(4, 0, 4, 0)
        refs_caption = QLabel("Official references")
        refs_caption.setStyleSheet(caption_style)
        refs_row.addWidget(refs_caption)
        for label, url in REFERENCE_URLS.items():
            btn = QPushButton(label)
            btn.setObjectName("link")
            btn.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            refs_row.addWidget(btn)
        refs_row.addStretch(1)
        layout.addLayout(refs_row)

        ctx.signals.environment_changed.connect(self._apply_detection)
        self.ctx.bridge.finished.connect(self._on_detect_finished)
        self._detect_pending = False
        self._auto_provision_attempted = False
        self._auto_provision_job_id: str | None = None
        self._wsl_install_job_id: str | None = None
        self._populate_distros()

    # ------------------------------------------------------------------ logic
    def _target(self) -> TargetEnvironment:
        if self.ctx.is_windows_host():
            distro = self.target_combo.currentData() or None
            self.ctx.selected_distro = distro
            return TargetEnvironment(kind="wsl", distro=distro)
        return TargetEnvironment(kind="linux")

    def _populate_distros(self) -> None:
        combo = self.target_combo
        combo.blockSignals(True)
        combo.clear()
        if self.ctx.is_windows_host():
            distros, error = list_distros()
            wsl2 = [d for d in distros if d.is_wsl2]
            if wsl2:
                default_index = 0
                for i, distro in enumerate(wsl2):
                    label = f"{distro.name}  (WSL {distro.wsl_version}, {distro.state})"
                    if distro.is_default:
                        label += "  — default"
                        default_index = i
                    combo.addItem(label, distro.name)
                # Windows: preselect the default (or first) WSL2 distro so the
                # runtime is usable — and auto-provisionable — without clicks.
                combo.setCurrentIndex(default_index)
                self.wsl_help.setVisible(False)
                self.wsl_install_button.setVisible(False)
            else:
                combo.addItem("No WSL2 distro found", None)
                self.wsl_help.setVisible(True)
                self.wsl_install_button.setVisible(True)
        else:
            combo.addItem("Native Linux", None)
            combo.setEnabled(False)
            self.wsl_help.setVisible(False)
        combo.blockSignals(False)

    def _run_detection(self) -> None:
        target = self._target()
        self.detect_button.setEnabled(False)
        self.detect_button.setText("Detecting…")
        self.verdict_banner.set_text("Probing the target for OpenFOAM Foundation v14…", "info")
        self._detect_pending = True
        self.ctx.bridge.run("detect", detect, target, 30.0)

    def _on_detect_finished(self, job_id: str, result) -> None:
        if job_id != "detect" or not self._detect_pending:
            return
        self._detect_pending = False
        self.detect_button.setEnabled(True)
        self.detect_button.setText("Detect OpenFOAM 14")
        if isinstance(result, Exception):
            self.verdict_banner.set_text(f"Detection failed to run: {result}", "danger")
            return
        self.ctx.set_detection(result)

    def _apply_detection(self, report) -> None:
        if report is None:
            return
        self.tile_version.set_value(report.version or "not found")
        self.tile_os.set_value(report.os_pretty or ("WSL2" if report.target.kind == "wsl" else "Linux"))
        self.tile_cores.set_value(report.hwcores or "?")
        self.tile_bashrc.set_value("found" if report.bashrc_present else "missing")

        self.tools_table.setRowCount(len(report.tools))
        for row, (tool, path) in enumerate(sorted(report.tools.items())):
            name_item = QTableWidgetItem(tool)
            path_item = QTableWidgetItem(path if path else "not found")
            path_item.setForeground(Qt.GlobalColor.darkGreen if path else Qt.GlobalColor.darkRed)
            self.tools_table.setItem(row, 0, name_item)
            self.tools_table.setItem(row, 1, path_item)
        self.tools_table.resizeColumnsToContents()

        issues = list(report.issues)
        if issues:
            self.issues_box.setPlainText("\n".join(f"• {issue}" for issue in issues))
            self.issues_box.setVisible(True)
        else:
            self.issues_box.clear()
            self.issues_box.setVisible(False)

        probe_text = []
        for probe in report.probes:
            probe_text.append(f"$ {probe.command}   (exit {probe.exit_code})\n{probe.output_tail}\n")
        self.probes_box.setPlainText("\n".join(probe_text))
        self.probes_box.setVisible(bool(probe_text))

        if report.v14_ok:
            missing = report.missing_tools
            if missing:
                self.verdict_banner.set_text(
                    "Foundation v14 is installed but these tools are missing from PATH: "
                    + ", ".join(missing)
                    + ". The base run workflow will still work; meshing/MPI steps need them.",
                    "warning",
                )
            else:
                self.verdict_banner.set_text(
                    "OpenFOAM Foundation v14 verified — environment is ready. "
                    "Proceed to Case Setup.",
                    "success",
                )
        elif report.bashrc_present:
            self.verdict_banner.set_text(
                "An OpenFOAM installation was found but it is NOT Foundation v14 — refusing to "
                "use it. See issues below.",
                "danger",
            )
        else:
            self.verdict_banner.set_text(
                "OpenFOAM Foundation v14 is not installed in this target. "
                "Use the install steps below.",
                "warning",
            )
        self.install_card.setVisible(not report.v14_ok)
        self._maybe_auto_provision(report)

    # ------------------------------------------------------- WSL bootstrap
    def _start_wsl_install(self, auto: bool = False) -> None:
        plan_ok, reason, argv = provision.wsl_install_plan()
        self.install_card.setVisible(True)
        if not plan_ok or argv is None:
            self.install_log.setVisible(True)
            self.install_log.setPlainText(
                "WSL2 + Ubuntu can only be installed on Windows with PowerShell available.\n\n"
                f"{reason}\n\n"
                "Manual route (elevated Command Prompt):\n"
                "  wsl --install -d Ubuntu-24.04\n"
                "Then reboot and open this app again."
            )
            return
        lead = ("Automatic setup (no WSL2 Ubuntu found) — installing it now. "
                if auto else "Installing WSL2 + Ubuntu 24.04. ")
        self.verdict_banner.set_text(
            lead + "A Windows elevation prompt (UAC) will ask for administrator approval.",
            "info",
        )
        self.wsl_install_button.setEnabled(False)
        self.wsl_install_button.setText("Waiting for UAC / installer…")
        self.install_log.setVisible(True)
        self.install_log.setPlainText(
            f"{reason}\n\n"
            "What happens next:\n"
            "1. Approve the UAC prompt (administrator).\n"
            "2. The elevated installer enables WSL2 + Virtual Machine Platform,\n"
            "   downloads the WSL2 kernel and Ubuntu 24.04, and registers the distro.\n"
            "3. Windows will ask for a REBOOT — you must reboot.\n"
            "4. Open this app after reboot: OpenFOAM 14 installs automatically (no password).\n"
        )
        self._wsl_install_job_id = self.ctx.start_job(
            "Install WSL2 + Ubuntu 24.04", argv, timeout_s=1800,
        )
        self.ctx.signals.job_finished.connect(self._on_wsl_install_finished)

    def _on_wsl_install_finished(self, job_id: str, result) -> None:
        if job_id != self._wsl_install_job_id:
            return
        self.ctx.signals.job_finished.disconnect(self._on_wsl_install_finished)
        self.wsl_install_button.setEnabled(True)
        self.wsl_install_button.setText(
            "Install WSL2 + Ubuntu 24.04 automatically (admin rights, one reboot)")
        code = getattr(result, "returncode", "?")
        if code == 0:
            msg = ("The elevated WSL installer finished. If Windows asked you to reboot, reboot now — "
                   "then open this app again; OpenFOAM 14 installs itself.")
            level = "success"
        else:
            msg = (f"The elevated WSL installer exited with code {code}. If the UAC prompt was declined, "
                   "run 'wsl --install -d Ubuntu-24.04' in an elevated Command Prompt yourself, reboot, "
                   "then open this app again.")
            level = "warning"
        self.verdict_banner.set_text(msg, level)
        self.install_log.appendPlainText("\n==> " + msg)

    # --------------------------------------------------- auto provisioning
    def auto_setup_if_needed(self) -> None:
        """Kick off v14 detection; the detection result may trigger an automatic
        install (once per session) when OpenFOAM Foundation v14 is missing."""
        self._run_detection()

    def _maybe_auto_provision(self, report) -> None:
        if report.v14_ok or self._auto_provision_attempted:
            return
        if not getattr(self.ctx.settings, "auto_provision_openfoam", True):
            return
        if provision.auto_provision_disabled():
            return
        target = report.target
        if target.kind == "wsl" and not target.distro:
            # Windows, no WSL2 distro at all → install WSL2 + Ubuntu itself (UAC).
            self._auto_provision_attempted = True
            self._start_wsl_install(auto=True)
            return
        self._auto_provision_attempted = True
        plan = provision.provision_plan(target)
        self.install_card.setVisible(True)
        if not plan.supported or plan.argv is None:
            self.install_log.setVisible(True)
            self.install_log.setPlainText(
                "OpenFOAM Foundation v14 was not found and could not be installed "
                f"automatically:\n\n{plan.reason}\n\n"
                "The exact official commands are shown above. After running them, "
                "click 'Detect OpenFOAM 14'."
            )
            return
        self.verdict_banner.set_text(
            "OpenFOAM Foundation v14 not found — installing automatically. "
            f"{plan.reason}",
            "info",
        )
        self.install_button.setEnabled(False)
        self.install_button.setText("Installing OpenFOAM 14…")
        self.install_log.setVisible(True)
        self.install_log.setPlainText(
            f"Automatic setup ({plan.elevation}): {plan.reason}\n"
            "Running the official openfoam.org install steps — this can take "
            "several minutes and may prompt for an administrator password.\n"
            "No other component on your system is modified.\n\n"
        )
        self._auto_provision_job_id = self.ctx.start_job(
            "Install OpenFOAM 14 (automatic)", plan.argv, timeout_s=2400,
        )
        self.ctx.signals.job_line.connect(self._on_install_line)
        self.ctx.signals.job_finished.connect(self._on_auto_provision_finished)

    def _on_auto_provision_finished(self, job_id: str, result) -> None:
        if job_id != self._auto_provision_job_id:
            return
        self.install_button.setEnabled(True)
        self.install_button.setText("Install with sudo (non-interactive)")
        code = getattr(result, "returncode", "?")
        note = (
            f"\n==> Automatic install finished with exit code {code}. "
            "Re-running detection…"
        )
        if code != 0:
            note += (
                "\nIf the administrator password was declined or the machine is offline, "
                "run the commands shown above in a terminal, then click 'Detect OpenFOAM 14'."
            )
        self.install_log.appendPlainText(note)
        self.ctx.signals.job_line.disconnect(self._on_install_line)
        self.ctx.signals.job_finished.disconnect(self._on_auto_provision_finished)
        self._run_detection()

    # -------------------------------------------------------------- install
    def _steps_text(self) -> str:
        return self.steps_view.toPlainText()

    def _copy_steps(self) -> None:
        commands = []
        for step in official_install_steps():
            prefix = "sudo " if step.privileged and not step.command.startswith("sudo") else ""
            commands.append(prefix + step.command)
        QApplication.clipboard().setText("\n".join(commands))

    def _run_install(self) -> None:
        target = self._target()
        if not sudo_noninteractive_works(target, timeout_s=8.0):
            self.install_log.setVisible(True)
            self.install_log.setPlainText(
                "Passwordless sudo is not available in this target.\n\n"
                "Open a terminal "
                + (f"inside WSL ({self.target_combo.currentData()})"
                   if target.kind == "wsl" else "on this machine")
                + " and run:\n\n"
                + self._copy_text()
                + "\n\nThen click 'Detect OpenFOAM 14' again."
            )
            return
        self.install_button.setEnabled(False)
        self.install_button.setText("Installing…")
        self.install_log.setVisible(True)
        self.install_log.clear()
        steps = official_install_steps()
        script_lines = ["set -e"]
        for step in steps:
            if step.note.startswith("Only needed"):
                continue  # 26.04-only step: skip silently unless user asked
            prefix = "sudo " if step.privileged and not step.command.startswith("sudo") else ""
            script_lines.append(f"echo '==> {step.title}'")
            script_lines.append(prefix + step.command)
        full_script = "; ".join(script_lines)
        argv = self._wsl_wrap(target, full_script)
        self.install_job = self.ctx.start_job(
            "Install OpenFOAM 14", argv, timeout_s=1800,
        )
        self.ctx.signals.job_line.connect(self._on_install_line)
        self.ctx.signals.job_finished.connect(self._on_install_finished)

    @staticmethod
    def _copy_text() -> str:
        lines = []
        for step in official_install_steps():
            prefix = "sudo " if step.privileged and not step.command.startswith("sudo") else ""
            lines.append(prefix + step.command)
        return "\n".join(lines)

    @staticmethod
    def _wsl_wrap(target: TargetEnvironment, script: str) -> list[str]:
        if target.kind == "wsl":
            argv = ["wsl.exe"]
            if target.distro:
                argv += ["-d", target.distro]
            argv += ["--", "bash", "-lc", script]
            return argv
        return ["bash", "-lc", script]

    def _on_install_line(self, job_id: str, line: str, stream: str) -> None:
        known = {getattr(self, "install_job", None), self._auto_provision_job_id}
        if job_id in known:
            self.install_log.appendPlainText(line)

    def _on_install_finished(self, job_id: str, result) -> None:
        if job_id != getattr(self, "install_job", None):
            return
        self.install_button.setEnabled(True)
        self.install_button.setText("Install with sudo (non-interactive)")
        self.install_log.appendPlainText(
            f"\n==> Install step finished with exit code {getattr(result, 'returncode', '?')}. "
            "Re-running detection…"
        )
        self.ctx.signals.job_line.disconnect(self._on_install_line)
        self.ctx.signals.job_finished.disconnect(self._on_install_finished)
        self._run_detection()
