"""Docker backend support for OpenFOAM.org (Foundation) and OpenFOAM.com (ESI/OpenCFD).

Provides a first-class alternative to WSL2 on Windows 11 (and on Linux) when
WSL2 is unavailable or broken, or when the user wants isolated containers for
different OpenFOAM distributions.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

DOCKER_IMAGE_ORG_14 = "openfoam/openfoam14-paraview512:latest"
DOCKER_IMAGE_COM_2412 = "opencfd/openfoam-default:2412"

DOCKER_BASHRC_ORG_14 = "/opt/openfoam14/etc/bashrc"
DOCKER_BASHRC_COM_2412 = "/usr/lib/openfoam/openfoam2412/etc/bashrc"


@dataclass(frozen=True)
class DockerStatus:
    """Measured state of Docker on this host."""

    cli_installed: bool
    daemon_running: bool
    server_version: str | None = None
    images: tuple[str, ...] = ()
    error: str | None = None

    @property
    def ready(self) -> bool:
        return self.cli_installed and self.daemon_running

    def has_image(self, image: str) -> bool:
        if image in self.images:
            return True
        base = image.split(":", 1)[0]
        return any(img == base or img.startswith(f"{base}:") for img in self.images)


def detect_docker(timeout: float = 8.0) -> DockerStatus:
    """Measure whether Docker CLI is installed, daemon is running, and which images exist."""
    exe = shutil.which("docker")
    if not exe:
        return DockerStatus(
            cli_installed=False,
            daemon_running=False,
            error="Docker CLI (docker) was not found on PATH. Install Docker Desktop.",
        )
    try:
        info = subprocess.run(
            [exe, "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return DockerStatus(
            cli_installed=True,
            daemon_running=False,
            error=f"Docker daemon check failed: {exc}",
        )
    if info.returncode != 0:
        err = (info.stderr or info.stdout or "Docker daemon is not running").strip()
        return DockerStatus(
            cli_installed=True,
            daemon_running=False,
            error=err.splitlines()[0] if err else "Docker daemon is not running.",
        )
    server_version = info.stdout.strip() or None
    images: list[str] = []
    try:
        imgs = subprocess.run(
            [exe, "images", "--format", "{{.Repository}}:{{.Tag}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if imgs.returncode == 0:
            images = [
                line.strip()
                for line in imgs.stdout.splitlines()
                if line.strip() and "<none>" not in line
            ]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return DockerStatus(
        cli_installed=True,
        daemon_running=True,
        server_version=server_version,
        images=tuple(images),
    )


def docker_run_argv(
    image: str,
    bash_command: str,
    *,
    workdir: Path | str | None = None,
) -> list[str]:
    """Build ``docker run --rm`` argv to execute *bash_command* inside *image*."""
    exe = shutil.which("docker") or "docker"
    argv = [exe, "run", "--rm"]
    if workdir is not None:
        host_dir = str(Path(workdir).resolve())
        argv.extend(["-v", f"{host_dir}:/case", "-w", "/case"])
    argv.extend([image, "bash", "-lc", bash_command])
    return argv


def docker_pull_argv(image: str) -> list[str]:
    """Build ``docker pull`` argv for *image*."""
    exe = shutil.which("docker") or "docker"
    return [exe, "pull", image]


__all__ = [
    "DOCKER_BASHRC_COM_2412",
    "DOCKER_BASHRC_ORG_14",
    "DOCKER_IMAGE_COM_2412",
    "DOCKER_IMAGE_ORG_14",
    "DockerStatus",
    "detect_docker",
    "docker_pull_argv",
    "docker_run_argv",
]
