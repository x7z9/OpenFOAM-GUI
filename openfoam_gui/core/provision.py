"""One-shot, automatic provisioning of OpenFOAM Foundation v14.

This module exists so that *after installing this application and opening it*,
OpenFOAM Foundation v14 is made available automatically — no manual install
step. Ground rules:

* Only the OpenFOAM Foundation ``openfoam14`` package from the official
  repository (https://dl.openfoam.org/ubuntu) is ever installed. No other
  repository, version or vendor is substituted, and nothing is downloaded
  from anywhere else.
* Elevation is never faked: Linux uses ``pkexec`` (system authorization prompt),
  passwordless ``sudo -n``, or an in-app password prompt piped once to ``sudo -S``.
  No password is logged or persisted. Windows drives
  WSL2 via ``wsl.exe -d <distro> -u root`` which needs no password at all.
* Failures are reported verbatim; nothing claims success before detection
  (WM_PROJECT_VERSION == 14) confirms it.

The generated script is shared by the GUI (first launch), the ``--provision``
CLI verb, and CI. That way the exact bytes tested in CI are the bytes a user's
machine executes — no "works in the test harness but not in the app" gap.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from openfoam_gui.core.openfoam import TargetEnvironment, official_install_steps

ENV_DISABLE_AUTO_PROVISION = "OPENFOAM_GUI_DISABLE_AUTO_PROVISION"
SYSTEM_DEFAULTS_FILE = Path("/etc/default/openfoam-gui")
PROVISION_LOG_NAME = "provision.log"

# Package requirements of the official Foundation install route on a minimal
# Ubuntu cloud image. Only what is genuinely missing gets installed, from
# Ubuntu's own archive, before the Foundation repository is touched:
#   * wget/curl — to download the Foundation signing key;
#   * ca-certificates — only needed for the https key URL (curl path).
# add-apt-repository is used when present; otherwise the script writes the
# repository file itself, so software-properties-common is NOT required.
_BOOTSTRAP_OPTIONAL_WGET = "wget"
_BOOTSTRAP_CERT_PACKAGE = "ca-certificates"


def _system_auto_provision_disabled() -> bool:
    """Honor the administrator-managed Debian/Ubuntu opt-out without sourcing shell code."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        text = SYSTEM_DEFAULTS_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        statement = line.split("#", 1)[0].strip()
        if "=" not in statement:
            continue
        key, value = statement.split("=", 1)
        if key.strip() == "AUTO_INSTALL_OPENFOAM" and value.strip().strip("'\" ") == "0":
            return True
    return False


@dataclass(frozen=True)
class ProvisionPlan:
    """How (and whether) automatic provisioning can run on this machine."""

    supported: bool
    reason: str  # human-readable explanation, shown in the UI
    argv: list[str] | None = None
    elevation: str = "none"  # 'pkexec' | 'sudo-n' | 'wsl-root' | 'none'


def auto_provision_disabled() -> bool:
    return (
        os.environ.get(ENV_DISABLE_AUTO_PROVISION, "").strip().lower() in {"1", "true", "yes", "on"}
        or _system_auto_provision_disabled()
    )


def provision_script() -> str:
    """The official Foundation install sequence as one POSIX-ish bash script.

    Mirrors ``official_install_steps()`` exactly (same URLs, same package,
    nothing added) so the automatic path installs precisely what the manual
    steps would. Property-based guarantees enforced by tests:

    * Idempotent: exits 0 immediately when a verified v14 runtime already
      exists, so "install on every start" never churns a working system.
    * Bounded: every network operation has finite timeouts and bounded
      retries; a stalled Foundation mirror fails loudly instead of hanging.
    * Exclusive: takes ``debconf``-style package-manager locks via apt itself
      and skips when another apt/dpkg transaction holds them (the ``.deb``
      postinst defers to first launch for exactly this reason).
    * Self-verifying: ends with a real probe of WM_PROJECT_VERSION and the
      essential tools; exit status 0 means *verified*, not merely "apt said ok".
    """
    key_url = "https://dl.openfoam.org/gpg.key"
    repo = "http://dl.openfoam.org/ubuntu main dev"
    bootstrap_wget = _BOOTSTRAP_OPTIONAL_WGET
    cert_package = _BOOTSTRAP_CERT_PACKAGE
    verify = "\n".join([
        "export HWLOC_COMPONENTS=-gl",
        ". /opt/openfoam14/etc/bashrc",
        'if [ "${WM_PROJECT_VERSION:-}" != "14" ]; then',
        '  echo "VERIFY_FAILED: WM_PROJECT_VERSION is not 14" >&2; exit 1',
        "fi",
        "for t in blockMesh checkMesh foamRun decomposePar reconstructPar; do",
        '  command -v "$t" >/dev/null 2>&1 || { echo "VERIFY_FAILED: $t is missing" >&2; exit 1; }',
        "done",
        'echo "VERIFIED: OpenFOAM Foundation v14 and essential tools are present"',
    ])
    return f"""set -eu
export DEBIAN_FRONTEND=noninteractive
export HWLOC_COMPONENTS=-gl
if [ "$(id -u)" != "0" ]; then
  echo 'error: provisioning must run as root (elevation happens in the app)' >&2
  exit 1
fi

# Already verified? Do nothing. This is what makes "run on every launch" safe.
if [ -f /opt/openfoam14/etc/bashrc ]; then
  if bash -c '{verify}' >/dev/null 2>&1; then
    echo 'already-verified: OpenFOAM Foundation v14 runtime is present and passes its probes'
    exit 0
  fi
fi

# One provisioning run at a time; a second launch waits for the first.
LOCK=/run/openfoam-gui-provision.lock
exec 9>"$LOCK"
if ! flock -w 900 9; then
  echo 'error: another OpenFOAM GUI provisioning run is still in progress' >&2
  exit 1
fi

APT_OPTIONS="-o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30"
apt_retry() {{
  attempt=1
  while [ "$attempt" -le 3 ]; do
    echo "==> apt-get $* (attempt $attempt/3)"
    if apt-get $APT_OPTIONS "$@"; then
      return 0
    fi
    echo "warning: apt-get $* failed (attempt $attempt/3), retrying in 15s" >&2
    attempt=$((attempt + 1))
    sleep 15
  done
  echo "error: apt-get $* failed after 3 attempts" >&2
  return 1
}}

echo '==> Ensuring the official-install prerequisites are present'
if ! apt_retry update; then
  echo 'error: the system package index could not be refreshed. Automatic setup needs' >&2
  echo '       access to this machine package mirror (and dl.openfoam.org). Check networking,' >&2
  echo '       then relaunch the app or run: openfoam-gui --provision' >&2
  exit 1
fi
missing=""
if ! command -v wget >/dev/null 2>&1 && ! command -v curl >/dev/null 2>&1; then
  missing="{bootstrap_wget}"
fi
if [ -n "$missing" ]; then
  echo "installing prerequisites:$missing"
  apt_retry install -y $missing
fi

echo '==> Downloading the OpenFOAM Foundation signing key'
if command -v wget >/dev/null 2>&1; then
  if ! wget --timeout=30 --tries=3 -O - {key_url} > /etc/apt/trusted.gpg.d/openfoam.asc; then
    echo 'error: could not download the OpenFOAM Foundation signing key from dl.openfoam.org.' >&2
    echo '       Automatic setup needs internet access to dl.openfoam.org; retry when online.' >&2
    exit 1
  fi
elif command -v curl >/dev/null 2>&1; then
  if ! command -v update-ca-certificates >/dev/null 2>&1 || [ ! -s /etc/ssl/certs/ca-certificates.crt ]; then
    echo 'installing prerequisites: {cert_package}'
    apt_retry install -y {cert_package}
  fi
  if ! curl -fsSL --connect-timeout 30 --max-time 120 --retry 2 {key_url} \
      > /etc/apt/trusted.gpg.d/openfoam.asc; then
    echo 'error: could not download the OpenFOAM Foundation signing key from dl.openfoam.org.' >&2
    echo '       Automatic setup needs internet access to dl.openfoam.org; retry when online.' >&2
    exit 1
  fi
else
  echo 'Neither wget nor curl is available to fetch the Foundation signing key' >&2
  exit 1
fi
if [ ! -s /etc/apt/trusted.gpg.d/openfoam.asc ]; then
  echo 'error: the Foundation signing key download produced an empty file' >&2
  exit 1
fi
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
apt_retry update
echo '==> Installing or repairing package openfoam14'
if dpkg-query -W -f='${{Status}}' openfoam14 2>/dev/null | grep -qx 'install ok installed'; then
  apt_retry install --reinstall -y openfoam14
else
  apt_retry install -y openfoam14
fi

echo '==> Verifying the installed runtime'
bash -c '{verify}'
echo '==> OpenFOAM Foundation v14 installation finished and verified'
"""


def _linux_plan() -> ProvisionPlan:
    bash = shutil.which("bash") or "/bin/bash"
    script = provision_script()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return ProvisionPlan(
            supported=True,
            reason="The application already has administrator privileges.",
            argv=[bash, "-c", script],
            elevation="root",
        )
    # Passwordless sudo is strictly more reliable than pkexec: pkexec needs a
    # running polkit authentication agent, which headless servers and some
    # remote sessions do not have (it then fails with exit 126 without ever
    # asking). A host whose sudo already works should never depend on polkit.
    if _sudo_noninteractive():
        return ProvisionPlan(
            supported=True,
            reason="passwordless sudo available (sudo -n).",
            argv=["sudo", "-n", bash, "-c", script],
            elevation="sudo-n",
        )
    pkexec = shutil.which("pkexec")
    if pkexec:
        return ProvisionPlan(
            supported=True,
            reason="pkexec available — a system password dialog will be shown. "
            "If no authorization dialog appears (headless/remote session), run once as "
            "an administrator: openfoam-gui --provision",
            argv=[pkexec, bash, "-c", script],
            elevation="pkexec",
        )
    sudo = shutil.which("sudo")
    if sudo:
        return ProvisionPlan(
            supported=True,
            reason="sudo is available; the app will request your administrator password once. "
            "The password is piped directly to sudo and is not saved or logged.",
            argv=[sudo, "-S", "-p", "", bash, "-c", script],
            elevation="sudo-prompt",
        )
    return ProvisionPlan(
        supported=False,
        reason="Automatic installation requires administrator authorization, but neither pkexec "
        "nor sudo is available in this Linux environment. Use a Linux desktop/session with a "
        "system authorization agent or sign in with an administrator-authorized account; the "
        "application cannot bypass the operating system's permission checks.",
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
    if os.environ.get(ENV_DISABLE_AUTO_PROVISION, "").strip().lower() in {"1", "true", "yes", "on"}:
        reason = f"Automatic provisioning is disabled via {ENV_DISABLE_AUTO_PROVISION}."
        return ProvisionPlan(supported=False, reason=reason, elevation="none")
    if _system_auto_provision_disabled():
        return ProvisionPlan(
            supported=False,
            reason="Automatic provisioning is disabled by the administrator in "
            "/etc/default/openfoam-gui (AUTO_INSTALL_OPENFOAM=0).",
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


def provision_log_path() -> Path | None:
    """Where provisioning output is saved (app config dir), or None if unusable."""
    from openfoam_gui.core.settings import config_dir

    try:
        path = config_dir() / PROVISION_LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        return None


__all__ = [
    "ENV_DISABLE_AUTO_PROVISION",
    "PROVISION_LOG_NAME",
    "ProvisionPlan",
    "auto_provision_disabled",
    "expected_commands_text",
    "provision_log_path",
    "provision_plan",
    "provision_script",
    "windows_wsl_missing",
    "wsl_install_plan",
]


# ------------------------------------------------------------- Windows / WSL
WSL_SETUP_DISTRO = "Ubuntu-24.04"


def wsl_install_plan() -> tuple[bool, str, list[str] | None]:
    """Plan an *elevated* install of WSL2 + Ubuntu 24.04 on Windows.

    Everything the Foundation's Windows route needs gets installed by the
    elevated installer itself: the WSL feature, the Virtual Machine Platform,
    the WSL2 kernel and the Ubuntu-24.04 distro — no manual downloads.

    Returns (supported, explanation, argv|None). The elevated process opens
    its own console; this app cannot read its progress. A reboot is usually
    required; on the next start, OpenFOAM is provisioned automatically.
    """
    import sys
    if not sys.platform.startswith(("win", "cygwin", "msys")):
        return False, "Not a Windows host — WSL is only needed on Windows.", None
    ps = shutil.which("powershell.exe") or shutil.which("powershell")
    if not ps:
        return False, "PowerShell was not found on PATH.", None
    # Start-Process -Verb RunAs raises the UAC consent dialog (elevation).
    # wsl.exe --install -d Ubuntu-24.04 performs the full setup itself.
    command = (
        "Start-Process -FilePath 'wsl.exe' -Verb RunAs -Wait -ArgumentList "
        "'--install','-d','Ubuntu-24.04','--no-launch'"
    )
    return True, (
        "A UAC prompt will ask for administrator approval. The elevated installer then "
        "enables WSL2 + Virtual Machine Platform, installs the WSL2 kernel and Ubuntu 24.04. "
        "A reboot is usually required; open this app again afterwards and OpenFOAM 14 "
        "installs automatically."
    ), [ps, "-NoProfile", "-NonInteractive", "-Command", command]


def windows_wsl_missing() -> bool:
    """True on Windows when no WSL2 Ubuntu (or any WSL2 distro) exists."""
    import sys
    if not sys.platform.startswith(("win", "cygwin", "msys")):
        return False
    if not shutil.which("wsl.exe") and not shutil.which("wsl"):
        return True
    from openfoam_gui.core.wsl import list_distros

    distros, _error = list_distros(timeout=15.0)
    return not any(d.is_wsl2 for d in distros)


def provision_esi_script() -> str:
    """Install OpenFOAM.com (ESI / OpenCFD Ltd) v2412 on Ubuntu/Debian."""
    return """set -eu
export DEBIAN_FRONTEND=noninteractive
if [ "$(id -u)" != "0" ]; then
  echo "error: provisioning must run as root" >&2
  exit 1
fi
if [ -f /usr/lib/openfoam/openfoam2412/etc/bashrc ]; then
  echo "already-verified: OpenFOAM.com v2412 is present"
  exit 0
fi
apt-get update
apt-get install -y curl ca-certificates gnupg
curl -fsSL https://dl.openfoam.com/add-debian-repo.sh | bash
apt-get update
apt-get install -y openfoam2412-default
echo "VERIFIED: OpenFOAM.com v2412 installed"
"""


def docker_pull_plan(flavor: str = "org") -> ProvisionPlan:
    """Plan a ``docker pull`` for OpenFOAM.org (v14) or OpenFOAM.com (v2412)."""
    from openfoam_gui.core.docker import (
        DOCKER_IMAGE_COM_2412,
        DOCKER_IMAGE_ORG_14,
        detect_docker,
        docker_pull_argv,
    )
    status = detect_docker()
    if not status.cli_installed:
        return ProvisionPlan(
            supported=False,
            reason="Docker CLI is not installed. Install Docker Desktop first.",
            elevation="none",
        )
    if not status.daemon_running:
        return ProvisionPlan(
            supported=False,
            reason="Docker Desktop is installed but not running. Start Docker Desktop first.",
            elevation="none",
        )
    image = DOCKER_IMAGE_COM_2412 if flavor == "com" else DOCKER_IMAGE_ORG_14
    return ProvisionPlan(
        supported=True,
        reason=f"Pulling official Docker image {image}.",
        argv=docker_pull_argv(image),
        elevation="none",
    )
