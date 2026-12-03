"""Detection and verification of the OpenFOAM Foundation v14 runtime.

Ground rules (enforced here, surfaced in the UI)
------------------------------------------------
* Only the **OpenFOAM Foundation v14** distribution is accepted:
  package ``openfoam14`` installed at ``/opt/openfoam14`` with
  ``/opt/openfoam14/etc/bashrc``. **WM_PROJECT_VERSION must read ``14``.**
* OpenCFD / OpenFOAM.com builds and other versions are never used as a
  fallback. If we detect them we say so explicitly and stop.
* Every probe reports raw output; the GUI shows exactly what was tested.
* Installing is never silent: the exact official commands (from
  https://openfoam.org/download/14-ubuntu/) are shown and require user
  approval, and sudo is only used when it works non-interactively
  (``sudo -n``) or the user pastes/executes the commands themselves.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field

from openfoam_gui.core.commands import FOUNDATION_14_BASHRC, posix_invocation
from openfoam_gui.core.runner import ProcessResult, run_quiet

PROBE_TOOL_NAMES = [
    "blockMesh",
    "checkMesh",
    "snappyHexMesh",
    "surfaceFeatures",
    "foamRun",
    "foamMultiRun",
    "decomposePar",
    "reconstructPar",
    "renumberMesh",
    "foamDictionary",
    "postProcess",
    "foamVersion",
    "potentialFoam",
    "mpirun",
    "paraFoam",
    "paraview",
]


ESI_2412_BASHRC = "/usr/lib/openfoam/openfoam2412/etc/bashrc"


@dataclass(frozen=True)
class TargetEnvironment:
    """Where OpenFOAM lives (or should live)."""

    kind: str  # 'linux' | 'wsl' | 'docker'
    distro: str | None = None  # WSL distro name, e.g. 'Ubuntu-24.04'
    bashrc: str = FOUNDATION_14_BASHRC
    flavor: str = "org"  # 'org' (Foundation) | 'com' (ESI / OpenCFD Ltd)
    docker_image: str | None = None

    @property
    def label(self) -> str:
        if self.kind == "wsl":
            return f"WSL2 ({self.distro or 'default distro'})"
        if self.kind == "docker":
            return f"Docker ({self.docker_image or 'OpenFOAM'})"
        return "Native Linux"


@dataclass
class ProbeLog:
    description: str
    command: str
    exit_code: int | None
    output_tail: str


@dataclass
class DetectionReport:
    target: TargetEnvironment
    bashrc_present: bool = False
    source_ok: bool = False
    version: str | None = None  # WM_PROJECT_VERSION, expected '14'
    project_dir: str | None = None
    os_pretty: str | None = None
    hwcores: str | None = None
    tools: dict[str, str] = field(default_factory=dict)  # tool -> path ('' if missing)
    foam_version_output: str | None = None
    issues: list[str] = field(default_factory=list)
    probes: list[ProbeLog] = field(default_factory=list)

    @property
    def v14_ok(self) -> bool:
        return self.bashrc_present and self.source_ok and self.version == "14"

    @property
    def missing_tools(self) -> list[str]:
        essential = ("blockMesh", "checkMesh", "foamRun", "decomposePar", "reconstructPar")
        return [t for t in essential if not self.tools.get(t)]


def _probe_script(bashrc: str) -> str:
    tools = " ".join(PROBE_TOOL_NAMES)
    # HWLOC_COMPONENTS=-gl works around a bashrc hang on Ubuntu 26.04
    # (pvdataserver --version); harmless elsewhere.
    return f"""export HWLOC_COMPONENTS=-gl
if [ ! -f {bashrc} ]; then echo "BASHRC_MISSING {bashrc}"; exit 3; fi
. {bashrc} >/dev/null 2>&1 || {{ echo "BASHRC_SOURCE_FAILED"; exit 4; }}
echo "WM_PROJECT_VERSION=${{WM_PROJECT_VERSION:-unset}}"
echo "WM_PROJECT_DIR=${{WM_PROJECT_DIR:-unset}}"
echo "FOAM_INST_DIR=${{FOAM_INST_DIR:-unset}}"
for t in {tools}; do printf 'TOOL %s %s\\n' "$t" "$(command -v $t 2>/dev/null)"; done
. /etc/os-release 2>/dev/null && echo "OS ${{PRETTY_NAME:-unknown}}"
echo "HWCORES $(getconf _NPROCESSORS_ONLN 2>/dev/null || nproc 2>/dev/null)"
exit 0"""


def detect(
    target: TargetEnvironment,
    timeout_s: float = 30.0,
    runner=run_quiet,
) -> DetectionReport:
    """Probe *target* for a working Foundation v14 installation."""
    report = DetectionReport(target=target)
    script = _probe_script(target.bashrc)
    if target.kind == "wsl":
        argv = posix_invocation(script, is_windows=os.name == "nt", wsl_distro=target.distro)
    elif target.kind == "docker":
        from openfoam_gui.core.docker import DOCKER_IMAGE_ORG_14, docker_run_argv
        argv = docker_run_argv(target.docker_image or DOCKER_IMAGE_ORG_14, script)
    else:
        argv = ["bash", "-lc", script]

    result: ProcessResult = runner(argv, timeout_s=timeout_s)
    output = result.stdout or ""
    report.probes.append(
        ProbeLog(
            description="OpenFOAM v14 environment probe",
            command="bash -lc <probe script>" if target.kind == "linux"
            else f"wsl.exe {'-d ' + target.distro + ' ' if target.distro else ''}-- bash -lc <probe script>",
            exit_code=result.returncode,
            output_tail=_tail(output, 4000),
        )
    )

    if result.timed_out:
        report.issues.append(
            f"Probe timed out after {timeout_s:.0f}s. If you are on Ubuntu 26.04 this is a known "
            "bashrc hang; the GUI already sets HWLOC_COMPONENTS=-gl. Check that sourcing "
            "/opt/openfoam14/etc/bashrc works in a plain terminal."
        )
        return report

    if "BASHRC_MISSING" in output:
        report.issues.append(
            f"OpenFOAM Foundation v14 is not installed: {target.bashrc} does not exist. "
            "Install package 'openfoam14' from the Foundation repository — see the Install tab."
        )
        return report
    if "BASHRC_SOURCE_FAILED" in output:
        report.bashrc_present = True
        report.issues.append(
            f"{target.bashrc} exists but could not be sourced. Check for syntax errors or a "
            "partial installation (try: bash -lc '. /opt/openfoam14/etc/bashrc')."
        )
        return report

    report.bashrc_present = True
    report.source_ok = True

    for line in output.splitlines():
        if line.startswith("WM_PROJECT_VERSION="):
            value = line.split("=", 1)[1].strip()
            report.version = None if value == "unset" else value
        elif line.startswith("WM_PROJECT_DIR="):
            report.project_dir = _clean(line.split("=", 1)[1])
        elif line.startswith("TOOL "):
            parts = line.split(maxsplit=2)
            if len(parts) >= 2:
                tool = parts[1]
                path = parts[2].strip() if len(parts) > 2 else ""
                report.tools[tool] = path
        elif line.startswith("OS "):
            report.os_pretty = line[3:].strip()
        elif line.startswith("HWCORES "):
            report.hwcores = line[8:].strip()

    if report.version != "14":
        found = report.version or "unknown"
        report.issues.append(
            f"Found OpenFOAM version {found!r} at {target.bashrc}, but this application supports "
            "only the OpenFOAM Foundation v14 release. Refusing to use it. "
            "Install the 'openfoam14' package (https://openfoam.org/download/14-ubuntu/)."
        )

    # foamVersion output (secondary, informational)
    fv = _probe_foam_version(target, timeout_s=min(20.0, timeout_s), runner=runner)
    if fv is not None:
        report.foam_version_output = fv.output_tail
        report.probes.append(fv)

    if not report.tools.get("foamRun"):
        report.issues.append(
            "foamRun was not found on PATH after sourcing the v14 bashrc. "
            "The Foundation v14 solver entry point is foamRun (it loads solver modules such as "
            "incompressibleFluid) — a missing foamRun indicates a broken or partial install."
        )
    return report


def _probe_foam_version(target, timeout_s, runner) -> ProbeLog | None:
    script = f"export HWLOC_COMPONENTS=-gl; . {target.bashrc} >/dev/null 2>&1 && foamVersion"
    if target.kind == "wsl":
        argv = posix_invocation(script, is_windows=os.name == "nt", wsl_distro=target.distro)
    else:
        argv = ["bash", "-lc", script]
    try:
        result = runner(argv, timeout_s=timeout_s)
    except Exception as exc:  # defensive — detection must never crash the UI
        return ProbeLog("foamVersion", "foamVersion", None, f"probe failed: {exc}")
    return ProbeLog(
        description="foamVersion",
        command="foamVersion",
        exit_code=result.returncode,
        output_tail=_tail((result.stdout or "") + (result.stderr or ""), 400),
    )


def _clean(value: str) -> str | None:
    value = value.strip()
    if value in ("", "unset"):
        return None
    return value


def _tail(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[-limit:]


# ---------------------------------------------------------------- installing

@dataclass(frozen=True)
class InstallStep:
    title: str
    command: str  # full shell command (sudo-prefixed where privileged)
    privileged: bool
    note: str = ""


def official_install_steps(ubuntu_codename: str | None = None) -> list[InstallStep]:
    """The official Ubuntu installation sequence for OpenFOAM 14.

    Source: https://openfoam.org/download/14-ubuntu/ (retrieved 2026-11-29).
    Do not reorder, do not substitute different package sources.
    """
    steps = [
        InstallStep(
            "Download the Foundation signing key",
            'sh -c "wget -O - https://dl.openfoam.org/gpg.key > /etc/apt/trusted.gpg.d/openfoam.asc"',
            privileged=True,
        ),
        InstallStep(
            "Remove stale Foundation repository entries",
            'rm /etc/apt/sources.list.d/*dl_openfoam_org*list',
            privileged=True,
            note="Safe if no such file exists.",
        ),
        InstallStep(
            "Add the Foundation Ubuntu repository",
            'add-apt-repository "http://dl.openfoam.org/ubuntu main dev"',
            privileged=True,
        ),
        InstallStep(
            "Ubuntu 26.04 only: force amd64 architecture for the repository",
            'sed -i "s/^\\(deb\\).*\\(http\\)/\\1 [arch=amd64] \\2/" '
            '/etc/apt/sources.list.d/*dl_openfoam_org*list',
            privileged=True,
            note="Only needed when apt warns about binary-amd64v3. Skip on 22.04/24.04.",
        ),
        InstallStep(
            "Refresh the package index",
            "apt update",
            privileged=True,
        ),
        InstallStep(
            "Install OpenFOAM 14 (ParaView included as a dependency)",
            "apt -y install openfoam14",
            privileged=True,
            note="Package openfoam14 installs into /opt/openfoam14.",
        ),
    ]
    return steps


def sudo_noninteractive_works(target: TargetEnvironment, timeout_s: float = 10.0) -> bool:
    """True iff ``sudo -n true`` succeeds inside the target (no password needed)."""
    if target.kind == "wsl":
        argv = ["wsl.exe"]
        if target.distro:
            argv += ["-d", target.distro]
        argv += ["--", "sudo", "-n", "true"]
    else:
        argv = ["sudo", "-n", "true"]
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout_s, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


def wrap_with_sudo(command: str) -> str:
    """Prefix a command with sudo, keeping shell metacharacters intact."""
    return f"sudo {command}"


def parse_ubuntu_codename(os_pretty: str | None) -> str | None:
    if not os_pretty:
        return None
    m = re.search(r"(\d+\.\d+)", os_pretty)
    return m.group(1) if m else None
