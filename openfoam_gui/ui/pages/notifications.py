"""Notifications page: the full, persisted event history.

The same data as the top-bar bell, shown large enough to read: what happened,
when, which part of the app reported it, and — for anything that failed — a
button that actually takes the user to the fix.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from openfoam_gui.ui.layout import WrapRow
from openfoam_gui.ui.widgets import Card, PageHeader
from openfoam_gui.ui.widgets.notifications import NotificationCenterPanel


class NotificationsPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("root")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(10)

        layout.addWidget(PageHeader(
            "Notifications",
            "Every install, run, import and repair outcome, newest first. The history "
            "survives restarts, so a long solver run does not disappear when the app "
            "is closed.",
        ))

        summary_card = Card("At a glance")
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("font-size: 12px; color:#475569;")
        summary_card.add_widget(self.summary)
        layout.addWidget(summary_card)

        panel_card = Card("History")
        self.panel = NotificationCenterPanel(self.ctx.notifications)
        panel_card.add_widget(self.panel, 1)
        layout.addWidget(panel_card, 1)

        self.ctx.notifications.subscribe(lambda _n: self._refresh_summary())
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        center = self.ctx.notifications
        counts = center.unread_by_level()
        total = len(center)
        unread = center.unread_count()
        if not total:
            self.summary.setText(
                "No events yet. Install results, solver runs and WSL repairs are "
                "recorded here automatically."
            )
            return
        parts = [f"{total} event{'s' if total != 1 else ''}", f"{unread} unread"]
        for level in ("error", "warning", "success", "info"):
            if counts[level]:
                parts.append(f"{counts[level]} {level}")
        self.summary.setText(" · ".join(parts))

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        # Opening the page is reading it; the bell clears, the history stays.
        self.panel.refresh()
        self._refresh_summary()


__all__ = ["NotificationsPage", "WrapRow"]
