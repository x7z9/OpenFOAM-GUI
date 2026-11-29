"""Geometry & Mesh page: run blockMesh / checkMesh, review quality metrics."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.casegen.meshcheck import MeshQuality, parse_checkmesh
from openfoam_gui.core.commands import OpenFoamCommand
from openfoam_gui.ui.widgets import Banner, Card, PageHeader
from openfoam_gui.ui.widgets.cards import StatTile
from openfoam_gui.ui.widgets.console import ConsoleWidget


class MeshPage(QScrollArea):
    """Meshing page. blockMesh for generated cases; snappyHexMesh guidance for STL."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._blockmesh_job: str | None = None
        self._checkmesh_job: str | None = None

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "Geometry & Mesh",
            "Generate the mesh with blockMesh, verify it with checkMesh, and read the quality "
            "metrics before spending a single solver step.",
        ))

        # ------------------------------------------------------ case banner
        self.no_case_banner = Banner(
            "No case is open. Create or open a case on the Case Setup page first.", "warning"
        )
        layout.addWidget(self.no_case_banner)

        case_card = Card("Active case")
        self.case_label = QLabel("—")
        self.case_label.setStyleSheet("font-size: 13px; font-weight: 600; color:#0f172a;")
        self.case_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        case_card.add_widget(self.case_label)
        self.dict_view = QPlainTextEdit()
        self.dict_view.setReadOnly(True)
        self.dict_view.setMaximumHeight(150)
        self.dict_view.setPlaceholderText("system/blockMeshDict will be shown here…")
        case_card.add_widget(self.dict_view)
        layout.addWidget(case_card)

        # ------------------------------------------------------ mesh actions
        action_card = Card("Mesh generation & verification")
        button_row = QHBoxLayout()
        self.blockmesh_btn = QPushButton("Run blockMesh")
        self.blockmesh_btn.setObjectName("primary")
        self.blockmesh_btn.clicked.connect(self._run_blockmesh)
        self.checkmesh_btn = QPushButton("Run checkMesh")
        self.checkmesh_btn.clicked.connect(self._run_checkmesh)
        self.mesh_timeout = QLineEdit("3600")
        self.mesh_timeout.setMaximumWidth(70)
        self.mesh_timeout.setToolTip("Hard timeout for meshing commands, seconds")
        button_row.addWidget(self.blockmesh_btn)
        button_row.addWidget(self.checkmesh_btn)
        button_row.addWidget(QLabel("timeout [s]"))
        button_row.addWidget(self.mesh_timeout)
        button_row.addStretch(1)
        action_card.add_layout(button_row)
        self.mesh_banner = Banner("", "info")
        action_card.add_widget(self.mesh_banner)

        quality_row = QHBoxLayout()
        quality_row.setSpacing(12)
        self.tile_cells = StatTile("Cells")
        self.tile_nonortho = StatTile("Max non-orthogonality [°]")
        self.tile_skew = StatTile("Max skewness")
        self.tile_aspect = StatTile("Max aspect ratio")
        self.tile_verdict = StatTile("checkMesh verdict")
        for tile in (self.tile_cells, self.tile_nonortho, self.tile_skew,
                     self.tile_aspect, self.tile_verdict):
            quality_row.addWidget(tile)
        action_card.add_layout(quality_row)

        self.console = ConsoleWidget()
        self.console.setMinimumHeight(180)
        action_card.add_widget(self.console)
        layout.addWidget(action_card)

        # ------------------------------------------------ snappyHexMesh (adv)
        snappy = QGroupBox("Advanced: snappyHexMesh from an STL surface (optional)")
        snappy_layout = QVBoxLayout(snappy)
        snappy_note = QLabel(
            "For body-fitted external flow, generate a snappyHexMeshDict for a user-supplied "
            "ASCII/binary STL. Review the generated dictionary before running — castellated "
            "meshing parameters depend on your geometry. This is an advanced path; blockMesh "
            "above remains the verified default. Nothing runs automatically."
        )
        snappy_note.setWordWrap(True)
        snappy_note.setStyleSheet("font-size: 11px; color:#475569;")
        snappy_layout.addWidget(snappy_note)
        stl_row = QHBoxLayout()
        self.stl_edit = QLineEdit()
        self.stl_edit.setPlaceholderText("/path/to/geometry.stl")
        stl_browse = QPushButton("Browse…")
        stl_browse.clicked.connect(self._browse_stl)
        stl_row.addWidget(self.stl_edit, 1)
        stl_row.addWidget(stl_browse)
        snappy_layout.addLayout(stl_row)
        loc_row = QHBoxLayout()
        loc_row.addWidget(QLabel("locationInMesh (x y z):"))
        self.loc_x = QDoubleSpinBox()
        self.loc_x.setRange(-1e3, 1e3)
        self.loc_x.setDecimals(4)
        self.loc_y = QDoubleSpinBox()
        self.loc_y.setRange(-1e3, 1e3)
        self.loc_y.setDecimals(4)
        self.loc_z = QDoubleSpinBox()
        self.loc_z.setRange(-1e3, 1e3)
        self.loc_z.setDecimals(4)
        for spin in (self.loc_x, self.loc_y, self.loc_z):
            loc_row.addWidget(spin)
        loc_row.addStretch(1)
        snappy_layout.addLayout(loc_row)
        self.snappy_ack = QCheckBox(
            "I have reviewed my STL (watertight, normals consistent) and "
            "understand the generated dictionary is a starting point."
        )
        snappy_layout.addWidget(self.snappy_ack)
        self.snappy_btn = QPushButton("Write snappyHexMeshDict (does not run it)")
        self.snappy_btn.clicked.connect(self._write_snappy_dict)
        snappy_layout.addWidget(self.snappy_btn)
        self.snappy_status = Banner("", "info")
        snappy_layout.addWidget(self.snappy_status)
        layout.addWidget(snappy)
        layout.addStretch(1)

        # --------------------------------------------------------- wiring
        ctx.signals.job_line.connect(self._on_job_line)
        ctx.signals.job_finished.connect(self._on_job_finished)
        ctx.signals.case_changed.connect(self._on_case_changed)
        self._on_case_changed(ctx.current_case)

    # -------------------------------------------------------------- helpers
    def _require_case(self):
        case = self.ctx.current_case
        if case is None:
            self.mesh_banner.set_text("No case is open — go to Case Setup first.", "warning")
            return None
        if not (case / "system" / "controlDict").is_file():
            self.mesh_banner.set_text("The open case is missing system/controlDict.", "danger")
            return None
        return case

    def _command(self, tool: str, args: list[str], case: Path):
        cmd = OpenFoamCommand(tool, args, case_dir=str(case))
        argv, cwd = cmd.argv_and_cwd(
            is_windows=self.ctx.is_windows_host(),
            wsl_distro=self.ctx.selected_distro,
        )
        return argv, cwd

    def _mesh_timeout(self) -> float:
        try:
            return max(30.0, float(self.mesh_timeout.text().strip()))
        except ValueError:
            return 3600.0

    # --------------------------------------------------------------- actions
    def _run_blockmesh(self) -> None:
        case = self._require_case()
        if not case:
            return
        argv, cwd = self._command("blockMesh", [], case)
        self.console.append_system("Running blockMesh …")
        self.mesh_banner.set_text("blockMesh running…", "info")
        self.blockmesh_btn.setEnabled(False)
        self._blockmesh_job = self.ctx.start_job("blockMesh", argv, cwd=cwd,
                                                 timeout_s=self._mesh_timeout())

    def _run_checkmesh(self) -> None:
        case = self._require_case()
        if not case:
            return
        argv, cwd = self._command("checkMesh", [], case)
        self.console.append_system("Running checkMesh …")
        self.mesh_banner.set_text("checkMesh running…", "info")
        self.checkmesh_btn.setEnabled(False)
        self._checkmesh_job = self.ctx.start_job("checkMesh", argv, cwd=cwd,
                                                 timeout_s=self._mesh_timeout())

    def _on_job_line(self, job_id: str, line: str, stream: str) -> None:
        if job_id in (self._blockmesh_job, self._checkmesh_job):
            self.console.append_line(line, stream)

    def _on_job_finished(self, job_id: str, result) -> None:
        if job_id == self._blockmesh_job:
            self._blockmesh_job = None
            self.blockmesh_btn.setEnabled(True)
            rc = getattr(result, "returncode", None)
            if getattr(result, "succeeded", False):
                self.mesh_banner.set_text(
                    "blockMesh finished — review the console, then run checkMesh.", "success")
            else:
                self.mesh_banner.set_text(
                    f"blockMesh failed (exit code {rc}). Check the log above; common causes: "
                    "invalid vertex list, non-positive cell counts, grading ≤ 0.",
                    "danger",
                )
        elif job_id == self._checkmesh_job:
            self._checkmesh_job = None
            self.checkmesh_btn.setEnabled(True)
            output = (getattr(result, "stdout", "") or "") + "\n" + (getattr(result, "stderr", "") or "")
            quality = parse_checkmesh(output)
            self.ctx.mesh_quality = quality
            self.ctx.signals.mesh_quality_changed.emit(quality)
            self._show_quality(quality)

    # --------------------------------------------------------------- display
    def _show_quality(self, q: MeshQuality) -> None:
        self.tile_cells.set_value(f"{q.n_cells:,}" if q.n_cells is not None else "?")
        nonortho = q.max_non_orthogonality
        self.tile_nonortho.set_value(f"{nonortho:.1f}" if nonortho is not None else "?")
        self.tile_skew.set_value(f"{q.max_skewness:.3f}" if q.max_skewness is not None else "?")
        self.tile_aspect.set_value(f"{q.max_aspect_ratio:.2f}" if q.max_aspect_ratio is not None else "?")
        if q.mesh_ok is True:
            verdict, level = "Mesh OK", "success"
        elif q.mesh_ok is False:
            verdict, level = f"FAILED ({q.failed_checks} check(s))", "danger"
        else:
            verdict, level = "unknown — see log", "warning"
        self.tile_verdict.set_value(verdict)
        self.mesh_banner.set_text(
            f"checkMesh: {verdict}. non-ortho < 60° good / < 70° required; "
            "skewness < 2 good / < 4 required.",
            level,
        )

    def _on_case_changed(self, path) -> None:
        self.no_case_banner.setVisible(path is None)
        if path is None:
            self.case_label.setText("—")
            self.dict_view.clear()
            return
        self.case_label.setText(str(path))
        bmd = Path(path) / "system" / "blockMeshDict"
        try:
            self.dict_view.setPlainText(bmd.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            self.dict_view.setPlainText("(blockMeshDict not readable)")

    # --------------------------------------------------------------- snappy
    def _browse_stl(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "Select STL surface", "",
                                                "STL files (*.stl);;All files (*)")
        if chosen:
            self.stl_edit.setText(chosen)

    def _write_snappy_dict(self) -> None:
        case = self._require_case()
        if not case:
            return
        stl = self.stl_edit.text().strip()
        if not stl:
            self.snappy_status.set_text("Choose an STL file first.", "warning")
            return
        if not Path(stl).is_file():
            self.snappy_status.set_text(f"STL not found: {stl}", "danger")
            return
        if not self.snappy_ack.isChecked():
            self.snappy_status.set_text(
                "Acknowledge the geometry checklist before writing the dictionary.", "warning"
            )
            return
        content = _snappy_template(Path(stl).name,
                                   self.loc_x.value(), self.loc_y.value(), self.loc_z.value())
        target = case / "system" / "snappyHexMeshDict"
        target.write_text(content, encoding="utf-8")
        tri_surface = case / "constant" / "triSurface"
        tri_surface.mkdir(parents=True, exist_ok=True)
        self.snappy_status.set_text(
            f"Written {target}. Copy your STL into {tri_surface}/{Path(stl).name} and review "
            "castellatedMeshControls before running snappyHexMesh. A surfaceFeatures step is "
            "needed for sharp edges.",
            "success",
        )


def _snappy_template(stl_name: str, x: float, y: float, z: float) -> str:
    return f"""/*--------------------------------*- C++ -*----------------------------------*\\
  SnappyHexMesh dictionary — generated by OpenFOAM GUI as a STARTING POINT.
  Review every entry against your geometry before running.
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}}

castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    {stl_name}
    {{
        type triSurfaceMesh;
        name body;
    }}
}};

castellatedMeshControls
{{
    maxLocalCells       100000;
    maxGlobalCells      2000000;
    minRefinementCells  10;
    nCellsInMesher      100000;
    resolveFeatureAngle 30;
    locationInMesh      ({x:.6g} {y:.6g} {z:.6g});
    allowFreeStandingZoneFaces true;

    refinementSurfaces
    {{
        body
        {{
            level (2 3);
        }}
    }}

    refinementRegions
    {{
    }}

    features
    (
    );
}}

snapControls
{{
    nSmoothPatch    3;
    tolerance       2.0;
    nSolveIter      30;
    nRelaxIter      5;
}}

addLayersControls
{{
    relativeSizes       true;
    layers
    {{
    }}
    expansionRatio      1.2;
    finalLayerThickness 0.3;
    minThickness        0.001;
    nGrow               0;
    featureAngle        130;
    slipFeatureAngle    30;
    nSmoothSurfaceNormals 1;
    nSmoothThickness    10;
    maxFaceThicknessRatio 0.5;
    nSmoothNormals      3;
    maxThicknessToMedialRatio 0.3;
    nMedialAxisIter     10;
    nBufferCellsNoExtrude 0;
    nLayerIter          50;
}}

meshQualityControls
{{
    maxNonOrtho         65;
    maxBoundarySkewness 20;
    maxInternalSkewness 4;
    maxConcave          80;
    minFlatness         0.5;
    minLen              1e-6;
    minVol              1e-13;
    minTetQuality       -1e30;
    minArea             -1;
    minTwist            0.02;
    minDeterminant      0.001;
    minFaceWeight       0.05;
    minVolRatio         0.01;
    minTriangleTwist    -1;
    nSmoothScale        4;
    errorReduction      0.75;
}}

debug 0;
mergeTolerance 1e-6;
"""
