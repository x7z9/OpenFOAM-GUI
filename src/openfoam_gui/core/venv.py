"""Isolated Python environment for analysis/ML packages.

Creates ``<workspace>/.venv`` so package installs NEVER touch the system (or
the app's) Python). Used by Tool Check (package installs) and the Predict
(machine learning) page. Everything runs as the current user — no elevation.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PKG_SPECS = [  # (pip name, why, optional)
    ("numpy", "Arrays — everything numeric", False),
    ("matplotlib", "Residual / field / force plots", False),
    ("pandas", "CSV datasets for ML", False),
    ("scikit-learn", "Better ML models (residual prediction)", False),
    ("scipy", "Faster nearest-cell sampling", False),
    ("pyvista", "3-D rendering in Python", False),
]


@dataclass
class VenvInfo:
    path: Path
    exists: bool
    interpreter: Path | None
    pip_ok: bool
    detail: str


@dataclass
class PackageStatus:
    name: str
    installed: bool
    version: str | None
    optional: bool


def venv_path(workspace: Path) -> Path:
    return Path(workspace) / ".venv"


def interpreter_path(venv: Path) -> Path:
    if sys.platform.startswith(("win", "cygwin", "msys")):
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _probe_python(cmd: list[str]) -> bool:
    try:
        proc = subprocess.run(
            cmd + ["-c", "import sys; print(sys.version_info[0])"],
            capture_output=True, timeout=15.0, check=False, text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0 and proc.stdout.strip().startswith(("3",))


def find_host_python() -> list[str] | None:
    """Return argv prefix for a usable host Python 3 (>= 3.9), or None."""
    candidates: list[list[str]] = []
    if shutil.which("python3"):
        candidates.append(["python3"])
    if shutil.which("python"):
        candidates.append(["python"])
    if sys.platform.startswith(("win", "cygwin", "msys")) and shutil.which("py"):
        candidates.append(["py", "-3"])
    for cand in candidates:
        if _probe_python(cand):
            return cand
    return None


def venv_info(workspace: Path) -> VenvInfo:
    venv = venv_path(workspace)
    py = interpreter_path(venv)
    if not py.exists():
        return VenvInfo(venv, False, None, False, "not created yet")
    pip_ok = _run_quiet([str(py), "-m", "pip", "--version"], timeout_s=25.0).returncode == 0
    detail = f"interpreter: {py}" if pip_ok else "venv exists but pip is not usable"
    return VenvInfo(venv, True, py, pip_ok, detail)


def _run_quiet(argv: list[str], timeout_s: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, timeout=timeout_s, check=False, text=True)


def create_venv(workspace: Path, log=print) -> VenvInfo:
    host = find_host_python()
    if host is None:
        raise RuntimeError(
            "Python 3 was not found on this machine (tried python3, python, py -3). "
            "Install Python 3.10+ from https://www.python.org/downloads/ and re-open this page."
        )
    venv = venv_path(workspace)
    if interpreter_path(venv).exists():
        log(f"venv already exists: {venv}")
        info = venv_info(workspace)
        if info.pip_ok:
            return info
        raise RuntimeError(f"venv exists at {venv} but pip is unusable; delete it and try again.")
    workspace.mkdir(parents=True, exist_ok=True)
    log(f"Creating isolated venv: {venv}")
    proc = _run_quiet(host + ["-m", "venv", str(venv)], timeout_s=180.0)
    if proc.returncode != 0:
        raise RuntimeError(f"venv creation failed:\n{proc.stdout}\n{proc.stderr}")
    log("venv created.")
    info = venv_info(workspace)
    if not info.pip_ok:
        # ensure pip (some minimal pythons need this)
        log("pip not found in venv — bootstrapping with ensurepip …")
        _run_quiet([str(info.interpreter), "-m", "ensurepip", "--upgrade"], timeout_s=180.0)
        info = venv_info(workspace)
        if not info.pip_ok:
            raise RuntimeError("pip could not be bootstrapped inside the venv.")
    log(info.detail)
    return info


def pip_install(workspace: Path, packages: list[str], log=print, timeout_s: float = 900.0) -> int:
    info = create_venv(workspace, log=log)
    py = str(info.interpreter)
    log(f"Installing: {', '.join(packages)}")
    proc = subprocess.run(
        [py, "-m", "pip", "install", "--disable-pip-version-check", *packages],
        capture_output=True, timeout=timeout_s, check=False, text=True,
    )
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        if line.strip():
            log(line)
    if proc.returncode != 0:
        raise RuntimeError(f"pip install failed (exit {proc.returncode}). See the log above.")
    log("Packages installed.")
    return proc.returncode


def installed_packages(workspace: Path) -> dict[str, str]:
    info = venv_info(workspace)
    if not info.pip_ok:
        return {}
    proc = _run_quiet([str(info.interpreter), "-m", "pip", "list", "--format=json"], timeout_s=60.0)
    if proc.returncode != 0:
        return {}
    try:
        data = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return {}
    return {row.get("name", "").lower(): row.get("version", "") for row in data}


def package_statuses(workspace: Path) -> list[PackageStatus]:
    installed = installed_packages(workspace)
    statuses: list[PackageStatus] = []
    for name, _why, optional in PKG_SPECS:
        key = name.lower()
        alt = {"scikit-learn": "sklearn"}.get(key, key)
        version = installed.get(key) or installed.get(alt)
        statuses.append(PackageStatus(name, version is not None, version, optional))
    return statuses


def venv_python_usable(workspace: Path) -> bool:
    return venv_info(workspace).pip_ok


def missing_packages(workspace: Path) -> list[str]:
    return [s.name for s in package_statuses(workspace) if not s.installed]


_version_re = re.compile(r"^\d+(\.\d+)*")
