"""Parsers for OpenFOAM function-object output files (postProcessing/).

Formats verified against the Foundation v14 ``forces`` implementation:

* ``force.dat``      rows: ``time  (px py pz)  (vx vy vz)  (mx my mz)  (mvx mvy mvz)``
  (pressure, viscous [, porous] force vectors then moments)
* ``forceCoeffs.dat`` header ``# Time Cm Cd Cl Cl(f) Cl(r)``; rows of floats.
* ``probes``         columns after ``# Time`` are the requested fields.

Header lines start with ``#``. Data rows contain floats and optional
parenthesised vectors. Parsers never raise; malformed rows are skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_DATA_FLOAT = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_VECTOR = re.compile(r"\(([^)]*)\)")


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def read_text(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def find_postprocessing(case_dir: str | Path) -> list[Path]:
    root = Path(case_dir) / "postProcessing"
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir())


def find_fo_files(case_dir: str | Path, fo_name: str) -> list[Path]:
    """Return data files for a function object, newest naming scheme first."""
    root = Path(case_dir) / "postProcessing" / fo_name
    if not root.is_dir():
        return []
    files = [p for p in root.rglob("*.dat") if p.is_file()]
    files.sort(key=lambda p: (len(p.parts), p.name))
    return files


def parse_columns_dat(path: str | Path) -> tuple[list[str], list[list[float]]]:
    """Header-aware column parse for forceCoeffs.dat-like files.

    Returns (column_names, rows) with column_names[0] == 'Time'.
    """
    text = read_text(Path(path))
    columns: list[str] = []
    rows: list[list[float]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _is_comment(line):
            stripped = line.lstrip("# ").strip()
            tokens = stripped.split()
            if tokens and tokens[0].lower() == "time" and len(tokens) >= 2:
                columns = tokens  # keep the most recent Time header
            continue
        floats = [float(t) for t in _DATA_FLOAT.findall(line)]
        if columns and floats:
            n = len(columns)
            if len(floats) >= n:
                rows.append(floats[:n])
        elif floats:
            rows.append(floats)
    return columns, rows


def parse_force_dat(path: str | Path) -> list[dict]:
    """Parse force.dat rows into dicts with pressure/viscous/porous vectors."""
    text = read_text(Path(path))
    records: list[dict] = []
    vector_names = ("pressure", "viscous", "porous")

    for raw in text.splitlines():
        line = raw.strip()
        if not line or _is_comment(line):
            continue
        time_match = _DATA_FLOAT.match(line)
        if not time_match:
            continue
        t = float(time_match.group(0))
        vectors = []
        for match in _VECTOR.finditer(line):
            parts = [float(x) for x in _DATA_FLOAT.findall(match.group(1))]
            if len(parts) == 3:
                vectors.append(parts)
        record: dict = {"time": t}
        # layout: force{pressure,viscous[,porous]} then moment{...}
        n_force = len(vectors) // 2 if len(vectors) >= 2 else len(vectors)
        for i in range(n_force):
            record[f"force_{vector_names[i]}"] = vectors[i]
        for i in range(n_force, len(vectors)):
            record[f"moment_{vector_names[i - n_force]}"] = vectors[i]
        if "force_pressure" in record and "force_viscous" in record:
            record["force_total"] = [
                record["force_pressure"][j] + record["force_viscous"][j]
                + (record["force_porous"][j] if "force_porous" in record else 0.0)
                for j in range(3)
            ]
        records.append(record)
    return records


_COEFF_CANON = {"cd": "Cd", "cl": "Cl", "cm": "Cm", "cl(f)": "Cl(f)", "cl(r)": "Cl(r)", "time": "time"}


def _canon_column(name: str) -> str:
    return _COEFF_CANON.get(name.strip().lower(), name.strip())


def parse_force_coeffs_dat(path: str | Path) -> dict[str, list[float]]:
    """Return {name: [values...], 'time': [times...]} using the file header.

    Header column names are canonicalised case-insensitively for the known
    coefficients (Time/Cm/Cd/Cl/Cl(f)/Cl(r)); unknown columns are kept as-is.
    """
    columns, rows = parse_columns_dat(path)
    if not rows:
        return {}
    if not columns:
        columns = ["time"] + [f"col{i}" for i in range(1, len(rows[0]))]
    columns = [_canon_column(c) for c in columns]
    series: dict[str, list[float]] = {name: [] for name in columns}
    for row in rows:
        for i, name in enumerate(columns):
            if i < len(row):
                series.setdefault(name, []).append(row[i])
    return series


def parse_probe_file(path: str | Path) -> tuple[list[str], list[list[float]]]:
    """Parse a probes output file (e.g. postProcessing/probes/0/p)."""
    return parse_columns_dat(path)


@dataclass
class PostProcessingSummary:
    function_objects: list[str] = field(default_factory=list)
    force_files: dict[str, int] = field(default_factory=dict)   # file name -> row count
    coeff_files: dict[str, int] = field(default_factory=dict)
    probe_files: dict[str, int] = field(default_factory=dict)
    latest_coeffs: dict[str, float] | None = None


def summarize_postprocessing(case_dir: str | Path) -> PostProcessingSummary:
    summary = PostProcessingSummary()
    for fo_dir in find_postprocessing(case_dir):
        summary.function_objects.append(fo_dir.name)
        for dat in fo_dir.rglob("*.dat"):
            name = dat.name.lower()
            rows = sum(1 for line in read_text(dat).splitlines()
                       if line.strip() and not _is_comment(line))
            if "forcecoeffs" in name or "coeffs" in name:
                series = parse_force_coeffs_dat(dat)
                if series:
                    summary.coeff_files[dat.name] = len(series.get("time", []))
                    lower_series = {k.lower(): v for k, v in series.items()}
                    if lower_series.get("cd"):
                        summary.latest_coeffs = {
                            k: v[-1] for k, v in series.items() if v
                        }
            elif "force" in name:
                summary.force_files[dat.name] = rows
            else:
                summary.probe_files[dat.name] = rows
    return summary
