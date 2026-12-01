"""Case data exports: per-run CSVs, an ML dataset of all runs, and a self-contained
HTML report (matplotlib PNGs embedded as base64 — one file, no dependencies).

Everything reads files that actually exist on disk (``<case>/logs/*.log`` written
by the app, plus ``postProcessing/`` outputs). Nothing is synthesized; missing
pieces are reported as missing.
"""

from __future__ import annotations

import base64
import csv
import html
import io
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from openfoam_gui.casegen.logparse import SolverLog, parse_log_text

_CELLS_RE = re.compile(r"(?:cells|nCells)\s*[:=]\s*([0-9]+)")
EARLY_STEPS = 5  # feature window: first N time levels


# ------------------------------------------------------------------ sampling
@dataclass
class RunSample:
    case: str
    log: str
    n_steps: int
    ended_ok: bool
    fields: list[str]
    times: list[float]
    exec_time_s: float | None
    clock_time_s: float | None
    max_courant: float | None
    cells: float | None
    # residual at time level i (0-based) per field (initial residual at that step)
    initial: list[dict[str, float]]
    # final residual per field at the last step
    finals: dict[str, float]

    @property
    def early_window_complete(self) -> bool:
        return len(self.initial) >= EARLY_STEPS


def solver_logs(case: Path) -> list[Path]:
    """Solver logs under <case>/logs: app-written ``*.log`` plus the OpenFOAM
    convention ``log.<tool>`` (e.g. ``log.foamRun``) from manual runs."""
    logs_dir = case / "logs"
    if not logs_dir.is_dir():
        return []
    found = {p for pattern in ("*.log", "log.*") for p in logs_dir.glob(pattern) if p.is_file()}
    return sorted(found)


def parse_solver_log(log_path: Path) -> SolverLog | None:
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    log = parse_log_text(text)
    if not log.steps:
        return None
    return log


def _cells_from_logs(logs: list[Path]) -> float | None:
    for log_path in logs:
        try:
            head = log_path.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            continue
        match = _CELLS_RE.search(head)
        if match:
            return float(match.group(1))
    return None


def collect_run_samples(workspace: Path) -> list[RunSample]:
    """Parse every solver log below *workspace* (one case directory per child)."""
    workspace = Path(workspace)
    samples: list[RunSample] = []
    if not workspace.is_dir():
        return samples
    case_dirs = [p for p in workspace.iterdir() if p.is_dir() and (p / "logs").is_dir()]
    for case in sorted(case_dirs):
        logs = solver_logs(case)
        cells = _cells_from_logs(logs)
        for log_path in logs:
            parsed = parse_solver_log(log_path)
            if parsed is None:
                continue
            steps = parsed.steps
            early: list[dict[str, float]] = []
            for step in steps[:EARLY_STEPS]:
                early.append({name: r.initial for name, r in step.residuals.items()})
            samples.append(RunSample(
                case=case.name,
                log=log_path.name,
                n_steps=len(steps),
                ended_ok=parsed.ended_ok,
                fields=parsed.fields,
                times=[s.time for s in steps],
                exec_time_s=parsed.execution_time_s,
                clock_time_s=parsed.clock_time_s,
                max_courant=parsed.max_courant,
                cells=cells,
                initial=early,
                finals=parsed.final_residuals,
            ))
    return samples


# --------------------------------------------------------------- csv export
def _residuals_rows(parsed: SolverLog):
    for i, step in enumerate(parsed.steps):
        row = {"index": i, "time": step.time}
        for field_name, reading in step.residuals.items():
            row[f"{field_name}_initial"] = reading.initial
            row[f"{field_name}_final"] = reading.final
        if step.courant_max is not None:
            row["courant_max"] = step.courant_max
        if step.courant_mean is not None:
            row["courant_mean"] = step.courant_mean
        if step.continuity_cumulative is not None:
            row["continuity_cumulative"] = step.continuity_cumulative
        yield row


def _force_rows(parsed: SolverLog):
    for i, step in enumerate(parsed.steps):
        if not step.force_coeffs:
            continue
        row = {"index": i, "time": step.time}
        row.update(step.force_coeffs)
        yield row


def _write_csv(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return path
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def export_case_csvs(case: Path, outdir: Path | None = None) -> list[Path]:
    """Write residuals.csv / forces.csv / runtime.csv for *case*. Returns the paths."""
    case = Path(case)
    outdir = Path(outdir) if outdir else case / "reports"
    written: list[Path] = []
    logs = [p for p in solver_logs(case) if parse_solver_log(p) is not None]
    if not logs:
        return written
    parsed = parse_solver_log(logs[-1])  # latest by name (timestamped)
    if parsed is None:  # pragma: no cover — guarded by the `is not None` filter above
        return written

    written.append(_write_csv(outdir / "residuals.csv", list(_residuals_rows(parsed))))

    force_rows = list(_force_rows(parsed))
    if force_rows:
        written.append(_write_csv(outdir / "forces.csv", force_rows))

    summary = [{
        "case": case.name,
        "log": logs[-1].name,
        "n_steps": len(parsed.steps),
        "ended_ok": parsed.ended_ok,
        "exec_time_s": parsed.execution_time_s,
        "clock_time_s": parsed.clock_time_s,
        "max_courant": parsed.max_courant,
        **{f"final_{name}": value for name, value in parsed.final_residuals.items()},
    }]
    written.append(_write_csv(outdir / "runtime.csv", summary))
    return written


def feature_names(samples: list[RunSample], k: int = EARLY_STEPS) -> list[str]:
    """Global feature column order: cells, then r{i}_{field} (i = 1..k), then courant_early."""
    fields = sorted({f for s in samples for f in s.fields})
    names = ["cells"]
    for i in range(k):
        for field_name in fields:
            names.append(f"r{i + 1}_{field_name}")
    names.append("courant_early")
    return names


def vector_from_names(sample: RunSample, names: list[str]) -> list[float] | None:
    """Build a feature vector aligned exactly to *names* (NaN where unknown).

    Returns None when the run does not yet have EARLY_STEPS time levels — such
    runs cannot be used for training or for early-stopping prediction.
    """
    if not sample.early_window_complete:
        return None
    values: list[float] = []
    for name in names:
        if name == "cells":
            values.append(sample.cells if sample.cells is not None else math.nan)
        elif name == "courant_early":
            values.append(sample.max_courant if sample.max_courant is not None else math.nan)
        elif name.startswith("r"):
            step_s, field_name = name.split("_", 1)
            i = int(step_s[1:]) - 1
            row = sample.initial[i]
            values.append(row.get(field_name, math.nan))
        else:
            raise ValueError(f"unknown feature column: {name}")
    return values


def build_ml_dataset(workspace: Path) -> dict:
    """Write <workspace>/.ml/dataset-runs.csv and dataset-series.csv."""
    workspace = Path(workspace)
    out = workspace / ".ml"
    out.mkdir(parents=True, exist_ok=True)
    samples = collect_run_samples(workspace)
    fields = sorted({f for s in samples for f in s.fields})
    names = feature_names(samples)

    runs_rows = []
    for s in samples:
        vec = vector_from_names(s, names)
        row: dict = {
            "case": s.case,
            "log": s.log,
            "n_steps": s.n_steps,
            "ended_ok": int(s.ended_ok),
            "exec_time_s": s.exec_time_s,
            "clock_time_s": s.clock_time_s,
            "max_courant": s.max_courant,
            "cells": s.cells,
        }
        if vec is not None:
            for name, value in zip(names[1:], vec[1:], strict=True):  # names[0] == cells already present
                row[name] = value
        for field_name, value in s.finals.items():
            row[f"final_{field_name}"] = value
        runs_rows.append(row)
    runs_path = _write_csv(out / "dataset-runs.csv", runs_rows)

    series_rows = []
    for s in samples:
        for i, step_fields in enumerate(s.initial):
            for field_name, value in step_fields.items():
                series_rows.append({
                    "case": s.case, "log": s.log,
                    "step": i + 1,
                    "time": s.times[i] if i < len(s.times) else "",
                    "field": field_name,
                    "initial_residual": value,
                })
    series_path = _write_csv(out / "dataset-series.csv", series_rows)

    return {
        "runs_csv": str(runs_path),
        "series_csv": str(series_path),
        "n_runs": len(samples),
        "n_series_rows": len(series_rows),
        "fields": fields,
    }


# ------------------------------------------------------------ html report
def _png_base64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    try:
        import matplotlib.pyplot as plt

        plt.close(fig)
    except Exception:  # noqa: S110 — closing the figure is best-effort
        pass
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _residual_plot(parsed: SolverLog):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    for field_name in parsed.fields:
        xs, ys = parsed.residual_series(field_name)
        if xs:
            ax.semilogy(xs, ys, label=field_name, linewidth=1.4)
    ax.set_xlabel("time")
    ax.set_ylabel("initial residual")
    ax.set_title("Residuals")
    ax.grid(True, which="both", linewidth=0.3, alpha=0.5)
    if parsed.fields:
        ax.legend(fontsize=8)
    return fig


def _courant_plot(parsed: SolverLog):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    xs, ys = parsed.courant_series()
    if xs:
        ax.plot(xs, ys, color="#b45309", linewidth=1.4)
    ax.set_xlabel("time")
    ax.set_ylabel("max Courant")
    ax.set_title("Courant number (max)")
    ax.grid(True, linewidth=0.3, alpha=0.5)
    return fig


def _forces_plot(parsed: SolverLog):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    for coeff in ("Cl", "Cd", "Cm"):
        xs, ys = parsed.force_coeff_series(coeff)
        if xs:
            ax.plot(xs, ys, label=coeff, linewidth=1.4)
    ax.set_xlabel("time")
    ax.set_ylabel("coefficient")
    ax.set_title("Force coefficients")
    ax.grid(True, linewidth=0.3, alpha=0.5)
    ax.legend(fontsize=8)
    return fig


def generate_html_report(case: Path, outdir: Path | None = None) -> Path:
    case = Path(case)
    outdir = Path(outdir) if outdir else case / "reports"
    outdir.mkdir(parents=True, exist_ok=True)
    logs = solver_logs(case)
    parsed = parse_solver_log(logs[-1]) if logs else None

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    path = outdir / f"report-{stamp}.html"

    version_line = ""
    if logs:
        try:
            for line in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()[:60]:
                if "OpenFOAM" in line:
                    version_line = line.strip()
                    break
        except OSError:
            pass

    images: list[tuple[str, str]] = []
    if parsed is not None:
        images.append(("Residuals", _png_base64(_residual_plot(parsed))))
        if parsed.courant_series()[0]:
            images.append(("Courant number", _png_base64(_courant_plot(parsed))))
        if any(parsed.force_coeff_series(c)[0] for c in ("Cl", "Cd", "Cm")):
            images.append(("Force coefficients", _png_base64(_forces_plot(parsed))))

    final_res = parsed.final_residuals if parsed else {}
    rows = "\n".join(
        f"<tr><td>{html.escape(name)}</td><td>{value:.4g}</td></tr>" for name, value in final_res.items()
    ) or "<tr><td colspan='2'>no solver log parsed</td></tr>"

    def _fmt(value):
        if value is None:
            return "not available"
        if isinstance(value, float):
            return f"{value:.4g}"
        return html.escape(str(value))

    time_dirs = (
        sorted(p.name for p in case.iterdir()
               if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name))
        if case.is_dir() else []
    )
    post_readme = (
        sorted({p.parent.name for p in (case / "postProcessing").glob("*/*")})
        if (case / "postProcessing").is_dir() else []
    )

    img_html = "\n".join(
        f"<h2>{html.escape(title)}</h2><img alt=\"{html.escape(title)}\" "
        f"src=\"data:image/png;base64,{b64}\" style=\"max-width:100%\"/>"
        for title, b64 in images
    )

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>OpenFOAM GUI report — {html.escape(case.name)}</title>
<style>
 body {{ font-family: Georgia, serif; max-width: 880px; margin: 2rem auto; color: #1e293b; }}
 h1, h2 {{ color: #0e7490; }}
 table {{ border-collapse: collapse; margin: 1rem 0; }}
 td, th {{ border: 1px solid #cbd5e1; padding: 6px 14px; text-align: left; }}
 th {{ background: #f1f5f9; }}
 .meta {{ color: #64748b; font-size: 0.9rem; }}
 .warn {{ background:#fffbeb; border:1px solid #fde68a; padding:10px; border-radius:8px; }}
</style></head><body>
<h1>OpenFOAM case report</h1>
<p class="meta">Case: <strong>{html.escape(case.name)}</strong> · generated {stamp} · OpenFOAM GUI</p>
<p class="meta">Solver banner:
{html.escape(version_line) or "not captured (log missing or not a solver log)"}</p>
<h2>Run summary</h2>
<table>
<tr><th>Field</th><th>Value</th></tr>
<tr><td>Log file</td><td>{html.escape(logs[-1].name) if logs else "none"}</td></tr>
<tr><td>Time steps</td><td>{len(parsed.steps) if parsed else 0}</td></tr>
<tr><td>Ended cleanly</td>
<td>{_fmt(parsed.ended_ok) if parsed else "not available"}</td></tr>
<tr><td>Execution time</td><td>{_fmt(parsed.execution_time_s if parsed else None)} s</td></tr>
<tr><td>Clock time</td><td>{_fmt(parsed.clock_time_s if parsed else None)} s</td></tr>
<tr><td>Max Courant</td><td>{_fmt(parsed.max_courant if parsed else None)}</td></tr>
<tr><td>Time directories</td><td>{html.escape(", ".join(time_dirs)) or "none yet"}</td></tr>
<tr><td>postProcessing outputs</td><td>{html.escape(", ".join(post_readme)) or "none"}</td></tr>
</table>
<h2>Final residuals</h2>
<table><tr><th>Field</th><th>Final residual</th></tr>
{rows}
</table>
{img_html}
<div class="warn"><strong>How to read this.</strong> Residuals are the solver’s own
“Initial residual” values per time level. They must fall by orders of magnitude for a
converged steady run. This report is generated from the files on disk; if a value is
missing it could not be parsed — nothing here is estimated or invented.</div>
</body></html>
"""
    path.write_text(doc, encoding="utf-8")
    return path


def dataset_summary(workspace: Path) -> dict:
    samples = collect_run_samples(workspace)
    return {
        "n_runs": len(samples),
        "trainable": sum(1 for s in samples if s.early_window_complete),
        "fields": sorted({f for s in samples for f in s.fields}),
    }
