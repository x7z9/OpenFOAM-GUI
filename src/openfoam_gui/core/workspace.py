"""Workspace and case-directory safety helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class WorkspaceError(ValueError):
    pass


def sanitize_case_name(name: str) -> str:
    """Validate a case (directory) name; reject traversal and odd characters."""
    name = (name or "").strip()
    if not _NAME_RE.match(name):
        raise WorkspaceError(
            f"Invalid case name {name!r}: use 1–128 chars from [A-Za-z0-9._-], "
            "starting with a letter or digit."
        )
    if name in (".", "..") or ".." in name.split(".")[:1]:
        raise WorkspaceError(f"Invalid case name {name!r}.")
    if name.startswith((".", "-")):
        raise WorkspaceError(f"Invalid case name {name!r}: must not start with '.' or '-'.")
    return name


def ensure_workspace(root: str | Path) -> Path:
    path = Path(root).expanduser()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise WorkspaceError(f"Cannot create workspace {path}: {exc}") from exc
    return path


def resolve_case_dir(workspace: str | Path, case_name: str) -> Path:
    """Resolve a case directory *inside* the workspace (never outside it)."""
    name = sanitize_case_name(case_name)
    root = ensure_workspace(workspace).resolve()
    candidate = (root / name).resolve()
    if root != candidate and root not in candidate.parents:
        raise WorkspaceError("Case directory escapes the workspace.")
    return candidate


@dataclass
class CaseEntry:
    path: Path
    has_control_dict: bool
    solver: str | None


def list_cases(workspace: str | Path) -> list[Path]:
    root = ensure_workspace(workspace)
    cases: list[Path] = []
    try:
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / "system" / "controlDict").is_file():
                cases.append(child)
    except OSError:
        pass
    return cases


def case_solver(case_dir: Path) -> str | None:
    """Extract the ``solver`` entry from controlDict, or None."""
    control = case_dir / "system" / "controlDict"
    try:
        text = control.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^\s*solver\s+([A-Za-z0-9_]+)\s*;", text, re.MULTILINE)
    return match.group(1) if match else None
