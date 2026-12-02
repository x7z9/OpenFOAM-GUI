"""The screenshot capture must never depict an unverified runtime.

Kept out of ``test_ui_smoke`` (which skips on hosts without libGL) because the
guard itself is pure logic and must run everywhere.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from openfoam_gui.core.openfoam import DetectionReport, TargetEnvironment

ROOT = Path(__file__).resolve().parents[1]


def _script_module():
    spec = importlib.util.spec_from_file_location(
        "take_screenshots_under_test", ROOT / "scripts" / "take_screenshots.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _FakeCtx:
    def __init__(self, report):
        self.detection = report

    def set_detection(self, report):
        self.detection = report

    def set_case(self, _path):
        pass

    def environment_ready(self):
        return bool(
            self.detection and self.detection.v14_ok and not self.detection.missing_tools
        )


class _FakeWindow:
    def __init__(self, report, badge="● v14 not detected"):
        self.ctx = _FakeCtx(report)
        self.env_badge = type("B", (), {"text": lambda self: badge})()


def test_screenshot_capture_refuses_an_unverified_host(tmp_path, monkeypatch):
    import openfoam_gui.core.openfoam as core_openfoam

    module = _script_module()
    missing = DetectionReport(target=TargetEnvironment("linux"))
    monkeypatch.setattr(core_openfoam, "detect", lambda *a, **k: missing)

    with pytest.raises(SystemExit, match="refusing to capture screenshots"):
        module.prepare_screenshot_window(_FakeWindow(missing), tmp_path)


def test_screenshots_use_the_real_ui_state_after_a_verified_probe(tmp_path):
    """The badge must be 'ready' (not a leftover placeholder) when capturing.

    Regression guard for the README screenshot that showed "v14 not verified":
    feeding a verified detection into the real window must update the header
    badge, and the capture helper must accept it.
    """
    try:
        from PySide6.QtWidgets import QApplication
    except Exception as exc:  # no libGL/EGL here; CI installs the Qt libs
        pytest.skip(f"PySide6/Qt not available: {exc}")
    app = QApplication.instance() or QApplication([])
    from openfoam_gui.core.openfoam import DetectionReport
    from openfoam_gui.ui.main_window import MainWindow

    window = MainWindow()
    try:
        assert "checking" in window.env_badge.text().lower(), (
            "before any probe the badge must say 'checking', never a verdict"
        )

        tools = {name: f"/opt/openfoam14/platforms/linux64GccDPInt32Opt/bin/{name}"
                 for name in ("blockMesh", "checkMesh", "foamRun", "decomposePar",
                              "reconstructPar")}
        verified = DetectionReport(
            target=TargetEnvironment("linux"),
            bashrc_present=True, source_ok=True, version="14", tools=tools,
        )
        import openfoam_gui.core.openfoam as core_openfoam

        original = core_openfoam.detect
        core_openfoam.detect = lambda *a, **k: verified
        try:
            module = _script_module()
            module.prepare_screenshot_window(window, tmp_path)
        finally:
            core_openfoam.detect = original

        assert window.env_badge.text() == "● Foundation v14 ready"
        app.processEvents()
    finally:
        window.close()
        window.deleteLater()
