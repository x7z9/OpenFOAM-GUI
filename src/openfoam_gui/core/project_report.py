"""Complete, self-contained project report (final workflow step).

One HTML file that can be shared or archived. Contents:

1. Cover — case identity, generator, timestamp, OpenFOAM banner
2. Input details — case on disk + everything the app captured this session
3. Main parameters — parsed from ``system/*`` and ``constant/*`` dictionaries
   (flat keys and one level of nesting, dotted — e.g. ``RAS.model``)
4. OpenFOAM case structure — annotated tree of ``0/``, ``constant/``, ``system/``
5. Property files & types — FoamFile class/object for every dictionary file
6. Boundary conditions — patch-by-patch ``type`` for every field in ``0/``
7. Mesh — polyMesh boundary table + point/face/cell counts (ASCII only)
8. Results — residual/Courant/force charts + final residuals (from solver logs)
9. File inventory — every file in the case with sizes
10. Screenshots — one per workflow step (captured by the UI when available)
11. Appendix — full raw contents of the dictionaries, in collapsible blocks

Nothing is invented. Missing pieces are shown as "not available" with a note;
screenshots that could not be captured are listed by name.
"""

from __future__ import annotations

import base64
import html
import re
from datetime import datetime, timezone
from pathlib import Path

from openfoam_gui import __version__
from openfoam_gui.casegen.logparse import parse_log_text

MAX_RAW_FILE_CHARS = 20_000
MAX_INVENTORY = 400
MAX_TREE_ENTRIES = 400

# ---------------------------------------------------------------- texts
FILE_NOTES: dict[str, str] = {
    "system/controlDict": "Time control, solver selection, runTimeModifiable",
    "system/fvSchemes": "Discretisation schemes (ddt/grad/div/laplacian/interpolation)",
    "system/fvSolution": "Linear-solver tolerances and SIMPLE/PIMPLE algorithm controls",
    "system/functions": "Function objects (residual samplers, forces, probes) — auto-loaded",
    "system/blockMeshDict": "blockMesh geometry & topology (vertex grading, boundary patches)",
    "system/decomposeParDict": "Domain decomposition for parallel (mpirun) runs",
    "system/snappyHexMeshDict": "snappyHexMesh refinement (castellation, snapping, layers)",
    "constant/momentumTransport": "Turbulence modelling (RAS/LES/laminar) and model selection",
    "constant/physicalProperties": "Fluid properties — viscosityModel and kinematic viscosity ν",
    "constant/kinematicProperties": "Fluid properties (compressible) — nu",
    "constant/thermophysicalProperties": "Thermophysical model for compressible flows",
    "constant/turbulenceProperties": "Legacy turbulence dictionary (pre-v12 name)",
    "constant/RASProperties": "RAS modelling constants (legacy split)",
    "constant/LESProperties": "LES modelling constants (legacy split)",
    "constant/MRFProperties": "Multiple-reference-frame regions",
    "constant/polyMesh/boundary": "Patch definitions — name, type, nFaces, startFace",
    "constant/polyMesh/points": "Mesh vertices (x y z per point)",
    "constant/polyMesh/faces": "Mesh faces (vertex index lists)",
    "constant/polyMesh/owner": "Cell ownership per face",
    "constant/polyMesh/neighbour": "Neighbouring cell per internal face",
    "constant/polyMesh/cells": "Cell point connectivity",
    "constant/polyMesh/pointProcAddressing": "Parallel decomposition of points",
    "0/U": "Initial & boundary field — velocity U [m/s]",
    "0/p": "Initial & boundary field — kinematic pressure p [m²/s²]",
    "0/T": "Initial & boundary field — temperature [K]",
    "0/k": "Initial & boundary field — turbulent kinetic energy [m²/s²]",
    "0/omega": "Initial & boundary field — specific dissipation rate [1/s]",
    "0/epsilon": "Initial & boundary field — turbulent dissipation rate [m²/s³]",
    "0/nut": "Initial & boundary field — turbulent viscosity [m²/s]",
    "0/nuTilda": "Initial & boundary field — Spalart-Allmaras transported variable",
    "0/v2": "Initial & boundary field — normal-stress difference [m²/s²]",
    "0/p_rgh": "Initial & boundary field — pressure minus hydrostatic (buoyant)",
    "0/alpha.water": "Initial & boundary field — phase fraction (multiphase)",
    "log.foamRun": "Solver log written by OpenFOAM GUI (foamRun)",
}

DIR_NOTES: dict[str, str] = {
    "0": "Time 0 — initial and boundary conditions for every field",
    "constant": "Mesh (polyMesh/) plus model/physical properties",
    "system": "Control dictionaries — solver, schemes, tolerances, functions",
    "logs": "Solver/tool logs written by OpenFOAM GUI",
    "reports": "Generated reports (this file + CSVs)",
    "postProcessing": "Function-object output (forces, probes, sampling)",
    ".ml": "Machine-learning datasets and models built by the Predict page",
}

TOP_LEVEL_PROPERTY_ORDER = [
    "system/controlDict",
    "system/fvSchemes",
    "system/fvSolution",
    "system/functions",
    "system/blockMeshDict",
    "system/decomposeParDict",
    "constant/momentumTransport",
    "constant/physicalProperties",
    "constant/kinematicProperties",
    "constant/thermophysicalProperties",
]

# ------------------------------------------------------------- utilities
_COMMENT_LINE = re.compile(r"//[^\n]*")
_COMMENT_BLOCK = re.compile(r"/\*.*?\*/", re.S)
_FOAMFILE_BLOCK = re.compile(r"FoamFile\s*\{.*?\}", re.S)


def _strip_comments(text: str) -> str:
    text = _COMMENT_BLOCK.sub("", text)
    return _COMMENT_LINE.sub("", text)


def _strip_foamfile(text: str) -> str:
    return _FOAMFILE_BLOCK.sub("", text, count=1)


def foam_header(text: str) -> dict[str, str]:
    """Parse the FoamFile { ... } header block into a flat dict."""
    match = re.search(r"FoamFile\s*\{(.*?)\}", text, re.S)
    header: dict[str, str] = {}
    if not match:
        return header
    for line in match.group(1).splitlines():
        line = line.split("//", 1)[0].strip()
        pair = re.match(r"^([A-Za-z_]\w*)\s+([^;]+);", line)
        if pair:
            header[pair.group(1)] = pair.group(2).strip()
    return header


def parse_foam_dict(text: str) -> list[tuple[str, str]]:
    """Flatten a Foam dictionary into dotted key/value pairs.

    Handles flat entries (``endTime 1;``), nested dictionaries
    (``ddtSchemes { default steadyState; }`` → ``ddtSchemes.default``) and
    keys containing parentheses (``div(phi,U)``). Values are whitespace-
    collapsed and capped at 300 chars. Unparseable lines are skipped —
    the raw appendix carries the ground truth.
    """
    body = _strip_foamfile(_strip_comments(text))
    # Normalise so every brace sits on its own line
    body = body.replace("{", "\n{\n").replace("}", "\n}\n")
    pairs: list[tuple[str, str]] = []
    stack: list[str] = []
    pending: str | None = None

    for raw in body.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped == "{":
            stack.append(pending or "")
            pending = None
            continue
        if stripped == "}":
            if stack:
                stack.pop()
            pending = None
            continue
        pair = re.match(r"^([^\s{};]+)\s+(.+?);", stripped)
        if pair:
            key, value = pair.group(1), pair.group(2).strip()
            value = re.sub(r"\s+", " ", value)
            if len(value) > 300:
                value = value[:297] + "…"
            prefix = [part for part in stack if part]
            pairs.append((".".join([*prefix, key]), value))
            pending = None
            continue
        if re.fullmatch(r"[A-Za-z_][\w./()-]*", stripped):
            pending = stripped
            continue
        pending = None
    return pairs


def parse_boundary_field(field_text: str) -> list[tuple[str, str, str]]:
    """Return [(patch, bc_type, snippet), ...] for every entry of boundaryField."""
    text = _strip_comments(field_text)
    match = re.search(r"boundaryField\s*\{", text)
    if not match:
        return []
    depth = 1
    start = match.end()
    index = start
    while index < len(text) and depth:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
        index += 1
    section = text[start:index - 1]

    rows: list[tuple[str, str, str]] = []
    entry = re.compile(r"([A-Za-z_][\w./-]*)\s*\{(.*?)\}", re.S)
    for entry_match in entry.finditer(section):
        patch = entry_match.group(1)
        inner = entry_match.group(2)
        type_match = re.search(r"type\s+([A-Za-z_][\w]*)\s*;", inner)
        bc_type = type_match.group(1) if type_match else "—"
        snippet = re.sub(r"\s+", " ", inner.strip())
        snippet = snippet if len(snippet) <= 160 else snippet[:157] + "…"
        rows.append((patch, bc_type, snippet))
    return rows


def parse_field_dimensions(field_text: str) -> str | None:
    match = re.search(r"dimensions\s+(\[[^\]]*\])\s*;", field_text)
    return match.group(1) if match else None


def parse_polymesh_boundary(text: str) -> list[tuple[str, str, int | None, int | None]]:
    rows: list[tuple[str, str, int | None, int | None]] = []
    body = _strip_foamfile(_strip_comments(text))
    for match in re.finditer(
        r"([A-Za-z_][\w./-]*)\s*\{(.*?)\}", body, re.S
    ):
        name, inner = match.group(1), match.group(2)
        type_match = re.search(r"type\s+([A-Za-z_][\w]*)\s*;", inner)
        faces_match = re.search(r"nFaces\s+(\d+)\s*;", inner)
        start_match = re.search(r"startFace\s+(\d+)\s*;", inner)
        rows.append((
            name,
            type_match.group(1) if type_match else "—",
            int(faces_match.group(1)) if faces_match else None,
            int(start_match.group(1)) if start_match else None,
        ))
    return rows


def polymesh_ascii_count(path: Path) -> int | None:
    """OpenFOAM ASCII mesh files start with the entry count on line 1."""
    try:
        with path.open("rb") as handle:
            head = handle.read(64)
        if head.startswith(b"BINARY"):
            return None
        first = head.decode("ascii", errors="ignore").splitlines()[0].strip()
        return int(first)
    except (OSError, ValueError, IndexError):
        return None


def _is_probably_binary(data: bytes) -> bool:
    return b"\x00" in data[:512]


def _read_text_lossy(path: Path) -> tuple[str | None, int]:
    try:
        data = path.read_bytes()
    except OSError:
        return None, 0
    if _is_probably_binary(data):
        return None, len(data)
    return data.decode("utf-8", errors="replace"), len(data)


def _case_relpaths(case: Path, limit: int = MAX_INVENTORY) -> tuple[list[str], list[tuple[str, int]]]:
    files: list[tuple[str, int]] = []
    try:
        for path in sorted(case.rglob("*")):
            if not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = -1
            files.append((path.relative_to(case).as_posix(), size))
            if len(files) >= limit:
                break
    except OSError:
        pass
    inventory = [(name, size) for name, size in files]
    return [name for name, _ in files], inventory


def _human_size(size: int) -> str:
    if size < 0:
        return "?"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def case_tree_lines(paths: list[str]) -> list[str]:
    """Render a sorted relative-path list as an indented tree (as text)."""
    tree: dict = {}
    for rel in paths:
        node = tree
        for part in rel.split("/"):
            node = node.setdefault(part, {})
    lines: list[str] = []

    def walk(node: dict, prefix: str) -> None:
        keys = sorted(node)
        for i, key in enumerate(keys):
            last = i == len(keys) - 1
            connector = "└── " if last else "├── "
            lines.append(prefix + connector + key)
            walk(node[key], prefix + ("    " if last else "│   "))

    walk(tree, "")
    return lines


def _time_dirs(case: Path) -> list[str]:
    out = []
    try:
        for child in case.iterdir():
            if child.is_dir():
                try:
                    float(child.name)
                except ValueError:
                    continue
                out.append(child.name)
    except OSError:
        pass
    return sorted(out, key=lambda n: float(n))

# ---------------------------------------------------------------- gatherer
def _gather(case: Path) -> dict:
    data: dict[str, object] = {}
    relpaths, inventory = _case_relpaths(case, MAX_INVENTORY)
    data["relpaths"] = relpaths
    data["inventory"] = inventory
    data["inventory_truncated"] = len(relpaths) >= MAX_INVENTORY

    # tree (capped)
    tree_paths = relpaths[:MAX_TREE_ENTRIES]
    data["tree_lines"] = case_tree_lines(tree_paths)
    data["tree_truncated"] = len(relpaths) > MAX_TREE_ENTRIES

    # property/dictionary files: every text file under 0/, constant/, system/
    property_files: list[dict] = []
    for rel in relpaths:
        if rel.startswith("constant/polyMesh/"):
            continue  # covered by the mesh section
        if not (rel.startswith("0/") or rel.startswith("constant/") or rel.startswith("system/")):
            continue
        text, size = _read_text_lossy(case / rel)
        if text is None:
            continue
        header = foam_header(text)
        rel_posix = rel
        property_files.append({
            "rel": rel_posix,
            "header": header,
            "keys": parse_foam_dict(text),
            "size": size,
            "lines": text.count("\n") + 1,
            "text": text,
        })
    property_files.sort(key=lambda item: (TOP_LEVEL_PROPERTY_ORDER.index(item["rel"])
                                          if item["rel"] in TOP_LEVEL_PROPERTY_ORDER
                                          else len(TOP_LEVEL_PROPERTY_ORDER),
                                          item["rel"]))
    data["property_files"] = property_files

    # mesh
    polymesh = case / "constant" / "polyMesh"
    boundary_file = polymesh / "boundary"
    mesh_patches: list[tuple[str, str, int | None, int | None]] = []
    if boundary_file.is_file():
        text = _read_text_lossy(boundary_file)[0]
        if text is not None:
            mesh_patches = parse_polymesh_boundary(text)
    data["mesh_patches"] = mesh_patches

    mesh_counts: dict[str, int | None | str] = {}
    for name in ("points", "faces", "cells", "owner", "neighbour"):
        target = polymesh / name
        if target.is_file():
            mesh_counts[name] = polymesh_ascii_count(target)
    data["mesh_counts"] = mesh_counts

    # fields (0/) with dimensions and boundary conditions
    fields: list[dict] = []
    zero_dir = case / "0"
    ordered = ["U", "p", "T", "k", "omega", "epsilon", "nut", "nuTilda", "v2", "f", "p_rgh"]
    field_files = sorted((zero_dir.iterdir() if zero_dir.is_dir() else []),
                         key=lambda p: (ordered.index(p.name) if p.name in ordered else len(ordered), p.name))
    for field_path in field_files:
        if not field_path.is_file():
            continue
        text, _ = _read_text_lossy(field_path)
        if text is None:
            continue
        fields.append({
            "name": field_path.name,
            "dimensions": parse_field_dimensions(text),
            "patches": parse_boundary_field(text),
            "class": foam_header(text).get("class", "—"),
        })
    data["fields"] = fields

    # solver log → final residuals + banner + charts
    logs_dir = case / "logs"
    if logs_dir.is_dir():
        logs = sorted({p for pattern in ("*.log", "log.*")
                       for p in logs_dir.glob(pattern) if p.is_file()})
    else:
        logs = []
    data["logs"] = [p.name for p in logs]
    latest_log = logs[-1] if logs else None
    parsed = None
    if latest_log is not None:
        text, _ = _read_text_lossy(latest_log)
        if text:
            parsed = parse_log_text(text)
            if not parsed.steps:
                parsed = None
    data["parsed"] = parsed
    data["final_residuals"] = parsed.final_residuals if parsed else {}
    data["time_dirs"] = _time_dirs(case)

    banner = None
    if latest_log is not None:
        try:
            for line in latest_log.read_text(encoding="utf-8", errors="replace").splitlines()[:80]:
                if "OpenFOAM" in line:
                    banner = line.strip()
                    break
        except OSError:
            banner = None
    data["solver_banner"] = banner

    images: list[tuple[str, str]] = []
    notes: list[str] = []
    try:
        from openfoam_gui.core import reports as rep
        if parsed is not None:
            for title, fn, include in (
                ("Residuals", rep._residual_plot, True),
                ("Courant number (max)", rep._courant_plot, bool(parsed.courant_series()[0])),
                ("Force coefficients", rep._forces_plot,
                 any(parsed.force_coeff_series(c)[0] for c in ("Cl", "Cd", "Cm"))),
            ):
                if not include:
                    continue
                try:
                    images.append((title, rep._png_base64(fn(parsed))))
                except Exception as exc:  # matplotlib/backend issues must not kill the report
                    notes.append(f"{title} chart not generated: {exc}")
        else:
            notes.append("No parsable solver log — charts and final residuals are not available.")
    except Exception as exc:
        notes.append(f"Charts not generated: {exc}")
    data["images"] = images
    data["notes"] = notes
    return data

# ------------------------------------------------------------------ html
_CSS = """
 body { font-family: Georgia, 'Times New Roman', serif; max-width: 1080px; margin: 2rem auto;
        color: #1e293b; padding: 0 1rem; }
 h1, h2, h3 { color: #0e7490; font-family: Helvetica, Arial, sans-serif; }
 h2 { border-bottom: 2px solid #e2e8f0; padding-bottom: .3rem; margin-top: 2.2rem; }
 h3 { margin-top: 1.4rem; }
 table { border-collapse: collapse; margin: 1rem 0; width: 100%; font-size: .92rem; }
 th, td { border: 1px solid #cbd5e1; padding: 5px 12px; text-align: left;
          vertical-align: top; }
 th { background: #f1f5f9; font-family: Helvetica, Arial, sans-serif; font-size: .85rem; }
 tr:nth-child(even) td { background: #f8fafc; }
 .meta { color: #64748b; font-size: .9rem; }
 .warn { background: #fffbeb; border: 1px solid #fde68a; padding: 10px 12px;
         border-radius: 8px; margin: 1rem 0; }
 .ok { background: #ecfdf5; border: 1px solid #a7f3d0; padding: 10px 12px; border-radius: 8px; }
 .muted { color: #64748b; font-style: italic; }
 .tree { background: #0f172a; color: #e2e8f0; padding: 14px; border-radius: 8px;
         font-size: .82rem; line-height: 1.45; overflow-x: auto; }
 pre.raw { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;
           padding: 12px; font-size: .8rem; line-height: 1.4; overflow-x: auto;
           max-height: 480px; overflow-y: auto; }
 nav.toc { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;
           padding: 14px 18px; columns: 2; font-family: Helvetica, Arial, sans-serif;
           font-size: .9rem; }
 nav.toc a { color: #0e7490; text-decoration: none; }
 figure { margin: 1.4rem 0; text-align: center; }
 figure img { max-width: 100%; border: 1px solid #cbd5e1; border-radius: 8px; }
 figcaption { color: #475569; font-size: .88rem; margin-top: .4rem;
            font-family: Helvetica, Arial, sans-serif; }
 .shot img { box-shadow: 0 4px 18px rgba(15, 23, 42, .25); }
 footer { border-top: 1px solid #e2e8f0; margin-top: 3rem; padding-top: 1rem;
          color: #94a3b8; font-size: .85rem; }
 @media print {
   body { max-width: none; margin: 0; }
   nav.toc { columns: 1; }
   h2 { page-break-after: avoid; }
   figure, table, details { page-break-inside: avoid; }
   pre.raw { max-height: none; }
 }
"""

_esc = html.escape


def _table(headers: list[str], rows: list[list[str]], empty_msg: str = "not available") -> str:
    if not rows:
        return f"<p class='muted'>{_esc(empty_msg)}</p>"
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "\n".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>\n{body}\n</tbody></table>"


def _grid_pairs(pairs: list[tuple[str, str]]) -> list[list[str]]:
    return [[_esc(key), _esc(value)] for key, value in pairs]


def _img_tag(title: str, b64: str) -> str:
    return (
        f'<figure><img alt="{_esc(title)}" src="data:image/png;base64,{b64}"/>'
        f"<figcaption>{_esc(title)}</figcaption></figure>"
    )

def build_project_report_html(case: Path,
                              extras: dict[str, list[tuple[str, str]]] | None = None,
                              screenshots: list[tuple[str, bytes]] | None = None,
                              notes: list[str] | None = None) -> str:
    """Render the complete report for *case* as one self-contained HTML string."""
    case = Path(case)
    data = _gather(case)
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")

    property_files: list[dict] = data["property_files"]  # type: ignore[assignment]
    fields: list[dict] = data["fields"]  # type: ignore[assignment]
    property_by_rel = {item["rel"]: item for item in property_files}

    toc: list[tuple[str, str]] = [
        ("inputs", "1 · Input details"),
        ("parameters", "2 · Main parameters"),
        ("structure", "3 · OpenFOAM case structure"),
        ("property-files", "4 · Property files & types"),
        ("boundaries", "5 · Boundary conditions"),
        ("mesh", "6 · Mesh"),
        ("results", "7 · Results & convergence"),
        ("inventory", "8 · File inventory"),
        ("screenshots", "9 · Screenshots (workflow steps)"),
        ("appendix", "10 · Appendix: raw dictionaries"),
    ]

    parts: list[str] = []
    parts.append(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Complete project report — {_esc(case.name)}</title>
<style>{_CSS}</style></head><body>
<h1>Complete project report</h1>
<p class="meta">Case <strong>{_esc(case.name)}</strong> · generated {_esc(stamp)} ·
OpenFOAM GUI v{_esc(__version__)} · Foundation v14 · self-contained file</p>
<p class="meta">Case directory: <code>{_esc(str(case))}</code></p>
<nav class="toc"><strong>Contents</strong><br>
{"<br>".join(f'<a href="#{anchor}">{_esc(title)}</a>' for anchor, title in toc)}
</nav>""")

    # ---------------------------------------------------- 1 · inputs
    log_files = data["logs"]
    time_dirs = data["time_dirs"]
    banner = data["solver_banner"] or "not captured (no solver log found)"
    rows = [
        ["Case name", _esc(case.name)],
        ["Case path", f"<code>{_esc(str(case))}</code>"],
        ["Created / modified", _esc(_dir_mtime(case))],
        ["Solver banner", _esc(banner)],
        ["Solver logs", _esc(", ".join(log_files) if log_files else "none found")],
        ["Time directories", _esc(", ".join(time_dirs) if time_dirs else "none yet")],
        ["OpenFOAM version", "Foundation v14 (validated at detection time)"],
    ]
    parts.append(f'<h2 id="inputs">1 · Input details</h2>{_table(["Field", "Value"], rows)}')

    if extras:
        for group_title, group_rows in extras.items():
            parts.append(f"<h3>{_esc(group_title)}</h3>")
            parts.append(_table(["Captured item", "Value"],
                                [[_esc(k), _esc(v)] for k, v in group_rows]))
    else:
        parts.append("<p class='muted'>No interactive session data was passed to this "
                     "report — every value below comes from the case files on disk.</p>")

    # ---------------------------------------------------- 2 · parameters
    parts.append('<h2 id="parameters">2 · Main parameters</h2>')
    if not property_files:
        parts.append("<p class='muted'>No dictionary files were found under 0/, constant/ or system/.</p>")
    for item in property_files:
        if not item["keys"]:
            continue
        parts.append(f"<h3>{_esc(item['rel'])}</h3>")
        parts.append(_table(["Parameter", "Value"], _grid_pairs(item["keys"])))

    # ---------------------------------------------------- 3 · structure
    tree = data["tree_lines"]
    parts.append('<h2 id="structure">3 · OpenFOAM case structure</h2>')
    parts.append("<p>Every OpenFOAM case has the same three mandatory roots — "
                 "<code>0/</code> (initial &amp; boundary fields), "
                 "<code>constant/</code> (mesh and model properties) and "
                 "<code>system/</code> (control dictionaries).</p>")
    parts.append(f"<pre class='tree'>{_esc(case.name)}/\n"
                + "\n".join(_esc(line) for line in tree) + "</pre>")
    if data["tree_truncated"]:
        parts.append("<p class='warn'>Tree truncated — the case has more entries than shown. "
                     "See the full inventory in section 8.</p>")
    present_dirs = sorted({rel.split("/", 1)[0] for rel in data["relpaths"]})  # type: ignore[arg-type]
    dir_rows = [[f"<code>{_esc(d)}/</code>", _esc(DIR_NOTES.get(d, "additional case content"))]
                for d in present_dirs]
    parts.append(_table(["Directory", "Purpose"], dir_rows))
    file_note_rows = [
        [f"<code>{_esc(rel)}</code>", _esc(note)]
        for rel, note in FILE_NOTES.items()
        if rel in property_by_rel or (data["relpaths"] and rel in data["relpaths"])  # type: ignore[operator]
    ]
    if file_note_rows:
        parts.append("<h3>Known files in this case</h3>")
        parts.append(_table(["File", "Role"], file_note_rows))

    # ---------------------------------------------------- 4 · property files
    parts.append('<h2 id="property-files">4 · Property files &amp; types</h2>')
    parts.append("<p>Every OpenFOAM dictionary declares its FoamFile header — the "
                 "<code>class</code> tells you what kind of object it is "
                 "(<code>dictionary</code> for control files, <code>volVectorField</code> / "
                 "<code>volScalarField</code> for fields, <code>polyBoundaryMesh</code> for the "
                 "patch list …).</p>")
    rows = []
    for item in property_files:
        header = item["header"]
        rows.append([
            f"<code>{_esc(item['rel'])}</code>",
            _esc(header.get("class", "—")),
            _esc(header.get("object", item["rel"].split("/")[-1])),
            _esc(header.get("format", "—")),
            _esc(_human_size(item["size"])),
            str(item["lines"]),
        ])
    parts.append(_table(["File", "FoamFile class", "object", "format", "size", "lines"], rows,
                        "No dictionary files found."))

    # ---------------------------------------------------- 5 · boundaries
    parts.append('<h2 id="boundaries">5 · Boundary conditions</h2>')
    if not fields:
        parts.append("<p class='muted'>No field files found under 0/.</p>")
    for field in fields:
        dims = field["dimensions"] or "—"
        parts.append(f"<h3>{_esc(field['name'])} "
                     f"<span class='meta'>· dimensions {_esc(dims)} · {_esc(field['class'])}</span></h3>")
        parts.append(_table(["Patch", "BC type", "Raw entry"],
                            [[_esc(p), _esc(t), f"<code>{_esc(s)}</code>"] for p, t, s in field["patches"]],
                            "no boundaryField parsed"))

    # ---------------------------------------------------- 6 · mesh
    parts.append('<h2 id="mesh">6 · Mesh</h2>')
    counts = data["mesh_counts"]
    count_rows = [
        ["Points", _fmt_count(counts.get("points"))],
        ["Faces", _fmt_count(counts.get("faces"))],
        ["Cells", _fmt_count(counts.get("cells"))],
        ["Internal faces (owner list)", _fmt_count(counts.get("owner"))],
    ]
    parts.append(_table(["Mesh item", "Count"], count_rows))
    parts.append("<p class='meta'>Counts are shown only for OpenFOAM ASCII meshes; "
                 "binary meshes report “binary — open in ParaView”.</p>")
    patches = data["mesh_patches"]
    parts.append(_table(["Patch", "Type", "nFaces", "startFace"],
                        [[_esc(n), _esc(t),
                          str(f) if f is not None else "—",
                          str(s) if s is not None else "—"] for n, t, f, s in patches],
                        "constant/polyMesh/boundary not found or not parseable."))

    # ---------------------------------------------------- 7 · results
    parts.append('<h2 id="results">7 · Results &amp; convergence</h2>')
    final_res = data["final_residuals"]
    if final_res:
        parts.append(_table(["Field", "Final residual"],
                            [[_esc(k), f"{v:.4g}"] for k, v in final_res.items()]))
    else:
        parts.append("<p class='muted'>No final residuals parsed — run the case first, "
                     "then regenerate this report.</p>")
    for title, b64 in data["images"]:
        parts.append(_img_tag(title, b64))
    for note in data["notes"]:
        parts.append(f"<p class='warn'>{_esc(note)}</p>")

    # ---------------------------------------------------- 8 · inventory
    inv = data["inventory"]
    total = sum(size for _, size in inv if size and size > 0)
    parts.append('<h2 id="inventory">8 · File inventory</h2>')
    parts.append(f"<p class='meta'>{len(inv)} files listed · total {_esc(_human_size(total))}</p>")
    parts.append(_table(["Path", "Size"],
                        [[f"<code>{_esc(rel)}</code>", _esc(_human_size(size))] for rel, size in inv],
                        "empty case"))
    if data["inventory_truncated"]:
        parts.append(f"<p class='warn'>Inventory capped at {MAX_INVENTORY} entries.</p>")

    # ---------------------------------------------------- 9 · screenshots
    parts.append('<h2 id="screenshots">9 · Screenshots — every workflow step</h2>')
    shots = screenshots or []
    if shots:
        for i, (caption, png_bytes) in enumerate(shots, start=1):
            b64 = base64.b64encode(png_bytes).decode("ascii")
            parts.append(
                f'<figure class="shot"><img alt="{_esc(caption)}" '
                f'src="data:image/png;base64,{b64}"/>'
                f"<figcaption><strong>{i}.</strong> {_esc(caption)}</figcaption></figure>"
            )
    else:
        parts.append("<p class='warn'>Screenshots were not captured in this environment "
                     "(the report was built headlessly). Generate the report from inside the app "
                     "— Post-processing → “Complete project report” — to embed them.</p>")
    if notes:
        parts.append("<p class='warn'>" + "<br>".join(_esc(n) for n in notes) + "</p>")

    # ---------------------------------------------------- 10 · appendix
    parts.append('<h2 id="appendix">10 · Appendix: raw dictionaries</h2>')
    parts.append("<p class='meta'>Verbatim file contents (comments included), capped at "
                 f"{MAX_RAW_FILE_CHARS} characters per file.</p>")
    for item in property_files:
        raw = item["text"]
        truncated = len(raw) > MAX_RAW_FILE_CHARS
        shown = raw[:MAX_RAW_FILE_CHARS] + ("\n… [truncated]" if truncated else "")
        parts.append(
            f"<details><summary><code>{_esc(item['rel'])}</code></summary>"
            f"<pre class='raw'>{_esc(shown)}</pre></details>"
        )

    parts.append(f"""<footer>
<p>Generated by <strong>OpenFOAM GUI v{_esc(__version__)}</strong> · {_esc(stamp)} ·
OpenFOAM Foundation v14. This file is self-contained: every image and table is embedded;
no network access is needed to view it. Values come from the case files on disk — where a
value is missing it could not be read or parsed, and it is shown as such. Nothing in this
report is estimated or invented.</p>
</footer></body></html>""")
    return "\n".join(parts)


def _dir_mtime(case: Path) -> str:
    try:
        return datetime.fromtimestamp(case.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except OSError:
        return "unknown"


def _fmt_count(value) -> str:
    if value is None:
        return "binary — count not shown"
    if isinstance(value, int):
        return f"{value:,}"
    return _esc(str(value))


def write_project_report(case: Path,
                         out_path: Path | None = None,
                         *,
                         extras: dict[str, list[tuple[str, str]]] | None = None,
                         screenshots: list[tuple[str, bytes]] | None = None,
                         notes: list[str] | None = None) -> Path:
    """Build the report and write it to *out_path*.

    Default: <case>/reports/<case>-complete-report.html
    """
    case = Path(case)
    if out_path is None:
        out_path = case / "reports" / f"{case.name}-complete-report.html"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        build_project_report_html(case, extras=extras, screenshots=screenshots, notes=notes),
        encoding="utf-8",
    )
    return out_path
