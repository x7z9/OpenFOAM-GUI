"""One-shot, automatic provisioning of OpenFOAM Foundation v14.

This module exists so that *after installing this application and opening it*,
OpenFOAM Foundation v14 is made available automatically — no manual install
step. Ground rules:

* Only the OpenFOAM Foundation ``openfoam14`` package from the official
  repository (https://dl.openfoam.org/ubuntu) is ever installed. No other
  repository, version or vendor is substituted, and nothing is downloaded
  from anywhere else.
* Elevation is never faked: Linux uses ``pkexec`` (graphical password prompt)
  when available, else ``sudo -n`` when passwordless sudo works, else the
  caller is asked to run the printed commands in a terminal. Windows drives
  WSL2 via ``wsl.exe -d <distro> -u root`` which needs no password at all.
* Failures are reported verbatim; nothing claims success before detection
  (WM_PROJECT_VERSION == 14) confirms it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from openfoam_gui.core.openfoam import TargetEnvironment, official_install_steps

ENV_DISABLE_AUTO_PROVISION = "OPENFOAM_GUI_DISABLE_AUTO_PROVISION"


@dataclass(frozen=True)
class ProvisionPlan:
    """How (and whether) automatic provisioning can run on this machine."""

    supported: bool
    reason: str  # human-readable explanation, shown in the UI
    argv: list[str] | None = None
    elevation: str = "none"  # 'pkexec' | 'sudo-n' | 'wsl-root' | 'none'


def auto_provision_disabled() -> bool:
    return os.environ.get(ENV_DISABLE_AUTO_PROVISION, "").strip().lower() in {"1", "true", "yes", "on"}


def provision_script() -> str:
    """The official Foundation install sequence as one POSIX-ish bash script.

    Mirrors ``official_install_steps()`` exactly (same URLs, same package,
    nothing added) so the automatic path installs precisely what the manual
    steps would.
    """
    key_url = "https://dl.openfoam.org/gpg.key"
    repo = "http://dl.openfoam.org/ubuntu main dev"
    return f"""set -e
export DEBIAN_FRONTEND=noninteractive
echo '==> Downloading the OpenFOAM Foundation signing key'
wget -O - {key_url} > /etc/apt/trusted.gpg.d/openfoam.asc
echo '==> Removing stale Foundation repository entries'
rm -f /etc/apt/sources.list.d/*dl_openfoam_org*list || true
echo '==> Adding the OpenFOAM Foundation Ubuntu repository'
if command -v add-apt-repository >/dev/null 2>&1; then
  add-apt-repository -y "{repo}"
else
  echo "deb [arch=amd64] {repo}" > /etc/apt/sources.list.d/openfoam-14-gui.list
fi
# Ubuntu 26.04+: the Foundation repo is amd64-only; make sure apt does not
# look for amd64v3 variants there. Harmless on older releases.
SRCGLOB=/etc/apt/sources.list.d
for f in $SRCGLOB/*dl_openfoam_org*list $SRCGLOB/*dl_openfoam_org*.sources; do
  [ -f "$f" ] || continue
  sed -i -E 's/^deb[[:space:]]+http/deb [arch=amd64] http/' "$f" || true
done
echo '==> apt-get update'
apt-get update
echo '==> Installing package openfoam14'
apt-get install -y openfoam14
echo '==> OpenFOAM Foundation v14 installation finished'
"""


def _linux_plan() -> ProvisionPlan:
    bash = shutil.which("bash") or "/bin/bash"
    script = provision_script()
    pkexec = shutil.which("pkexec")
    if pkexec:
        return ProvisionPlan(
            supported=True,
            reason="pkexec available — a system password dialog will be shown.",
            argv=[pkexec, bash, "-c", script],
            elevation="pkexec",
        )
    if _sudo_noninteractive():
        return ProvisionPlan(
            supported=True,
            reason="passwordless sudo available (sudo -n).",
            argv=["sudo", "-n", bash, "-c", script],
            elevation="sudo-n",
        )
    return ProvisionPlan(
        supported=False,
        reason="No non-interactive elevation route: pkexec is not installed and "
        "sudo requires a password. Run the commands shown in the Install card "
        "inside a terminal, then click 'Detect OpenFOAM 14'.",
        elevation="none",
    )


def _sudo_noninteractive() -> bool:
    sudo = shutil.which("sudo")
    if not sudo:
        return False
    try:
        proc = subprocess.run(
            [sudo, "-n", "true"],
            capture_output=True,
            timeout=8.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _wsl_plan(distro: str | None) -> ProvisionPlan:
    if not shutil.which("wsl.exe"):
        return ProvisionPlan(
            supported=False,
            reason="wsl.exe was not found on PATH — WSL2 is required on Windows.",
            elevation="none",
        )
    if not distro:
        return ProvisionPlan(
            supported=False,
            reason="No WSL2 distribution selected. Install Ubuntu with "
            "'wsl --install -d Ubuntu-24.04' (elevated prompt, one reboot), then "
            "open this app again — OpenFOAM 14 will install automatically.",
            elevation="none",
        )
    argv = ["wsl.exe", "-d", distro, "-u", "root", "--", "bash", "-c", provision_script()]
    return ProvisionPlan(
        supported=True,
        reason=f"WSL2 distro '{distro}' can be provisioned directly as root "
        "(wsl.exe -u root); no password required.",
        argv=argv,
        elevation="wsl-root",
    )


def provision_plan(target: TargetEnvironment) -> ProvisionPlan:
    """Decide whether automatic provisioning can run, and how."""
    if auto_provision_disabled():
        return ProvisionPlan(
            supported=False,
            reason=f"Automatic provisioning is disabled via {ENV_DISABLE_AUTO_PROVISION}.",
            elevation="none",
        )
    if target.kind == "wsl":
        return _wsl_plan(target.distro)
    return _linux_plan()


def expected_commands_text() -> str:
    """The exact official commands, for display/paste fallbacks."""
    lines: list[str] = []
    for i, step in enumerate(official_install_steps(), 1):
        prefix = "sudo " if step.privileged and not step.command.startswith("sudo") else ""
        lines.append(f"{i}. {step.title}\n   {prefix}{step.command}")
    return "\n".join(lines)


__all__ = [
    "ENV_DISABLE_AUTO_PROVISION",
    "ProvisionPlan",
    "auto_provision_disabled",
    "expected_commands_text",
    "provision_plan",
    "provision_script",
]
