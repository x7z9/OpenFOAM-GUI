"""Environment & Runtime page: detect / install / verify OpenFOAM Foundation v14."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import provision
from openfoam_gui.core.openfoam import TargetEnvironment, detect
from openfoam_gui.core.settings import config_dir
from openfoam_gui.core.wsl import list_distros
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.cards import StatTile

REFERENCE_URLS = {
    "Ubuntu install": "https://openfoam.org/download/14-ubuntu/",
    "Windows / WSL2": "https://openfoam.org/download/windows/",
    "OpenFOAM v14": "https://openfoam.org/version/14/",
}


def _notify(ctx, title: str, body: str, level: str, source: str = "",
            action_label: str = "", action=None) -> None:
    """Publish an event if this context supports it (keeps pages testable)."""
    notify = getattr(ctx, "notify", None)
    if callable(notify):
        notify(title, body, level, source=source,
               action_label=action_label, action=action)


def _log_action(ctx, log_path) -> tuple:
    """Action + label that opens the provisioning log, or a no-op placeholder."""
    if log_path is None:
        return None, ""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    return (lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path))),
            "Open the install log")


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
        host_form.setSpacing(14)
        host_form.setContentsMargins(0, 0, 0, 0)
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
        # No stretch factor here: inside a vertical form layout a stretch makes
        # the combo expand into the space of the buttons below it, which
        # overlapped (observed with the Windows style) whenever the card had
        # spare height. It should size to its own hint like every other row.
        host_form.addWidget(self.target_combo)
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

        # "WSL does not work" is the most common Windows 11 failure, and it has
        # several different causes (BIOS virtualization, features off, kernel
        # stale, WSL1 distro). Guessing wastes the user's time, so this opens
        # the page that *measures* the machine and offers the exact fix.
        self.wsl_diagnose_button = QPushButton(
            "WSL not working? Diagnose this PC")
        self.wsl_diagnose_button.setToolTip(
            "Measures the Windows features, firmware virtualization and the WSL2 "
            "kernel, then gives the exact fix for this machine."
        )
        self.wsl_diagnose_button.clicked.connect(self._open_windows_setup)
        self.wsl_diagnose_button.setVisible(False)
        host_card.add_widget(self.wsl_diagnose_button)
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
            "Automatic OpenFOAM Foundation v14 setup",
            "The official openfoam.org package is installed automatically on first start; "
            "administrator approval may be requested.",
        )
        self.install_explanation = QLabel(
            "This app downloads and installs the official openfoam14 package, then re-runs "
            "the version and solver-tool checks. No command-line installation is required."
        )
        self.install_explanation.setWordWrap(True)
        self.install_card.add_widget(self.install_explanation)

        install_row = QHBoxLayout()
        self.install_button = QPushButton("Retry automatic installation")
        self.install_button.setObjectName("primary")
        self.install_button.setToolTip(
            "Re-check the runtime and, if needed, install the official OpenFOAM Foundation v14 "
            "package using the system authorization prompt."
        )
        self.install_button.clicked.connect(self._retry_auto_provision)
        install_row.addWidget(self.install_button)
        install_row.addStretch(1)
        self.install_card.add_layout(install_row)
        self.install_log = QPlainTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setMaximumHeight(160)
        self.install_log.setVisible(False)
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
                self.wsl_diagnose_button.setVisible(False)
            else:
                combo.addItem("No WSL2 distro found", None)
                self.wsl_help.setVisible(True)
                self.wsl_install_button.setVisible(True)
                self.wsl_diagnose_button.setVisible(True)
        else:
            combo.addItem("Native Linux", None)
            combo.setEnabled(False)
            self.wsl_help.setVisible(False)
            self.wsl_diagnose_button.setVisible(False)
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
                _notify(
                    self.ctx, "OpenFOAM v14 verified — ready to run",
                    "WM_PROJECT_VERSION=14 and the solver tools probe passed.",
                    "success", source="environment",
                )
        elif report.bashrc_present:
            self.verdict_banner.set_text(
                "An OpenFOAM installation was found but it is NOT Foundation v14 — refusing to "
                "use it. See issues below.",
                "danger",
            )
        else:
            if (not getattr(self.ctx.settings, "auto_provision_openfoam", True)
                    or provision.auto_provision_disabled()):
                self.verdict_banner.set_text(
                    "OpenFOAM Foundation v14 is not installed, and automatic provisioning is disabled.",
                    "warning",
                )
                self.install_button.setEnabled(False)
                self.install_log.setVisible(True)
                self.install_log.setPlainText(
                    "Automatic installation is disabled by application settings, the launch environment, "
                    "or the administrator's /etc/default/openfoam-gui configuration. Re-enable it and "
                    "restart the app to provision OpenFOAM automatically."
                )
            else:
                self.verdict_banner.set_text(
                    "OpenFOAM Foundation v14 is not installed — starting automatic setup.",
                    "warning",
                )
        self.install_card.setVisible(not report.v14_ok or bool(report.missing_tools))
        self._maybe_auto_provision(report)

    # ------------------------------------------------------- WSL bootstrap
    def _open_windows_setup(self) -> None:
        """Jump to the WSL2 doctor page (Windows only)."""
        self.ctx.signals.navigate_to.emit("windows")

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
        runtime_ready = report.v14_ok and not report.missing_tools
        if runtime_ready or self._auto_provision_attempted:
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
            self.install_button.setEnabled(True)
            self.install_log.setPlainText(
                "OpenFOAM Foundation v14 is missing and automatic provisioning could not start.\n\n"
                f"{plan.reason}\n\n"
                "No installation commands are required from you inside this application. "
                "Ask the system administrator to enable a supported authorization prompt (polkit) "
                "or sudo access for this desktop session, then choose Retry automatic installation."
            )
            return
        issue = (
            "OpenFOAM Foundation v14 is present, but required solver tools are missing "
            f"({', '.join(report.missing_tools)}); repairing the official package automatically. "
            if report.v14_ok
            else "OpenFOAM Foundation v14 not found — installing automatically. "
        )
        self.verdict_banner.set_text(issue + plan.reason, "info")
        stdin_text = None
        if plan.elevation == "sudo-prompt":
            password, accepted = QInputDialog.getText(
                self,
                "Administrator authorization",
                "Enter your Linux administrator password to install the official OpenFOAM v14 package.\n"
                "It is used once for sudo and is not saved or written to the log:",
                QLineEdit.EchoMode.Password,
            )
            if not accepted:
                self.install_button.setEnabled(True)
                self.install_log.setVisible(True)
                self.install_log.setPlainText(
                    "Automatic installation was cancelled before any system changes were made. "
                    "Choose Retry automatic installation to try again."
                )
                return
            stdin_text = password + "\n"
            password = ""

        self.install_button.setEnabled(False)
        self.install_button.setText("Installing OpenFOAM 14…")
        self.install_log.setVisible(True)
        self.install_log.setPlainText(
            f"Automatic setup ({plan.elevation}): {plan.reason}\n"
            "Running the official openfoam.org install steps — this can take "
            "several minutes and may prompt for an administrator password.\n"
            "Only the official openfoam14 package and its declared apt dependencies are installed.\n\n"
        )
        log_path = config_dir() / "provision.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            log_path = None
        self._auto_provision_job_id = self.ctx.start_job(
            "Install OpenFOAM 14 (automatic)", plan.argv, timeout_s=3600,
            log_file=str(log_path) if log_path is not None else None,
            stdin_text=stdin_text,
        )
        self.ctx.signals.job_line.connect(self._on_install_line)
        self.ctx.signals.job_finished.connect(self._on_auto_provision_finished)

    def _on_auto_provision_finished(self, job_id: str, result) -> None:
        if job_id != self._auto_provision_job_id:
            return
        self.install_button.setEnabled(True)
        self.install_button.setText("Retry automatic installation")
        code = getattr(result, "returncode", "?")
        note = (
            f"\n==> Automatic install finished with exit code {code}. "
            "Re-running detection…"
        )
        if code != 0:
            note += (
                "\nAutomatic installation did not complete. Check the messages above and network access, "
                "then retry. The runtime is verified only after a fresh version/tool probe passes."
            )
            log_path = provision.provision_log_path()
            action, label = _log_action(self.ctx, log_path)
            _notify(
                self.ctx, "OpenFOAM v14 automatic install failed",
                f"The installer exited with code {code}. Nothing is marked verified until a "
                "fresh probe passes.",
                "error", source="environment",
                action_label=label, action=action,
            )
        else:
            _notify(
                self.ctx, "OpenFOAM v14 automatic install finished",
                "Re-checking the runtime now; 'ready' appears only after the probe passes.",
                "info", source="environment",
            )
        self.install_log.appendPlainText(note)
        self.ctx.signals.job_line.disconnect(self._on_install_line)
        self.ctx.signals.job_finished.disconnect(self._on_auto_provision_finished)
        self._run_detection()

    # -------------------------------------------------------------- install
    def _retry_auto_provision(self) -> None:
        """Repeat detection and the automatic installation path after a failure/cancel."""
        self._auto_provision_attempted = False
        self.install_log.clear()
        self.install_log.setVisible(False)
        self._run_detection()

    def _on_install_line(self, job_id: str, line: str, stream: str) -> None:
        known = {getattr(self, "install_job", None), self._auto_provision_job_id}
        if job_id in known:
            self.install_log.appendPlainText(line)
