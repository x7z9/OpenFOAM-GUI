"""Settings page."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui import __version__
from openfoam_gui.ui.widgets import Banner, Card, PageHeader


class SettingsPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 14, 22, 14)
        root.setSpacing(12)

        root.addWidget(PageHeader(
            "Settings",
            "Application preferences. OpenFOAM itself is configured only through its official "
            "bashrc — these settings never override it.",
        ))

        card = Card("Workspace & execution")
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(10)

        ws_row = QHBoxLayout()
        self.workspace_edit = QLineEdit(self.ctx.settings.workspace)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_workspace)
        ws_row.addWidget(self.workspace_edit, 1)
        ws_row.addWidget(browse)
        ws_wrap = QWidget()
        ws_wrap.setLayout(ws_row)
        form.addRow("Workspace (case root)", ws_wrap)

        self.cores = QSpinBox()
        self.cores.setRange(1, 256)
        self.cores.setValue(self.ctx.settings.default_cores)
        form.addRow("Default MPI subdomains", self.cores)

        self.job_timeout = QSpinBox()
        self.job_timeout.setRange(1, 168)
        self.job_timeout.setValue(max(1, self.ctx.settings.job_timeout_s // 3600))
        self.job_timeout.setSuffix(" h")
        form.addRow("Default solver timeout", self.job_timeout)

        self.auto_mesh = QCheckBox("Prompt to run checkMesh after blockMesh")
        self.auto_mesh.setChecked(self.ctx.settings.auto_check_mesh)
        form.addRow(self.auto_mesh)

        self.write_logs = QCheckBox("Save every run console into <case>/logs/")
        self.write_logs.setChecked(self.ctx.settings.write_log_files)
        form.addRow(self.write_logs)

        self.auto_provision = QCheckBox(
            "Automatically install OpenFOAM Foundation v14 on startup when missing "
            "(official openfoam.org packages; asks for admin rights)"
        )
        self.auto_provision.setChecked(self.ctx.settings.auto_provision_openfoam)
        form.addRow(self.auto_provision)
        card.add_layout(form)

        save_row = QHBoxLayout()
        save_btn = QPushButton("Save settings")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)
        save_row.addWidget(save_btn)
        self.status = Banner("", "info")
        save_row.addWidget(self.status, 1)
        card.add_layout(save_row)
        root.addWidget(card)

        about = Card("About OpenFOAM GUI")
        text = QLabel(
            f"Version {__version__}\n\n"
            "OpenFOAM GUI drives the OpenFOAM Foundation v14 release — the official open-source "
            "CFD toolchain from openfoam.org. OpenFOAM is licensed under the GNU GPL; this "
            "application under the MIT license.\n\n"
            "OpenFOAM is a registered trademark of OpenCFD Ltd. The OpenFOAM Foundation and "
            "openfoam.org are the canonical sources for the version 14 release.\n\n"
            "Verification commands (shown, never faked): /opt/openfoam14/etc/bashrc sourcing, "
            "WM_PROJECT_VERSION == 14, foamVersion, blockMesh/checkMesh exit codes, solver-log "
            "parsing. No solver output is ever synthesized by this application."
        )
        text.setWordWrap(True)
        text.setStyleSheet("font-size: 12px; color:#334155;")
        about.add_widget(text)
        root.addWidget(about)
        root.addStretch(1)

    def _browse_workspace(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select workspace", self.workspace_edit.text())
        if chosen:
            self.workspace_edit.setText(chosen)

    def _save(self) -> None:
        raw = self.workspace_edit.text().strip()
        if raw:
            self.ctx.settings.workspace = raw
        self.ctx.settings.default_cores = self.cores.value()
        self.ctx.settings.job_timeout_s = self.job_timeout.value() * 3600
        self.ctx.settings.auto_check_mesh = self.auto_mesh.isChecked()
        self.ctx.settings.write_log_files = self.write_logs.isChecked()
        self.ctx.settings.auto_provision_openfoam = self.auto_provision.isChecked()
        try:
            self.ctx.save_settings()
        except OSError as exc:
            self.status.set_text(f"Could not save settings: {exc}", "danger")
            return
        self.status.set_text("Settings saved.", "success")
        self.ctx.signals.status_message.emit("Settings saved.")
