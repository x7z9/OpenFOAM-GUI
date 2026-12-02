"""Adaptive layout primitives: screen-fit sizing, scroll-safe pages, flow layout.

The v1.7.x UI assumed a large desktop (hard 1024x800 minimum window, no scroll
areas anywhere). On a 1366x768 laptop, a 1280x720 screen, or a scaled Windows
display the window grew past the screen and dense pages were crushed until
labels overlapped and buttons fell out of view.

The rules every page now follows:

* **Never wider than the screen.** Sizing is computed from the *available*
  geometry, with a floor that fits the smallest supported display.
* **Never taller than the screen.** The window fits; page content that still
  needs more room scrolls vertically instead of being clipped.
* **Never squeezed.** Widgets declare sensible minimums and pages let content
  wrap; a scrollbar appears rather than text overlapping text.
* **Works at any DPI.** No absolute pixel arithmetic on text; sizes derive from
  the font metrics and Qt's own device-independent units.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QLayout,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

# Smallest display we promise to lay out without clipping. Anything at or above
# this gets a usable window; below it, scrolling still keeps everything
# reachable (the old floor of 1024x800 made the window *larger* than the screen,
# which is what pushed controls off-screen entirely).
MIN_WINDOW_WIDTH = 900
MIN_WINDOW_HEIGHT = 560

# Preferred size when the screen is large; the window never exceeds the screen.
PREFERRED_WIDTH = 1440
PREFERRED_HEIGHT = 900

# Gap left around the window so title bars, docks and taskbars stay reachable.
SCREEN_MARGIN = 24


def fit_window_size(available: QSize | None) -> QSize:
    """Compute a window size that always fits *available* screen geometry.

    Pure function (no Qt side effects) so it is unit-testable for many screen
    sizes, including ones smaller than the old hard floor.
    """
    if available is None or available.width() <= 0 or available.height() <= 0:
        return QSize(PREFERRED_WIDTH, PREFERRED_HEIGHT)

    width = min(PREFERRED_WIDTH, available.width() - SCREEN_MARGIN)
    height = min(PREFERRED_HEIGHT, available.height() - SCREEN_MARGIN)

    # On very large screens we still centre a comfortable window rather than
    # stretching to the edges.
    width = max(width, min(MIN_WINDOW_WIDTH, available.width()))
    height = max(height, min(MIN_WINDOW_HEIGHT, available.height()))
    return QSize(max(1, width), max(1, height))


class PageScrollArea(QScrollArea):
    """A page host that scrolls vertically instead of clipping its content.

    Horizontal scrolling is deliberately disabled: pages are built to reflow
    their width instead of demanding more of it, which is what caused the
    Post-processing page to need 1332px on a 1042px viewport.
    """

    def __init__(self, page: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self._page = page
        self.setObjectName("pageScroll")
        self.setWidget(page)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        # Height is the page's natural height (the viewport scrolls); width is
        # *ignored* in favour of the viewport so layouts reflow instead of
        # demanding more width than the window has (post pages asked for 1332px).
        page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        page.setMinimumWidth(0)
        self.viewport().setAutoFillBackground(False)

    @property
    def page(self) -> QWidget:
        """The hosted page (lets callers map a stack widget back to its page)."""
        return self._page

    def scroll_to_top(self) -> None:
        bar = self.verticalScrollBar()
        if bar is not None:
            bar.setValue(0)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        # Keep the page's width pinned to the viewport so layouts reflow
        # (a QScrollArea otherwise lets the widget keep its sizeHint width,
        # which is how wide pages forced horizontal clipping).
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            width = self.viewport().width()
            if self.widget().width() != width:
                self.widget().setFixedWidth(max(1, width))
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        width = self.viewport().width()
        if width > 0 and self.widget().width() != width:
            self.widget().setFixedWidth(width)


class FlowLayout(QLayout):
    """Left-to-right layout that wraps to the next line when space runs out.

    Used for button rows and stat tiles so a narrow window stacks controls
    instead of slicing them off at the right edge.
    """

    def __init__(self, parent: QWidget | None = None, margin: int = 0, h_spacing: int = 8,
                 v_spacing: int = 8):
        super().__init__(parent)
        self._items: list = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    # -- QLayout plumbing -------------------------------------------------
    def addItem(self, item):  # noqa: N802 - Qt API
        self._items.append(item)

    def count(self):  # noqa: D102 - Qt API
        return len(self._items)

    def itemAt(self, index):  # noqa: N802,D102 - Qt API
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):  # noqa: N802,D102 - Qt API
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802,D102 - Qt API
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802,D102 - Qt API
        return True

    def heightForWidth(self, width):  # noqa: N802,D102 - Qt API
        # Height of the wrapped rows *only*. QVBoxLayout allocates exactly this
        # much (plus the item's minimum) to the layout item, so including the
        # contents margins here double-counted them and pushed siblings out.
        return self._do_layout(width, apply=False, include_margins=False)

    def setGeometry(self, rect):  # noqa: N802,D102 - Qt API
        super().setGeometry(rect)
        self._do_layout(rect.width(), apply=True)

    def sizeHint(self):  # noqa: N802,D102 - Qt API
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802,D102 - Qt API
        # One row high at minimum: the layout must never be squeezed to zero,
        # which previously let card titles slide under their own content.
        tallest = QSize(1, 1)
        for item in self._items:
            tallest = tallest.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return QSize(tallest.width() + margins.left() + margins.right(),
                     tallest.height() + margins.top() + margins.bottom())

    def sizePolicy(self):  # noqa: N802 - Qt API
        # Wrapping rows size to content. Two things matter:
        #  * the vertical policy must not expand (otherwise the layout swallows
        #    the card's spare height and paints tiles over the card title);
        #  * hasHeightForWidth must be set, or Qt ignores heightForWidth() and
        #    allocates the whole spare height to this item anyway.
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        return policy

    # -- layout algorithm -------------------------------------------------
    def _do_layout(self, width: int, apply: bool, *, include_margins: bool = True) -> int:
        margins = self.contentsMargins()
        effective = max(1, width - margins.left() - margins.right())
        x = margins.left()
        y = margins.top()
        line_height = 0

        for item in self._items:
            hint = item.sizeHint()
            w = max(1, hint.width())
            h = max(1, hint.height())
            if x + w > margins.left() + effective and line_height > 0:
                x = margins.left()
                y += line_height + self._v_spacing
                line_height = 0
            if apply:
                item.setGeometry(_qrect(x, y, w, h))
            x += w + self._h_spacing
            line_height = max(line_height, h)

        total = y + line_height
        if include_margins:
            total += margins.bottom()
            return total
        # Rows extent excludes the top margin already spent; report the rows.
        return max(0, total - margins.top())


class ResponsiveSplit(QWidget):
    """Two-column body that stacks into one column on narrow windows.

    Wide screens get a comfortable form + live-summary side by side; below
    ``breakpoint`` pixels the summary moves under the form so the inputs keep
    their full width and their values stay readable.
    """

    def __init__(
        self,
        primary: QWidget,
        secondary: QWidget,
        breakpoint: int = 1000,
        stretch_primary: int = 3,
        stretch_secondary: int = 2,
        spacing: int = 14,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._breakpoint = breakpoint
        self._secondary = secondary
        self._box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._box.setContentsMargins(2, 8, 2, 2)
        self._box.setSpacing(spacing)
        self._primary = primary
        self._box.addWidget(primary, stretch_primary)
        self._box.addWidget(secondary, stretch_secondary)
        self._stacked = False

    @property
    def is_stacked(self) -> bool:
        return self._stacked

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._apply(self.width() < self._breakpoint)

    def _apply(self, stacked: bool) -> None:
        if stacked == self._stacked:
            return
        self._stacked = stacked
        self._box.setDirection(
            QBoxLayout.Direction.TopToBottom if stacked
            else QBoxLayout.Direction.LeftToRight
        )
        self._box.setStretch(0, 1 if stacked else 3)
        self._box.setStretch(1, 0 if stacked else 2)
        # Stacked: the summary should sit at its natural height, not stretch.
        self._secondary.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Maximum if stacked else QSizePolicy.Policy.Preferred,
        )


class WrapRow(QWidget):
    """A widget whose height follows its wrapped content.

    QVBoxLayout does not consult heightForWidth() on a *nested layout*, so a
    bare ``FlowLayout`` added with ``addLayout`` still received the entire
    spare height and painted over siblings (overlapping card titles). Hosting
    the flow layout inside a widget makes height-for-width propagate correctly.
    """

    def __init__(self, h_spacing: int = 8, v_spacing: int = 8, parent: QWidget | None = None):
        super().__init__(parent)
        self._flow = FlowLayout(self, h_spacing=h_spacing, v_spacing=v_spacing)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def add(self, widget: QWidget) -> None:
        self._flow.addWidget(widget)

    def add_widget(self, widget: QWidget) -> None:
        self.add(widget)

    def addStretch(self, _amount: int = 0) -> None:  # noqa: N802 - Qt-like API
        """Accepted for drop-in compatibility with QHBoxLayout call sites."""

    def count(self) -> int:
        return self._flow.count()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        return self._flow.heightForWidth(width)

    def sizeHint(self):  # noqa: N802 - Qt API
        return self._flow.sizeHint()

    def minimumSizeHint(self):  # noqa: N802 - Qt API
        return self._flow.minimumSize()


def _qrect(x: int, y: int, w: int, h: int):
    from PySide6.QtCore import QRect

    return QRect(x, y, w, h)


__all__ = [
    "FlowLayout",
    "WrapRow",
    "MIN_WINDOW_HEIGHT",
    "MIN_WINDOW_WIDTH",
    "PREFERRED_HEIGHT",
    "PREFERRED_WIDTH",
    "PageScrollArea",
    "ResponsiveSplit",
    "SCREEN_MARGIN",
    "fit_window_size",
]
