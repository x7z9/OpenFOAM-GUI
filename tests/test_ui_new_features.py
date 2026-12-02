"""UI tests for the Windows setup page, notification bell/page and branding."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
except Exception as exc:  # Qt cannot load here
    pytest.skip(f"PySide6/Qt not available: {exc}", allow_module_level=True)

from openfoam_gui.core import branding, wsl_doctor  # noqa: E402
from openfoam_gui.core.wsl_doctor import Diagnosis, Probes  # noqa: E402


# ------------------------------------------------------------------- branding
def test_app_icon_has_all_sizes_for_crisp_taskbar():
    icon = branding.app_icon()
    assert not icon.isNull()
    sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
    for expected in (16, 24, 32, 48, 256):
        assert (expected, expected) in sizes


def test_logo_renders_visible_pixels_at_every_size():
    """A mark that renders blank is worse than no mark."""
    for size in (16, 32, 128):
        image = branding.logo_image(size)
        assert not image.isNull()
        # At least some pixels must be painted (alpha > 0 somewhere).
        opaque = any(
            image.pixelColor(x, y).alpha() > 0
            for x in range(0, size, max(1, size // 8))
            for y in range(0, size, max(1, size // 8))
        )
        assert opaque, f"logo at {size}px is blank"


def test_icon_assets_are_generated_and_committed():
    assets = branding.assets_dir()
    assert (assets / "openfoam-gui.ico").is_file()
    for size in (16, 32, 48, 256):
        assert (assets / f"app-{size}.png").is_file()


def test_ico_is_a_valid_container():
    data = (branding.assets_dir() / "openfoam-gui.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"  # ICO magic
    count = int.from_bytes(data[4:6], "little")
    assert count >= 5


def test_window_sets_its_own_icon_and_brand_title():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    try:
        assert not win.windowIcon().isNull()
        assert "OpenFOAM GUI" in win.windowTitle()
    finally:
        win.close()
        win.deleteLater()


# ---------------------------------------------------------------- navigation
def test_notifications_page_exists_and_is_ordered_before_settings():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    try:
        assert "notifications" in win.pages
        order = win.page_order
        assert order.index("notifications") < order.index("settings")
    finally:
        win.close()
        win.deleteLater()


def test_windows_page_only_exists_on_windows_hosts():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    try:
        present = "windows" in win.pages
        assert present == bool(win.ctx.host.is_windows)
        # A nav entry must exist exactly when the page does.
        assert ("windows" in win.nav._buttons) == present
    finally:
        win.close()
        win.deleteLater()


def test_bell_reflects_unread_notifications():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    try:
        win.ctx.notifications.clear()
        assert "🔔" in win.bell.text()
        win.ctx.notify("Solver finished", level="success", source="run")
        _app.processEvents()
        assert win.bell.text().strip().endswith("1")
        win.ctx.notify("Install failed", level="error", source="environment")
        _app.processEvents()
        assert win.bell.text().strip().endswith("2")
        win.ctx.notifications.mark_all_read()
        win.bell.refresh()
        assert not win.bell.text().strip().endswith("2")
    finally:
        win.ctx.notifications.clear()
        win.close()
        win.deleteLater()


# ------------------------------------------------------------ windows doctor
def _fake_windows_probes() -> Probes:
    """A Windows 11 host whose only blocker is firmware virtualization."""

    def run(argv, timeout):  # noqa: ARG001
        joined = " ".join(argv)
        if "Win32_ComputerSystem" in joined:
            return 0, ("HypervisorPresent=False\nVirtFirmwareEnabled=False\n"
                       "VMMonitorModeExtensions=False")
        if "Win32_OperatingSystem" in joined:
            return 0, "WindowsCaption=Microsoft Windows 11 Home\nWindowsBuild=26100"
        if "Get-WindowsOptionalFeature" in joined:
            return 0, ("Microsoft-Windows-Subsystem-Linux=Enabled\n"
                       "VirtualMachinePlatform=Enabled")
        if "wsl.exe -l -v" in joined:
            return 0, "  NAME         STATE    VERSION\n* Ubuntu-24.04  Stopped  2"
        if "uname -r" in joined:
            return 1, "HCS_E_HYPERV_NOT_INSTALLED"
        if "wsl.exe --status" in joined:
            return 1, "Error code: HCS_E_HYPERV_NOT_INSTALLED"
        return 0, ""

    return Probes(run=run, which=lambda n: f"C:\\Windows\\System32\\{n}",
                  powershell="powershell.exe")


def test_windows_page_renders_a_real_diagnosis():
    """The page must show measured checks, not a generic 'WSL broken' text."""
    from openfoam_gui.ui.pages.windows_setup import WindowsSetupPage

    class Ctx:
        host = type("H", (), {"is_windows": True, "kind": "windows"})()

        class signals:
            navigate_to = type("S", (), {"emit": staticmethod(lambda *_: None)})()

        @staticmethod
        def notify(*_a, **_k):
            return None

        bridge = None

    page = WindowsSetupPage(Ctx())
    diag = wsl_doctor.diagnose(probes=_fake_windows_probes(), host_is_windows=True)
    page._render(diag)

    assert page.table.rowCount() == len(diag.checks)
    assert "virtualization" in page.headline_label.text().lower()
    # A blocking BIOS step is offered, and it is not an auto-runnable one.
    assert page.actions_layout.count() >= 1
    # isVisible() is False for an unshown parent window, so assert the state the
    # page set: the "run the check" placeholder must be hidden. (A blocking fix
    # was found, so a hint is shown.)
    assert page.empty_actions.isHidden()


def test_windows_page_diagnosis_offers_actions_to_copy():
    from openfoam_gui.ui.pages.windows_setup import WindowsSetupPage

    class Ctx:
        host = type("H", (), {"is_windows": True, "kind": "windows"})()

        class signals:
            navigate_to = type("S", (), {"emit": staticmethod(lambda *_: None)})()

        @staticmethod
        def notify(*_a, **_k):
            return None

        bridge = None

    page = WindowsSetupPage(Ctx())
    diag = Diagnosis(verdict="wsl2-ready", headline="Ready", detail="ok",
                     wsl2_usable=True)
    page._render(diag)
    assert not page.copy_button.isEnabled()
    assert not page.empty_actions.isHidden()


def test_user_symptom_mapping_covers_every_windows_failure():
    from openfoam_gui.ui.pages.windows_setup import looks_like_the_user_symptom

    for verdict in ("virtualization-off", "features-off", "wsl-broken",
                    "wsl-missing", "no-distro", "wsl1-only"):
        assert looks_like_the_user_symptom(Diagnosis(verdict=verdict))
    assert not looks_like_the_user_symptom(Diagnosis(verdict="wsl2-ready"))


# --------------------------------------------------------- embedded generator
def test_generator_offers_an_embedded_view_with_an_honest_fallback():
    from openfoam_gui.ui.main_window import MainWindow
    from openfoam_gui.ui.pages.generator import webengine_available

    win = MainWindow()
    try:
        page = win.pages["generator"]
        assert page.embed_button.text() in {"Open embedded", "Open in browser"}
        if not webengine_available():
            assert page.embed_button.text() == "Open in browser"
    finally:
        win.close()
        win.deleteLater()
