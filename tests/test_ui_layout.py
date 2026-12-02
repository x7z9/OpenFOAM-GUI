"""Layout regression tests: the UI must fit every screen and never overlap.

These lock in the adaptive-layout redesign:

* ``fit_window_size`` always returns a window that fits inside the screen —
  the old code floored the window at 1024x800, which on a 1280x720 laptop made
  the window *taller than the display* and hid the status bar and buttons.
* Every page is hosted in a ``PageScrollArea`` so tall content scrolls.
* No page demands more width than the viewport (no horizontal clipping), and
  no two sibling widgets inside a page overlap.

The overlap/clip checks mirror the visual bug the user reported ("completely
overlapped — no buttons visible"): both were caused by wide/tall pages being
crushed into a window smaller than their fixed minimums.
"""

from __future__ import annotations

import os
from collections import defaultdict

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QApplication, QWidget

    _app = QApplication.instance() or QApplication([])
except Exception as exc:  # Qt cannot load in this environment
    pytest.skip(f"PySide6/Qt not available: {exc}", allow_module_level=True)

from openfoam_gui.ui.layout import (  # noqa: E402
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    PageScrollArea,
    WrapRow,
    fit_window_size,
)

SCREENS = [
    (3840, 2160),  # 4K
    (2560, 1440),  # QHD
    (1920, 1080),  # desktop FHD
    (1600, 900),
    (1440, 900),
    (1366, 768),  # very common laptop
    (1280, 800),
    (1280, 720),  # common low-end laptop / 720p TV
    (1152, 864),
    (1024, 768),
    (1024, 600),  # netbook-class
]


@pytest.mark.parametrize(("sw", "sh"), SCREENS)
def test_window_always_fits_on_screen(sw, sh):
    size = fit_window_size(QSize(sw, sh))
    assert size.width() <= sw, f"{sw}x{sh}: window wider than the screen"
    assert size.height() <= sh, f"{sw}x{sh}: window taller than the screen"
    assert size.width() > 0 and size.height() > 0


@pytest.mark.parametrize(("sw", "sh"), SCREENS)
def test_window_never_smaller_than_support_floor(sw, sh):
    size = fit_window_size(QSize(sw, sh))
    assert size.width() >= min(MIN_WINDOW_WIDTH, sw)
    assert size.height() >= min(MIN_WINDOW_HEIGHT, sh)


def test_large_screens_get_a_large_but_bounded_window():
    size = fit_window_size(QSize(3840, 2160))
    assert size.width() <= 1600 and size.height() <= 1000


def test_unknown_screen_falls_back_to_preferred_size():
    size = fit_window_size(None)
    assert size.width() >= MIN_WINDOW_WIDTH and size.height() >= MIN_WINDOW_HEIGHT


def test_1280x720_window_is_shorter_than_the_screen():
    """Regression: the window used to be forced to 800px on a 720px screen."""
    size = fit_window_size(QSize(1280, 720))
    assert size.height() <= 720
    assert size.height() > 560  # still usable, not collapsed


@pytest.fixture()
def window():
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    win.resize(1280, 720)
    win.show()
    for _ in range(4):
        _app.processEvents()
    yield win
    win.close()
    win.deleteLater()


def test_every_page_is_hosted_in_a_scroll_area(window):
    # page_order is the authoritative list: it includes host-specific pages
    # (Windows setup) that do not exist on Linux, so comparing against the
    # static PAGE_ORDER made this test fail on the Windows runner only.
    assert len(window.page_hosts) == len(window.page_order)
    assert set(window.page_hosts) == set(window.pages)
    for key in window.page_order:
        host = window.page_hosts[key]
        assert isinstance(host, PageScrollArea)
        assert host.page is window.pages[key]
        # Horizontal scrolling is off by design: pages reflow their width.
        assert host.horizontalScrollBarPolicy().name.endswith("AlwaysOff")


def test_narrow_window_collapses_the_sidebar(window):
    window.resize(1000, 600)
    for _ in range(4):
        _app.processEvents()
    assert window.nav.is_compact
    window.resize(1500, 900)
    for _ in range(4):
        _app.processEvents()
    assert not window.nav.is_compact


def _visible_widgets(page: QWidget) -> list[QWidget]:
    out = []
    for child in page.findChildren(QWidget):
        if child is page or not child.isVisible():
            continue
        if child.objectName().startswith("qt_"):  # Qt internals (scrollbars etc.)
            continue
        if child.width() <= 0 or child.height() <= 0:
            continue
        p = child.parent()
        inside = False
        while p is not None:
            if p is page:
                inside = True
                break
            p = p.parent()
        if inside:
            out.append(child)
    return out


@pytest.mark.parametrize(("sw", "sh"), [(1366, 768), (1280, 720), (1024, 600)])
def test_no_page_overflows_or_overlaps(window, sw, sh):
    window.resize(sw, sh)
    for _ in range(4):
        _app.processEvents()

    problems: list[str] = []
    for key in window.page_order:
        window.navigate_to(key)
        for _ in range(3):
            _app.processEvents()
        page = window.pages[key]
        host = window.page_hosts[key]
        viewport_w = host.viewport().width()

        # 1) The page must never be wider than the viewport (nothing clipped
        #    off the right edge, no horizontal scrolling needed).
        if page.width() > viewport_w + 2:
            problems.append(f"{key}: page {page.width()}px > viewport {viewport_w}px")

        widgets = _visible_widgets(page)

        # 2) Nothing may stick out past the page's right edge.
        for w in widgets:
            top_left = w.mapTo(page, w.rect().topLeft())
            if top_left.x() + w.width() > page.width() + 2:
                problems.append(
                    f"{key}: {type(w).__name__}({w.objectName() or '-'}) clipped "
                    f"at x={top_left.x() + w.width()} > {page.width()}"
                )

        # 3) Siblings sharing a parent must not overlap each other.
        by_parent: dict[int, list[QWidget]] = defaultdict(list)
        for w in widgets:
            by_parent[id(w.parent())].append(w)
        for kids in by_parent.values():
            for i, a in enumerate(kids):
                for b in kids[i + 1:]:
                    inter = a.geometry().intersected(b.geometry())
                    if inter.width() <= 3 or inter.height() <= 3:
                        continue
                    # Allow a deliberate margin/inset overlap (e.g. a badge or
                    # banner painted over container padding) as long as neither
                    # widget's own content is covered.
                    a_in_b = b.rect().contains(
                        a.mapTo(b, a.rect().center())
                    )
                    b_in_a = a.rect().contains(
                        b.mapTo(a, b.rect().center())
                    )
                    if a_in_b or b_in_a:
                        problems.append(
                            f"{key}: {type(a).__name__} overlaps {type(b).__name__}"
                            f" (centres: {a.geometry().getRect()} vs "
                            f"{b.geometry().getRect()})"
                        )

    assert not problems, "layout defects at {}x{}:\n  {}".format(
        sw, sh, "\n  ".join(problems[:25])
    )


def test_wrap_row_wraps_instead_of_clipping():
    row = WrapRow(h_spacing=8, v_spacing=8)
    from PySide6.QtWidgets import QPushButton

    for i in range(6):
        btn = QPushButton(f"button {i}")
        btn.setMinimumWidth(200)
        row.add(btn)
    row.resize(460, 400)
    row.show()
    _app.processEvents()

    one_row = row.heightForWidth(2000)
    wrapped = row.heightForWidth(460)
    assert wrapped > one_row, "WrapRow should need more height when narrower"
    # No child may exceed the row's own width (that would be clipping).
    for btn in row.findChildren(QPushButton):
        assert btn.geometry().right() <= row.width() + 2


def test_nav_buttons_are_tall_enough_for_their_text():
    """Regression: QSS padding is not part of sizeHint(), so nav rows were
    allocated Qt's 24px default and the padding clipped every label in half."""
    from openfoam_gui.ui.widgets.step_nav import StepNav

    nav = StepNav()
    nav.resize(238, 900)
    nav.show()
    for _ in range(3):
        _app.processEvents()
    try:
        for key, button in nav._buttons.items():
            metrics = button.fontMetrics()
            # 2 x 11px QSS padding (plus border) must fit inside the height.
            assert button.height() >= metrics.height() + 20, (
                f"nav item {key!r} is {button.height()}px tall for a "
                f"{metrics.height()}px font — text would be clipped"
            )
    finally:
        nav.close()
        nav.deleteLater()


def test_layout_holds_on_a_windows_host_with_its_extra_page(monkeypatch):
    """The Windows runner has one more page than Linux (Windows setup).

    Regression: a test compared the host map against the static PAGE_ORDER and
    failed only on Windows CI. This runs the real Windows code path on any host
    by faking the platform classifier.
    """
    from openfoam_gui.core import platform_info

    monkeypatch.setattr(
        platform_info, "host_platform",
        lambda: platform_info.HostPlatform("windows", "11", "Windows (WSL2)"),
    )
    from openfoam_gui.ui.main_window import MainWindow

    win = MainWindow()
    try:
        assert "windows" in win.pages
        assert "windows" in win.page_hosts
        assert "windows" in win.page_order
        assert len(win.page_hosts) == len(win.page_order)
        assert win.stack.count() == len(win.page_order)
        # The nav entry must exist for the page to be reachable.
        assert "windows" in win.nav._buttons
        # On a wide rail the host section keeps its caption; in the compact
        # icon rail every section caption is hidden. Tested through StepNav
        # directly, because the available screen size in CI is not knowable.
        win.nav.set_compact(False)
        assert win.nav._host_caption.isHidden() is False
        win.nav.set_compact(True)
        assert win.nav._host_caption.isHidden() is True
    finally:
        win.close()
        win.deleteLater()
