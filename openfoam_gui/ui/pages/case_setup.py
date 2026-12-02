"""Case Setup page: create a new v14 case wizard or open an existing one."""

from __future__ import annotations

import contextlib
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen import templates
from openfoam_gui.casegen.generator import generate_case
from openfoam_gui.casegen.spec import (
    FLUID_PRESETS,
    RAS_MODELS,
    CaseConfig,
    ForcesSpec,
    MeshSpec,
    ProbesSpec,
    RunSpec,
)
from openfoam_gui.ui.layout import ResponsiveSplit
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.cards import StatTile

FLUID_CUSTOM_KEY = "custom"


class CaseSetupPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(12)

        layout.addWidget(PageHeader(
            "Case Setup",
            "Create a complete, runnable OpenFOAM Foundation v14 case from a verified template, "
            "or open an existing case in the workspace.",
        ))

        tabs = QTabWidget()
        tabs.addTab(self._build_new_case_tab(), "New case")
        tabs.addTab(self._build_open_tab(), "Open existing")
        layout.addWidget(tabs, 1)

        self._refresh_estimates()

    # ---------------------------------------------------------------- tabs
    def _build_new_case_tab(self) -> QWidget:
        tab = QWidget()
        # Form + live summary sit side by side on desktop and stack on narrow
        # windows, so input values never get squeezed into an unreadable column.
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ------------------------------------------------------------- form
        sections = QTabWidget()
        tab1 = QWidget()
        sec1 = QVBoxLayout(tab1)
        sec1.setContentsMargins(2, 10, 2, 2)
        sec1.setSpacing(10)
        tab2 = QWidget()
        sec2 = QVBoxLayout(tab2)
        sec2.setContentsMargins(2, 10, 2, 2)
        sec2.setSpacing(10)
        tab3 = QWidget()
        sec3 = QVBoxLayout(tab3)
        sec3.setContentsMargins(2, 10, 2, 2)
        sec3.setSpacing(10)

        identity = Card("Case identity")
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(6)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. cavity-tutorial  (letters, digits, . _ -)")
        self.name_edit.setMaxLength(128)
        self.name_edit.textChanged.connect(self._refresh_estimates)
        form.addRow("Case name", self.name_edit)
        identity.add_layout(form)
        sec1.addWidget(identity)

        physics = Card("Physics & models",
                       "Incompressible, constant-property flow — the regime the v14 "
                       "incompressibleFluid module covers officially.")
        pform = QFormLayout()
        pform.setHorizontalSpacing(20)
        pform.setVerticalSpacing(6)

        # archetype selection
        arch_row = QHBoxLayout()
        self.arch_cavity = QRadioButton("Lid-driven cavity (2D)")
        self.arch_cavity.setToolTip("Closed box, top wall driven — classic v14 tutorial template.")
        self.arch_duct = QRadioButton("Planar duct inlet → outlet (2D)")
        self.arch_duct.setToolTip("Internal flow with fixed-velocity inlet and fixed-pressure outlet.")
        self.arch_cavity.setChecked(True)
        arch_group = QButtonGroup(self)
        arch_group.addButton(self.arch_cavity)
        arch_group.addButton(self.arch_duct)
        self.arch_cavity.toggled.connect(self._on_archetype_changed)
        arch_row.addWidget(self.arch_cavity)
        arch_row.addWidget(self.arch_duct)
        arch_row.addStretch(1)
        pform.addRow("Template", self._wrap(arch_row))

        self.fluid_combo = QComboBox()
        for preset in FLUID_PRESETS:
            self.fluid_combo.addItem(preset.name, preset.key)
        self.fluid_combo.currentIndexChanged.connect(self._on_fluid_changed)
        pform.addRow("Fluid (ν, kinematic)", self.fluid_combo)

        self.nu_spin = QDoubleSpinBox()
        self.nu_spin.setDecimals(8)
        self.nu_spin.setRange(1e-9, 1e2)
        self.nu_spin.setSuffix(" m²/s")
        self.nu_spin.setValue(1.5e-05)
        self.nu_spin.setSpecialValueText("")  # never shows 0 label
        self.nu_spin.setEnabled(False)
        self.nu_spin.valueChanged.connect(self._refresh_estimates)
        pform.addRow("Kinematic viscosity", self.nu_spin)

        sim_row = QHBoxLayout()
        self.sim_laminar = QRadioButton("Laminar")
        self.sim_ras = QRadioButton("RANS (steady / transient)")
        self.sim_ras.setChecked(True)
        sim_group = QButtonGroup(self)
        sim_group.addButton(self.sim_laminar)
        sim_group.addButton(self.sim_ras)
        self.sim_laminar.toggled.connect(self._on_simtype_changed)
        sim_row.addWidget(self.sim_laminar)
        sim_row.addWidget(self.sim_ras)
        sim_row.addStretch(1)
        pform.addRow("Regime", self._wrap(sim_row))

        self.ras_combo = QComboBox()
        for model in RAS_MODELS:
            self.ras_combo.addItem(model.label, model.key)
        self.ras_combo.setCurrentIndex([m.key for m in RAS_MODELS].index("kOmegaSST"))
        self.ras_combo.currentIndexChanged.connect(self._refresh_estimates)
        pform.addRow("RAS model", self.ras_combo)
        physics.add_layout(pform)
        sec1.addWidget(physics)

        mesh_card = Card("Mesh (blockMesh)",
                         "Structured hex mesh generated with the official blockMesh utility. "
                         "For body-fitted complex geometry use the mesh page afterwards.")
        mform = QGridLayout()
        mform.setHorizontalSpacing(18)
        mform.setVerticalSpacing(6)
        self.lx = self._len_spin(0.1)
        self.ly = self._len_spin(0.1)
        self.lz = self._len_spin(0.01)
        self.nx = self._int_spin(40)
        self.ny = self._int_spin(40)
        self.nz = self._int_spin(1, minimum=1)
        self.grading_x = self._ratio_spin()
        self.grading_y = self._ratio_spin()
        cells = [
            ("Lx [m]", self.lx), ("Ly [m]", self.ly), ("Lz [m]", self.lz),
            ("nx", self.nx), ("ny", self.ny), ("nz", self.nz),
            ("grading x", self.grading_x), ("grading y", self.grading_y),
        ]
        for i, (label, widget) in enumerate(cells):
            mform.addWidget(QLabel(label), i // 2, (i % 2) * 2)
            mform.addWidget(widget, i // 2, (i % 2) * 2 + 1)
        mesh_card.add_layout(mform)

        self.lid_velocity = self._vel_spin(1.0)
        self.inlet_velocity = self._vel_spin(10.0)
        vel_form = QFormLayout()
        vel_form.setHorizontalSpacing(20)
        vel_form.setVerticalSpacing(6)
        self.lid_row_label = QLabel("Lid velocity [m/s]")
        vel_form.addRow(self.lid_row_label, self.lid_velocity)
        self.inlet_row_label = QLabel("Inlet velocity [m/s]")
        self.inlet_row_label.setVisible(False)
        self.inlet_velocity.setVisible(False)
        vel_form.addRow(self.inlet_row_label, self.inlet_velocity)
        mesh_card.add_layout(vel_form)
        sec2.addWidget(mesh_card)

        run_card = Card("Run control")
        rform = QFormLayout()
        rform.setHorizontalSpacing(20)
        rform.setVerticalSpacing(6)
        mode_row = QHBoxLayout()
        self.mode_steady = QRadioButton("Steady (SIMPLE, iteration-based)")
        self.mode_transient = QRadioButton("Transient (PIMPLE, seconds)")
        self.mode_steady.setChecked(True)
        mode_group = QButtonGroup(self)
        mode_group.addButton(self.mode_steady)
        mode_group.addButton(self.mode_transient)
        self.mode_steady.toggled.connect(self._on_mode_changed)
        mode_row.addWidget(self.mode_steady)
        mode_row.addWidget(self.mode_transient)
        mode_row.addStretch(1)
        rform.addRow("Time mode", self._wrap(mode_row))
        self.end_time = QDoubleSpinBox()
        self.end_time.setRange(0.001, 1e7)
        self.end_time.setValue(2000.0)
        self.end_time.setDecimals(3)
        self.end_time_label = QLabel("endTime [iterations]")
        rform.addRow(self.end_time_label, self.end_time)
        self.delta_t = QDoubleSpinBox()
        self.delta_t.setRange(1e-6, 1e3)
        self.delta_t.setValue(1.0)
        self.delta_t.setDecimals(6)
        self.delta_t_label = QLabel("deltaT [1 iteration]")
        rform.addRow(self.delta_t_label, self.delta_t)
        self.write_interval = QSpinBox()
        self.write_interval.setRange(1, 100000)
        self.write_interval.setValue(200)
        rform.addRow("writeInterval [steps]", self.write_interval)
        self.cores = QSpinBox()
        self.cores.setRange(1, 64)
        self.cores.setValue(max(1, min(4, os_cpu_count())))
        rform.addRow("Parallel subdomains (MPI)", self.cores)
        run_card.add_layout(rform)
        sec2.addWidget(run_card)

        fo_card = Card("Function objects (forces & probes)",
                       "Written into system/functions — read automatically by foamRun. "
                       "Output lands in postProcessing/.")
        fo_form = QFormLayout()
        fo_form.setHorizontalSpacing(20)
        fo_form.setVerticalSpacing(6)
        self.forces_enable = QCheckBox("Integrate pressure/viscous forces (forces + coefficients)")
        self.forces_enable.toggled.connect(self._on_forces_changed)
        fo_form.addRow(self.forces_enable)
        self.forces_patch = QComboBox()
        fo_form.addRow("Target patch", self.forces_patch)
        self.rho_inf = QDoubleSpinBox()
        self.rho_inf.setRange(0.01, 20000.0)
        self.rho_inf.setValue(1.204)
        self.rho_inf.setSuffix(" kg/m³")
        fo_form.addRow("Reference density ρ∞", self.rho_inf)
        ref_grid = QGridLayout()
        self.a_ref = QDoubleSpinBox()
        self.a_ref.setRange(1e-6, 1e3)
        self.a_ref.setValue(0.01)
        self.a_ref.setSuffix(" m²")
        self.l_ref = QDoubleSpinBox()
        self.l_ref.setRange(1e-6, 1e3)
        self.l_ref.setValue(0.1)
        self.l_ref.setSuffix(" m")
        self.mag_u_inf = QDoubleSpinBox()
        self.mag_u_inf.setRange(1e-3, 1000.0)
        self.mag_u_inf.setValue(1.0)
        self.mag_u_inf.setSuffix(" m/s")
        ref_grid.addWidget(QLabel("Aref"), 0, 0)
        ref_grid.addWidget(self.a_ref, 0, 1)
        ref_grid.addWidget(QLabel("lRef"), 0, 2)
        ref_grid.addWidget(self.l_ref, 0, 3)
        ref_grid.addWidget(QLabel("|U∞|"), 0, 4)
        ref_grid.addWidget(self.mag_u_inf, 0, 5)
        fo_form.addRow("Reference scales", self._wrap(ref_grid))
        self.probes_enable = QCheckBox("Sample p/U/k/ω at probe points")
        fo_form.addRow(self.probes_enable)
        probe_row = QHBoxLayout()
        self.probe_x = QDoubleSpinBox()
        self.probe_x.setRange(-1e3, 1e3)
        self.probe_x.setValue(0.05)
        self.probe_x.setDecimals(4)
        self.probe_y = QDoubleSpinBox()
        self.probe_y.setRange(-1e3, 1e3)
        self.probe_y.setValue(0.05)
        self.probe_y.setDecimals(4)
        self.probe_z = QDoubleSpinBox()
        self.probe_z.setRange(-1e3, 1e3)
        self.probe_z.setValue(0.005)
        self.probe_z.setDecimals(4)
        probe_row.addWidget(QLabel("x"))
        probe_row.addWidget(self.probe_x)
        probe_row.addWidget(QLabel("y"))
        probe_row.addWidget(self.probe_y)
        probe_row.addWidget(QLabel("z"))
        probe_row.addWidget(self.probe_z)
        fo_form.addRow("Probe location", self._wrap(probe_row))
        fo_card.add_layout(fo_form)
        sec3.addWidget(fo_card)

        sec1.addStretch(1)
        sec2.addStretch(1)
        sec3.addStretch(1)
        sections.addTab(tab1, "1 · Identity and physics")
        sections.addTab(tab2, "2 · Mesh and run")
        sections.addTab(tab3, "3 · Function objects")

        left_panel = QWidget()
        left_col = QVBoxLayout(left_panel)
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(8)
        left_col.addWidget(sections, 1)
        self.create_button = QPushButton("Create case")
        self.create_button.setObjectName("primary")
        self.create_button.clicked.connect(self._create_case)
        self.create_error = QLabel("")
        self.create_error.setStyleSheet("color:#b91c1c; font-size:12px;")
        self.create_error.setWordWrap(True)
        left_col.addWidget(self.create_button)
        left_col.addWidget(self.create_error)

        # ------------------------------------------------------- side summary
        side_panel = QWidget()
        side_col = QVBoxLayout(side_panel)
        side_col.setContentsMargins(0, 0, 0, 0)
        side_col.setSpacing(10)
        summary = Card("Live summary")
        self.sum_cells = StatTile("Cell count", "1,600")
        self.sum_re = StatTile("Reynolds (U·L/ν)", "—")
        self.sum_k = StatTile("k (5% intensity)", "—")
        self.sum_res = StatTile("Expected wall y+ regime", "wall functions")
        summary.add_widget(self.sum_cells)
        summary.add_widget(self.sum_re)
        summary.add_widget(self.sum_k)
        summary.add_widget(self.sum_res)
        side_col.addWidget(summary)

        files_card = Card("Files that will be written")
        files_label = QLabel(
            "system/controlDict · fvSchemes · fvSolution · blockMeshDict\n"
            "system/decomposeParDict · functions\n"
            "constant/physicalProperties · momentumTransport\n"
            "0/U · 0/p [+ turbulence fields]\n"
            "Allrun · Allclean · case.openfoam-gui.json"
        )
        files_label.setStyleSheet("font-family: monospace; font-size: 10px; color:#334155;")
        files_label.setWordWrap(True)
        files_card.add_widget(files_label)
        side_col.addWidget(files_card)

        physics_note = Card("Assumptions enforced by this wizard")
        note = QLabel(
            "• Incompressible, isothermal, constant-viscosity Newtonian flow\n"
            "• Kinematic pressure p [m²/s²] (not Pa)\n"
            "• 2-D planar mesh (1-cell thick, frontAndBack = empty)\n"
            "• Solver module: incompressibleFluid (Foundation v14)"
        )
        note.setWordWrap(True)
        note.setStyleSheet("font-size: 11px; color:#475569;")
        physics_note.add_widget(note)
        side_col.addWidget(physics_note)
        side_col.addStretch(1)
        self.split = ResponsiveSplit(left_panel, side_panel, breakpoint=1040)
        outer.addWidget(self.split, 1)

        self._wire_estimate_refresh()
        self._on_archetype_changed()
        self._on_fluid_changed()
        return tab

    def _build_open_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(4, 12, 4, 4)
        layout.setSpacing(14)

        card = Card("Cases in the workspace",
                    f"Workspace: {self.ctx.settings.workspace}")
        self.case_list = QListWidget()
        self.case_list.setMinimumHeight(140)
        self.case_list.itemDoubleClicked.connect(lambda _item: self._open_selected())
        self.refresh_list_btn = QPushButton("Refresh list")
        self.refresh_list_btn.clicked.connect(self.refresh_cases)
        self.open_selected_btn = QPushButton("Open selected case")
        self.open_selected_btn.setObjectName("primary")
        self.open_selected_btn.clicked.connect(self._open_selected)
        self.browse_btn = QPushButton("Browse for another case…")
        self.browse_btn.clicked.connect(self._browse_case)
        row = QHBoxLayout()
        row.addWidget(self.refresh_list_btn)
        row.addStretch(1)
        row.addWidget(self.browse_btn)
        row.addWidget(self.open_selected_btn)
        self.open_status = Banner("", "info")
        card.add_widget(self.case_list, 1)
        card.add_layout(row)
        card.add_widget(self.open_status)
        layout.addWidget(card, 1)

        self.refresh_cases()
        return tab

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _wrap(layout) -> QWidget:
        widget = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        widget.setLayout(layout)
        return widget

    @staticmethod
    def _len_spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(4)
        spin.setRange(1e-4, 1e3)
        spin.setValue(value)
        spin.setSuffix(" m")
        return spin

    @staticmethod
    def _int_spin(value: int, minimum: int = 1) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, 2000)
        spin.setValue(value)
        return spin

    @staticmethod
    def _ratio_spin() -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(3)
        spin.setRange(0.05, 20.0)
        spin.setValue(1.0)
        return spin

    @staticmethod
    def _vel_spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(4)
        spin.setRange(1e-3, 1e3)
        spin.setValue(value)
        spin.setSuffix(" m/s")
        return spin

    def _wire_estimate_refresh(self) -> None:
        for spin in (self.lx, self.ly, self.lz, self.nx, self.ny, self.nz,
                     self.lid_velocity, self.inlet_velocity, self.nu_spin):
            if hasattr(spin, "valueChanged"):
                spin.valueChanged.connect(self._refresh_estimates)

    # ------------------------------------------------------------- slots
    def _on_archetype_changed(self) -> None:
        duct = self.arch_duct.isChecked()
        self.inlet_velocity.setVisible(duct)
        self.inlet_row_label.setVisible(duct)
        self.lid_velocity.setVisible(not duct)
        self.lid_row_label.setVisible(not duct)
        # forces patch options follow archetype
        self.forces_patch.clear()
        patches = ["upperWall", "lowerWall"] if duct else ["movingWall", "fixedWalls"]
        for patch in patches:
            self.forces_patch.addItem(patch, patch)
        self.rho_inf.setValue(1.204 if self.fluid_combo.currentData() != "water_20c" else 998.2)
        self._refresh_estimates()

    def _on_fluid_changed(self) -> None:
        key = self.fluid_combo.currentData()
        preset = next((p for p in FLUID_PRESETS if p.key == key), FLUID_PRESETS[0])
        self.nu_spin.blockSignals(True)
        self.nu_spin.setValue(preset.nu)
        self.nu_spin.blockSignals(False)
        self.nu_spin.setEnabled(key == FLUID_CUSTOM_KEY)
        if key == "water_20c":
            self.rho_inf.setValue(998.2)
        elif key.startswith("air"):
            self.rho_inf.setValue(1.204)
        self._refresh_estimates()

    def _on_simtype_changed(self) -> None:
        self.ras_combo.setEnabled(self.sim_ras.isChecked())
        self._refresh_estimates()

    def _on_mode_changed(self) -> None:
        steady = self.mode_steady.isChecked()
        if steady:
            self.end_time_label.setText("endTime [iterations]")
            self.delta_t_label.setText("deltaT [1 iteration]")
            self.end_time.setValue(2000.0)
            self.delta_t.setValue(1.0)
            self.write_interval.setValue(200)
        else:
            self.end_time_label.setText("endTime [s]")
            self.delta_t_label.setText("deltaT [s]")
            self.end_time.setValue(20.0)
            self.delta_t.setValue(0.005)
            self.write_interval.setValue(100)
        self._refresh_estimates()

    def _on_forces_changed(self, enabled: bool) -> None:
        for widget in (self.forces_patch, self.rho_inf, self.a_ref, self.l_ref, self.mag_u_inf):
            widget.setEnabled(enabled)

    # ------------------------------------------------------------ estimates
    def _current_config(self, name: str | None = None) -> CaseConfig:
        cfg = CaseConfig(name=(name or self.name_edit.text().strip() or "unnamed"))
        cfg.mesh = MeshSpec(
            archetype="duct" if self.arch_duct.isChecked() else "cavity",
            lx=self.lx.value(), ly=self.ly.value(), lz=self.lz.value(),
            nx=self.nx.value(), ny=self.ny.value(), nz=self.nz.value(),
            grading_x=self.grading_x.value(), grading_y=self.grading_y.value(),
            lid_velocity=self.lid_velocity.value(),
            inlet_velocity=self.inlet_velocity.value(),
        )
        cfg.fluid_key = self.fluid_combo.currentData()
        cfg.custom_nu = self.nu_spin.value()
        cfg.simulation_type = "RAS" if self.sim_ras.isChecked() else "laminar"
        cfg.ras_model = self.ras_combo.currentData()
        cfg.run = RunSpec(
            steady=self.mode_steady.isChecked(),
            end_time=self.end_time.value(),
            delta_t=self.delta_t.value(),
            write_interval=self.write_interval.value(),
            n_subdomains=self.cores.value(),
        )
        cfg.forces = ForcesSpec(
            enabled=self.forces_enable.isChecked(),
            patch=self.forces_patch.currentData() or "movingWall",
            rho_inf=self.rho_inf.value(),
            a_ref=self.a_ref.value(),
            l_ref=self.l_ref.value(),
            mag_u_inf=self.mag_u_inf.value(),
        )
        cfg.probes = ProbesSpec(
            enabled=self.probes_enable.isChecked(),
            locations=[(self.probe_x.value(), self.probe_y.value(), self.probe_z.value())],
        )
        return cfg

    def _refresh_estimates(self) -> None:
        cfg = self._current_config("preview")
        cells = cfg.mesh.cell_count
        self.sum_cells.set_value(f"{cells:,}")
        u_ref = cfg.mesh.inlet_velocity if cfg.mesh.archetype == "duct" else cfg.mesh.lid_velocity
        length = cfg.mesh.lx if cfg.mesh.archetype == "cavity" else cfg.mesh.ly
        re = u_ref * length / max(cfg.nu(), 1e-12)
        self.sum_re.set_value(f"{re:,.0f}")
        k, _omega, _eps, _v2 = templates.turbulent_estimates(u_ref, cfg.mesh.ly)
        self.sum_k.set_value(f"{k:.3e} m²/s²")
        y_plus = "unit-consistent"
        self.sum_res.set_value(y_plus)

    # -------------------------------------------------------------- create
    def _create_case(self) -> None:
        name = self.name_edit.text().strip()
        try:
            cfg = self._current_config(name)
            generated = generate_case(cfg, self.ctx.workspace(), overwrite=False)
        except FileExistsError as exc:
            self.create_error.setText(str(exc))
            return
        except Exception as exc:  # surfaced verbatim — never hidden
            self.create_error.setText(f"Case creation failed: {exc}")
            return
        self.create_error.clear()
        self.ctx.set_case(generated.root)
        self.ctx.set_config(cfg)
        self.refresh_cases()
        self.open_status.set_text(
            f"Case created at {generated.root} — {len(generated.files)} files written.",
            "success",
        )
        self.ctx.signals.status_message.emit(f"Case '{name}' created.")
        self.ctx.signals.navigate_to.emit("mesh")

    # ---------------------------------------------------------------- open
    def refresh_cases(self) -> None:
        self.case_list.clear()
        try:
            cases = self.ctx.known_cases(refresh=True)
        except Exception:
            cases = []
        if not cases:
            item = QListWidgetItem("No cases yet — create one on the 'New case' tab.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.case_list.addItem(item)
            return
        from openfoam_gui.core.workspace import case_solver

        for path in cases:
            solver = case_solver(path) or "?"
            item = QListWidgetItem(f"{path.name}    —    solver: {solver}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.case_list.addItem(item)

    def _open_selected(self) -> None:
        item = self.case_list.currentItem()
        path = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not path:
            self.open_status.set_text("Select a case first.", "warning")
            return
        self._load_case(Path(path))

    def _browse_case(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select an OpenFOAM case directory",
                                                  self.ctx.settings.workspace)
        if chosen:
            self._load_case(Path(chosen))

    def _load_case(self, path: Path) -> None:
        if not (path / "system" / "controlDict").is_file():
            self.open_status.set_text(
                f"{path} is not an OpenFOAM case (system/controlDict not found).", "danger"
            )
            return
        self.ctx.set_case(path)
        cfg = self.ctx.load_case_config(path)
        solver = None
        with contextlib.suppress(Exception):
            from openfoam_gui.core.workspace import case_solver
            solver = case_solver(path)
        extra = f" Detected solver module: {solver}." if solver else ""
        if cfg is None:
            extra += " (No openfoam-gui metadata found — geometry pages will be read-only.)"
        self.open_status.set_text(f"Opened case {path}.{extra}", "success")
        self.ctx.signals.status_message.emit(f"Case '{path.name}' opened.")


def os_cpu_count() -> int:
    import os

    return os.cpu_count() or 1
