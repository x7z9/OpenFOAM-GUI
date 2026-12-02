"""Workflow tool registry — the shared definition of what the app can do.

The same registry powers both AI surfaces:

* the **MCP server** (``openfoam_gui.mcp_server`` / ``openfoam-gui --mcp``), so
  any MCP-capable client (Claude Desktop, Claude Code, Cursor, …) can drive the
  complete workflow — environment probe → case creation/import → validation →
  mesh check → solver run → log analysis → report;
* the **in-app AI Lab tool-use mode**, where the chat assistant calls the same
  operations on your behalf (network calls still only go to your chosen
  provider; tool calls themselves are local, and action tools need the
  explicit "Allow actions" consent).

Safety model
------------
* Qt-free, plain Python + stdlib. Actions live behind ``WORKFLOW_TOOLS`` with
  ``action=True``; ``call_tool(..., allow_actions=False)`` refuses them.
* Cases are referenced by **name** (a single path segment) and resolved inside
  the workspace; paths passed for reading/writing/editing are confined to the
  case directory. Zip imports only ever write into the workspace.
* ``run_openfoam`` executes an allowlist of OpenFOAM Foundation v14 binaries,
  argv-based (no shell), ``cwd`` confined to the case directory, timeout-capped,
  and writes the captured output to ``<case>/logs/log.<tool>`` so the Monitor
  page and reports see it.
* ``write_case_file`` is the only free-form edit; it is confined to the case
  directory, capped at 256 KB, refuses to overwrite without ``overwrite: true``
  and keeps a timestamped backup of anything it replaces.
* Nothing here phones home. The only network traffic any tool causes is the
  user-initiated probes (environment/tool check hit local package managers and
  local paths — no remote hosts).
"""

from __future__ import annotations

import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from openfoam_gui import __version__
from openfoam_gui.core import runner
from openfoam_gui.core.settings import default_workspace

MAX_TOOL_RESULT_CHARS = 12_000  # cap what a single tool call returns
MAX_FILE_READ_BYTES = 131_072  # 128 KB ceiling for read_case_file
MAX_WRITE_BYTES = 262_144  # 256 KB ceiling for write_case_file
MAX_LOG_TAIL_CHARS = 16_384  # stdout/stderr tail returned by run_openfoam
MAX_LIST_FILES = 500

# Foundation v14 executables the AI may invoke. No arbitrary binaries, no shell.
RUN_ALLOWLIST = (
    "blockMesh",
    "checkMesh",
    "snappyHexMesh",
    "surfaceFeatures",
    "decomposePar",
    "reconstructPar",
    "foamToVTK",
    "foamRun",
    "postProcess",
)


class ToolError(RuntimeError):
    """A tool-level failure (bad arguments, refused operation, missing data)."""


@dataclass
class ToolContext:
    workspace: Path

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).expanduser()


@dataclass
class WorkflowTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], Any]
    action: bool = False


# --------------------------------------------------------------------------
# argument helpers
# --------------------------------------------------------------------------
def _arg_str(args: dict[str, Any], key: str, *, required: bool = True, default: str = "") -> str:
    raw = args.get(key)
    if raw is None:
        if required:
            raise ToolError(f"missing required argument: {key!r}")
        return default
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError(f"argument {key!r} must be a non-empty string")
    return raw.strip()


def _arg_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    raw = args.get(key, default)
    if isinstance(raw, bool):
        return raw
    raise ToolError(f"argument {key!r} must be a boolean")


def _arg_int(args: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    raw = args.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ToolError(f"argument {key!r} must be an integer")
    if not lo <= raw <= hi:
        raise ToolError(f"argument {key!r} out of range [{lo}, {hi}]")
    return raw


def _arg_str_list(args: dict[str, Any], key: str, default: list[str]) -> list[str]:
    raw = args.get(key, default)
    if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
        raise ToolError(f"argument {key!r} must be a list of strings")
    return list(raw)


def _tail(text: str, limit: int = MAX_LOG_TAIL_CHARS) -> str:
    if len(text) <= limit:
        return text
    return "… [truncated]\n" + text[-limit:]


def _jsonable(obj: Any) -> Any:
    return json.loads(json.dumps(obj, default=str))


# --------------------------------------------------------------------------
# workspace / case confinement
# --------------------------------------------------------------------------
_CASE_NAME_BAD = re.compile(r"[/\\\x00-\x1f]")


def _case_name(args: dict[str, Any], key: str = "case") -> str:
    name = _arg_str(args, key)
    if _CASE_NAME_BAD.search(name) or name in {".", ".."}:
        raise ToolError(f"{key!r} must be a single case folder name, not a path: {name!r}")
    return name


def _case_dir(ctx: ToolContext, name: str) -> Path:
    base = ctx.workspace.expanduser().resolve()
    case = (base / name).resolve()
    if case.parent != base:
        raise ToolError(f"case {name!r} escapes the workspace")
    if not case.is_dir():
        raise ToolError(f"case not found in workspace: {name!r} (looked in {case})")
    return case


def _resolve_in_case(case_dir: Path, relpath: str) -> Path:
    if relpath.startswith(("/", "~")) or re.match(r"^[A-Za-z]:", relpath):
        raise ToolError(f"relpath must be relative to the case directory: {relpath!r}")
    dest = (case_dir / relpath).resolve()
    if dest != case_dir and case_dir not in dest.parents:
        raise ToolError(f"relpath escapes the case directory: {relpath!r}")
    return dest


def _inventory(case_dir: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(case_dir.rglob("*")):
        rel = path.relative_to(case_dir).as_posix()
        if rel.startswith("reports/"):  # generated HTML embeds images — skip the noise
            continue
        found.append(rel + ("/" if path.is_dir() else ""))
        if len(found) >= MAX_LIST_FILES:
            break
    return found


def _default_target() -> str:
    from openfoam_gui.core.platform_info import host_platform

    kind = host_platform().kind
    return kind if kind in ("linux", "wsl") else "linux"


def _logs_dir(case: Path) -> Path:
    return case / "logs"


def _latest_log(case: Path) -> Path | None:
    from openfoam_gui.core.reports import solver_logs

    logs = solver_logs(case)
    return logs[-1] if logs else None


def _mesh_log(case: Path) -> Path | None:
    logs = _logs_dir(case)
    if not logs.is_dir():
        return None
    candidates = [p for p in logs.glob("log.checkMesh*") if p.is_file()]
    candidates += [p for p in logs.glob("*checkMesh*.log") if p.is_file()]
    return sorted(set(candidates))[-1] if candidates else None


# --------------------------------------------------------------------------
# tool handlers
# --------------------------------------------------------------------------
def _tool_workspace_info(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core.workspace import case_solver, list_cases

    root = ctx.workspace.expanduser()
    exists = root.is_dir()
    cases = []
    if exists:
        for case in list_cases(root):
            cases.append({
                "name": case.name,
                "path": str(case),
                "solver": case_solver(case) or "unknown",
            })
    return {
        "workspace": str(root),
        "exists": exists,
        "default_workspace": str(default_workspace()),
        "case_count": len(cases),
        "cases": cases,
    }


def _tool_host_info(ctx: ToolContext, args: dict[str, Any]) -> Any:
    import sys

    from openfoam_gui.core.platform_info import host_platform

    host = host_platform()
    return {
        "app": "OpenFOAM GUI",
        "app_version": __version__,
        "platform_kind": host.kind,
        "platform_detail": host.detail,
        "platform_release": host.release,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
    }


def _tool_detect_environment(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core.openfoam import TargetEnvironment, detect

    kind = _arg_str(args, "target", required=False, default=_default_target())
    if kind not in {"linux", "wsl"}:
        raise ToolError("target must be 'linux' or 'wsl'")
    distro = _arg_str(args, "distro", required=False, default="") or None
    report = detect(TargetEnvironment(kind, distro=distro), timeout_s=30.0)
    return {
        "target": kind,
        "label": report.target.label,
        "bashrc_present": report.bashrc_present,
        "source_ok": report.source_ok,
        "version": report.version,
        "v14_ok": report.v14_ok,
        "project_dir": report.project_dir,
        "os_pretty": report.os_pretty,
        "hwcores": report.hwcores,
        "missing_tools": report.missing_tools,
        "tools": report.tools,
        "issues": report.issues,
    }


def _tool_tool_check(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core.openfoam import TargetEnvironment
    from openfoam_gui.core.toolcheck import check_tools

    kind = _arg_str(args, "target", required=False, default=_default_target())
    if kind not in {"linux", "wsl"}:
        raise ToolError("target must be 'linux' or 'wsl'")
    distro = _arg_str(args, "distro", required=False, default="") or None
    report = check_tools(TargetEnvironment(kind, distro=distro), timeout_s=25.0)
    return {
        "target": report.target_label,
        "tools": {key: {"found": st.found, "detail": st.detail} for key, st in report.statuses.items()},
    }


def _tool_get_case_config(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.casegen.generator import load_case_config

    case = _case_dir(ctx, _case_name(args))
    cfg = load_case_config(case)
    if cfg is None:
        raise ToolError(
            f"{case.name} was not generated by the wizard (no readable case config). "
            "It is still valid for validation/solver tools — this tool just cannot echo its setup."
        )
    return {"case": case.name, "config": cfg.to_dict()}


def _tool_list_case_files(ctx: ToolContext, args: dict[str, Any]) -> Any:
    case = _case_dir(ctx, _case_name(args))
    files = _inventory(case)
    return {
        "case": case.name,
        "count": len(files),
        "truncated": len(files) >= MAX_LIST_FILES,
        "files": files,
    }


def _tool_read_case_file(ctx: ToolContext, args: dict[str, Any]) -> Any:
    case = _case_dir(ctx, _case_name(args))
    relpath = _arg_str(args, "relpath")
    max_bytes = _arg_int(args, "max_bytes", 32_768, 512, MAX_FILE_READ_BYTES)
    dest = _resolve_in_case(case, relpath)
    if not dest.is_file():
        raise ToolError(f"not a file in case {case.name}: {relpath!r}")
    raw = dest.read_bytes()[: max_bytes + 1]
    truncated = len(raw) > max_bytes
    raw = raw[:max_bytes]
    if b"\x00" in raw[:4096]:
        raise ToolError(f"refusing to return a binary file: {relpath!r}")
    return {
        "case": case.name,
        "relpath": dest.relative_to(case).as_posix(),
        "bytes": len(raw),
        "truncated": truncated,
        "content": raw.decode("utf-8", errors="replace"),
    }


def _tool_validate_case(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.casegen.meshcheck import parse_checkmesh
    from openfoam_gui.casegen.validator import validate_case

    case = _case_dir(ctx, _case_name(args))
    mesh = None
    mesh_log = _mesh_log(case)
    if mesh_log is not None:
        try:
            mesh = parse_checkmesh(mesh_log.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            mesh = None
    report = validate_case(case, mesh=mesh)
    return {
        "case": case.name,
        "ok": report.ok,
        "verdict": report.verdict,
        "errors": [{"code": f.code, "message": f.message, "hint": f.hint} for f in report.errors],
        "warnings": [{"code": f.code, "message": f.message, "hint": f.hint} for f in report.warnings],
        "mesh_log": str(mesh_log) if mesh_log else None,
    }


def _tool_check_mesh_quality(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.casegen.meshcheck import parse_checkmesh

    case = _case_dir(ctx, _case_name(args))
    mesh_log = _mesh_log(case)
    if mesh_log is None:
        raise ToolError(
            f"no checkMesh log found in {case / 'logs'}. Run the 'checkMesh' tool via run_openfoam first "
            "(it writes <case>/logs/log.checkMesh)."
        )
    mesh = parse_checkmesh(mesh_log.read_text(encoding="utf-8", errors="replace"))
    return {"case": case.name, "log": str(mesh_log), "mesh": _jsonable(asdict(mesh))}


def _tool_analyze_case_log(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core.reports import parse_solver_log

    case = _case_dir(ctx, _case_name(args))
    log_path = _latest_log(case)
    if log_path is None:
        raise ToolError(
            f"no solver log in {case / 'logs'} — run the case first (run_openfoam)"
        )
    parsed = parse_solver_log(log_path)
    if parsed is None:
        raise ToolError(f"could not parse {log_path}")
    last = parsed.steps[-1] if parsed.steps else None
    return {
        "case": case.name,
        "log": str(log_path),
        "steps": len(parsed.steps),
        "ended_ok": parsed.ended_ok,
        "execution_time_s": parsed.execution_time_s,
        "fields": parsed.fields,
        "final_residuals": parsed.final_residuals,
        "max_courant": parsed.max_courant,
        "last_time": last.time if last else None,
        "last_courant_max": last.courant_max if last else None,
        "continuity_cumulative": last.continuity_cumulative if last else None,
        "force_coeffs": last.force_coeffs if last else {},
    }


def _tool_generate_case(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.casegen.generator import generate_case
    from openfoam_gui.casegen.spec import CaseConfig, MeshSpec, RunSpec

    name = _arg_str(args, "name")
    archetype = _arg_str(args, "archetype", required=False, default="cavity")
    if archetype not in {"cavity", "duct"}:
        raise ToolError("archetype must be 'cavity' or 'duct'")
    simulation_type = _arg_str(args, "simulation_type", required=False, default="RAS")
    if simulation_type not in {"laminar", "RAS"}:
        raise ToolError("simulation_type must be 'laminar' or 'RAS'")
    ras_model = _arg_str(args, "ras_model", required=False, default="kOmegaSST")
    if ras_model not in {"kOmegaSST", "kEpsilon"}:
        raise ToolError("ras_model must be 'kOmegaSST' or 'kEpsilon'")
    fluid_key = _arg_str(args, "fluid_key", required=False, default="air_20c")
    if fluid_key not in {"air_20c", "water_20c", "custom"}:
        raise ToolError("fluid_key must be 'air_20c', 'water_20c' or 'custom'")
    notes = _arg_str(args, "notes", required=False, default="")
    overwrite = _arg_bool(args, "overwrite", False)

    cfg = CaseConfig(name=name, fluid_key=fluid_key, simulation_type=simulation_type,
                     ras_model=ras_model, notes=notes)
    cfg.mesh = MeshSpec(archetype=archetype)
    cfg.run = RunSpec()
    try:
        generated = generate_case(cfg, ctx.workspace, overwrite=overwrite)
    except FileExistsError as exc:
        raise ToolError(str(exc)) from None

    from openfoam_gui.casegen.validator import validate_case

    verdict = validate_case(generated.root)
    return {
        "case": generated.root.name,
        "root": str(generated.root),
        "files": len(generated.files),
        "validation": {"ok": verdict.ok, "verdict": verdict.verdict},
    }


def _tool_import_case_zip(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core import casezip

    raw = _arg_str(args, "zip_path")
    zip_path = Path(raw).expanduser()
    if not zip_path.is_file():
        raise ToolError(f"file not found: {zip_path}")
    try:
        case_root = casezip.import_case_zip(zip_path, ctx.workspace)
    except RuntimeError as exc:
        raise ToolError(str(exc)) from None
    return {"case": case_root.name, "root": str(case_root)}


def _run_openfoam_impl(ctx: ToolContext, case_name: str, tool: str,
                       extra_args: list[str], timeout_s: int) -> dict[str, Any]:
    if tool not in RUN_ALLOWLIST:
        raise ToolError(
            f"tool {tool!r} is not allowlisted. Allowed: {', '.join(RUN_ALLOWLIST)}. "
            "Arbitrary commands are refused by design."
        )
    case = _case_dir(ctx, case_name)
    argv = [tool, *extra_args]
    logs = _logs_dir(case)
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / f"log.{tool}"
    suffix = 2
    while log_path.exists():
        log_path = logs / f"log.{tool}-{suffix}"
        suffix += 1
    t0 = time.monotonic()
    result = runner.run_quiet(argv, timeout_s=float(timeout_s), cwd=str(case))
    duration = time.monotonic() - t0
    body = (result.stdout or "")
    if result.stderr:
        body += "\n--- stderr ---\n" + result.stderr
    try:
        log_path.write_text(body, encoding="utf-8", errors="replace")
    except OSError:
        log_path = None
    return {
        "case": case.name,
        "argv": argv,
        "returncode": result.returncode,
        "timed_out": bool(result.timed_out),
        "duration_s": round(duration, 2),
        "log_file": str(log_path) if log_path else None,
        "stdout_tail": _tail(result.stdout or ""),
        "stderr_tail": _tail(result.stderr or ""),
    }


def _tool_run_openfoam(ctx: ToolContext, args: dict[str, Any]) -> Any:
    case = _case_name(args)
    tool = _arg_str(args, "tool")
    extra = _arg_str_list(args, "args", [])
    if tool == "foamRun" and not extra:
        extra = ["-solver", "incompressibleFluid"]
    timeout_s = _arg_int(args, "timeout_s", 600, 10, 3600)
    return _run_openfoam_impl(ctx, case, tool, extra, timeout_s)


def _tool_write_case_file(ctx: ToolContext, args: dict[str, Any]) -> Any:
    case = _case_dir(ctx, _case_name(args))
    relpath = _arg_str(args, "relpath")
    content = args.get("content")
    if not isinstance(content, str):
        raise ToolError("argument 'content' must be a string")
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        raise ToolError(f"content exceeds the {MAX_WRITE_BYTES} byte cap")
    overwrite = _arg_bool(args, "overwrite", False)
    dest = _resolve_in_case(case, relpath)
    if dest.is_dir():
        raise ToolError(f"target is a directory: {relpath!r}")
    backup = None
    if dest.exists():
        if not overwrite:
            raise ToolError(
                f"{relpath!r} already exists — pass overwrite=true to replace it "
                "(a timestamped backup is kept automatically)"
            )
        backup = dest.with_name(dest.name + f".bak-{int(time.time())}")
        shutil.copy2(dest, backup)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return {
        "case": case.name,
        "relpath": dest.relative_to(case).as_posix(),
        "bytes": len(encoded),
        "backup": str(backup) if backup else None,
    }


def _tool_export_case_report(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from openfoam_gui.core.reports import generate_html_report

    case = _case_dir(ctx, _case_name(args))
    path = generate_html_report(case)
    return {"case": case.name, "report": str(path)}


# --------------------------------------------------------------------------
# registry
# --------------------------------------------------------------------------
_S = {"type": "string"}
_SCHEMA_OBJ = lambda props, required=None: {  # noqa: E731 — compact schema tables
    "type": "object",
    "properties": props,
    "required": list(required or []),
    "additionalProperties": False,
}

WORKFLOW_TOOLS: list[WorkflowTool] = [
    WorkflowTool(
        "workspace_info",
        "Show the OpenFOAM-GUI workspace: path, whether it exists, and every case in it "
        "(name, solver, absolute path). Start here to orient yourself.",
        _SCHEMA_OBJ({}),
        _tool_workspace_info,
    ),
    WorkflowTool(
        "host_info",
        "App version and host platform (kind, release, python, frozen or not).",
        _SCHEMA_OBJ({}),
        _tool_host_info,
    ),
    WorkflowTool(
        "detect_environment",
        "Probe for the OpenFOAM Foundation v14 installation (bashrc, version, tools). "
        "Slow (~5-30 s). Same probe the Environment page runs.",
        _SCHEMA_OBJ({
            "target": {**_S, "enum": ["linux", "wsl"], "description": "linux = native, wsl = WSL2 (Windows)"},
            "distro": {**_S, "description": "WSL distro name, e.g. 'Ubuntu-24.04' (WSL target only)"},
        }),
        _tool_detect_environment,
    ),
    WorkflowTool(
        "tool_check",
        "Check OpenFOAM + external tools (blockMesh, checkMesh, foamRun, paraview, python…). "
        "Slow (~25 s). Same probe the Tool Check page runs.",
        _SCHEMA_OBJ({
            "target": {**_S, "enum": ["linux", "wsl"]},
            "distro": _S,
        }),
        _tool_tool_check,
    ),
    WorkflowTool(
        "get_case_config",
        "Echo the wizard setup (mesh, fluid, turbulence, run controls) of a generated case.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_get_case_config,
    ),
    WorkflowTool(
        "list_case_files",
        "Inventory of a case (relative paths), capped at 500 entries, generated reports pruned.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_list_case_files,
    ),
    WorkflowTool(
        "read_case_file",
        "Read a text file inside the case (paths confined to the case; binary refused; "
        "cap 128 KB, default 32 KB).",
        _SCHEMA_OBJ({
            "case": _S,
            "relpath": {**_S, "description": "path relative to the case root, e.g. 'system/controlDict'"},
            "max_bytes": {"type": "integer", "minimum": 512, "maximum": MAX_FILE_READ_BYTES},
        }, ["case", "relpath"]),
        _tool_read_case_file,
    ),
    WorkflowTool(
        "validate_case",
        "Run the pre-flight validator on a case (structure, dictionaries, boundary conditions, "
        "dimensions). If a checkMesh log exists it is included in the verdict.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_validate_case,
    ),
    WorkflowTool(
        "check_mesh_quality",
        "Parse the newest <case>/logs/log.checkMesh and report cells, non-orthogonality, "
        "skewness and failing checks.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_check_mesh_quality,
    ),
    WorkflowTool(
        "analyze_case_log",
        "Parse the latest solver log: step count, final residuals per field, max Courant, "
        "continuity, force coefficients, whether it ended cleanly.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_analyze_case_log,
    ),
    WorkflowTool(
        "generate_case",
        "Generate a complete, runnable v14 case (lid-driven cavity or duct) and validate it. "
        "Refuses to overwrite an existing case unless overwrite=true.",
        _SCHEMA_OBJ({
            "name": {**_S, "description": "case folder name (single segment)"},
            "archetype": {**_S, "enum": ["cavity", "duct"]},
            "fluid_key": {**_S, "enum": ["air_20c", "water_20c", "custom"]},
            "simulation_type": {**_S, "enum": ["laminar", "RAS"]},
            "ras_model": {**_S, "enum": ["kOmegaSST", "kEpsilon"]},
            "notes": _S,
            "overwrite": {"type": "boolean"},
        }, ["name"]),
        _tool_generate_case,
        action=True,
    ),
    WorkflowTool(
        "import_case_zip",
        "Import an OpenFOAM case ZIP (e.g. downloaded from the bundled Case Generator) into the "
        "workspace. Path-safety enforced; never clobbers an existing folder.",
        _SCHEMA_OBJ({
            "zip_path": {**_S, "description": "absolute path of the .zip file (e.g. ~/Downloads/case.zip)"},
        }, ["zip_path"]),
        _tool_import_case_zip,
        action=True,
    ),
    WorkflowTool(
        "run_openfoam",
        "Run one OpenFOAM Foundation v14 binary on a case (allowlisted: blockMesh, checkMesh, "
        "snappyHexMesh, surfaceFeatures, decomposePar, reconstructPar, foamToVTK, foamRun, "
        "postProcess). Writes <case>/logs/log.<tool>; captured stdout/stderr returned as tails. "
        "For foamRun with no args, runs 'foamRun -solver incompressibleFluid'.",
        _SCHEMA_OBJ({
            "case": _S,
            "tool": {**_S, "enum": list(RUN_ALLOWLIST)},
            "args": {
                "type": "array",
                "items": _S,
                "description": "arguments, e.g. ['-solver','incompressibleFluid']",
            },
            "timeout_s": {"type": "integer", "minimum": 10, "maximum": 3600},
        }, ["case", "tool"]),
        _tool_run_openfoam,
        action=True,
    ),
    WorkflowTool(
        "write_case_file",
        "Create or replace a text file inside the case (confined; 256 KB cap; no overwrite without "
        "overwrite=true; replaced files are backed up with a timestamp). The way to customise "
        "dictionaries (0/U, system/fvSchemes, …) by AI.",
        _SCHEMA_OBJ({
            "case": _S,
            "relpath": {**_S, "description": "path relative to the case root, e.g. 'system/fvSchemes'"},
            "content": _S,
            "overwrite": {"type": "boolean"},
        }, ["case", "relpath", "content"]),
        _tool_write_case_file,
        action=True,
    ),
    WorkflowTool(
        "export_case_report",
        "Generate the self-contained HTML run report (residuals, Courant, forces) for a case "
        "under <case>/reports/.",
        _SCHEMA_OBJ({"case": _S}, ["case"]),
        _tool_export_case_report,
        action=True,
    ),
]

_TOOLS_BY_NAME = {tool.name: tool for tool in WORKFLOW_TOOLS}


def list_tools(*, include_actions: bool) -> list[WorkflowTool]:
    if include_actions:
        return list(WORKFLOW_TOOLS)
    return [tool for tool in WORKFLOW_TOOLS if not tool.action]


def tool_schemas(*, include_actions: bool) -> list[dict[str, Any]]:
    """MCP-shaped tool descriptors (name, description, inputSchema)."""
    return [
        {"name": tool.name, "description": tool.description, "inputSchema": tool.input_schema}
        for tool in list_tools(include_actions=include_actions)
    ]


def openai_tools(*, include_actions: bool) -> list[dict[str, Any]]:
    """OpenAI/Azure chat-completions ``tools`` payload."""
    return [
        {"type": "function", "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.input_schema,
        }}
        for tool in list_tools(include_actions=include_actions)
    ]


def anthropic_tools(*, include_actions: bool) -> list[dict[str, Any]]:
    """Anthropic Messages API ``tools`` payload."""
    return [
        {"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
        for tool in list_tools(include_actions=include_actions)
    ]


def call_tool(ctx: ToolContext, name: str, arguments: Any, *, allow_actions: bool) -> Any:
    tool = _TOOLS_BY_NAME.get(name)
    if tool is None:
        raise ToolError(
            f"unknown tool: {name!r}. Available: {', '.join(sorted(_TOOLS_BY_NAME))}"
        )
    if tool.action and not allow_actions:
        raise ToolError(
            f"tool {name!r} performs actions (writes files / runs commands) and is disabled. "
            "Enable action tools explicitly (MCP: drop --read-only; in the AI Lab: tick "
            "'Allow actions')."
        )
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ToolError(f"arguments for tool {name!r} must be a JSON object")
    result = tool.handler(ctx, arguments)
    return _jsonable(result)


def render_tool_result(result: Any) -> str:
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + "\n… [truncated]"
    return text
