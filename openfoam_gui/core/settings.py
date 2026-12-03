"""Persistent user settings (JSON, platform-appropriate config directory)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "openfoam-gui"


def config_dir() -> Path:
    if sys.platform.startswith(("win", "cygwin", "msys")):
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "OpenFOAM GUI"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "openfoam-gui"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_NAME


def default_workspace() -> Path:
    return Path.home() / "OpenFOAM" / "cases"


@dataclass
class Settings:
    workspace: str = field(default_factory=lambda: str(default_workspace()))
    default_cores: int = 2
    job_timeout_s: int = 6 * 3600  # 6 h hard cap for solver runs
    mesh_timeout_s: int = 3600
    auto_check_mesh: bool = True
    write_log_files: bool = True
    recent_cases: list[str] = field(default_factory=list)
    max_recent: int = 8
    check_updates: bool = False  # never phone home silently
    # Automatically install OpenFOAM Foundation v14 (official openfoam.org
    # packages) the first time the app finds it missing. Never disables the
    # manual flow; can be turned off in Settings.
    auto_provision_openfoam: bool = True
    # Active OpenFOAM distribution & execution backend (switchable per project):
    #   openfoam_flavor: 'org' (OpenFOAM.org Foundation v14) | 'com' (OpenFOAM.com ESI Ltd v2412)
    #   backend: 'auto' | 'wsl' | 'docker' | 'linux'
    openfoam_flavor: str = "org"
    backend: str = "auto"
    docker_image: str = ""
    wsl_distro: str = ""

    def normalized(self) -> Settings:
        self.default_cores = max(1, min(int(self.default_cores or 1), 256))
        self.job_timeout_s = max(30, int(self.job_timeout_s or 30))
        self.mesh_timeout_s = max(30, int(self.mesh_timeout_s or 30))
        self.max_recent = max(1, int(self.max_recent or 8))
        self.recent_cases = list(dict.fromkeys(self.recent_cases))[: self.max_recent]
        return self


class SettingsStore:
    def __init__(self, path: Path | None = None):
        self.path = path or (config_dir() / "settings.json")

    def load(self) -> Settings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                known = set(Settings.__dataclass_fields__)  # type: ignore[attr-defined]
                data = {k: v for k, v in raw.items() if k in known}
                return Settings(**data).normalized()
        except FileNotFoundError:
            pass
        except (json.JSONDecodeError, TypeError, ValueError):
            # Corrupt settings must never break startup — back up and reset.
            try:
                backup = self.path.with_suffix(".corrupt.json")
                backup.write_bytes(self.path.read_bytes())
            except OSError:
                pass
        return Settings().normalized()

    def save(self, settings: Settings) -> None:
        settings = settings.normalized()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


def add_recent_case(settings: Settings, case_dir: str) -> Settings:
    recent = [case_dir] + [p for p in settings.recent_cases if p != case_dir]
    settings.recent_cases = recent[: settings.max_recent]
    return settings
