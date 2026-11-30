"""Machine learning on the user's own runs.

Question answered: *given the first few time levels (plus mesh size and early
Courant number), what will the final residuals / runtime be?*

* No internet, no downloads, no pretrained black boxes: models are trained on
  the runs in YOUR workspace (``<workspace>/.ml/model-<target>.json``).
* Backend: scikit-learn RidgeCV when importable, else a pure-NumPy ridge
  solver (closed form). Both are recorded in the model file.
* Samples with unknown values are dropped, and the drop count is reported.
  At least MIN_SAMPLES usable runs are required — otherwise training refuses
  and says exactly how many are needed.
* Models are stored as JSON (weights + feature names + normalization), never as
  pickle — loading a model cannot execute code.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from openfoam_gui.core.reports import (
    EARLY_STEPS,
    RunSample,
    collect_run_samples,
    feature_names,
    vector_from_names,
)

MODEL_FORMAT = 1
MIN_SAMPLES = 10
RIDGE_LAMBDA = 1e-3

TARGETS = {
    "exec_time_s": "Execution time (s) — how long will this case take?",
    "n_steps": "Number of time levels — how long until the run ends?",
}
for _field in ("Ux", "Uy", "Uz", "p", "k", "epsilon", "omega", "nut"):
    TARGETS[f"final_{_field}"] = f"Final residual of {_field} — is this run converging?"


@dataclass
class TrainResult:
    backend: str
    target: str
    n_samples: int
    n_dropped: int
    n_features: int
    r2: float
    mae: float
    feature_names: list[str]
    model_path: Path


@dataclass
class SavedModel:
    path: Path
    target: str
    backend: str
    feature_names: list[str]
    r2: float
    mae: float
    n_samples: int
    created: str


def _design_matrix(samples, names, target):
    rows, y, dropped = [], [], 0
    for s in samples:
        vec = vector_from_names(s, names)
        if vec is None:
            dropped += 1
            continue
        if target.startswith("final_"):
            value = s.finals.get(target[len("final_"):])
        elif target == "exec_time_s":
            value = s.exec_time_s
        elif target == "n_steps":
            value = float(s.n_steps)
        else:
            raise ValueError(f"unknown target: {target}")
        if value is None:
            dropped += 1
            continue
        rows.append(list(vec))
        y.append(float(value))
    if not rows:
        return np.empty((0, 0)), np.asarray([], dtype=float), dropped, names, [], {}

    X = np.asarray(rows, dtype=float)
    keep: list[int] = []
    imputed: dict[str, float] = {}
    for j in range(X.shape[1]):
        col = X[:, j]
        mask = np.isnan(col)
        if mask.all():
            continue  # column unknown everywhere — drop it, note it in the model
        if mask.any():
            col_mean = float(np.nanmean(col))
            col[mask] = col_mean
            X[:, j] = col
            imputed[names[j]] = col_mean
        keep.append(j)
    kept_names = [names[j] for j in keep]
    X = X[:, keep]
    return X, np.asarray(y, dtype=float), dropped, kept_names, imputed, X


def _ridge_fit_predict(Xtr, ytr, Xte, lam=RIDGE_LAMBDA):
    """Closed-form ridge on standardized features."""
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0)
    sd[sd == 0] = 1.0
    Xtr_s = (Xtr - mu) / sd
    Xte_s = (Xte - mu) / sd
    XtX = Xtr_s.T @ Xtr_s + lam * np.eye(Xtr_s.shape[1])
    w = np.linalg.solve(XtX, Xtr_s.T @ (ytr - ytr.mean()))
    pred = Xte_s @ w + ytr.mean()
    return w, ytr.mean(), mu, sd, pred

def _r2(y_true, y_pred):
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")


def train_model(workspace: Path, target: str, model_dir: Path | None = None) -> TrainResult:
    if target not in TARGETS:
        raise ValueError(f"unknown target: {target}")
    workspace = Path(workspace)
    samples = collect_run_samples(workspace)
    names = feature_names(samples)
    X, y, dropped, kept_names, imputed, _ = _design_matrix(samples, names, target)
    if X.shape[0] < MIN_SAMPLES:
        raise RuntimeError(
            f"Not enough usable runs in {workspace}: {X.shape[0]} usable "
            f"({dropped} dropped — missing/incomplete). At least {MIN_SAMPLES} are needed "
            "to train a model you can trust. Run more cases first."
        )

    n = X.shape[0]
    rng = np.random.RandomState(42)
    perm = rng.permutation(n)
    n_test = max(2, int(round(n * 0.2)))
    test_idx, train_idx = perm[:n_test], perm[n_test:]
    Xtr, Xte = X[train_idx], X[test_idx]
    ytr, yte = y[train_idx], y[test_idx]

    backend = "numpy-ridge"
    try:
        from sklearn.linear_model import RidgeCV  # type: ignore
        model = RidgeCV(alphas=np.logspace(-3, 3, 13))
        model.fit(Xtr, ytr)
        pred = model.predict(Xte)
        mu = Xtr.mean(axis=0)
        sd = Xtr.std(axis=0)
        sd[sd == 0] = 1.0
        backend = "sklearn-RidgeCV"
    except Exception:
        _w, _intercept, mu, sd, pred = _ridge_fit_predict(Xtr, ytr, Xte)

    r2 = _r2(yte, pred)
    mae = float(np.mean(np.abs(yte - pred)))

    # Refit on all data for the saved model (reported metrics come from the holdout).
    try:
        from sklearn.linear_model import RidgeCV  # type: ignore
        final_model = RidgeCV(alphas=np.logspace(-3, 3, 13))
        final_model.fit(X, y)
        final_coef = final_model.coef_.tolist()
        final_intercept = float(final_model.intercept_)
        mu = X.mean(axis=0)
        sd = X.std(axis=0)
        sd[sd == 0] = 1.0
        backend = "sklearn-RidgeCV"
    except Exception:
        final_w, final_intercept, mu, sd, _ = _ridge_fit_predict(X, y, X)
        final_coef = final_w.tolist()
        backend = "numpy-ridge"

    model_dir = Path(model_dir) if model_dir else workspace / ".ml"
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / f"model-{target}.json"
    payload = {
        "format": MODEL_FORMAT,
        "backend": backend,
        "target": target,
        "all_feature_names": names,
        "feature_names": kept_names,
        "impute": imputed,
        "coef": final_coef,
        "intercept": final_intercept,
        "mean": mu.tolist(),
        "std": sd.tolist(),
        "r2_holdout": r2,
        "mae_holdout": mae,
        "n_samples": int(X.shape[0]),
        "n_dropped": int(dropped),
        "created_utc": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
    }
    model_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return TrainResult(backend=backend, target=target, n_samples=int(X.shape[0]),
                       n_dropped=int(dropped), n_features=len(kept_names), r2=r2, mae=mae,
                       feature_names=kept_names, model_path=model_path)


def load_model(path: Path) -> SavedModel:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != MODEL_FORMAT:
        raise ValueError("not an OpenFOAM GUI model file (unsupported format)")
    return SavedModel(
        path=Path(path),
        target=data["target"],
        backend=data.get("backend", "unknown"),
        feature_names=list(data["feature_names"]),
        r2=float(data.get("r2_holdout", float("nan"))),
        mae=float(data.get("mae_holdout", float("nan"))),
        n_samples=int(data.get("n_samples", 0)),
        created=data.get("created_utc", "?"),
    )


def list_models(workspace: Path) -> list[SavedModel]:
    model_dir = Path(workspace) / ".ml"
    models: list[SavedModel] = []
    if model_dir.is_dir():
        for path in sorted(model_dir.glob("model-*.json")):
            try:
                models.append(load_model(path))
            except (ValueError, KeyError, json.JSONDecodeError, OSError):
                continue
    return models


def predict_with_model(model_path: Path, sample: RunSample) -> float:
    data = json.loads(Path(model_path).read_text(encoding="utf-8"))
    if data.get("format") != MODEL_FORMAT:
        raise ValueError("not an OpenFOAM GUI model file (unsupported format)")
    all_names = list(data.get("all_feature_names", data["feature_names"]))
    kept = list(data["feature_names"])
    impute = {k: float(v) for k, v in data.get("impute", {}).items()}
    vec = vector_from_names(sample, all_names)
    if vec is None:
        raise RuntimeError(
            f"This run does not have the first {EARLY_STEPS} time levels yet — "
            "prediction needs at least that many."
        )
    by_name = dict(zip(all_names, vec, strict=True))
    missing = [n for n in kept if n not in by_name]
    if missing:
        raise RuntimeError(f"model/run feature mismatch: {missing}")
    vec_np = np.asarray([by_name[n] for n in kept], dtype=float)
    for j, n in enumerate(kept):
        if math.isnan(vec_np[j]):
            if n in impute:
                vec_np[j] = impute[n]
            else:
                raise RuntimeError(f"this run is missing feature '{n}' and no imputation value was stored")
    coef = np.asarray(data["coef"], dtype=float)
    if data.get("backend", "").startswith("sklearn"):
        # scikit-learn models are trained on raw features
        return float(vec_np @ coef + float(data["intercept"]))
    mu = np.asarray(data["mean"], dtype=float)
    sd = np.asarray(data["std"], dtype=float)
    sd[sd == 0] = 1.0
    x = (vec_np - mu) / sd
    return float(x @ coef + float(data["intercept"]))
