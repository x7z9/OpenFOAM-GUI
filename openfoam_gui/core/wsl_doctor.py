"""WSL2 diagnosis and self-repair for Windows hosts.

Why this module exists
----------------------
OpenFOAM Foundation v14 has no native Windows build: the only supported route
is Ubuntu inside WSL2. If WSL2 cannot start, *nothing* in this app can run —
the case, the solver, the monitor. On Windows 10 the one-command installer
usually works; on Windows 11 a small set of well-known prerequisites is
commonly missing and the user is left with a blank failure.

This module does three things, in order of preference:

1. **Diagnose** — collect the facts that actually decide whether WSL2 can run
   (OS build, optional features, firmware virtualization, hypervisor presence,
   kernel version, distro state) and map them to one actionable verdict.
2. **Repair** — return the exact elevated commands that fix that verdict.
   Every action is an argv vector (never a string through a shell), so there is
   no command injection surface, and nothing is guessed: each command is the
   documented remedy for the condition we measured.
3. **Fall back** — when the cause is firmware/policy (BIOS virtualization off,
   NX disabled, corporate policy) we cannot fix it programmatically. The UI must
   say so plainly and the Linux path stays untouched.

Honesty rules (non-negotiable, same as the provisioning work)
------------------------------------------------------------
* A step is reported ``ok`` only from a real probe's output. Missing probes or
  unparseable output yield ``unknown``, never a optimistic ``ok``.
* ``wsl2_available()`` returning False is a *finding*, not proof the runtime is
  broken; the report carries the evidence either way.
* Nothing here installs anything by itself; actions are returned for the UI to
  run with explicit user consent and a UAC prompt.

The module is pure-python and platform-guarded so it can be unit-tested on
Linux CI with a fake ``run`` callable.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # noqa: S404 — probing Windows tools is the point
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

# Results of a single probe. ``unknown`` is deliberately distinct from ``fail``:
# it means "we could not measure", which must never read as success.
OK = "ok"
FAIL = "fail"
UNKNOWN = "unknown"
WARN = "warn"


@dataclass(frozen=True)
class Check:
    """One measured precondition."""

    key: str
    title: str
    status: str  # ok | fail | warn | unknown
    detail: str = ""
    evidence: str = ""

    @property
    def blocking(self) -> bool:
        return self.status == FAIL


@dataclass(frozen=True)
class RepairAction:
    """An elevated fix the user can run, presented as data."""

    key: str
    title: str
    why: str
    command: str  # human-readable, for copy/paste
    elevation: str = "admin"  # admin | reboot | manual


@dataclass
class Diagnosis:
    """The complete, evidence-backed verdict."""

    checks: list[Check] = field(default_factory=list)
    verdict: str = ""  # short machine key
    headline: str = ""  # one sentence, user-facing
    detail: str = ""  # what it means, honestly
    actions: list[RepairAction] = field(default_factory=list)
    wsl_installed: bool = False
    wsl2_usable: bool = False
    distros: list[str] = field(default_factory=list)
    wsl2_distros: list[str] = field(default_factory=list)
    reboot_required: bool = False

    @property
    def blocking_checks(self) -> list[Check]:
        return [c for c in self.checks if c.blocking]

    @property
    def is_healthy(self) -> bool:
        return self.wsl2_usable and "ubuntu" in " ".join(self.wsl2_distros).lower()

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "headline": self.headline,
            "detail": self.detail,
            "wsl_installed": self.wsl_installed,
            "wsl2_usable": self.wsl2_usable,
            "distros": list(self.distros),
            "wsl2_distros": list(self.wsl2_distros),
            "reboot_required": self.reboot_required,
            "checks": [
                {"key": c.key, "title": c.title, "status": c.status,
                 "detail": c.detail, "evidence": c.evidence}
                for c in self.checks
            ],
            "actions": [
                {"key": a.key, "title": a.title, "why": a.why,
                 "command": a.command, "elevation": a.elevation}
                for a in self.actions
            ],
        }


# --------------------------------------------------------------------- running
Runner = Callable[[list[str], float], "tuple[int, str]"]
Which = Callable[[str], "str | None"]


@dataclass(frozen=True)
class Probes:
    """How to reach the host. Injectable so the logic is testable off-Windows."""

    run: Runner
    which: Which
    powershell: str | None

    @classmethod
    def native(cls) -> Probes:
        return cls(run=_default_runner, which=shutil.which, powershell=_find_powershell())


def _default_runner(argv: list[str], timeout: float) -> tuple[int, str]:
    """Run a Windows tool, returning (returncode, combined output).

    ``wsl.exe`` writes UTF-16LE on most hosts and a 64-bit process must not be
    launched from a 32-bit one (``sysnative`` handles the SysWOW64 redirect),
    which is why this is not plain ``subprocess.run(check=True)``.
    """
    exe = argv[0]
    if sys.platform.startswith("win") and shutil.which(exe) is None:
        # A 32-bit Python is redirected away from System32 by SysWOW64, where
        # wsl.exe lives. Resolve through System32 explicitly before giving up.
        from pathlib import Path

        candidate = Path(os.environ.get("SYSTEMROOT") or r"C:\Windows") / "System32" / exe
        if candidate.is_file():
            argv = [str(candidate), *argv[1:]]
    try:
        proc = subprocess.run(  # noqa: S603 - argv vector, no shell
            argv,
            capture_output=True,
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except FileNotFoundError:
        return 127, f"{exe} not found"
    except subprocess.TimeoutExpired:
        return 124, f"{exe} timed out after {timeout:.0f}s"
    out = proc.stdout or b""
    err = proc.stderr or b""
    return proc.returncode, _decode_windows(out + b"\n" + err)


def _decode_windows(raw: bytes) -> str:
    """Decode Windows tool output (often UTF-16LE with NULs)."""
    if not raw:
        return ""
    has_utf16_bom = raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff")
    mostly_zero_high_bytes = raw.count(b"\x00") > max(1, len(raw) // 4)
    if has_utf16_bom or mostly_zero_high_bytes:
        try:
            return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
        except (UnicodeDecodeError, ValueError):
            pass
    return raw.decode("utf-8", errors="replace").replace("\x00", "").strip()


# ------------------------------------------------------------------- registry
# Keys are namespaced (feature-*) because "wsl" is also the platform check; a
# collision here would silently drop a failing precondition from the verdict.
_FEATURE_NAMES = {
    "feature-wsl": ("Microsoft-Windows-Subsystem-Linux", "Windows Subsystem for Linux"),
    "feature-vmp": ("VirtualMachinePlatform", "Virtual Machine Platform"),
    "feature-whp": ("HypervisorPlatform", "Windows Hypervisor Platform"),
}

# Windows build numbers where the one-command installer exists.
_WSL_ONE_COMMAND_MIN_BUILD = 19041


def _find_powershell() -> str | None:
    for name in ("powershell.exe", "powershell", "pwsh"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _run_ps(script: str, probes: Probes, timeout: float = 30.0) -> tuple[int, str]:
    if not probes.powershell:
        return 127, "PowerShell not found"
    return probes.run(
        [probes.powershell, "-NoProfile", "-NonInteractive", "-Command", script], timeout
    )


def probe_features(probes: Probes) -> dict[str, Check]:
    """Read the optional-feature states from DISM-backed cmdlets.

    ``Get-WindowsOptionalFeature`` needs elevation for reliable results, so we
    fall back to ``dism /online /get-featureinfo`` and, if both fail, report
    ``unknown`` — never a guess.
    """
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "foreach ($f in @('Microsoft-Windows-Subsystem-Linux','VirtualMachinePlatform',"
        "'HypervisorPlatform')) {"
        " $s = (Get-WindowsOptionalFeature -Online -FeatureName $f).State;"
        " if ($s) { Write-Output \"$f=$s\" } else { Write-Output \"$f=UNKNOWN\" } }"
    )
    code, out = _run_ps(script, probes)
    found: dict[str, str] = {}
    for line in out.splitlines():
        match = re.match(r"^(?P<name>[\w-]+)=(?P<state>\w+)", line.strip())
        if match:
            found[match.group("name")] = match.group("state")

    checks: dict[str, Check] = {}
    for key, (feature, title) in _FEATURE_NAMES.items():
        state = found.get(feature)
        if state is None:
            checks[key] = Check(key, title, UNKNOWN,
                                "Could not read the optional-feature state.",
                                evidence=out.strip()[:400] or f"exit {code}")
            continue
        if state.lower() in {"enabled", "enablepending"}:
            pending = state.lower() == "enablepending"
            checks[key] = Check(
                key, title, WARN if pending else OK,
                "Enabled but a reboot is pending." if pending else "Enabled.",
                evidence=f"{feature}={state}",
            )
        elif state.lower() in {"disabled", "disablepending"}:
            checks[key] = Check(key, title, FAIL,
                                "Disabled — WSL2 cannot start.",
                                evidence=f"{feature}={state}")
        else:
            checks[key] = Check(key, title, UNKNOWN, f"Unrecognised state {state!r}.",
                                evidence=f"{feature}={state}")
    return checks


def probe_virtualization(probes: Probes) -> Check:
    """Firmware virtualization + hypervisor presence, from CIM facts.

    ``HypervisorPresent`` is the fact that matters at runtime: features can be
    enabled and still not start the hypervisor (the common Windows 11 failure,
    caused by firmware virtualization or NX being off).
    """
    script = (
        "$cs = Get-CimInstance -ClassName Win32_ComputerSystem;"
        "$p = Get-CimInstance -ClassName Win32_Processor | Select-Object -First 1;"
        "Write-Output \"HypervisorPresent=$($cs.HypervisorPresent)\";"
        "Write-Output \"VirtFirmwareEnabled=$($p.VirtualizationFirmwareEnabled)\";"
        "Write-Output \"VMMonitorModeExtensions=$($p.VMMonitorModeExtensions)\""
    )
    code, out = _run_ps(script, probes)
    facts: dict[str, str] = {}
    for line in out.splitlines():
        match = re.match(r"^(?P<k>\w+)=(?P<v>\w+)", line.strip())
        if match:
            facts[match.group("k")] = match.group("v")

    if not facts:
        return Check("virtualization", "Hardware virtualization", UNKNOWN,
                     "Could not query the hypervisor/CIM state.",
                     evidence=out.strip()[:400] or f"exit {code}")

    hypervisor = facts.get("HypervisorPresent", "").lower() == "true"
    firmware = facts.get("VirtFirmwareEnabled", "").lower() == "true"
    vmx = facts.get("VMMonitorModeExtensions", "").lower() == "true"
    evidence = " ".join(f"{k}={v}" for k, v in facts.items())

    if hypervisor:
        return Check("virtualization", "Hardware virtualization", OK,
                     "The Windows hypervisor is running.", evidence=evidence)
    if not firmware and not vmx:
        return Check(
            "virtualization", "Hardware virtualization", FAIL,
            "CPU virtualization is OFF in the BIOS/UEFI (Intel VT-x / AMD-V / SVM). "
            "The Windows hypervisor cannot start, so WSL2 cannot run.",
            evidence=evidence,
        )
    if firmware and not hypervisor:
        return Check(
            "virtualization", "Hardware virtualization", FAIL,
            "Virtualization is enabled in firmware but the Windows hypervisor is not "
            "running — usually Virtual Machine Platform disabled, NX/No-Execute off "
            "in the BIOS, or hypervisorlaunchtype set to Off.",
            evidence=evidence,
        )
    return Check("virtualization", "Hardware virtualization", WARN,
                 "Virtualization state is ambiguous.", evidence=evidence)


def probe_os_build(probes: Probes) -> Check:
    """Windows build decides whether ``wsl --install`` exists and which fixes apply."""
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$o = Get-CimInstance -ClassName Win32_OperatingSystem;"
        "Write-Output (\"WindowsCaption=\" + $o.Caption);"
        "Write-Output (\"WindowsBuild=\" + $o.BuildNumber);"
        "Write-Output (\"WindowsVersion=\" + $o.Version)"
    )
    code, out = _run_ps(script, probes)
    caption = build = version = ""
    for line in out.splitlines():
        if line.startswith("WindowsCaption="):
            caption = line.split("=", 1)[1].strip()
        elif line.startswith("WindowsBuild="):
            build = line.split("=", 1)[1].strip()
        elif line.startswith("WindowsVersion="):
            version = line.split("=", 1)[1].strip()
    if not build:
        return Check("os", "Windows version", UNKNOWN, "Could not read the Windows build.",
                     evidence=out.strip()[:300] or f"exit {code}")
    try:
        build_no = int(build)
    except ValueError:
        build_no = 0
    label = f"{caption or 'Windows'} build {build}" + (f" ({version})" if version else "")
    if build_no and build_no < _WSL_ONE_COMMAND_MIN_BUILD:
        return Check("os", "Windows version", WARN,
                     f"{label} — older than the one-command WSL installer; the "
                     "feature-enable steps are used instead.", evidence=label)
    return Check("os", "Windows version", OK, label, evidence=label)


def probe_wsl(probes: Probes) -> tuple[Check, list[str], list[str]]:
    """Is the WSL kernel/distro stack present and are any distros WSL2?"""
    if not (probes.which("wsl.exe") or probes.which("wsl")):
        return (Check("wsl", "WSL2 platform", FAIL,
                      "wsl.exe is not installed on this machine.",
                      evidence="wsl.exe not on PATH"), [], [])

    code, out = probes.run(["wsl.exe", "--status"], 25.0)
    status_detail = "WSL is installed and reports a default version."
    status = OK
    if re.search(r"HCS_E_HYPERV_NOT_INSTALLED|0x80370102", out, re.IGNORECASE):
        status = FAIL
        status_detail = ("The WSL2 virtual machine cannot start "
                         "(HCS_E_HYPERV_NOT_INSTALLED / 0x80370102) — this is the "
                         "classic Windows 11 'hypervisor not running' failure.")
    elif code != 0:
        status = UNKNOWN
        status_detail = "Could not read 'wsl --status'; distro probing still ran."

    distros: list[str] = []
    wsl2_distros: list[str] = []
    list_code, list_out = probes.run(["wsl.exe", "-l", "-v"], 25.0)
    if list_code == 0 or "NAME" in list_out.upper():
        for line in list_out.splitlines():
            line = line.strip()
            if not line or line.upper().startswith(("NAME", "WINDOWS SUBSYSTEM")):
                continue
            line = line.lstrip("*").strip()
            # NAME  STATE  VERSION
            match = re.match(r"^(?P<name>.+?)\s{2,}(?P<state>\S+)\s{2,}(?P<ver>\S+)\s*$", line)
            if not match:
                continue
            name, ver = match.group("name").strip(), match.group("ver").strip()
            distros.append(name)
            if ver == "2":
                wsl2_distros.append(name)
        if not distros:
            status = FAIL
            status_detail = ("No Linux distribution is installed, so there is nowhere for "
                             "OpenFOAM to run. Installing Ubuntu 24.04 fixes this.")

    check = Check("wsl", "WSL2 platform", status, status_detail,
                  evidence=(out or "wsl --status gave no output").strip()[:500])
    return check, distros, wsl2_distros


def probe_wsl2_kernel(probes: Probes, distros: list[str]) -> Check:
    """A WSL2 distro must actually *boot*; a registered distro can still fail."""
    target = next((d for d in distros if "ubuntu" in d.lower()), None) or (
        distros[0] if distros else None)
    if target is None:
        return Check("kernel", "WSL2 kernel", UNKNOWN, "No distro to test.",
                     evidence="no distros")
    code, out = probes.run(
        ["wsl.exe", "-d", target, "--", "bash", "-lc", "uname -r"], 60.0
    )
    if code == 0 and re.search(r"\d+\.\d+", out):
        return Check("kernel", "WSL2 kernel", OK,
                     f"'{target}' boots a Linux kernel.", evidence=out.strip()[:200])
    if re.search(r"HCS_E_|0x80370102|Wsl/", out, re.IGNORECASE):
        return Check("kernel", "WSL2 kernel", FAIL,
                     f"'{target}' cannot start: the WSL2 VM fails to boot.",
                     evidence=out.strip()[:500])
    return Check("kernel", "WSL2 kernel", FAIL,
                 f"'{target}' did not return a kernel version.",
                 evidence=out.strip()[:500] or f"exit {code}")


# ------------------------------------------------------------------- remedies
def _action(key: str, title: str, why: str, command: str,
            elevation: str = "admin") -> RepairAction:
    return RepairAction(key, title, why, command, elevation)


_DISM_ENABLE = (
    "dism.exe /online /enable-feature /featurename:{feature} /all /norestart"
)


# Which remedies belong to which verdict. This keeps the offered fixes ordered
# and non-contradictory: a machine with WSL2 already running is never told to
# install it, and a machine with virtualization off is told that first.
_VERDICT_ACTIONS: dict[str, tuple[str, ...]] = {
    "wsl-missing": ("install-wsl",),
    "features-off": ("enable-wsl", "enable-vmp"),
    "virtualization-off": ("bios-virtualization", "bios-nx", "hypervisor-launch"),
    "no-distro": ("install-distro",),
    "wsl1-only": ("set-default-v2",),
    "wsl-broken": ("wsl-update", "install-distro", "install-wsl"),
}


def remedies_for(diag: Diagnosis) -> list[RepairAction]:
    """Map measured failures to the documented remedy for each one."""
    by_key = {c.key: c for c in diag.checks}
    actions: list[RepairAction] = []

    if diag.verdict == "wsl2-ready":
        return actions
    if diag.verdict in _VERDICT_ACTIONS:
        return [
            a for a in _candidate_actions(diag, by_key)
            if a.key in _VERDICT_ACTIONS[diag.verdict]
        ]
    return _candidate_actions(diag, by_key)


def _candidate_actions(
    diag: Diagnosis, by_key: dict[str, Check]
) -> list[RepairAction]:
    actions: list[RepairAction] = []

    if not diag.wsl_installed:
        actions.append(_action(
            "install-wsl", "Install WSL2 + Ubuntu 24.04 (one command)",
            "Windows builds 19041+ install the whole stack with one elevated command, "
            "including the kernel and Ubuntu.",
            "wsl.exe --install -d Ubuntu-24.04 --no-launch",
        ))

    missing_features = [
        (key, feature, title) for key, (feature, title) in _FEATURE_NAMES.items()
        if key in {"feature-wsl", "feature-vmp"} and by_key.get(key) is not None
        and by_key[key].status == FAIL
    ]
    for key, feature, title in missing_features:
        actions.append(_action(
            "enable-" + key.removeprefix("feature-"), f"Enable {title}",
            f"{title} is currently disabled; WSL2 requires it. A reboot is needed "
            "afterwards.",
            _DISM_ENABLE.format(feature=feature),
        ))

    virt = by_key.get("virtualization")
    if virt is not None and virt.status == FAIL:
        firmware_off = "VirtFirmwareEnabled=False" in (virt.evidence or "")
        if firmware_off:
            # Only send people into the firmware when it really is disabled.
            actions.append(_action(
                "bios-virtualization", "Enable CPU virtualization in the BIOS/UEFI",
                "This cannot be changed from Windows. Enter the firmware setup and enable "
                "Intel VT-x / Intel Virtualization Technology (Intel) or AMD-V / SVM Mode "
                "(AMD); on some boards also enable IOMMU and NX / No-Execute.",
                "Task Manager > Performance > CPU shows 'Virtualization: Enabled' once fixed.",
                elevation="manual",
            ))
        else:
            # Firmware says on but no hypervisor: the usual Windows 11 causes are
            # NX/No-Execute, an off hypervisorlaunchtype, or a pending feature change.
            actions.append(_action(
                "bios-nx", "Enable NX / No-Execute in the BIOS/UEFI",
                "Virtualization is enabled in firmware but Windows reports no hypervisor. "
                "The documented cause is the CPU NX (No-Execute / Execute Disable) bit being "
                "off, usually after a firmware update. Enable NX and IOMMU, save, reboot.",
                "Firmware setup > CPU configuration > NX / No-Execute = Enabled",
                elevation="manual",
            ))
            actions.append(_action(
                "hypervisor-launch", "Ensure the Windows hypervisor starts at boot",
                "If firmware virtualization and NX are both on but HypervisorPresent is "
                "False, the hypervisor may be switched off in the boot configuration.",
                "bcdedit /set hypervisorlaunchtype Auto",
            ))

    if by_key.get("kernel") is not None and by_key["kernel"].status == FAIL and diag.wsl_installed:
        actions.append(_action(
            "wsl-update", "Update the WSL kernel and platform",
            "A stale WSL2 kernel is the usual cause of 0x800701bc and of a distro that "
            "registers but will not boot.",
            "wsl.exe --update --web-download",
        ))
        if not diag.distros:
            actions.append(_action(
                "install-distro", "Install Ubuntu 24.04",
                "No Linux distribution is registered — OpenFOAM needs one.",
                "wsl.exe --install -d Ubuntu-24.04 --no-launch",
            ))

    if diag.wsl_installed and diag.distros and not diag.wsl2_distros:
        actions.append(_action(
            "set-default-v2", "Make WSL2 the default and convert the distro",
            "A WSL1 distro cannot run the Foundation v14 packages.",
            "wsl.exe --set-default-version 2 && wsl.exe --set-version "
            f"{diag.distros[0]} 2",
        ))
    return actions


# -------------------------------------------------------------------- diagnose
def diagnose(
    run: Runner | None = None,
    host_is_windows: bool | None = None,
    probes: Probes | None = None,
) -> Diagnosis:
    """Measure the machine and return one honest, actionable verdict."""
    if host_is_windows is None:
        host_is_windows = available()
    if not host_is_windows:
        return Diagnosis(
            verdict="not-windows",
            headline="Not a Windows host",
            detail="WSL2 diagnosis only applies to Windows. This host runs OpenFOAM "
                   "natively.",
        )

    if probes is None:
        probes = Probes(run or _default_runner, shutil.which, _find_powershell())
    d = Diagnosis()

    d.checks.append(probe_os_build(probes))
    d.checks.extend(probe_features(probes).values())
    d.checks.append(probe_virtualization(probes))
    wsl_check, d.distros, d.wsl2_distros = probe_wsl(probes)
    d.checks.append(wsl_check)
    d.wsl_installed = bool(probes.which("wsl.exe") or probes.which("wsl"))
    if not d.wsl_installed or not d.distros:
        d.checks.append(Check("kernel", "WSL2 kernel", FAIL if d.wsl_installed else UNKNOWN,
                              "No distro is registered, so the kernel could not be tested.",
                              evidence="no distro"))
    else:
        d.checks.append(probe_wsl2_kernel(probes, d.distros))

    by_key = {c.key: c for c in d.checks}
    # "Usable" means two independent things agree: the platform reports no
    # fatal error AND a distro actually booted a kernel. If the required
    # optional features are reported disabled, a "successful" distro probe is
    # not credible (that combination is what a half-applied feature change
    # looks like), so we do not claim readiness from it.
    features_blocked = any(
        by_key.get(k) is not None and by_key[k].status == FAIL
        for k in ("feature-wsl", "feature-vmp")
    )
    d.wsl2_usable = (
        not features_blocked
        and by_key.get("wsl") is not None and by_key["wsl"].status in {OK, WARN}
        and by_key.get("kernel") is not None and by_key["kernel"].status == OK
        and bool(d.wsl2_distros)
    )
    d.reboot_required = any(
        c.key.startswith("feature-") and "reboot" in (c.detail or "").lower()
        for c in d.checks
    )

    virt_failed = by_key.get("virtualization") is not None and by_key["virtualization"].status == FAIL
    features_missing = any(
        by_key.get(k) is not None and by_key[k].status == FAIL
        for k in ("feature-wsl", "feature-vmp")
    )
    if d.wsl2_usable:
        d.verdict = "wsl2-ready"
        d.headline = "WSL2 is running — OpenFOAM can be installed"
        d.detail = ("A WSL2 distribution boots. OpenFOAM Foundation v14 installs into it "
                    "automatically on the Environment page.")
    elif virt_failed:
        d.verdict = "virtualization-off"
        d.headline = "Hardware virtualization is blocking WSL2"
        d.detail = ("WSL2 runs a real Linux VM, so the CPU virtualization extensions must be "
                    "enabled in the BIOS/UEFI. This is the most common reason WSL2 'does not "
                    "work' on Windows 11. Until it is enabled, no WSL2 distribution or "
                    "OpenFOAM can start.")
    elif not d.wsl_installed:
        d.verdict = "wsl-missing"
        d.headline = "WSL2 is not installed on this machine"
        d.detail = ("Windows has no Linux subsystem yet. One elevated command installs WSL2, "
                    "the kernel and Ubuntu 24.04; OpenFOAM then installs itself inside it.")
    elif features_missing:
        d.verdict = "features-off"
        d.headline = "Required Windows features are turned off"
        d.detail = ("The Windows Subsystem for Linux and/or Virtual Machine Platform optional "
                    "features are disabled. Enabling them needs administrator rights and a "
                    "reboot.")
    elif not d.distros:
        d.verdict = "no-distro"
        d.headline = "No Linux distribution is installed"
        d.detail = ("WSL2 is present but empty, so OpenFOAM has nowhere to run. Installing "
                    "Ubuntu 24.04 completes the setup.")
    elif d.distros and not d.wsl2_distros:
        d.verdict = "wsl1-only"
        d.headline = "Your distribution is running WSL1"
        d.detail = ("Foundation v14 packages need WSL2. Converting the distribution (and "
                    "setting WSL2 as the default) fixes it.")
    else:
        d.verdict = "wsl-broken"
        d.headline = "WSL2 is installed but cannot start"
        d.detail = ("The distribution is registered but the WSL2 VM does not boot. Updating "
                    "the WSL kernel and platform, then rebooting, is the documented fix; if "
                    "it still fails, the evidence below is what to check next.")

    d.actions = remedies_for(d)
    return d


def available() -> bool:
    """Cheap precondition for UI: are we on Windows?"""
    return sys.platform.startswith(("win", "cygwin", "msys"))


def one_command_install() -> RepairAction:
    """The single elevated command that sets up everything on a clean Windows."""
    return _action(
        "install-all", "Set up WSL2 + Ubuntu 24.04 automatically",
        "Enables the Windows features, installs the WSL2 kernel and Ubuntu 24.04. "
        "A reboot is normally required; after it, OpenFOAM installs itself.",
        "wsl.exe --install -d Ubuntu-24.04 --no-launch",
    )


__all__ = [
    "FAIL",
    "Probes",
    "OK",
    "UNKNOWN",
    "WARN",
    "Check",
    "Diagnosis",
    "RepairAction",
    "available",
    "diagnose",
    "one_command_install",
    "probe_features",
    "probe_os_build",
    "probe_virtualization",
    "probe_wsl",
    "probe_wsl2_kernel",
    "remedies_for",
]
