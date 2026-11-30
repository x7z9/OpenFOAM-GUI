"""Tool check: every external tool the workflow can use, and how to install it.

Ground rules
------------
* Only official sources are ever offered: Ubuntu/Debian apt packages (plus the
  OpenFOAM Foundation repository for the solvers themselves), PyPI for the
  isolated Python environment. No random tarballs, no PPAs, no drop-in builds.
* Every probe reports real output; "installed" always means the binary/package
  was actually found on the target (native Linux, or the selected WSL2 distro).
* Nothing is installed without an explicit click; privileged apt operations go
  through pkexec (graphical prompt) or passwordless sudo, or are shown as
  copy-paste commands — never silently.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field

from openfoam_gui.core.commands import posix_invocation
from openfoam_gui.core.openfoam import TargetEnvironment
from openfoam_gui.core.runner import ProcessResult, run_quiet


@dataclass(frozen=True)
class ToolSpec:
    key: str                # machine name (also the apt/pip name where applicable)
    name: str               # display name
    purpose: str            # one line, shown in the UI
    group: str              # 'openfoam' | 'external' | 'builddep'
    probe: str              # 'command' or 'dpkg'
    apt_package: str | None = None   # Ubuntu package providing it (None => shipped by openfoam14)
    optional: bool = False


# Binaries probed with `command -v` inside the target environment.
OPENFOAM_TOOLS: list[ToolSpec] = [
    ToolSpec("blockMesh", "blockMesh", "Background (block-structured) mesh generator", "openfoam", "command"),
    ToolSpec("snappyHexMesh", "snappyHexMesh", "STL-based refinement, adding layers", "openfoam", "command"),
    ToolSpec(
        "checkMesh",
        "checkMesh",
        "Mesh quality report (skewness, non-orthogonality, …)",
        "openfoam",
        "command"
    ),
    ToolSpec("foamRun", "foamRun", "Solver entry point (v14 modular solvers)", "openfoam", "command"),
    ToolSpec("decomposePar", "decomposePar", "Split the case for MPI runs", "openfoam", "command"),
    ToolSpec(
        "reconstructPar",
        "reconstructPar",
        "Merge time directories after an MPI run",
        "openfoam",
        "command"
    ),
    ToolSpec("foamToVTK", "foamToVTK", "Export results VTK for ParaView/VTK tools", "openfoam", "command"),
    ToolSpec(
        "paraFoam",
        "paraFoam",
        "Foundation wrapper that launches ParaView on a case",
        "openfoam",
        "command"
    ),
    ToolSpec(
        "paraview",
        "ParaView",
        "3-D visualisation (native GUI)",
        "openfoam",
        "command",
        apt_package="paraview"
    ),
    ToolSpec(
        "mpirun",
        "mpirun (OpenMPI)",
        "Parallel runs across CPU cores",
        "openfoam",
        "command",
        apt_package="openmpi-bin"
    ),
]

EXTERNAL_TOOLS: list[ToolSpec] = [
    ToolSpec("gmsh", "gmsh", "External mesher (CAD/STL → mesh)", "external", "command", apt_package="gmsh"),
    ToolSpec(
        "gnuplot",
        "gnuplot",
        "Quick terminal plots of solver output",
        "external",
        "command",
        apt_package="gnuplot-nox"
    ),
]

# Dev packages needed to compile OpenFOAM v14 from source (see third_party/).
BUILD_DEPS: list[ToolSpec] = [
    ToolSpec(
        "g++",
        "g++",
        "C++ compiler (build-essential)",
        "builddep",
        "command",
        apt_package="build-essential"
    ),
    ToolSpec(
        "cmake",
        "cmake",
        "Build system used by third-party libraries",
        "builddep",
        "command",
        apt_package="cmake"
    ),
    ToolSpec(
        "flex",
        "flex",
        "Lexer generator (required by wmake)",
        "builddep",
        "command",
        apt_package="flex"
    ),
    ToolSpec(
        "bison",
        "bison",
        "Parser generator (required by wmake)",
        "builddep",
        "command",
        apt_package="bison"
    ),
    ToolSpec(
        "libopenmpi-dev",
        "MPI (OpenMPI dev)",
        "Headers for parallel builds (libmpi)",
        "builddep",
        "dpkg",
        apt_package="libopenmpi-dev"
    ),
    ToolSpec(
        "libscotch-dev",
        "Scotch",
        "Domain decomposition (metis alternative)",
        "builddep",
        "dpkg",
        apt_package="libscotch-dev"
    ),
    ToolSpec(
        "libmetis-dev",
        "METIS",
        "Domain decomposition library",
        "builddep",
        "dpkg",
        apt_package="libmetis-dev"
    ),
    ToolSpec(
        "libcgal-dev",
        "CGAL",
        "Computational geometry (particle meshing)",
        "builddep",
        "dpkg",
        apt_package="libcgal-dev"
    ),
    ToolSpec(
        "libfftw3-dev",
        "FFTW",
        "Fast Fourier transform library",
        "builddep",
        "dpkg",
        apt_package="libfftw3-dev"
    ),
    ToolSpec(
        "zlib1g-dev",
        "zlib dev",
        "Compression library headers",
        "builddep",
        "dpkg",
        apt_package="zlib1g-dev"
    ),
]

ALL_GROUPS = (OPENFOAM_TOOLS, EXTERNAL_TOOLS, BUILD_DEPS)


@dataclass
class ToolStatus:
    key: str
    found: bool
    detail: str = ""   # path, or dpkg status line, or ''


@dataclass
class ToolCheckReport:
    target_label: str
    statuses: dict[str, ToolStatus] = field(default_factory=dict)
    raw: str = ""

    def found(self, key: str) -> bool:
        st = self.statuses.get(key)
        return bool(st and st.found)

    def missing(self, specs: list[ToolSpec]) -> list[ToolSpec]:
        return [s for s in specs if not self.found(s.key)]


def probe_script() -> str:
    lines = ["export HWLOC_COMPONENTS=-gl"]
    for group in ALL_GROUPS:
        for spec in group:
            if spec.probe == "command":
                lines.append(
                    f"printf 'CHECK {spec.key} '; "
                    f"command -v {spec.key} || printf 'MISSING'; printf '\\n'"
                )
            else:  # dpkg: precise package status, no guessing
                lines.append(
                    f"printf 'CHECK {spec.key} '; "
                    f"dpkg-query -W -f='${{db:Status-Abbrev}}' {spec.apt_package} 2>/dev/null | head -1 "
                    f"|| printf 'pd'"
                    f"; printf '\\n'"
                )
    lines.append("exit 0")
    return "\n".join(lines)


def parse_probe_output(output: str) -> dict[str, ToolStatus]:
    # kind of each probed key, so dpkg status codes ("ii", "un", "pn", "rc", …)
    # are interpreted correctly: only "ii" means installed.
    kind = {spec.key: spec.probe for group in ALL_GROUPS for spec in group}
    statuses: dict[str, ToolStatus] = {}
    for line in output.splitlines():
        if not line.startswith("CHECK "):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        key = parts[1].strip()
        value = parts[2].strip() if len(parts) > 2 else ""
        if kind.get(key) == "dpkg":
            if value.startswith("ii"):
                statuses[key] = ToolStatus(key, True, f"dpkg: {value}")
            elif value in {"", "pd"}:
                statuses[key] = ToolStatus(key, False, "not installed")
            else:
                statuses[key] = ToolStatus(key, False, f"not installed (dpkg status {value!r})")
            continue
        # command probe
        if value.startswith("/"):
            statuses[key] = ToolStatus(key, True, value)
        elif value == "MISSING" or value == "":
            statuses[key] = ToolStatus(key, False, "not installed")
        else:
            statuses[key] = ToolStatus(key, False, value)
    return statuses


def check_tools(target: TargetEnvironment, timeout_s: float = 25.0, runner=run_quiet) -> ToolCheckReport:
    script = probe_script()
    if target.kind == "wsl":
        argv = posix_invocation(script, is_windows=os.name == "nt", wsl_distro=target.distro)
    else:
        argv = ["bash", "-lc", script]
    result: ProcessResult = runner(argv, timeout_s=timeout_s)
    output = (result.stdout or "") + (result.stderr or "")
    report = ToolCheckReport(target_label=target.label, statuses=parse_probe_output(output), raw=output)
    # Conservative: a failed/timed-out probe marks everything unknown-as-missing, never as found.
    for group in ALL_GROUPS:
        for spec in group:
            report.statuses.setdefault(spec.key, ToolStatus(spec.key, False, "probe failed — see output"))
    return report


def apt_install_script(packages: list[str]) -> str:
    """The official apt install sequence, exactly like the v14 provisioning script."""
    pkgs = " ".join(sorted(set(packages)))
    return f"""set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y {pkgs}
echo '==> Package install finished'
"""


def apt_plan(target: TargetEnvironment, packages: list[str]) -> tuple[bool, str, list[str] | None, str]:
    """Decide how apt can be run for *packages* on *target*.

    Returns (supported, reason, argv|None, elevation).
    """
    if target.kind == "wsl":
        if not shutil.which("wsl.exe"):
            return False, "wsl.exe not found — WSL2 is required on Windows.", None, "none"
        if not target.distro:
            return False, "No WSL2 distribution selected.", None, "none"
        bash = "/bin/bash"
        argv = ["wsl.exe", "-d", target.distro, "-u", "root", "--", bash, "-c", apt_install_script(packages)]
        return True, f"WSL2 distro '{target.distro}' as root (no password).", argv, "wsl-root"
    bash = shutil.which("bash") or "/bin/bash"
    script = apt_install_script(packages)
    pkexec = shutil.which("pkexec")
    if pkexec:
        argv = [pkexec, bash, "-c", script]
        return True, "pkexec available — a system password dialog will be shown.", argv, "pkexec"
    if _sudo_noninteractive():
        return True, "passwordless sudo (sudo -n).", ["sudo", "-n", bash, "-c", script], "sudo-n"
    return (
        False,
        "No non-interactive elevation route (pkexec missing and sudo needs a password). "
        "Run the commands shown below in a terminal.",
        None,
        "none",
    )


def _sudo_noninteractive() -> bool:
    sudo = shutil.which("sudo")
    if not sudo:
        return False
    try:
        proc = subprocess.run([sudo, "-n", "true"], capture_output=True, timeout=8.0, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def missing_apt_packages(specs: list[ToolSpec], report: ToolCheckReport) -> list[str]:
    return sorted({s.apt_package for s in specs if s.apt_package and not report.found(s.key)})


def tool_fix_hint(missing: list[str]) -> str:
    if not missing:
        return ""
    return (
        "Missing packages can be installed with:\n"
        "  sudo apt update && sudo apt install -y " + " ".join(missing) + "\n"
        "or use the Install buttons above (system password will be requested)."
    )
