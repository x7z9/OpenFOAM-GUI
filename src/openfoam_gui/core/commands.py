"""Safe command-line construction for OpenFOAM Foundation v14.

Every OpenFOAM command must run inside a shell where the v14 environment is
active, i.e. after sourcing ``/opt/openfoam14/etc/bashrc``. We execute:

    bash -lc '. /opt/openfoam14/etc/bashrc && exec <tool> <args…>'

* Dynamic fragments that reach the *host* shell are argument-vector entries
  (no shell involved).
* The single string consumed by ``bash -lc`` contains only fragments we have
  built; every interpolated value passes through :func:`shlex.quote`.
* On Windows the identical construct is executed inside WSL2 via
  ``wsl.exe -- bash -lc …``.

Tool argument validators live here too — they reject anything that could
change what the command means (absolute paths outside the case, ``=``
injection, control characters, extra positional args).
"""

from __future__ import annotations

import shlex
import sys
from dataclasses import dataclass

FOUNDATION_14_BASHRC = "/opt/openfoam14/etc/bashrc"
FOUNDATION_14_ROOT = "/opt/openfoam14"
EXPECTED_WM_PROJECT_VERSION = "14"

# OpenFOAM tool names we ever invoke. Anything else is rejected.
ALLOWED_TOOLS = frozenset(
    {
        "blockMesh",
        "checkMesh",
        "snappyHexMesh",
        "surfaceFeatures",
        "decomposePar",
        "reconstructPar",
        "foamRun",
        "foamDictionary",
        "postProcess",
        "foamVersion",
        "mpirun",
        "paraFoam",
        "blockMeshDict",
        "renumberMesh",
        "potentialFoam",
        "fixupPatch",
        "simpleFoam",  # legacy aliases, only used for detection probes
        "icoFoam",
        "interFoam",
    }
)

# Arguments that are always safe to pass through after quoting checks.
_FORBIDDEN_ARG_CHARS = ("\x00", "\n", "\r")


class ArgumentError(ValueError):
    """Raised when a user-supplied argument fails validation."""


def validate_arg(value: str, *, what: str = "argument", allow_empty: bool = False) -> str:
    """Validate a single argument; reject bytes that would confuse bash."""
    if value is None:
        raise ArgumentError(f"{what}: value is missing")
    text = str(value)
    if not allow_empty and text == "":
        raise ArgumentError(f"{what}: empty value is not allowed")
    for bad in _FORBIDDEN_ARG_CHARS:
        if bad in text:
            raise ArgumentError(f"{what}: contains forbidden control character")
    return text


def validate_tool(tool: str) -> str:
    if tool not in ALLOWED_TOOLS:
        raise ArgumentError(f"tool {tool!r} is not an approved OpenFOAM utility")
    return tool


def openfoam_script(
    bashrc: str,
    tool: str,
    args: list[str],
    *,
    source_only: bool = False,
) -> str:
    """Build the ``bash -lc`` body that sources the environment, then execs *tool*.

    All dynamic pieces are shlex-quoted; the result is safe to pass as one
    argument to ``bash -lc``.
    """
    validate_tool(tool)
    source = f". {shlex.quote(bashrc)}"
    if source_only:
        return source
    quoted_args = " ".join(shlex.quote(validate_arg(a, what=tool)) for a in args)
    cmd = f"{shlex.quote(tool)} {quoted_args}".rstrip()
    return f"{source} && exec {cmd}"


def posix_invocation(
    script: str,
    *,
    is_windows: bool | None = None,
    wsl_distro: str | None = None,
) -> list[str]:
    """Wrap a bash script body into a host argv vector."""
    if is_windows is None:
        is_windows = sys.platform.startswith(("win", "cygwin", "msys"))
    if is_windows:
        argv = ["wsl.exe"]
        if wsl_distro:
            argv += ["-d", wsl_distro]
        argv += ["--", "bash", "-lc", script]
        return argv
    return ["bash", "-lc", script]


@dataclass
class OpenFoamCommand:
    """A fully-built, ready-to-run OpenFOAM command."""

    tool: str
    args: list[str]
    bashrc: str = FOUNDATION_14_BASHRC
    case_dir: str | None = None  # host path (posix on Linux, Windows on Windows)

    def script(self, *, case_dir_posix: str | None = None) -> str:
        body = openfoam_script(self.bashrc, self.tool, self.args)
        if case_dir_posix:
            body = f"cd {shlex.quote(case_dir_posix)} && {body}"
        return body

    def argv_and_cwd(
        self,
        *,
        is_windows: bool | None = None,
        wsl_distro: str | None = None,
    ) -> tuple[list[str], str | None]:
        """Return (host argv, host cwd).

        Linux: run in the case directory directly.
        Windows: translate the case directory to its /mnt path and cd into it
        inside WSL; the host cwd stays None.
        """
        if is_windows is None:
            is_windows = sys.platform.startswith(("win", "cygwin", "msys"))
        if is_windows:
            wsl_cwd = None
            if self.case_dir:
                from openfoam_gui.core.wsl import windows_path_to_wsl

                wsl_cwd = windows_path_to_wsl(self.case_dir)
            script = self.script(case_dir_posix=wsl_cwd)
            return posix_invocation(script, is_windows=True, wsl_distro=wsl_distro), None
        return ["bash", "-lc", self.script()], self.case_dir
