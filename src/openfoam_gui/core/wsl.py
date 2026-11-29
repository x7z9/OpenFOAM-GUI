"""WSL2 integration helpers for running OpenFOAM from native Windows.

Windows has no native OpenFOAM Foundation build; the officially supported
route is WSL2 with Ubuntu (https://openfoam.org/download/windows/). These
helpers locate the WSL installation, enumerate distros, translate paths and
build safe ``wsl.exe`` argument vectors.

Security notes
--------------
* ``wsl.exe`` is always invoked with an argument vector — never through a
  shell — so no Windows-side command injection is possible.
* The Linux-side script passed to ``bash -lc`` is constructed by callers with
  every dynamic value processed by :func:`shlex.quote`.
* ``wsl -l -v`` output is UTF-16LE on most Windows hosts (with or without a
  BOM); decoding is handled explicitly.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

WSL_EXE = "wsl.exe"


@dataclass(frozen=True)
class WslDistro:
    name: str
    state: str  # 'Running' | 'Stopped' | raw value
    wsl_version: str  # '2' (expected) | '1' | other
    is_default: bool

    @property
    def is_wsl2(self) -> bool:
        return self.wsl_version.strip() == "2"


def parse_wsl_list_v(raw: bytes | str) -> list[WslDistro]:
    """Parse ``wsl -l -v`` output (UTF-16LE or UTF-8) into distro records."""
    if isinstance(raw, bytes):
        # UTF-16 is the documented default for wsl.exe console output.
        if raw.startswith(b"\xff\xfe") or raw.count(b"\x00") > max(1, len(raw) // 4):
            text = raw.decode("utf-16-le", errors="replace").lstrip("﻿")
        else:
            text = raw.decode("utf-8", errors="replace")
    else:
        text = raw
    text = text.replace("\x00", "")
    distros: list[WslDistro] = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.upper().startswith("NAME"):
            continue  # header row
        is_default = stripped.startswith("*")
        stripped = stripped.lstrip("*").strip()
        # Columns: NAME  STATE  VERSION
        match = re.match(r"^(?P<name>.+?)\s{2,}(?P<state>\S+)\s{2,}(?P<version>\S+)\s*$", stripped)
        if not match:
            parts = stripped.split()
            if len(parts) >= 3:
                name, state, version = parts[0], parts[-2], parts[-1]
            else:
                continue
        else:
            name, state, version = match.group("name"), match.group("state"), match.group("version")
        distros.append(WslDistro(name=name.strip(), state=state.strip(),
                                 wsl_version=version.strip(), is_default=is_default))
    return distros


def list_distros(timeout: float = 15.0) -> tuple[list[WslDistro], str | None]:
    """Enumerate WSL distros. Returns (distros, error_message)."""
    try:
        proc = subprocess.run(
            [WSL_EXE, "-l", "-v"],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return [], "wsl.exe not found — WSL is not installed or not on PATH."
    except subprocess.TimeoutExpired:
        return [], f"wsl.exe -l -v timed out after {timeout:.0f}s."
    raw = proc.stdout or b""
    distros = parse_wsl_list_v(raw)
    if proc.returncode != 0 and not distros:
        err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        hint = err or "WSL returned a non-zero exit code."
        # Typical fresh machine: "Windows Subsystem for Linux has no installed distributions"
        return [], hint
    return distros, None


def windows_path_to_wsl(path: str) -> str:
    """Translate a Windows path to its WSL mount path.

    Handles ``C:\\dir\\case`` → ``/mnt/c/dir/case`` and ``C:/dir`` styles.
    UNC paths (``\\\\server\\share``) are rejected — WSL cannot mount them
    transparently and silently corrupting the working directory is worse than
    an explicit error.
    """
    if path.startswith("\\\\") or path.startswith("//"):
        raise ValueError(
            f"UNC path {path!r} cannot be mapped into WSL; use a local drive path instead."
        )
    match = re.match(r"^(?P<drive>[A-Za-z]):[\\/](?P<rest>.*)$", path.replace("\\", "/"))
    if not match:
        # Already POSIX-style (e.g. user typed /mnt/c/...); pass through.
        if path.startswith("/"):
            return path
        raise ValueError(f"Cannot translate Windows path {path!r} to WSL.")
    drive = match.group("drive").lower()
    rest = match.group("rest").replace("\\", "/")
    return f"/mnt/{drive}/{rest.rstrip('/')}" if rest else f"/mnt/{drive}"


def wsl_argv(distro: str | None, bash_script: str, bashrc_via_login: bool = True) -> list[str]:
    """Build ``wsl.exe [-d distro] -- bash -lc <script>`` as an argv vector."""
    argv = [WSL_EXE]
    if distro:
        argv += ["-d", distro]
    argv += ["--", "bash", "-lc", bash_script]
    return argv


def build_bash_lc_script(body: str) -> str:
    """Wrap a shell snippet so it reads naturally in a bash -lc invocation."""
    return body.strip()
