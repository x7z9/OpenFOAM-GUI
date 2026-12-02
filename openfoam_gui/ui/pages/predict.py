"""Predict page — machine learning trained on the user's own runs.

"given the first few iterations (or the case settings), what will the final
residuals / runtime be?" — so a doomed run can be stopped early, or settings can
be picked without trying every combination.

Models are trained locally on this machine (scikit-learn when available, else a
NumPy ridge solver), stored as JSON in <workspace>/.ml/, and never uploaded.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import predict, reports
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

RESEARCH_BLURB = (
    "Pretrained ML/DL models (2026 survey — see docs/ML-MODELS.md):\n"
    "• NVIDIA PhysicsNeMo-CFD + DoMINO — automotive external aerodynamics surrogate "
    "(needs GPU + NGC/Hugging Face checkpoints; niche, not general OpenFOAM).\n"
    "• The Well (polymathic-ai) FNO checkpoints — research datasets (MHD etc.), not v14 solvers.\n"
    "• DeepCFD/SwiftCFD — 2-D laminar obstacles (UNet), demo-grade.\n"
    "• CFD-copilot / NL2FOAM — LLM fine-tunes for case setup, no released weights.\n"
    "None of these is a drop-in for arbitrary v14 cases; the reliable automation is "
    "training on YOUR runs (left) plus the AI Lab for analysis help."
)


class PredictPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(12)

        layout.addWidget(PageHeader(
            "Predict",
            "A model learns from YOUR own runs: given the first few time levels (or the "
            "case settings), predict the final residuals / runtime. Trained locally, "
            "stored as JSON in <workspace>/.ml/, never uploaded.",
        ))

        self.banner = Banner(
            "How this works: your parsed solver logs are the training data. Features = residuals "
            "at the first 5 time levels (+ mesh cells when the logs record them, + early max "
            "Courant). Results are only as good as your history — treat them as triage, not proof.",
            "info",
        )
        layout.addWidget(self.banner)

        # ----------------------------------------------------------- runs
        runs_card = Card("1 · Discover runs in this workspace",
                         "Every case with solver logs under your workspace is usable.")
        self.runs_button = QPushButton("Discover runs")
        self.runs_button.clicked.connect(self._discover)
        runs_row = QHBoxLayout()
        runs_row.addWidget(self.runs_button)
        self.runs_summary = QLabel("not scanned yet")
        self.runs_summary.setStyleSheet("color:#475569;")
        runs_row.addWidget(self.runs_summary)
        runs_row.addStretch(1)
        runs_card.add_layout(runs_row)
        self.runs_table = QTableWidget(0, 6)
        self.runs_table.setHorizontalHeaderLabels(["Case", "Log", "Steps", "exec (s)", "ended", "fields"])
        self.runs_table.verticalHeader().setVisible(False)
        self.runs_table.horizontalHeader().setStretchLastSection(True)
        self.runs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.runs_table.setMinimumHeight(120)
        # Natural height, capped: an empty result list must not push the
        # training controls a full screen down. Rows remain reachable by
        # scrolling inside the table.
        self.runs_table.setMaximumHeight(220)
        runs_card.add_widget(self.runs_table)
        layout.addWidget(runs_card)

        # ----------------------------------------------------------- train
        train_card = Card("2 · Train a model",
                          "Needs at least 10 usable runs (20% holdout for honest R²/MAE). "
                          "Unknown feature values (e.g. mesh cells absent from logs) "
                          "are imputed with the column mean and reported.")
        train_form = QFormLayout()
        self.target_combo = QComboBox()
        for key, label in predict.TARGETS.items():
            self.target_combo.addItem(label, key)
        train_form.addRow("Predict:", self.target_combo)
        train_card.add_layout(train_form)
        train_row = QHBoxLayout()
        self.train_button = QPushButton("Train model")
        self.train_button.setObjectName("primary")
        self.train_button.clicked.connect(self._train)
        train_row.addWidget(self.train_button)
        train_row.addStretch(1)
        train_card.add_layout(train_row)
        self.train_result = QPlainTextEdit()
        self.train_result.setReadOnly(True)
        self.train_result.setPlaceholderText(
            "Training result appears here (backend, holdout R²/MAE, feature count, model path)…")
        self.train_result.setMaximumHeight(150)
        train_card.add_widget(self.train_result)
        layout.addWidget(train_card)

        # --------------------------------------------------------- predict
        pred_card = Card("3 · Predict this case",
                         "Uses the selected model on the current case's first 5 time levels. "
                         "Open the case in Run first if the table is empty.")
        pred_row = QHBoxLayout()
        self.model_combo = QComboBox()
        self.refresh_models_button = QPushButton("↻")
        self.refresh_models_button.setToolTip("Re-read <workspace>/.ml/model-*.json")
        self.refresh_models_button.clicked.connect(self._refresh_models)
        self.predict_button = QPushButton("Predict")
        self.predict_button.clicked.connect(self._predict)
        pred_row.addWidget(self.model_combo, 1)
        pred_row.addWidget(self.refresh_models_button)
        pred_row.addWidget(self.predict_button)
        pred_card.add_layout(pred_row)
        self.prediction_label = QLabel("")
        self.prediction_label.setWordWrap(True)
        self.prediction_label.setStyleSheet("font-size:14px; color:#0f172a; padding:6px 0;")
        pred_card.add_widget(self.prediction_label)
        layout.addWidget(pred_card)

        # ------------------------------------------------- research blurb
        research = Card("Pretrained models (what exists, honestly)", RESEARCH_BLURB)
        layout.addWidget(research)

        self._refresh_models()

    # ------------------------------------------------------------- helpers
    def _workspace(self) -> Path:
        return Path(self.ctx.settings.workspace)

    def _discover(self):
        samples = reports.collect_run_samples(self._workspace())
        self.runs_summary.setText(
            f"{len(samples)} parsed run(s) — {sum(1 for s in samples if s.early_window_complete)} trainable "
            f"(need the first {reports.EARLY_STEPS} time levels each)"
        )
        table = self.runs_table
        table.setRowCount(len(samples))
        for row, s in enumerate(samples):
            table.setItem(row, 0, QTableWidgetItem(s.case))
            table.setItem(row, 1, QTableWidgetItem(s.log))
            table.setItem(row, 2, QTableWidgetItem(str(s.n_steps)))
            table.setItem(row, 3, QTableWidgetItem("" if s.exec_time_s is None else f"{s.exec_time_s:.1f}"))
            table.setItem(row, 4, QTableWidgetItem("yes" if s.ended_ok else "…"))
            table.setItem(row, 5, QTableWidgetItem(", ".join(s.fields)))
        table.resizeColumnsToContents()

    def _train(self):
        target = self.target_combo.currentData()
        self.train_button.setEnabled(False)
        self.train_button.setText("Training…")
        self.ctx.bridge.run("ml-train", predict.train_model, self._workspace(), target)
        # finished handled via shared bridge handler installed below
        self.ctx.bridge.finished.connect(self._on_train_finished)

    def _on_train_finished(self, job_id: str, result) -> None:
        if job_id != "ml-train":
            return
        self.ctx.bridge.finished.disconnect(self._on_train_finished)
        self.train_button.setEnabled(True)
        self.train_button.setText("Train model")
        if isinstance(result, Exception):
            self.train_result.setPlainText(f"Training failed:\n{result}")
            return
        res = result
        r2 = f"{res.r2:.3f}" if res.r2 == res.r2 else "n/a (constant target)"
        self.train_result.setPlainText(
            f"Target: {res.target}\n"
            f"Backend: {res.backend}    trained on {res.n_samples} run(s)   dropped {res.n_dropped}\n"
            f"Features used: {res.n_features} (cells column dropped if unknown everywhere; "
            f"missing cells imputed with column mean)\n"
            f"Holdout (20%): R² = {r2},  MAE = {res.mae:.4g}\n"
            f"Model saved: {res.model_path}\n\n"
            "R² is honest holdout performance. ≪1.0 means weak predictions; "
            "more diverse runs → better models. Never use this to declare a case converged."
        )
        self._refresh_models()

    def _refresh_models(self):
        self.model_combo.clear()
        models = predict.list_models(self._workspace())
        if not models:
            self.model_combo.addItem("(no trained models yet)", None)
            return
        for model in models:
            r2 = f"R²={model.r2:.2f}" if model.r2 == model.r2 else "R²=n/a"
            label = f"{model.target}  ·  {model.backend}  ·  {r2}  ·  n={model.n_samples}"
            self.model_combo.addItem(label, str(model.path))

    def _predict(self):
        model_path = self.model_combo.currentData()
        if not model_path:
            QMessageBox.information(
                self, "Predict", "Train a model first (step 2), or pick one from the list.")
            return
        case = self.ctx.current_case
        if case is None:
            QMessageBox.information(
                self, "Predict",
                "Open a case first (Case Setup), run at least 5 time levels, then Predict.")
            return
        samples = [s for s in reports.collect_run_samples(Path(self.ctx.settings.workspace))
                   if s.case == Path(case).name]
        if not samples:
            self.prediction_label.setText("No solver log found for the current case yet — run it first.")
            return
        sample = samples[-1]
        try:
            value = predict.predict_with_model(Path(model_path), sample)
        except Exception as exc:
            self.prediction_label.setText(f"Prediction failed: {exc}")
            return
        target = predict.load_model(Path(model_path)).target
        if target == "exec_time_s":
            text = f"predicted execution time ≈ {value:.1f} s ({value/60:.1f} min)"
        elif target == "n_steps":
            text = f"predicted time levels ≈ {value:.0f}"
        elif target.startswith("final_"):
            text = f"predicted final residual of {target[len('final_'):]} ≈ {value:.3g}"
        else:
            text = f"predicted {target} ≈ {value:.4g}"
        self.prediction_label.setText(
            f"{text}\n(model trained on {predict.load_model(Path(model_path)).n_samples} runs — "
            "an estimate, not a verdict. Compare with the actual monitor.)"
        )
