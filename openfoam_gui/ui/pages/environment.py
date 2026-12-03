"""Environment & Runtime page: step-by-step backend, OpenFOAM.org / .com switcher & verification."""

from __future__ import annotations

import subprocess

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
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

from openfoam_gui.core import docker as docker_mod
from openfoam_gui.core import openfoam, platform_info, provision, wsl
from openfoam_gui.core.openfoam import (
    ESI_2412_BASHRC,
    FOUNDATION_14_BASHRC,
    DetectionReport,
    TargetEnvironment,
)
from openfoam_gui.ui.context import AppContext
from openfoam_gui.ui.widgets.common import Banner, Card, PageHeader, StatTile


def _status_pill(text: str, ok: bool | None = None) -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if ok is True:
        lbl.setStyleSheet(
            "background:#dcfce7; color:#166534; border:1px solid #86efac; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )
    elif ok is False:
        lbl.setStyleSheet(
            "background:#fee2e2; color:#991b1b; border:1px solid #fca5a5; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )
    else:
        lbl.setStyleSheet(
            "background:#f1f5f9; color:#475569; border:1px solid #cbd5e1; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )
    return lbl


def _set_pill(lbl: QLabel, text: str, ok: bool | None) -> None:
    lbl.setText(text)
    if ok is True:
        lbl.setStyleSheet(
            "background:#dcfce7; color:#166534; border:1px solid #86efac; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )
    elif ok is False:
        lbl.setStyleSheet(
            "background:#fee2e2; color:#991b1b; border:1px solid #fca5a5; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )
    else:
        lbl.setStyleSheet(
            "background:#f1f5f9; color:#475569; border:1px solid #cbd5e1; "
            "border-radius:10px; padding:2px 8px; font-size:11px; font-weight:600;"
        )


class EnvironmentPage(QWidget):
    detection_finished = Signal(object)  # DetectionReport
    provision_finished = Signal(bool, str)

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._busy = False
        self._auto_provision_attempted = False
        self._docker_status = docker_mod.DockerStatus(cli_installed=False, daemon_running=False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        layout.addWidget(
            PageHeader(
                "Environment & Runtime",
                "Step-by-step: Backend (WSL2/Docker) → OpenFOAM (.org/.com) → Install → Verify.",
            )
        )

        # ------------------------------------------------ Step-by-step arrow bar
        step_bar = QHBoxLayout()
        step_bar.setSpacing(8)
        self.step1_pill = _status_pill("1. Backend", None)
        self.step2_pill = _status_pill("2. OpenFOAM Type", None)
        self.step3_pill = _status_pill("3. Install / Pull", None)
        self.step4_pill = _status_pill("4. Verify & Ready", None)
        for i, pill in enumerate((self.step1_pill, self.step2_pill, self.step3_pill, self.step4_pill)):
            step_bar.addWidget(pill)
            if i < 3:
                arrow = QLabel("→")
                arrow.setStyleSheet("color:#64748b; font-size:16px; font-weight:700;")
                step_bar.addWidget(arrow)
        step_bar.addStretch(1)
        layout.addLayout(step_bar)

        # ------------------------------------------------ Step 1: Execution Backend
        host_card = Card(
            "Step 1 → Execution Backend",
            "On Windows 11, use WSL2 or Docker Desktop. Switch anytime if WSL2 is unavailable.",
        )
        host_grid = QGridLayout()
        host_grid.setHorizontalSpacing(14)
        host_grid.setVerticalSpacing(8)

        host_grid.addWidget(QLabel("Host platform:"), 0, 0)
        self.host_label = QLabel(platform_info.host_platform().label)
        self.host_label.setStyleSheet("font-weight:600;")
        host_grid.addWidget(self.host_label, 0, 1)

        host_grid.addWidget(QLabel("Active backend:"), 0, 2)
        self.backend_combo = QComboBox()
        self.backend_combo.addItem("Auto (WSL2 / Native)", "auto")
        self.backend_combo.addItem("WSL2 (Ubuntu)", "wsl")
        self.backend_combo.addItem("Docker Desktop / Engine", "docker")
        idx = self.backend_combo.findData(self.ctx.settings.backend)
        if idx >= 0:
            self.backend_combo.setCurrentIndex(idx)
        self.backend_combo.currentIndexChanged.connect(self._on_backend_changed)
        host_grid.addWidget(self.backend_combo, 0, 3)

        host_grid.addWidget(QLabel("WSL2 target:"), 1, 0)
        self.distro_combo = QComboBox()
        self.distro_combo.setMinimumWidth(200)
        self.distro_combo.currentIndexChanged.connect(self._on_target_changed)
        host_grid.addWidget(self.distro_combo, 1, 1)

        self.wsl_status_pill = _status_pill("WSL2: checking…", None)
        host_grid.addWidget(self.wsl_status_pill, 1, 2)

        self.docker_status_pill = _status_pill("Docker: checking…", None)
        host_grid.addWidget(self.docker_status_pill, 1, 3)

        host_card.add_layout(host_grid)

        backend_btns = QHBoxLayout()
        backend_btns.setSpacing(8)
        self.refresh_btn = QPushButton("↻ Refresh Backends")
        self.refresh_btn.clicked.connect(self.refresh_distros)
        backend_btns.addWidget(self.refresh_btn)

        self.wsl_install_button = QPushButton("Install WSL2 + Ubuntu 24.04")
        self.wsl_install_button.setObjectName("primary")
        self.wsl_install_button.clicked.connect(self._start_wsl_install)
        self.wsl_install_button.setVisible(False)
        backend_btns.addWidget(self.wsl_install_button)

        self.wsl_diagnose_button = QPushButton("WSL not working? Diagnose PC")
        self.wsl_diagnose_button.clicked.connect(self._open_windows_setup)
        self.wsl_diagnose_button.setVisible(False)
        backend_btns.addWidget(self.wsl_diagnose_button)

        backend_btns.addStretch(1)
        host_card.add_layout(backend_btns)

        self.wsl_help = QLabel()
        self.wsl_help.setWordWrap(True)
        self.wsl_help.setStyleSheet(
            "color:#92400e; background:#fffbeb; border:1px solid #fde68a; "
            "border-radius:8px; padding:8px; font-size:12px;"
        )
        self.wsl_help.setVisible(False)
        host_card.add_widget(self.wsl_help)
        layout.addWidget(host_card)

        # ------------------------------------------------ Step 2: OpenFOAM.org vs .com
        flavor_card = Card(
            "Step 2 → Choose OpenFOAM Distribution (.org or .com)",
            "Download both and switch between OpenFOAM.org and OpenFOAM.com per project.",
        )
        flavor_grid = QGridLayout()
        flavor_grid.setHorizontalSpacing(14)
        flavor_grid.setVerticalSpacing(8)

        # OpenFOAM.org row
        org_title = QLabel("OpenFOAM.org (Foundation v14)")
        org_title.setStyleSheet("font-weight:600;")
        flavor_grid.addWidget(org_title, 0, 0)
        self.org_status_pill = _status_pill("Not checked", None)
        flavor_grid.addWidget(self.org_status_pill, 0, 1)
        self.use_org_btn = QPushButton("Use .org v14")
        self.use_org_btn.clicked.connect(lambda: self._switch_flavor("org"))
        flavor_grid.addWidget(self.use_org_btn, 0, 2)
        self.install_org_btn = QPushButton("Download / Install .org v14")
        self.install_org_btn.clicked.connect(lambda: self._install_flavor("org"))
        flavor_grid.addWidget(self.install_org_btn, 0, 3)

        # OpenFOAM.com row
        com_title = QLabel("OpenFOAM.com (ESI / OpenCFD Ltd v2412)")
        com_title.setStyleSheet("font-weight:600;")
        flavor_grid.addWidget(com_title, 1, 0)
        self.com_status_pill = _status_pill("Not checked", None)
        flavor_grid.addWidget(self.com_status_pill, 1, 1)
        self.use_com_btn = QPushButton("Use .com v2412")
        self.use_com_btn.clicked.connect(lambda: self._switch_flavor("com"))
        flavor_grid.addWidget(self.use_com_btn, 1, 2)
        self.install_com_btn = QPushButton("Download / Install .com v2412")
        self.install_com_btn.clicked.connect(lambda: self._install_flavor("com"))
        flavor_grid.addWidget(self.install_com_btn, 1, 3)

        flavor_card.add_layout(flavor_grid)
        layout.addWidget(flavor_card)

        # ------------------------------------------------ Step 3 & 4: Verification
        detect_card = Card(
            "Step 3 & 4 → Verify Active Runtime",
            "Probes the active backend + OpenFOAM distribution and lists resolved solver tools.",
        )
        detect_row = QHBoxLayout()
        self.detect_button = QPushButton("Detect OpenFOAM")
        self.detect_button.setObjectName("primary")
        self.detect_button.clicked.connect(self._run_detection)
        detect_row.addWidget(self.detect_button)

        self.install_button = QPushButton("Retry automatic installation")
        self.install_button.clicked.connect(self._start_install)
        detect_row.addWidget(self.install_button)
        detect_row.addStretch(1)
        detect_card.add_layout(detect_row)

        self.verdict_banner = Banner("", "info")
        detect_card.add_widget(self.verdict_banner)

        facts = QGridLayout()
        facts.setHorizontalSpacing(18)
        facts.setVerticalSpacing(6)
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
        self.tools_table.setMinimumHeight(84)
        self.tools_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        detect_card.add_widget(self.tools_table, 1)

        self.issues_box = QPlainTextEdit()
        self.issues_box.setReadOnly(True)
        self.issues_box.setPlaceholderText("Issues will appear here…")
        self.issues_box.setMaximumHeight(96)
        self.issues_box.setVisible(False)
        detect_card.add_widget(self.issues_box)

        self.probes_box = QPlainTextEdit()
        self.probes_box.setReadOnly(True)
        self.probes_box.setPlaceholderText("Raw probe transcripts…")
        self.probes_box.setMaximumHeight(110)
        self.probes_box.setVisible(False)
        detect_card.add_widget(self.probes_box)
        layout.addWidget(detect_card, 1)

        # ------------------------------------------------ Install log card
        self.install_card = Card("Installation / Docker Pull Output")
        self.install_log = QPlainTextEdit()
        self.install_log.setReadOnly(True)
        self.install_log.setMaximumHeight(130)
        self.install_card.add_widget(self.install_log)
        self.install_card.setVisible(False)
        layout.addWidget(self.install_card)

        self.detection_finished.connect(self._on_detection_finished)
        self.provision_finished.connect(self._on_provision_finished)

        self._sync_flavor_buttons()
        self.refresh_distros()
        QTimer.singleShot(150, self._run_detection)

    # --------------------------------------------------------- Target & Flavor
    def _on_backend_changed(self) -> None:
        self.ctx.settings.backend = self.backend_combo.currentData() or "auto"
        self.ctx.save_settings()
        self._run_detection()

    def _on_target_changed(self) -> None:
        distro = self.distro_combo.currentData()
        if distro:
            self.ctx.settings.wsl_distro = distro
            self.ctx.save_settings()
        self._run_detection()

    def _switch_flavor(self, flavor: str) -> None:
        self.ctx.settings.openfoam_flavor = flavor
        self.ctx.save_settings()
        self._sync_flavor_buttons()
        self._run_detection()

    def _sync_flavor_buttons(self) -> None:
        active = self.ctx.settings.openfoam_flavor
        self.use_org_btn.setObjectName("primary" if active == "org" else "")
        self.use_com_btn.setObjectName("primary" if active == "com" else "")
        self.use_org_btn.setText("✓ Active (.org v14)" if active == "org" else "Use .org v14")
        self.use_com_btn.setText("✓ Active (.com v2412)" if active == "com" else "Use .com v2412")
        for btn in (self.use_org_btn, self.use_com_btn):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        _set_pill(
            self.step2_pill,
            "2. OpenFOAM.org v14" if active == "org" else "2. OpenFOAM.com v2412",
            True,
        )

    def refresh_distros(self) -> None:
        plat = platform_info.host_platform()
        self.host_label.setText(plat.label)
        self._docker_status = docker_mod.detect_docker(timeout=5.0)
        if self._docker_status.ready:
            ver = self._docker_status.server_version or "ok"
            _set_pill(self.docker_status_pill, f"Docker: Running ({ver})", True)
        elif self._docker_status.cli_installed:
            _set_pill(self.docker_status_pill, "Docker: Installed (Not Running)", False)
        else:
            _set_pill(self.docker_status_pill, "Docker: Not Installed", False)

        self.distro_combo.blockSignals(True)
        self.distro_combo.clear()
        if plat.os_name == "windows":
            distros, err = wsl.list_distros()
            wsl2_distros = [d for d in distros if d.is_wsl2]
            if wsl2_distros:
                for d in wsl2_distros:
                    self.distro_combo.addItem(f"{d.name} (WSL {d.version})", d.name)
                _set_pill(self.wsl_status_pill, f"WSL2: Installed ({wsl2_distros[0].name})", True)
                self.wsl_help.setVisible(False)
                self.wsl_install_button.setVisible(False)
                self.wsl_diagnose_button.setVisible(True)
            else:
                self.distro_combo.addItem("No WSL2 distro found", None)
                _set_pill(self.wsl_status_pill, "WSL2: Not Ready", False)
                self.wsl_help.setText(
                    err or "No WSL2 distro found. Install WSL2 or switch Active backend to Docker."
                )
                self.wsl_help.setVisible(True)
                self.wsl_install_button.setVisible(True)
                self.wsl_diagnose_button.setVisible(True)
        else:
            self.distro_combo.addItem("Native Linux", None)
            _set_pill(self.wsl_status_pill, "Native Linux", True)
            self.wsl_help.setVisible(False)
            self.wsl_install_button.setVisible(False)
            self.wsl_diagnose_button.setVisible(False)
        self.distro_combo.blockSignals(False)

    def _current_target(self) -> TargetEnvironment:
        plat = platform_info.host_platform()
        flavor = self.ctx.settings.openfoam_flavor
        bashrc = ESI_2412_BASHRC if flavor == "com" else FOUNDATION_14_BASHRC
        backend = self.backend_combo.currentData() or self.ctx.settings.backend
        if backend == "docker":
            img = (
                self.ctx.settings.docker_image
                or (docker_mod.DOCKER_IMAGE_COM_2412 if flavor == "com" else docker_mod.DOCKER_IMAGE_ORG_14)
            )
            _set_pill(self.step1_pill, "1. Docker", self._docker_status.ready)
            return TargetEnvironment(kind="docker", bashrc=bashrc, flavor=flavor, docker_image=img)
        if plat.os_name == "windows":
            distro = self.distro_combo.currentData()
            _set_pill(self.step1_pill, f"1. WSL2 ({distro or 'missing'})", bool(distro))
            return TargetEnvironment(kind="wsl", distro=distro, bashrc=bashrc, flavor=flavor)
        _set_pill(self.step1_pill, "1. Native Linux", True)
        return TargetEnvironment(kind="linux", bashrc=bashrc, flavor=flavor)

    # -------------------------------------------------------------- Detection
    def _run_detection(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.detect_button.setEnabled(False)
        self.detect_button.setText("Detecting…")
        target = self._current_target()

        def work() -> None:
            report = openfoam.detect(target)
            self.detection_finished.emit(report)

        self.ctx.executor.submit("detect-openfoam", work)

    def _on_detection_finished(self, report: DetectionReport) -> None:
        self._busy = False
        self.detect_button.setEnabled(True)
        self.detect_button.setText("Detect OpenFOAM")
        self.ctx.set_detection(report)
        self.refresh(report)

        if (
            not report.v14_ok
            and not self._auto_provision_attempted
            and self.ctx.settings.auto_provision_openfoam
            and not provision.auto_provision_disabled()
        ):
            self._auto_provision_attempted = True
            self._start_install()

    def refresh(self, report: DetectionReport | None = None) -> None:
        if report is None:
            report = self.ctx.detection
        if report is None:
            return

        flavor = self.ctx.settings.openfoam_flavor
        ok = report.bashrc_present and report.source_ok and bool(report.version)
        if flavor == "org":
            _set_pill(self.org_status_pill, "Installed & Ready" if ok else "Not Installed", ok)
        else:
            _set_pill(self.com_status_pill, "Installed & Ready" if ok else "Not Installed", ok)

        _set_pill(self.step3_pill, "3. Installed" if ok else "3. Needs Install", ok)
        _set_pill(self.step4_pill, "4. Ready" if ok else "4. Not Ready", ok)

        self.tile_version.set_value(report.version or "—", ok)
        self.tile_os.set_value(report.os_pretty or report.target.label)
        self.tile_cores.set_value(report.hwcores or "—")
        self.tile_bashrc.set_value("found" if report.bashrc_present else "missing", report.bashrc_present)

        if ok:
            self.verdict_banner.set_banner(
                f"OpenFOAM ({report.target.flavor}) v{report.version} is ready on {report.target.label}.",
                "ok",
            )
        else:
            self.verdict_banner.set_banner(
                f"OpenFOAM ({report.target.flavor}) is not ready on {report.target.label}. "
                "Click Download / Install above, or switch Backend to Docker.",
                "warn",
            )

        self.tools_table.setRowCount(len(report.tools))
        for r, (name, path) in enumerate(sorted(report.tools.items())):
            self.tools_table.setItem(r, 0, QTableWidgetItem(name))
            self.tools_table.setItem(r, 1, QTableWidgetItem(path or "MISSING"))

        self.issues_box.setVisible(bool(report.issues))
        self.issues_box.setPlainText("\n".join(report.issues))
        self.probes_box.setVisible(bool(report.probes))
        self.probes_box.setPlainText(
            "\n\n".join(f"[{p.description}] exit={p.exit_code}\n{p.output_tail}" for p in report.probes)
        )

    # --------------------------------------------------------- Install / Pull
    def _install_flavor(self, flavor: str) -> None:
        self.ctx.settings.openfoam_flavor = flavor
        self.ctx.save_settings()
        self._sync_flavor_buttons()
        self._start_install()

    def _start_install(self) -> None:
        if self._busy:
            return
        target = self._current_target()
        flavor = self.ctx.settings.openfoam_flavor
        if target.kind == "docker":
            plan = provision.docker_pull_plan(flavor)
        elif flavor == "com":
            # ESI v2412 in WSL2 / Linux
            script = provision.provision_esi_script()
            if target.kind == "wsl":
                if not target.distro:
                    plan = provision.ProvisionPlan(False, "No WSL2 distro selected. Switch to Docker.")
                else:
                    plan = provision.ProvisionPlan(
                        True,
                        f"Installing OpenFOAM.com v2412 in WSL2 ({target.distro})",
                        ["wsl.exe", "-d", target.distro, "-u", "root", "--", "bash", "-c", script],
                        "wsl-root",
                    )
            else:
                plan = provision.ProvisionPlan(
                    True, "Installing OpenFOAM.com v2412", ["pkexec", "bash", "-c", script], "pkexec"
                )
        else:
            plan = provision.provision_plan(target)

        self.install_card.setVisible(True)
        if not plan.supported or not plan.argv:
            self.install_log.setPlainText(plan.reason)
            return

        self._busy = True
        self.install_button.setEnabled(False)
        self.install_log.setPlainText(f"Running: {plan.reason}\n")
        argv = list(plan.argv)

        def work() -> None:
            try:
                proc = subprocess.run(argv, capture_output=True, text=True, timeout=1800, check=False)
                out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                self.provision_finished.emit(proc.returncode == 0, out.strip() or f"exit={proc.returncode}")
            except Exception as exc:
                self.provision_finished.emit(False, str(exc))

        self.ctx.executor.submit("provision-openfoam", work)

    def _on_provision_finished(self, ok: bool, output: str) -> None:
        self._busy = False
        self.install_button.setEnabled(True)
        self.install_log.setPlainText(output[-8000:] if output else ("Success" if ok else "Failed"))
        self._run_detection()

    def _start_wsl_install(self) -> None:
        ok, reason, argv = provision.wsl_install_plan()
        self.install_card.setVisible(True)
        if not ok or not argv:
            self.install_log.setPlainText(reason)
            return
        self.wsl_install_button.setEnabled(False)
        self.wsl_install_button.setText("Waiting for UAC / installer…")

        def work() -> None:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=900, check=False)
            self.provision_finished.emit(proc.returncode == 0, (proc.stdout or "") + (proc.stderr or ""))

        self.ctx.executor.submit("wsl-install", work)

    def _open_windows_setup(self) -> None:
        win = self.window()
        if hasattr(win, "navigate_to"):
            win.navigate_to("windows")
