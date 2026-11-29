"""Host platform introspection.

OpenFOAM Foundation v14 ships Linux (Ubuntu) packages only. This module
classifies where we are running so the rest of the code can pick the right
execution strategy:

* ``linux``   — native Linux: run ``bash`` directly.
* ``windows`` — native Windows: drive OpenFOAM inside WSL2 via ``wsl.exe``.
* ``macos``   — unsupported (Foundation supports macOS via Multipass only;
  not implemented — surfaced as a clear, honest limitation in the UI).
* ``wsl``     — running *inside* WSL: treat as Linux (that *is* the supported
  OpenFOAM host on Windows).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class HostPlatform:
    kind: str  # 'linux' | 'wsl' | 'windows' | 'macos' | 'other'
    release: str
    detail: str

    @property
    def is_posix(self) -> bool:
        return self.kind in ("linux", "wsl")

    @property
    def is_windows(self) -> bool:
        return self.kind == "windows"


def _read_wsl_marker() -> bool:
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        with open("/proc/version", encoding="utf-8", errors="ignore") as handle:
            return "microsoft" in handle.read().lower()
    except OSError:
        return False


def host_platform() -> HostPlatform:
    release = sys_platform_release()
    if sys.platform.startswith("linux"):
        if _read_wsl_marker():
            distro = os.environ.get("WSL_DISTRO_NAME", "Ubuntu")
            return HostPlatform("wsl", release, f"WSL distro {distro}")
        return HostPlatform("linux", release, "Native Linux")
    if sys.platform.startswith(("win", "cygwin", "msys")):
        return HostPlatform("windows", release, "Windows (OpenFOAM runs inside WSL2)")
    if sys.platform == "darwin":
        return HostPlatform("macos", release, "macOS (not supported by Foundation v14 packages)")
    return HostPlatform("other", release, sys.platform)


def sys_platform_release() -> str:
    import platform

    try:
        return platform.release()
    except Exception:
        return "unknown"
