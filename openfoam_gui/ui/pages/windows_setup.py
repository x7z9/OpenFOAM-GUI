"""Windows setup: diagnose and repair WSL2 so OpenFOAM can run on Windows 11.

This page is the answer to "WSL does not work on Windows 11". It never guesses:
it runs the probes in :mod:`openfoam_gui.core.wsl_doctor`, shows every check
with its verbatim evidence, states one plain-language verdict, and offers the
exact elevated fix for that specific failure.

Two of the eleven Windows prerequisites can only be changed in firmware (CPU
virtualization / NX). For those the page says so directly and gives BIOS menu
names per vendor rather than pretending a button can fix it.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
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

from openfoam_gui.core import wsl_doctor
from openfoam_gui.core.wsl_doctor import FAIL, OK, UNKNOWN, WARN, Diagnosis
from openfoam_gui.ui.layout import WrapRow
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

_STATUS_TEXT = {
    OK: ("✓", "#047857"),
    WARN: ("!", "#b45309"),
    FAIL: ("✕", "#b91c1c"),
    UNKNOWN: ("?", "#64748b"),
}

_BIOS_HINTS = {
    "Intel": "Intel: enable 'Intel Virtualization Technology (VT-x)' and "
             "'VT-d' (Advanced → CPU Configuration).",
    "AMD": "AMD: enable 'SVM Mode' (Advanced → CPU Configuration) and "
           "'IOMMU' (AMD CBS → NBIO Common Options).",
    "Both": "Also enable 'NX' / 'No-Execute' / 'Execute Disable Bit' — WSL2 "
            "refuses to start without it, and a firmware update can reset it.",
}


def looks_like_the_user_symptom(diag: Diagnosis) -> bool:
    """True when the measured state explains 'WSL does not work on Windows 11'."""
    return diag.verdict in {"virtualization-off", "features-off", "wsl-broken",
                            "wsl-missing", "no-distro", "wsl1-only"}


class WindowsSetupPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._diag: Diagnosis | None = None
        self.setObjectName("root")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(10)

        layout.addWidget(PageHeader(
            "Windows setup & WSL2",
            "OpenFOAM Foundation v14 has no native Windows build — it runs inside "
            "Ubuntu on WSL2. This page measures whether that stack can work on this "
            "machine and gives the exact fix for whatever is blocking it.",
        ))

        self.host_banner = Banner("", "info")
        layout.addWidget(self.host_banner)

        # ----------------------------------------------------------- verdict
        verdict_card = Card("Verdict")
        self.headline_label = QLabel("Not checked yet")
        self.headline_label.setWordWrap(True)
        self.headline_label.setStyleSheet("font-size: 16px; font-weight: 700; color:#0f172a;")
        verdict_card.add_widget(self.headline_label)
        self.detail = QLabel(
            "Run the check to measure this machine. Nothing is changed by checking."
        )
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet("font-size: 12px; color:#475569;")
        verdict_card.add_widget(self.detail)

        buttons = WrapRow(h_spacing=8, v_spacing=8)
        self.check_button = QPushButton("Check this PC")
        self.check_button.setObjectName("primary")
        self.check_button.clicked.connect(self.run_check)
        self.install_button = QPushButton("Set up WSL2 + Ubuntu automatically")
        self.install_button.setToolTip(
            "Runs the one elevated command that installs WSL2, the kernel and "
            "Ubuntu 24.04. A UAC prompt appears; a reboot is usually needed."
        )
        self.install_button.clicked.connect(self._install_wsl)
        self.copy_button = QPushButton("Copy fix commands")
        self.copy_button.clicked.connect(self._copy_commands)
        self.copy_button.setEnabled(False)
        self.open_env_button = QPushButton("Go to Environment →")
        self.open_env_button.clicked.connect(
            lambda: self.ctx.signals.navigate_to.emit("environment"))
        for widget in (self.check_button, self.install_button,
                       self.copy_button, self.open_env_button):
            buttons.add(widget)
        verdict_card.add_widget(buttons)
        layout.addWidget(verdict_card)

        # ------------------------------------------------------------- checks
        checks_card = Card(
            "Measured preconditions",
            "Every row is a real probe. '?' means it could not be measured — "
            "that is never reported as a pass.",
        )
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Check", "Result", "Evidence"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(190)
        # Grow with the number of checks instead of clipping them; the page
        # itself scrolls (PageScrollArea), the table just needs to be tall
        # enough that every measured precondition is readable.
        self.table.setMaximumHeight(420)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 230)
        self.table.setColumnWidth(1, 90)
        checks_card.add_widget(self.table)
        layout.addWidget(checks_card)

        # ------------------------------------------------------------ actions
        self.actions_card = Card(
            "Fix it",
            "Each step is the documented remedy for the failure measured above. "
            "Administrator commands raise a UAC prompt; BIOS steps cannot be automated.",
        )
        self.actions_box = QWidget()
        self.actions_layout = QVBoxLayout(self.actions_box)
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(8)
        self.actions_card.add_widget(self.actions_box)
        self.empty_actions = QLabel("Run the check to see the steps for this machine.")
        self.empty_actions.setStyleSheet("color:#64748b; font-size:12px;")
        self.actions_card.add_widget(self.empty_actions)
        layout.addWidget(self.actions_card)

        # ------------------------------------------------------------- BIOS
        bios_card = Card(
            "If the fix is in the BIOS",
            "Firmware settings survive Windows reinstalls and are the most common "
            "reason WSL2 'just does not work' on Windows 11.",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        for row, key in enumerate(("Intel", "AMD", "Both")):
            label = QLabel(key if key != "Both" else "All CPUs")
            label.setStyleSheet("font-weight:600; color:#334155; font-size:12px;")
            value = QLabel(_BIOS_HINTS[key])
            value.setWordWrap(True)
            value.setStyleSheet("color:#475569; font-size:12px;")
            grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(value, row, 1)
        grid.setColumnStretch(1, 1)
        bios_card.add_layout(grid)
        layout.addWidget(bios_card)

        # ------------------------------------------------------------- log
        log_card = Card("Command output", "What the elevated commands printed.")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(90)
        self.log.setMaximumHeight(220)
        self.log.setPlaceholderText("The check writes its findings above; commands run here.")
        log_card.add_widget(self.log)
        layout.addWidget(log_card)

        self._update_host_banner()
        bridge = getattr(self.ctx, "bridge", None)
        if bridge is not None:  # pages stay constructible without a job bridge
            bridge.finished.connect(self._on_bridge_finished)

    # ---------------------------------------------------------------- helpers
    def _update_host_banner(self) -> None:
        host = self.ctx.host
        if getattr(host, "is_windows", False):
            self.host_banner.set_text(
                "Windows host detected. OpenFOAM will run inside WSL2 Ubuntu — "
                "that is the officially supported route (openfoam.org/download/windows).",
                "info",
            )
        elif getattr(host, "kind", "") == "wsl":
            self.host_banner.set_text(
                "You are already inside a WSL distro, so OpenFOAM runs natively here. "
                "The Windows setup checks are not needed.", "success",
            )
        else:
            self.host_banner.set_text(
                "This is not a Windows host, so WSL2 does not apply. OpenFOAM runs "
                "natively on this machine — use the Environment page.", "success",
            )

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)

    # ------------------------------------------------------------------ check
    def run_check(self) -> None:
        self.check_button.setEnabled(False)
        self.check_button.setText("Checking…")
        self._log("Running WSL2 preconditions…")
        bridge = getattr(self.ctx, "bridge", None)
        if bridge is None:
            self._render(wsl_doctor.diagnose(host_is_windows=True))
            return
        bridge.run("wsl-doctor", wsl_doctor.diagnose)

    def _on_bridge_finished(self, key: str, ok: bool, payload) -> None:
        if key != "wsl-doctor":
            return
        self.check_button.setEnabled(True)
        self.check_button.setText("Check this PC")
        if not ok or not isinstance(payload, Diagnosis):
            self._log(f"Check failed: {payload}")
            self.ctx.notify("WSL2 check failed", str(payload), "error", source="wsl")
            return
        self._render(payload)

    def _render(self, diag: Diagnosis) -> None:
        self._diag = diag
        self.headline_label.setText(diag.headline)
        self.detail.setText(diag.detail)
        color = "#047857" if diag.is_healthy else "#b45309"
        self.headline_label.setStyleSheet(
            f"font-size: 16px; font-weight: 700; color:{color};")

        self.table.setRowCount(len(diag.checks))
        row_height = max(24, self.table.verticalHeader().defaultSectionSize())
        self.table.setMinimumHeight(min(420, 10 + row_height * len(diag.checks)))
        for row, check in enumerate(diag.checks):
            glyph, colour = _STATUS_TEXT.get(check.status, ("?", "#64748b"))
            name = QTableWidgetItem(check.title)
            name.setData(Qt.ItemDataRole.UserRole, check.detail)
            name.setToolTip(check.detail)
            result = QTableWidgetItem(f"{glyph} {check.status}")
            result.setForeground(Qt.GlobalColor.transparent)  # styled below
            result.setToolTip(check.detail)
            evidence = QTableWidgetItem((check.evidence or check.detail).replace("\n", " ⏎ "))
            evidence.setToolTip(check.evidence or check.detail)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, result)
            self.table.setItem(row, 2, evidence)
            result.setForeground(Qt.GlobalColor.black)
            from PySide6.QtGui import QBrush, QColor

            result.setForeground(QBrush(QColor(colour)))

        self._render_actions(diag)
        self.copy_button.setEnabled(bool(diag.actions))

        # Publish one notification per check of the run, so the outcome is not
        # lost if the user navigates away mid-check.
        if diag.is_healthy:
            self.ctx.notify(
                "WSL2 is ready — OpenFOAM can be installed",
                diag.detail, "success", source="wsl",
            )
        else:
            self.ctx.notify(
                diag.headline,
                diag.detail,
                "warning" if diag.verdict != "wsl-missing" else "info",
                source="wsl",
                action_label="Open Windows setup",
                action=lambda: self.ctx.signals.navigate_to.emit("windows"),
            )
        self._log(f"verdict: {diag.verdict}")
        for check in diag.checks:
            self._log(f"  [{check.status:7}] {check.title}: {check.detail}")

    def _render_actions(self, diag: Diagnosis) -> None:
        while self.actions_layout.count():
            item = self.actions_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.empty_actions.setVisible(not diag.actions)
        for action in diag.actions:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(10)
            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            title = QLabel(action.title)
            title.setWordWrap(True)
            title.setStyleSheet("font-weight: 650; color:#0f172a; font-size:12px;")
            why = QLabel(action.why)
            why.setWordWrap(True)
            why.setStyleSheet("color:#475569; font-size:11px;")
            text_col.addWidget(title)
            text_col.addWidget(why)
            row_layout.addLayout(text_col, 1)
            if action.elevation in {"admin", "reboot"}:
                run_button = QPushButton("Run as administrator")
                run_button.setObjectName("primary")
                run_button.clicked.connect(
                    lambda _=False, a=action: self._run_action(a)
                )
                row_layout.addWidget(run_button, 0, Qt.AlignmentFlag.AlignTop)
            else:
                badge = QLabel("BIOS step")
                badge.setStyleSheet("color:#b45309; font-weight:600; font-size:11px;")
                row_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            self.actions_layout.addWidget(row)

    # ---------------------------------------------------------------- actions
    def _elevated(self, command: str) -> list[str] | None:
        """Wrap a command so Windows shows a UAC prompt for it."""
        import shutil

        ps = shutil.which("powershell.exe") or shutil.which("powershell")
        if not ps:
            return None
        escaped = command.replace("'", "''")
        script = (
            "Start-Process -FilePath 'cmd.exe' -Verb RunAs -Wait "
            f"-ArgumentList '/c', '{escaped}'"
        )
        return [ps, "-NoProfile", "-Command", script]

    def _run_action(self, action) -> None:
        argv = self._elevated(action.command)
        if argv is None:
            self._log("PowerShell not found — run this in an elevated terminal:")
            self._log(action.command)
            return
        self._log(f"$ {action.command}")
        bridge = getattr(self.ctx, "bridge", None)
        if bridge is not None:
            bridge.run(f"wsl-action-{action.key}", _run_and_capture, argv)

    def _install_wsl(self) -> None:
        from openfoam_gui.core.provision import wsl_install_plan

        supported, explanation, argv = wsl_install_plan()
        if not supported or argv is None:
            self._log(explanation)
            return
        self._log(explanation)
        self.ctx.notify(
            "WSL2 + Ubuntu setup started",
            "A UAC prompt asks for administrator approval. A reboot is usually "
            "needed; after it, OpenFOAM installs itself automatically.",
            "info", source="wsl",
        )
        bridge = getattr(self.ctx, "bridge", None)
        if bridge is not None:
            bridge.run("wsl-install-wizard", _run_and_capture, argv)

    def _copy_commands(self) -> None:
        if self._diag is None:
            return
        lines = [f"# {self._diag.headline}", f"# {self._diag.detail}", ""]
        for action in self._diag.actions:
            prefix = "# (BIOS step) " if action.elevation == "manual" else ""
            lines.append(f"{prefix}{action.command}")
        text = "\n".join(lines)
        QApplication.clipboard().setText(text)
        self._log("Fix commands copied to the clipboard.")
        self.ctx.notify("Fix commands copied", text[:200], "info", source="wsl")


def _run_and_capture(argv: list[str]) -> dict:
    """Run an elevated argv vector and return its output (bridge payload)."""
    import subprocess  # noqa: S404 - argv vectors only

    try:
        proc = subprocess.run(  # noqa: S603
            argv, capture_output=True, timeout=1800, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "output": str(exc)}
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    err = (proc.stderr or b"").decode("utf-8", errors="replace")
    return {"ok": proc.returncode == 0, "output": (out + err).strip()}


__all__ = ["WindowsSetupPage", "looks_like_the_user_symptom"]
