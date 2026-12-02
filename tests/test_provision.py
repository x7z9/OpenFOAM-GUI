"""Automatic provisioning of OpenFOAM Foundation v14 — plan logic & packaging hooks."""

from __future__ import annotations

import os
import shutil
import sys

import pytest

from openfoam_gui.core import provision
from openfoam_gui.core.openfoam import TargetEnvironment
from openfoam_gui.core.settings import Settings, SettingsStore


@pytest.fixture(autouse=True)
def _enable_auto_provision(monkeypatch):
    # conftest sets this to protect developer machines — clear it so plan logic is tested.
    monkeypatch.delenv(provision.ENV_DISABLE_AUTO_PROVISION, raising=False)
    # Provision-plan tests model a regular desktop-user session, even under root CI.
    if hasattr(os, "geteuid"):
        monkeypatch.setattr(os, "geteuid", lambda: 1000)


# ------------------------------------------------------------ provision_script
def test_provision_script_is_official_and_self_contained():
    script = provision.provision_script()
    # Exactly the Foundation's repository and signing key, nothing else.
    assert "https://dl.openfoam.org/gpg.key" in script
    assert "http://dl.openfoam.org/ubuntu main dev" in script
    assert "--timeout=30 --tries=3" in script
    assert "Acquire::http::Timeout=30" in script
    assert "install -y openfoam14" in script
    # No other package sources or mirrors are ever added.
    for forbidden in ("openfoam.com", "deb [arch=amd64] http://archive.ubuntu.com", "ppa:", "snap"):
        assert forbidden not in script


def test_provision_script_requires_bash_set_e():
    assert provision.provision_script().startswith("set -e")


# ------------------------------------------------------------------ linux plan
def test_linux_plan_prefers_pkexec(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: {
        "pkexec": "/usr/bin/pkexec", "bash": "/bin/bash", "sudo": "/usr/bin/sudo",
    }.get(name))
    monkeypatch.setattr(provision, "_sudo_noninteractive", lambda: True)
    plan = provision.provision_plan(TargetEnvironment("linux"))
    assert plan.supported
    assert plan.elevation == "pkexec"
    assert plan.argv is not None and plan.argv[0] == "/usr/bin/pkexec"
    assert "openfoam14" in plan.argv[-1]


def test_linux_plan_falls_back_to_passwordless_sudo(monkeypatch):
    def fake_which(name):
        return {"bash": "/bin/bash", "sudo": "/usr/bin/sudo"}.get(name)  # no pkexec

    monkeypatch.setattr(shutil, "which", fake_which)
    monkeypatch.setattr(provision, "_sudo_noninteractive", lambda: True)
    plan = provision.provision_plan(TargetEnvironment("linux"))
    assert plan.supported and plan.elevation == "sudo-n"
    assert plan.argv is not None and plan.argv[:3] == ["sudo", "-n", "/bin/bash"]


def test_linux_plan_uses_password_prompt_when_sudo_needs_auth(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: {
        "bash": "/bin/bash", "sudo": "/usr/bin/sudo",
    }.get(name))
    monkeypatch.setattr(provision, "_sudo_noninteractive", lambda: False)
    plan = provision.provision_plan(TargetEnvironment("linux"))
    assert plan.supported and plan.elevation == "sudo-prompt"
    assert plan.argv is not None
    assert plan.argv[:4] == ["/usr/bin/sudo", "-S", "-p", ""]
    assert "openfoam14" in plan.argv[-1]


def test_linux_plan_honest_when_no_elevation_route(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: {"bash": "/bin/bash"}.get(name))
    monkeypatch.setattr(provision, "_sudo_noninteractive", lambda: False)
    plan = provision.provision_plan(TargetEnvironment("linux"))
    assert not plan.supported and plan.argv is None
    assert "administrator authorization" in plan.reason


# -------------------------------------------------------------------- wsl plan
def test_wsl_plan_uses_root_without_password(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/wsl.exe" if name == "wsl.exe" else None)
    plan = provision.provision_plan(TargetEnvironment("wsl", distro="Ubuntu-24.04"))
    assert plan.supported and plan.elevation == "wsl-root"
    argv = plan.argv
    assert argv is not None
    assert argv[:4] == ["wsl.exe", "-d", "Ubuntu-24.04", "-u"]
    assert "root" in argv
    assert "sudo" not in argv  # never needs a password: root inside WSL
    assert "openfoam14" in argv[-1]


def test_wsl_plan_needs_a_distro(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/wsl.exe" if name == "wsl.exe" else None)
    plan = provision.provision_plan(TargetEnvironment("wsl", distro=None))
    assert not plan.supported
    assert "wsl --install" in plan.reason


def test_wsl_plan_honest_when_wsl_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    plan = provision.provision_plan(TargetEnvironment("wsl", distro="Ubuntu-24.04"))
    assert not plan.supported and "wsl.exe" in plan.reason


# -------------------------------------------------------------------- opt-out
def test_auto_provision_disabled_via_env(monkeypatch):
    monkeypatch.setenv(provision.ENV_DISABLE_AUTO_PROVISION, "1")
    assert provision.auto_provision_disabled()
    plan = provision.provision_plan(TargetEnvironment("linux"))
    assert not plan.supported
    monkeypatch.delenv(provision.ENV_DISABLE_AUTO_PROVISION)
    assert not provision.auto_provision_disabled()


def test_auto_provision_honors_system_opt_out_without_sourcing_shell(monkeypatch, tmp_path):
    monkeypatch.setattr(provision.sys, "platform", "linux")
    defaults = tmp_path / "openfoam-gui"
    defaults.write_text("# admin setting\nAUTO_INSTALL_OPENFOAM='0'\n", encoding="utf-8")
    monkeypatch.setattr(provision, "SYSTEM_DEFAULTS_FILE", defaults)

    assert provision.auto_provision_disabled()


def test_settings_default_enables_auto_provision_and_roundtrips(tmp_path):
    s = Settings()
    assert s.auto_provision_openfoam is True
    store = SettingsStore(tmp_path / "settings.json")
    s.auto_provision_openfoam = False
    store.save(s)
    loaded = store.load()
    assert loaded.auto_provision_openfoam is False


# --------------------------------------------------------------- packaging
def test_deb_postinst_defers_provisioning_until_package_manager_is_idle():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    postinst = os.path.join(root, "packaging", "linux", "postinst")
    build = os.path.join(root, "packaging", "linux", "build_deb.sh")
    assert os.path.isfile(postinst)
    assert os.access(postinst, os.X_OK)
    with open(postinst, encoding="utf-8") as fh:
        body = fh.read()
    assert "AUTO_INSTALL_OPENFOAM" in body       # explicit opt-out honored
    assert "\napt-get " not in body               # never nest apt inside dpkg postinst
    assert "WM_PROJECT_VERSION" in body          # if installed, verify actual v14 runtime
    assert "first launched" in body               # first-run auto-provision contract
    with open(build, encoding="utf-8") as fh:
        assert fh.read().count("DEBIAN/postinst") >= 2


@pytest.mark.skipif(sys.platform.startswith("win"), reason="POSIX postinst")
def test_postinst_syntax_is_valid():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    postinst = os.path.join(root, "packaging", "linux", "postinst")
    assert shutil.which("sh") is not None
    import subprocess

    proc = subprocess.run(["sh", "-n", postinst], capture_output=True, check=False)
    assert proc.returncode == 0
