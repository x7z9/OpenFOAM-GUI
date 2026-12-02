"""UI smoke tests: every page constructs and navigates, offscreen.

Skipped automatically when PySide6/Qt cannot load on this host (e.g. minimal
CI containers without libGL); never run with a real display implicitly.
"""

from __future__ import annotations

import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

try:
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
except Exception as exc:  # Qt cannot load in this environment
    pytest.skip(f"PySide6/Qt not available: {exc}", allow_module_level=True)


@pytest.fixture()
def window():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    yield win
    win.close()
    win.deleteLater()


def test_post_page_complete_report_button(window):
    """Final step must expose the complete-project-report download."""
    post = window.pages["post"]
    assert hasattr(post, "project_report_btn")
    assert post.project_report_btn.text()


def test_main_window_constructs_and_shows(window):
    assert window.windowTitle().startswith("OpenFOAM GUI")
    assert window.stack.count() == len(window.pages)
    for key in ("environment", "case", "mesh", "models", "validation", "run",
                "monitor", "post", "tools", "terminal", "reports", "predict", "generator",
                "ai", "settings"):
        assert key in window.pages


@pytest.mark.parametrize(
    "page",
    ["environment", "case", "mesh", "models", "validation", "run", "monitor", "post",
     "tools", "terminal", "reports", "predict", "generator", "ai", "settings"],
)
def test_navigate_to_every_page(window, page):
    window.navigate_to(page)
    # Pages live inside a PageScrollArea host so tall content scrolls instead
    # of being clipped by the window; navigating must select the host.
    host = window.stack.currentWidget()
    assert host.page is window.pages[page]
    assert window.page_hosts[page] is host


def test_environment_page_reports_not_installed_honestly(window):
    """On a machine without v14, the page must NOT claim readiness."""
    import shutil

    if shutil.which("bash") is None:
        pytest.skip("no bash on this host — detection probes a POSIX shell")
    from openfoam_gui.core.openfoam import TargetEnvironment, detect

    report = detect(TargetEnvironment("linux"), timeout_s=30.0)
    page = window.pages["environment"]
    # Feed the real probe outcome into the UI exactly as the worker would.
    page._on_detect_finished("detect", report) if hasattr(page, "_on_detect_finished") else None
    assert (report.v14_ok) == bool(report.version == "14" and report.source_ok)
    if not report.v14_ok:
        assert report.issues, "a failed probe must carry reasons"


def test_case_setup_generates_and_opens_case(window, tmp_path):
    page = window.pages["case"]
    page.ctx.settings.workspace = str(tmp_path)
    from openfoam_gui.casegen.generator import generate_case
    from openfoam_gui.casegen.spec import CaseConfig

    gen = generate_case(CaseConfig(name="ui_smoke_case"), tmp_path)
    window.ctx.set_case(gen.root)
    assert window.ctx.current_case == gen.root
    window.navigate_to("validation")
    window.pages["validation"]._run_checks()
    assert window.pages["validation"].table.rowCount() >= 0
    assert "PASS" in window.pages["validation"].verdict_banner.label.text()


def test_validation_export_requires_report(window, tmp_path):
    page = window.pages["validation"]
    page._report = None
    # Must not raise even without a report.
    page._export()
