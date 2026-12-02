"""Tests for the WSL2 doctor: every Windows 11 failure mode maps to a fix.

The doctor reads real Windows state, so these tests drive it with fake probes
that reproduce the documented output of each failure
(HCS_E_HYPERV_NOT_INSTALLED, disabled optional features, WSL1-only distros,
missing distros...). What is verified is the *decision*: the right verdict, the
right remedy, and — the honesty rule — that unmeasured facts are reported
``unknown`` and never ``ok``.
"""

from __future__ import annotations

from openfoam_gui.core import wsl_doctor
from openfoam_gui.core.wsl_doctor import (
    FAIL,
    OK,
    UNKNOWN,
    Probes,
    diagnose,
    probe_features,
    probe_virtualization,
)

PS = "powershell.exe"

CIM = "Win32_ComputerSystem"
OS_CIM = "Win32_OperatingSystem"


def _runner(responses: dict[str, tuple[int, str]]):
    """Answer by matching a distinctive fragment of the argv."""

    def run(argv, timeout):  # noqa: ARG001 - must match the Runner signature
        joined = " ".join(argv)
        # Longest matching needle wins: several scripts query CIM classes, and a
        # generic 'Win32_ComputerSystem' must not shadow a specific one.
        matches = [k for k in responses if k in joined]
        if not matches:
            return 0, ""
        return responses[max(matches, key=len)]

    return run


def _probes(responses: dict[str, tuple[int, str]], has_wsl: bool = True) -> Probes:
    return Probes(
        run=_runner(responses),
        which=lambda name: f"C:\\Windows\\System32\\{name}" if has_wsl else None,
        powershell=PS,
    )


def _virt(hypervisor: bool, firmware: bool, vmx: bool | None = None) -> dict:
    vmx = firmware if vmx is None else vmx
    return {
        CIM: (0, f"HypervisorPresent={hypervisor}\n"
                 f"VirtFirmwareEnabled={firmware}\n"
                 f"VMMonitorModeExtensions={vmx}")
    }


# --------------------------------------------------------------- probe results
def test_virtualization_off_in_bios_blocks_wsl2():
    check = probe_virtualization(_probes(_virt(False, False)))
    assert check.status == FAIL
    assert check.blocking
    assert "BIOS" in check.detail or "UEFI" in check.detail


def test_virtualization_enabled_reports_ok_with_evidence():
    check = probe_virtualization(_probes(_virt(True, True)))
    assert check.status == OK
    assert "HypervisorPresent=True" in check.evidence


def test_unreadable_virtualization_is_unknown_not_ok():
    """Honesty: no measurement must never be reported as success."""
    check = probe_virtualization(_probes({CIM: (1, "")}))
    assert check.status == UNKNOWN
    assert not check.blocking


def test_firmware_on_but_hypervisor_absent_is_still_a_failure():
    check = probe_virtualization(_probes(_virt(False, True)))
    assert check.status == FAIL
    assert "NX" in check.detail or "hypervisor" in check.detail.lower()


def test_disabled_features_are_detected():
    probes = _probes({"Get-WindowsOptionalFeature": (
        0,
        "Microsoft-Windows-Subsystem-Linux=Disabled\n"
        "VirtualMachinePlatform=Enabled\n"
        "HypervisorPlatform=Disabled",
    )})
    checks = probe_features(probes)
    assert checks["feature-wsl"].status == FAIL
    assert checks["feature-vmp"].status == OK
    assert checks["feature-whp"].status == FAIL


def test_unknown_feature_state_is_not_reported_as_ok():
    checks = probe_features(_probes({"Get-WindowsOptionalFeature": (0, "")}))
    assert all(c.status == UNKNOWN for c in checks.values())


def test_missing_powershell_is_unknown_not_ok():
    probes = Probes(run=_runner({}), which=lambda n: f"x\\{n}", powershell=None)
    check = probe_virtualization(probes)
    assert check.status == UNKNOWN


# ------------------------------------------------------------ whole diagnoses
def _machine() -> dict[str, tuple[int, str]]:
    """A healthy Windows 11 host with a bootable Ubuntu WSL2 distro."""
    responses = _virt(True, True)
    responses.update({
        OS_CIM: (0, "WindowsCaption=Microsoft Windows 11 Pro\nWindowsBuild=22631\nWindowsVersion=10.0.22631"),
        "Get-WindowsOptionalFeature": (
            0,
            "Microsoft-Windows-Subsystem-Linux=Enabled\n"
            "VirtualMachinePlatform=Enabled\n"
            "HypervisorPlatform=Enabled",
        ),
        "wsl.exe --status": (0, "Default Distribution: Ubuntu-24.04\nDefault Version: 2"),
        "wsl.exe -l -v": (0, "  NAME            STATE      VERSION\n"
                             "* Ubuntu-24.04    Running    2"),
        "uname -r": (0, "6.6.87.2-microsoft-standard-WSL2"),
    })
    return responses


def test_healthy_machine_is_reported_ready():
    diag = diagnose(probes=_probes(_machine()), host_is_windows=True)
    assert diag.verdict == "wsl2-ready"
    assert diag.wsl2_usable
    assert diag.is_healthy
    assert not diag.blocking_checks
    assert diag.actions == []


def test_windows11_hypervisor_failure_gets_bios_action_not_a_guess():
    """The headline Windows 11 bug: features on, hypervisor not running."""
    responses = _machine()
    responses.update(_virt(False, False))
    hcs = ("WSL2 is not supported with your current machine configuration. "
           "Error code: Wsl/Service/CreateInstance/CreateVm/HCS/HCS_E_HYPERV_NOT_INSTALLED")
    responses["wsl.exe --status"] = (1, hcs)
    responses["uname -r"] = (1, hcs)

    diag = diagnose(probes=_probes(responses), host_is_windows=True)

    assert diag.verdict == "virtualization-off"
    assert not diag.wsl2_usable
    keys = {a.key for a in diag.actions}
    assert "bios-virtualization" in keys
    assert any(a.elevation == "manual" for a in diag.actions)
    assert "BIOS" in diag.detail or "UEFI" in diag.detail


def test_hcs_error_with_firmware_enabled_points_at_hypervisor_launch():
    responses = _machine()
    responses.update(_virt(False, True))
    responses["wsl.exe --status"] = (1, "Error code: HCS_E_HYPERV_NOT_INSTALLED")
    responses["uname -r"] = (1, "Error code: HCS_E_HYPERV_NOT_INSTALLED")
    diag = diagnose(probes=_probes(responses), host_is_windows=True)
    commands = " ".join(a.command for a in diag.actions)
    assert "bcdedit" in commands
    # Firmware virtualization is already ON, so we must not send the user into
    # the BIOS for the wrong setting: the NX/No-Execute hint is the right one.
    keys = {a.key for a in diag.actions}
    assert "bios-virtualization" not in keys
    assert "bios-nx" in keys


def test_wsl_not_installed_offers_the_one_command_install():
    responses = _machine()
    for key in ("wsl.exe --status", "wsl.exe -l -v"):
        responses[key] = (1, "wsl.exe not found")
    diag = diagnose(probes=_probes(responses, has_wsl=False), host_is_windows=True)
    assert diag.verdict == "wsl-missing"
    assert not diag.wsl_installed
    assert any(a.key == "install-all" or a.key == "install-wsl" for a in diag.actions)


def test_no_distro_is_its_own_verdict_with_an_install_action():
    responses = _machine()
    responses["wsl.exe -l -v"] = (0, "Windows Subsystem for Linux has no installed distributions.")
    responses["uname -r"] = (1, "no distro")
    diag = diagnose(probes=_probes(responses), host_is_windows=True)
    assert diag.verdict == "no-distro"
    assert not diag.is_healthy
    assert any("Ubuntu" in a.command for a in diag.actions)


def test_wsl1_only_distro_is_detected_and_convertible():
    responses = _machine()
    responses["wsl.exe -l -v"] = (0, "  NAME    STATE     VERSION\n* Ubuntu  Stopped   1")
    diag = diagnose(probes=_probes(responses), host_is_windows=True)
    assert diag.verdict == "wsl1-only"
    assert not diag.wsl2_usable
    assert any("--set-version" in a.command for a in diag.actions)


def test_stale_kernel_gets_wsl_update_action():
    responses = _machine()
    responses["uname -r"] = (1, "WslRegisterDistribution failed with error: 0x800701bc")
    diag = diagnose(probes=_probes(responses), host_is_windows=True)
    assert diag.verdict == "wsl-broken"
    assert any(a.key == "wsl-update" for a in diag.actions)


def test_disabled_features_verdict_wins_over_other_noise():
    responses = _machine()
    responses["Get-WindowsOptionalFeature"] = (
        0,
        "Microsoft-Windows-Subsystem-Linux=Disabled\n"
        "VirtualMachinePlatform=Disabled\n"
        "HypervisorPlatform=Disabled",
    )
    diag = diagnose(probes=_probes(responses), host_is_windows=True)
    assert diag.verdict == "features-off"
    keys = {a.key for a in diag.actions}
    assert {"enable-wsl", "enable-vmp"} <= keys
    assert "dism.exe" in " ".join(a.command for a in diag.actions)


def test_diagnosis_serialises_for_json_transport():
    diag = diagnose(probes=_probes(_machine()), host_is_windows=True)
    payload = diag.as_dict()
    assert payload["verdict"] == "wsl2-ready"
    assert isinstance(payload["checks"], list) and payload["checks"]
    assert all({"key", "status", "title"} <= set(c) for c in payload["checks"])


def test_non_windows_host_is_not_diagnosed():
    diag = diagnose(host_is_windows=False)
    assert diag.verdict == "not-windows"
    assert diag.actions == []


def test_one_command_install_is_a_single_elevated_action():
    action = wsl_doctor.one_command_install()
    assert action.elevation == "admin"
    assert "wsl.exe --install" in action.command
    assert "Ubuntu" in action.command
