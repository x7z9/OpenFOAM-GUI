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
