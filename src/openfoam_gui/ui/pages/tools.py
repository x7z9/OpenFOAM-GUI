"""Tool Check page: every external tool the workflow can use, with one-click installs.

Sections (mirrors what the workflow needs):
  1. OpenFOAM Foundation v14 programs (blockMesh, snappyHexMesh, checkMesh, …)
  2. External tools & post-processing (gmsh, gnuplot)
  3. Build dependencies — only needed to compile OpenFOAM from source
  4. Isolated Python environment (``<workspace>/.venv``) for numeric/ML packages

Install policy: apt via pkexec/sudo -n (or WSL root), PyPI into the venv as the
current user. Nothing installs without a click; everything is logged.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import provision, toolcheck, venv
from openfoam_gui.core.openfoam import TargetEnvironment
from openfoam_gui.ui.widgets import Card, PageHeader

_FIND_CMD = "which / command -v"


def _status_item(found: bool, detail: str) -> QTableWidgetItem:
    item = QTableWidgetItem(("✓  " if found else "✗  ") + (detail if found else "MISSING"))
    item.setForeground(Qt.GlobalColor.darkGreen if found else Qt.GlobalColor.darkRed)
    return item


class ToolCheckPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._report: toolcheck.ToolCheckReport | None = None
        self._job_id: str | None = None
        self._pip_job_id: str | None = None

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Tool check",
            "Everything the workflow can use, and what to install if it is missing. "
            "Probes run against the same target as the rest of the app "
            "(native Linux, or the selected WSL2 Ubuntu).",
        ))

        self.target_label = QLabel()
        self.target_label.setStyleSheet("color:#475569; font-size:12px;")
        layout.addWidget(self.target_label)

        detect_row = QHBoxLayout()
        self.detect_button = QPushButton("Detect tools now")
        self.detect_button.setObjectName("primary")
        self.detect_button.clicked.connect(self._detect)
        detect_row.addWidget(self.detect_button)
        detect_row.addStretch(1)
        layout.addLayout(detect_row)

        # ------------------------------------------- OpenFOAM programs card
        of_card = Card("OpenFOAM programs",
                       "Solver ecosystem itself. Missing pieces come from the official "
                       "openfoam14 package — the installer button repairs them.")
        self.of_table, self.of_status = self._make_table()
        of_card.add_widget(self.of_table)
        of_row = QHBoxLayout()
        self.of_install = QPushButton("Install / repair openfoam14 (official repository)")
        self.of_install.clicked.connect(self._repair_openfoam)
        self.of_missing_apt = QPushButton("Install missing pieces via apt")
        self.of_missing_apt.setToolTip("Installs paraview and openmpi-bin (official Ubuntu packages).")
        self.of_missing_apt.clicked.connect(lambda: self._apt_install(self._of_missing_packages()))
        of_row.addWidget(self.of_install)
        of_row.addWidget(self.of_missing_apt)
        of_row.addStretch(1)
        of_card.add_layout(of_row)
        layout.addWidget(of_card)

        # ------------------------------------------- external tools card
        ext_card = Card("External tools & post-processing",
                        "gmsh (external mesher), gnuplot (quick terminal plots). "
                        "Both are optional but useful.")
        self.ext_table, self.ext_status = self._make_table()
        ext_card.add_widget(self.ext_table)
        ext_row = QHBoxLayout()
        self.ext_install = QPushButton("Install missing (gmsh, gnuplot)")
        self.ext_install.clicked.connect(lambda: self._apt_install(["gmsh", "gnuplot-nox"]))
        ext_row.addWidget(self.ext_install)
        ext_row.addStretch(1)
        ext_card.add_layout(ext_row)
        layout.addWidget(ext_card)

        # ------------------------------------------- build dependencies card
        bd_card = Card("Build dependencies (only to compile OpenFOAM from source)",
                       "Not needed to run the app — openfoam14 ships binaries. Needed if you "
                       "intend to build the vendored source in third_party/. "
                       "Official Ubuntu packages only.")
        self.bd_table, self.bd_status = self._make_table()
        bd_card.add_widget(self.bd_table)
        bd_row = QHBoxLayout()
        self.bd_install = QPushButton("Install build dependencies")
        self.bd_install.setToolTip("build-essential cmake flex bison libopenmpi-dev libscotch-dev "
                                   "libmetis-dev libcgal-dev libfftw3-dev zlib1g-dev")
        self.bd_install.clicked.connect(self._install_build_deps)
        bd_row.addWidget(self.bd_install)
        bd_row.addStretch(1)
        bd_card.add_layout(bd_row)
        layout.addWidget(bd_card)

        # ------------------------------------------- python environment card
        py_card = Card("Python environment — isolated venv",
                       "The analysis/ML packages live in an isolated venv inside your "
                       "workspace (<workspace>/.venv) — never your system Python.")
        py_form = QFormLayout()
        self.venv_path_label = QLabel()
        self.venv_path_label.setStyleSheet("color:#475569; font-size:12px;")
        self.venv_python_label = QLabel()
        self.venv_python_label.setStyleSheet("color:#475569; font-size:12px;")
        py_form.addRow("venv:", self.venv_path_label)
        py_form.addRow("interpreter:", self.venv_python_label)
        py_card.add_layout(py_form)
        self.py_table, self.py_status = self._make_table(packages=True)
        py_card.add_widget(self.py_table)
        py_row = QHBoxLayout()
        self.py_install_all = QPushButton("Install Python packages (venv)")
        self.py_install_all.setObjectName("primary")
        self.py_install_all.setToolTip("Creates <workspace>/.venv if needed, then installs "
                                       "numpy, matplotlib, pandas, scikit-learn, scipy, pyvista from PyPI.")
        self.py_install_all.clicked.connect(lambda: self._pip_install(all_packages=True))
        self.py_install_missing = QPushButton("Install missing only")
        self.py_install_missing.clicked.connect(lambda: self._pip_install(all_packages=False))
        py_row.addWidget(self.py_install_all)
        py_row.addWidget(self.py_install_missing)
        py_row.addStretch(1)
        py_card.add_layout(py_row)
        layout.addWidget(py_card)

        # ------------------------------------------- shared log
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Probe output and install logs will appear here…")
        self.log_box.setMaximumHeight(180)
        self.log_box.setVisible(False)
        layout.addWidget(self.log_box)
        layout.addStretch(1)

        # seed tables
        self._fill_table(self.of_table, toolcheck.OPENFOAM_TOOLS)
        self._fill_table(self.ext_table, toolcheck.EXTERNAL_TOOLS)
        self._fill_table(self.bd_table, toolcheck.BUILD_DEPS)
        self._refresh_python_card()
        self._target_label_update()

        self.ctx.bridge.finished.connect(self._on_bridge_finished)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _make_table(packages: bool = False):
        table = QTableWidget(0, 3)
        headers = ["Package" if packages else "Tool",
                   "Why" if packages else "What for",
                   "Status"]
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setMinimumHeight(120)
        return table, None

    @staticmethod
    def _fill_table(table, specs):
        table.setRowCount(len(specs))
        for row, spec in enumerate(specs):
            table.setItem(row, 0, QTableWidgetItem(spec.name))
            table.setItem(row, 1, QTableWidgetItem(spec.purpose))
            item = QTableWidgetItem("not probed yet")
            item.setForeground(Qt.GlobalColor.gray)
            table.setItem(row, 2, item)
        table.resizeColumnsToContents()
        table.setColumnWidth(1, 420)

    def _fill_python_table(self):
        specs = venv.PKG_SPECS
        statuses = {s.name.lower(): s for s in venv.package_statuses(self._workspace())}
        table = self.py_table
        table.setRowCount(len(specs))
        for row, (name, why, optional) in enumerate(specs):
            table.setItem(row, 0, QTableWidgetItem(name + ("  (optional)" if optional else "")))
            table.setItem(row, 1, QTableWidgetItem(why))
            st = statuses.get(name.lower())
            if st and st.installed:
                item = QTableWidgetItem(f"✓  installed {st.version}")
                item.setForeground(Qt.GlobalColor.darkGreen)
            else:
                item = QTableWidgetItem("✗  missing")
                item.setForeground(Qt.GlobalColor.darkRed)
            table.setItem(row, 2, item)
        table.resizeColumnsToContents()
        table.setColumnWidth(1, 420)

    def _workspace(self) -> Path:
        return Path(self.ctx.settings.workspace)

    def _target(self) -> TargetEnvironment:
        if self.ctx.is_windows_host():
            distro = getattr(self.ctx, "selected_distro", None)
            return TargetEnvironment(kind="wsl", distro=distro)
        return TargetEnvironment(kind="linux")

    def _target_label_update(self):
        self.target_label.setText(f"Target: {self._target().label}")

    def _log(self, text: str):
        self.log_box.setVisible(True)
        self.log_box.appendPlainText(text.rstrip("\n"))

    # ------------------------------------------------------------ detection
    def _detect(self):
        target = self._target()
        self._target_label_update()
        self.detect_button.setEnabled(False)
        self.detect_button.setText("Detecting…")
        self._log(f"$ probe {target.label}\n")
        self.ctx.bridge.run("toolcheck", toolcheck.check_tools, target, 30.0)

    def _on_bridge_finished(self, job_id: str, result) -> None:
        if job_id == "toolcheck":
            self.detect_button.setEnabled(True)
            self.detect_button.setText("Detect tools now")
            if isinstance(result, Exception):
                self._log(f"probe failed: {result}")
                return
            self._report = result
            self._apply_report(result)
        elif job_id == "venv-refresh":
            self._refresh_python_card()

    def _apply_report(self, report: toolcheck.ToolCheckReport) -> None:
        table_map = [
            (self.of_table, toolcheck.OPENFOAM_TOOLS),
            (self.ext_table, toolcheck.EXTERNAL_TOOLS),
            (self.bd_table, toolcheck.BUILD_DEPS),
        ]
        for table, specs in table_map:
            for row, spec in enumerate(specs):
                st = report.statuses.get(spec.key)
                table.setItem(row, 2, _status_item(bool(st and st.found), (st.detail if st else "")))
        self._log(report.raw.rstrip() or "(no output)")

    # -------------------------------------------------------------- apt jobs
    def _of_missing_packages(self) -> list[str]:
        if self._report is None:
            return [s.apt_package for s in toolcheck.OPENFOAM_TOOLS if s.apt_package]
        return toolcheck.missing_apt_packages(toolcheck.OPENFOAM_TOOLS, self._report)

    def _apt_install(self, packages: list[str]) -> None:
        if not packages:
            self._log("Nothing missing — every required package was found.")
            return
        target = self._target()
        supported, reason, argv, _elevation = toolcheck.apt_plan(target, packages)
        if not supported or argv is None:
            self._log(f"Cannot install automatically: {reason}\n\n" + toolcheck.tool_fix_hint(packages))
            return
        self._run_apt_job(argv, packages, reason)

    def _install_build_deps(self) -> None:
        if self._report is not None:
            missing = toolcheck.missing_apt_packages(toolcheck.BUILD_DEPS, self._report)
            packages = missing or [s.apt_package for s in toolcheck.BUILD_DEPS if s.apt_package]
        else:
            packages = [s.apt_package for s in toolcheck.BUILD_DEPS if s.apt_package]
        self._apt_install(packages)

    def _repair_openfoam(self) -> None:
        target = self._target()
        plan = provision.provision_plan(target)
        if not plan.supported or plan.argv is None:
            self._log(f"Cannot install automatically: {plan.reason}\n\n" + provision.expected_commands_text())
            return
        self._run_apt_job(plan.argv, ["openfoam14"], plan.reason)

    def _run_apt_job(self, argv: list[str], packages: list[str], reason: str) -> None:
        self._log(f"Elevated install of: {', '.join(packages)}\n({reason})\n")
        self._job_id = self.ctx.start_job(
            f"Install {' '.join(packages)}", argv, timeout_s=2400,
        )
        self.ctx.signals.job_line.connect(self._on_job_line)
        self.ctx.signals.job_finished.connect(self._on_apt_finished)

    def _on_job_line(self, job_id: str, line: str, stream: str) -> None:
        if job_id == self._job_id or job_id == self._pip_job_id:
            self._log(line)

    def _on_apt_finished(self, job_id: str, result) -> None:
        if job_id != self._job_id:
            return
        self.ctx.signals.job_line.disconnect(self._on_job_line)
        self.ctx.signals.job_finished.disconnect(self._on_apt_finished)
        code = getattr(result, "returncode", "?")
        self._log(f"\n==> Install finished (exit {code}). Re-probing…")
        self._detect()

    # ------------------------------------------------------------ pip jobs
    def _pip_install(self, all_packages: bool) -> None:
        workspace = self._workspace()
        missing = venv.missing_packages(workspace)
        packages = [name for name, _why, _opt in venv.PKG_SPECS] if all_packages else missing
        if not packages:
            self._log("All Python packages already installed in the venv.")
            return
        host = venv.find_host_python()
        if host is None:
            self._log("Python 3 was not found on this machine (tried python3, python, py -3).\n"
                      "Install Python 3.10+ from https://www.python.org/downloads/ and try again.")
            return
        venv_dir = venv.venv_path(workspace)
        interpreter = venv.interpreter_path(venv_dir)
        if interpreter.exists():
            argv = [str(interpreter), "-m", "pip", "install", "--disable-pip-version-check", *packages]
            self._start_pip_job(argv, packages)
            return
        argv = host + ["-m", "venv", str(venv_dir)]
        self._log(f"Creating isolated venv: {venv_dir}\n")
        self._pending_packages = packages
        self._pip_job_id = self.ctx.start_job("Create venv", argv, timeout_s=300)
        self.ctx.signals.job_line.connect(self._on_job_line)
        self.ctx.signals.job_finished.connect(self._on_venv_created)

    def _on_venv_created(self, job_id: str, result) -> None:
        if job_id != self._pip_job_id:
            return
        self.ctx.signals.job_line.disconnect(self._on_job_line)
        self.ctx.signals.job_finished.disconnect(self._on_venv_created)
        code = getattr(result, "returncode", "?")
        if code != 0:
            self._log(f"venv creation failed (exit {code}). See the output above.")
            return
        interpreter = venv.interpreter_path(venv.venv_path(self._workspace()))
        packages = getattr(self, "_pending_packages", [])
        argv = [str(interpreter), "-m", "pip", "install", "--disable-pip-version-check", *packages]
        self._start_pip_job(argv, packages)

    def _start_pip_job(self, argv: list[str], packages: list[str]) -> None:
        self._log(f"Installing into the isolated venv: {', '.join(packages)}\n")
        self._pip_job_id = self.ctx.start_job("Install Python packages", argv, timeout_s=1800)
        self.ctx.signals.job_line.connect(self._on_job_line)
        self.ctx.signals.job_finished.connect(self._on_pip_finished)

    def _on_pip_finished(self, job_id: str, result) -> None:
        if job_id != self._pip_job_id:
            return
        self.ctx.signals.job_line.disconnect(self._on_job_line)
        self.ctx.signals.job_finished.disconnect(self._on_pip_finished)
        code = getattr(result, "returncode", "?")
        self._log(f"\n==> pip finished (exit {code}).")
        self._refresh_python_card()

    def _refresh_python_card(self) -> None:
        workspace = self._workspace()
        info = venv.venv_info(workspace)
        self.venv_path_label.setText(str(info.path))
        if info.exists:
            self.venv_python_label.setText(info.detail)
        else:
            self.venv_python_label.setText("not created yet — created automatically on first install")
        self._fill_python_table()
