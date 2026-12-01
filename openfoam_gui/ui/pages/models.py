"""Models & Boundary Conditions page: physical model, numerics and BCs."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen import bc_edit, templates
from openfoam_gui.casegen.generator import regenerate_model_files
from openfoam_gui.casegen.spec import BC_TYPES, FLUID_PRESETS, RAS_MODELS
from openfoam_gui.ui.widgets import Banner, Card, PageHeader


class ModelsPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._field_files: dict[str, Path] = {}

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Models & Boundary Conditions",
            "Review and adjust the physical model, numerical setup and per-patch boundary "
            "conditions of the open case. Applying edits rewrites only the affected files "
            "(originals are backed up next to the file).",
        ))

        self.no_case = Banner("No case is open — create or open one on the Case Setup page.", "warning")
        layout.addWidget(self.no_case)

        # ---------------------------------------------------- physical model
        model_card = Card("Physical model")
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(10)

        self.fluid_combo = QComboBox()
        for preset in FLUID_PRESETS:
            self.fluid_combo.addItem(preset.name, preset.key)
        form.addRow("Fluid", self.fluid_combo)

        self.nu_spin = QDoubleSpinBox()
        self.nu_spin.setDecimals(6)
        self.nu_spin.setRange(1e-9, 1e2)
        self.nu_spin.setSuffix(" m²/s")
        form.addRow("Kinematic viscosity ν", self.nu_spin)

        sim_row = QHBoxLayout()
        self.sim_laminar = QRadioButton("Laminar")
        self.sim_ras = QRadioButton("RAS (RANS)")
        self.sim_ras.setChecked(True)
        from PySide6.QtWidgets import QButtonGroup
        sim_group = QButtonGroup(self)
        sim_group.addButton(self.sim_laminar)
        sim_group.addButton(self.sim_ras)
        sim_row.addWidget(self.sim_laminar)
        sim_row.addWidget(self.sim_ras)
        sim_row.addStretch(1)
        sim_wrap = QWidget()
        sim_wrap.setLayout(sim_row)
        sim_row.setContentsMargins(0, 0, 0, 0)
        form.addRow("Regime", sim_wrap)

        self.ras_combo = QComboBox()
        for model in RAS_MODELS:
            self.ras_combo.addItem(model.label, model.key)
        self.ras_combo.setCurrentIndex([m.key for m in RAS_MODELS].index("kOmegaSST"))
        form.addRow("RAS model (v14-tested)", self.ras_combo)

        self.estimates_label = QLabel("Estimates: k=—, ω=—, ε=—")
        self.estimates_label.setStyleSheet("font-size: 11px; color:#475569; font-family: monospace;")
        form.addRow("Derived turbulence quantities", self.estimates_label)
        model_card.add_layout(form)

        apply_row = QHBoxLayout()
        self.apply_model_btn = QPushButton("Apply model to case")
        self.apply_model_btn.setObjectName("primary")
        self.apply_model_btn.clicked.connect(self._apply_model)
        apply_row.addWidget(self.apply_model_btn)
        self.model_status = Banner("", "info")
        apply_row.addWidget(self.model_status, 1)
        model_card.add_layout(apply_row)
        layout.addWidget(model_card)

        # ------------------------------------------------------- run numerics
        numerics = Card("Time & discretization")
        nform = QFormLayout()
        nform.setHorizontalSpacing(20)
        nform.setVerticalSpacing(10)
        mode_row = QHBoxLayout()
        self.mode_steady = QRadioButton("Steady (SIMPLE)")
        self.mode_transient = QRadioButton("Transient (PIMPLE)")
        from PySide6.QtWidgets import QButtonGroup as _BG
        mode_group = _BG(self)
        mode_group.addButton(self.mode_steady)
        mode_group.addButton(self.mode_transient)
        self.mode_steady.setChecked(True)
        self.mode_steady.toggled.connect(self._on_mode_toggled)
        mode_row.addWidget(self.mode_steady)
        mode_row.addWidget(self.mode_transient)
        mode_row.addStretch(1)
        mode_wrap = QWidget()
        mode_wrap.setLayout(mode_row)
        mode_row.setContentsMargins(0, 0, 0, 0)
        nform.addRow("Time mode", mode_wrap)
        self.end_time = QDoubleSpinBox()
        self.end_time.setRange(1e-3, 1e7)
        self.end_time.setValue(2000.0)
        self.end_time.setDecimals(3)
        self.end_time_label = QLabel("endTime [iterations]")
        nform.addRow(self.end_time_label, self.end_time)
        self.delta_t = QDoubleSpinBox()
        self.delta_t.setRange(1e-6, 1e3)
        self.delta_t.setValue(1.0)
        self.delta_t.setDecimals(6)
        self.delta_t_label = QLabel("deltaT [1 iteration]")
        nform.addRow(self.delta_t_label, self.delta_t)
        self.write_interval = QSpinBox()
        self.write_interval.setRange(1, 100000)
        self.write_interval.setValue(200)
        nform.addRow("writeInterval [steps]", self.write_interval)
        numerics.add_layout(nform)
        n_row = QHBoxLayout()
        self.apply_numerics_btn = QPushButton("Apply numerics to case")
        self.apply_numerics_btn.setObjectName("primary")
        self.apply_numerics_btn.clicked.connect(self._apply_numerics)
        n_row.addWidget(self.apply_numerics_btn)
        self.numerics_status = Banner("", "info")
        n_row.addWidget(self.numerics_status, 1)
        numerics.add_layout(n_row)
        layout.addWidget(numerics)

        # ---------------------------------------------------- boundary fields
        bc_card = Card("Boundary conditions (0/ field files)",
                       "One row per patch/field combination found in the case on disk. "
                       "Type is validated against a known v14-compatible list; values are "
                       "written back verbatim (prefixed with `uniform` unless already "
                       "`uniform`/`nonuniform`).")
        self.bc_table = QTableWidget(0, 4)
        self.bc_table.setHorizontalHeaderLabels(["Patch", "Field", "Type", "Value"])
        self.bc_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.bc_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.bc_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.bc_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.bc_table.verticalHeader().setVisible(False)
        self.bc_table.setMinimumHeight(260)
        bc_card.add_widget(self.bc_table)
        bc_row = QHBoxLayout()
        self.apply_bc_btn = QPushButton("Apply BC edits")
        self.apply_bc_btn.setObjectName("primary")
        self.apply_bc_btn.clicked.connect(self._apply_bc_edits)
        self.reload_bc_btn = QPushButton("Reload from disk")
        self.reload_bc_btn.clicked.connect(self._reload_bc_table)
        bc_row.addWidget(self.apply_bc_btn)
        bc_row.addWidget(self.reload_bc_btn)
        self.bc_status = Banner("", "info")
        bc_row.addWidget(self.bc_status, 1)
        bc_card.add_layout(bc_row)
        layout.addWidget(bc_card)

        revalidate_row = QHBoxLayout()
        self.revalidate_btn = QPushButton("Re-run full validation →")
        self.revalidate_btn.setObjectName("link")
        self.revalidate_btn.clicked.connect(lambda: self.ctx.signals.navigate_to.emit("validation"))
        revalidate_row.addWidget(self.revalidate_btn)
        revalidate_row.addStretch(1)
        layout.addLayout(revalidate_row)
        layout.addStretch(1)

        # wire-up
        self.ctx.signals.case_changed.connect(self._on_case_changed)
        self.ctx.signals.config_changed.connect(self._on_config_changed)
        self.fluid_combo.currentIndexChanged.connect(self._refresh_estimates)
        self.nu_spin.valueChanged.connect(self._refresh_estimates)
        self.sim_ras.toggled.connect(self.ras_combo.setEnabled)
        self.sim_ras.toggled.connect(self._refresh_estimates)
        self.ras_combo.currentIndexChanged.connect(self._refresh_estimates)
        self._on_case_changed(self.ctx.current_case)

    # -------------------------------------------------------------- helpers
    def _current_config(self):
        cfg = self.ctx.case_config
        return cfg

    def _require_case(self):
        case = self.ctx.current_case
        if case is None:
            self.no_case.set_text("No case is open — create or open one first.", "warning")
            return None
        return case

    def _require_metadata(self):
        cfg = self._current_config()
        if cfg is None:
            self.model_status.set_text(
                "This case has no openfoam-gui metadata (case.openfoam-gui.json) — model files "
                "can't be regenerated safely. Boundary-condition editing still works.",
                "warning",
            )
            return None
        return cfg

    # --------------------------------------------------------------- slots
    def _on_case_changed(self, path) -> None:
        self.no_case.setVisible(path is None)
        if path is None:
            self.bc_table.setRowCount(0)
            return
        cfg = self.ctx.load_case_config(path)
        if cfg is not None:
            self._populate_from_config(cfg)
        self._reload_bc_table()

    def _on_config_changed(self, cfg) -> None:
        if cfg is not None:
            self._populate_from_config(cfg)

    def _populate_from_config(self, cfg) -> None:
        key = cfg.fluid_key
        index = self.fluid_combo.findData(key)
        if index >= 0:
            self.fluid_combo.blockSignals(True)
            self.fluid_combo.setCurrentIndex(index)
            self.fluid_combo.blockSignals(False)
        self.nu_spin.blockSignals(True)
        self.nu_spin.setValue(cfg.nu())
        self.nu_spin.blockSignals(False)
        self.sim_ras.setChecked(cfg.simulation_type.upper() == "RAS")
        self.sim_laminar.setChecked(cfg.simulation_type.lower() == "laminar")
        ras_index = self.ras_combo.findData(cfg.ras_model)
        if ras_index >= 0:
            self.ras_combo.setCurrentIndex(ras_index)
        self.mode_steady.setChecked(cfg.run.steady)
        self.mode_transient.setChecked(not cfg.run.steady)
        self.end_time_label.setText("endTime [iterations]" if cfg.run.steady else "endTime [s]")
        self.delta_t_label.setText("deltaT [1 iteration]" if cfg.run.steady else "deltaT [s]")
        self.end_time.setValue(cfg.run.end_time)
        self.delta_t.setValue(cfg.run.delta_t)
        self.write_interval.setValue(int(cfg.run.write_interval))
        self._refresh_estimates()

    def _on_mode_toggled(self, steady: bool) -> None:
        if steady:
            self.end_time_label.setText("endTime [iterations]")
            self.delta_t_label.setText("deltaT [1 iteration]")
        else:
            self.end_time_label.setText("endTime [s]")
            self.delta_t_label.setText("deltaT [s]")

    def _refresh_estimates(self) -> None:
        cfg = self._current_config()
        u_ref = 1.0
        height = 0.1
        if cfg is not None:
            u_ref = cfg.mesh.inlet_velocity if cfg.mesh.archetype == "duct" else cfg.mesh.lid_velocity
            height = cfg.mesh.ly
        nu = self.nu_spin.value()
        k, omega, epsilon, _v2 = templates.turbulent_estimates(u_ref, height)
        regime = "laminar" if self.sim_laminar.isChecked() else f"RAS: {self.ras_combo.currentData()}"
        self.estimates_label.setText(
            f"({regime})  k = {k:.4e} m²/s²   ω = {omega:.4e} 1/s   "
            f"ε = {epsilon:.4e} m²/s³   ν = {nu:.3e} m²/s"
        )

    def _model_config(self):
        cfg = self._require_metadata()
        if cfg is None:
            return None
        import copy

        cfg = copy.deepcopy(cfg)
        key = self.fluid_combo.currentData()
        cfg.fluid_key = key
        cfg.custom_nu = self.nu_spin.value()
        cfg.simulation_type = "RAS" if self.sim_ras.isChecked() else "laminar"
        cfg.ras_model = self.ras_combo.currentData()
        return cfg

    def _apply_model(self) -> None:
        case = self._require_case()
        cfg = self._model_config()
        if case is None or cfg is None:
            return
        try:
            written = regenerate_model_files(cfg, case)
        except OSError as exc:
            self.model_status.set_text(f"Write failed: {exc}", "danger")
            return
        self.ctx.set_config(cfg)
        self.model_status.set_text(
            "Applied: " + ", ".join(p.name for p in written) + " (backups saved as *.bak-*)", "success"
        )
        # turbulence model change may add/remove field files — tell the user explicitly
        self._reload_bc_table()

    def _apply_numerics(self) -> None:
        case = self._require_case()
        cfg = self._model_config()
        if case is None or cfg is None:
            return
        cfg.run.steady = self.mode_steady.isChecked()
        cfg.run.end_time = self.end_time.value()
        cfg.run.delta_t = self.delta_t.value()
        cfg.run.write_interval = self.write_interval.value()
        try:
            written = regenerate_model_files(cfg, case)
        except OSError as exc:
            self.numerics_status.set_text(f"Write failed: {exc}", "danger")
            return
        self.ctx.set_config(cfg)
        self.numerics_status.set_text(
            "Applied: " + ", ".join(p.name for p in written) + " (backups saved as *.bak-*)", "success"
        )

    # ------------------------------------------------------------------ BCs
    def _field_dir(self):
        case = self.ctx.current_case
        return (case / "0") if case else None

    def _reload_bc_table(self) -> None:
        self.bc_table.setRowCount(0)
        field_dir = self._field_dir()
        if field_dir is None or not field_dir.is_dir():
            return
        self._field_files = {}
        rows = []
        for field_file in sorted(field_dir.glob("*")):
            if not field_file.is_file():
                continue
            try:
                bcs = bc_edit.read_boundary_bcs(field_file)
            except Exception:
                bcs = {}
            for patch, (btype, value) in bcs.items():
                rows.append((patch, field_file.name, btype, value))
            self._field_files[field_file.name] = field_file
        rows.sort(key=lambda r: (r[0], r[1]))
        self.bc_table.setRowCount(len(rows))
        for i, (patch, field, btype, value) in enumerate(rows):
            self.bc_table.setItem(i, 0, QTableWidgetItem(patch))
            self.bc_table.setItem(i, 1, QTableWidgetItem(field))
            combo = QComboBox()
            for candidate in BC_TYPES:
                combo.addItem(candidate)
            index = combo.findText(btype)
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.addItem(btype)
                combo.setCurrentIndex(combo.count() - 1)
            self.bc_table.setCellWidget(i, 2, combo)
            value_item = QTableWidgetItem(value or "")
            self.bc_table.setItem(i, 3, value_item)
        self.bc_table.resizeRowsToContents()

    def _apply_bc_edits(self) -> None:
        field_dir = self._field_dir()
        if field_dir is None:
            return
        edits_per_field: dict[str, dict[str, tuple[str, str | None]]] = {}
        errors: list[str] = []
        for i in range(self.bc_table.rowCount()):
            patch = self.bc_table.item(i, 0).text()
            field = self.bc_table.item(i, 1).text()
            combo = self.bc_table.cellWidget(i, 2)
            btype = combo.currentText().strip() if combo else "zeroGradient"
            value_item = self.bc_table.item(i, 3)
            raw_value = (value_item.text().strip() if value_item else "")
            value = raw_value if raw_value else None
            needs_value = btype in {"fixedValue", "fixedGradient", "mixed"}
            if needs_value and not value:
                errors.append(f"{field}/{patch}: {btype} requires a value (e.g. \"uniform (1 0 0)\").")
            edits_per_field.setdefault(field, {})[patch] = (btype, value)
        if errors:
            self.bc_status.set_text("Fix these first:\n" + "\n".join(errors), "danger")
            return
        applied: list[str] = []
        for field, edits in edits_per_field.items():
            path = field_dir / field
            try:
                bc_edit.apply_bc_edits_to_file(path, edits)
                applied.append(field)
            except (OSError, ValueError) as exc:
                errors.append(f"{field}: {exc}")
        if errors:
            self.bc_status.set_text("Some files failed: " + "; ".join(errors), "danger")
        else:
            self.bc_status.set_text(
                "Updated: " + ", ".join(sorted(applied)) + " (backups: *.bak)", "success"
            )
        self._reload_bc_table()
