"""Notification bell + centre panel.

Two pieces, both small:

* :class:`NotificationBell` — the button that lives in the top bar. It shows an
  unread count and colours itself by the worst unread level, so a failed solver
  run is visible without opening anything.
* :class:`NotificationCenterPanel` — a scrollable list of the persisted history
  with per-item actions ("Open the log", "Fix WSL…"), mark-all-read and clear.

Both subscribe to :class:`openfoam_gui.core.notifications.NotificationCenter`,
which owns the data and the persistence; these classes never invent a message.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core.notifications import (
    ERROR,
    INFO,
    SUCCESS,
    WARNING,
    Notification,
    NotificationCenter,
)

_GLYPH = {INFO: "ℹ", SUCCESS: "✓", WARNING: "!", ERROR: "✕"}
_COLOR = {
    INFO: "#0e7490",
    SUCCESS: "#047857",
    WARNING: "#b45309",
    ERROR: "#b91c1c",
}
_SEVERITY = {INFO: 0, SUCCESS: 0, WARNING: 1, ERROR: 2}


class NotificationBell(QPushButton):
    """Top-bar bell with an unread badge and severity colouring."""

    clicked_center = Signal()

    def __init__(self, center: NotificationCenter, parent=None):
        super().__init__(parent)
        self._center = center
        self.setObjectName("notifyBell")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setToolTip("Notifications — install, run and repair events")
        self.clicked.connect(self.clicked_center.emit)
        self._unsubscribe = center.subscribe(lambda _n: self.refresh())
        self.refresh()

    def refresh(self) -> None:
        unread = self._center.unread_count()
        worst = ERROR if self._center.unread_by_level()[ERROR] else (
            WARNING if self._center.unread_by_level()[WARNING] else INFO
        )
        self.setText(f"🔔 {unread}" if unread else "🔔")
        self.setAccessibleName(
            f"Notifications, {unread} unread" if unread else "Notifications, none unread"
        )
        border = _COLOR[worst] if unread else "#d6dee9"
        color = _COLOR[worst] if unread else "#475569"
        self.setStyleSheet(
            "QPushButton#notifyBell {"
            f" border: 1px solid {border}; border-radius: 8px; padding: 6px 10px;"
            f" background: #ffffff; color: {color}; font-size: 13px; font-weight: 600; }}"
            "QPushButton#notifyBell:hover { background: #ecfeff; }"
        )

    def dispose(self) -> None:
        with_unsubscribe = getattr(self, "_unsubscribe", None)
        if with_unsubscribe is not None:
            with_unsubscribe()


class NotificationItemWidget(QFrame):
    """One notification row: severity glyph, title, body, optional action."""

    def __init__(self, note: Notification, parent=None):
        super().__init__(parent)
        self.setObjectName("noteItem")
        self.setFrameShape(QFrame.Shape.NoFrame)
        accent = _COLOR[note.level]
        self.setStyleSheet(
            "QFrame#noteItem { background: #ffffff; border: 1px solid #e3e8f0;"
            f" border-left: 3px solid {accent}; border-radius: 8px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        glyph = QLabel(_GLYPH[note.level])
        glyph.setFixedWidth(16)
        glyph.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        glyph.setStyleSheet(f"color: {accent}; font-weight: 700; font-size: 13px;")
        layout.addWidget(glyph)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title = QLabel(note.title + (f"  ×{note.count}" if note.count > 1 else ""))
        title.setWordWrap(True)
        weight = "650" if not note.read else "600"
        title.setStyleSheet(
            f"color: #0f172a; font-size: 12px; font-weight: {weight};"
        )
        text_col.addWidget(title)
        if note.body:
            body = QLabel(note.body)
            body.setWordWrap(True)
            body.setStyleSheet("color: #475569; font-size: 11px;")
            text_col.addWidget(body)
        meta = QLabel(_when(note.created) + (f" · {note.source}" if note.source else ""))
        meta.setStyleSheet("color: #94a3b8; font-size: 10px;")
        text_col.addWidget(meta)
        layout.addLayout(text_col, 1)

        if note.has_action and note.action_label:
            action = QPushButton(note.action_label)
            action.setObjectName("link")
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.clicked.connect(note.trigger)
            layout.addWidget(action, 0, Qt.AlignmentFlag.AlignTop)


def _when(epoch: float) -> str:
    import time

    delta = max(0.0, time.time() - epoch)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    return time.strftime("%d %b %H:%M", time.localtime(epoch))


class NotificationCenterPanel(QWidget):
    """Scrollable history with bulk actions."""

    def __init__(self, center: NotificationCenter, on_open_page: Callable[[], None] | None = None,
                 parent=None):
        super().__init__(parent)
        self._center = center
        self.setObjectName("notePanel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("Notifications")
        title.setProperty("class", "cardTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.mark_button = QPushButton("Mark all read")
        self.mark_button.clicked.connect(self._mark_all_read)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self._clear)
        header.addWidget(self.mark_button)
        header.addWidget(self.clear_button)
        outer.addLayout(header)

        self.empty = QLabel(
            "Nothing yet. Install results, solver runs, WSL repairs and import "
            "outcomes appear here."
        )
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet("color: #64748b; font-size: 12px;")
        outer.addWidget(self.empty)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._holder = QWidget()
        self._list = QVBoxLayout(self._holder)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(6)
        self._list.addStretch(1)
        self.scroll.setWidget(self._holder)
        outer.addWidget(self.scroll, 1)

        self._unsubscribe = center.subscribe(lambda _n: self.refresh())
        self.refresh()

    # ---------------------------------------------------------------- updates
    def refresh(self) -> None:
        while self._list.count() > 1:
            item = self._list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        items = self._center.items
        for note in items[:60]:
            self._list.insertWidget(self._list.count() - 1, NotificationItemWidget(note))
        self.empty.setVisible(not items)
        self.scroll.setVisible(bool(items))
        self.mark_button.setEnabled(any(not n.read for n in items))
        self.clear_button.setEnabled(bool(items))

    def _mark_all_read(self) -> None:
        self._center.mark_all_read()
        self.refresh()

    def _clear(self) -> None:
        self._center.clear()
        self.refresh()

    def dispose(self) -> None:
        with_unsubscribe = getattr(self, "_unsubscribe", None)
        if with_unsubscribe is not None:
            with_unsubscribe()


__all__ = ["NotificationBell", "NotificationCenterPanel", "NotificationItemWidget"]
