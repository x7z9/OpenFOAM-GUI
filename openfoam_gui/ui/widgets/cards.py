"""Reusable styled widgets (cards, banners, stat tiles)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
)


class Card(QFrame):
    def __init__(self, title: str | None = None, subtitle: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setProperty("class", "card")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 12, 16, 12)
        self.layout_.setSpacing(6)
        if title:
            label = QLabel(title)
            label.setProperty("class", "cardTitle")
            # FlowLayout children negotiate height themselves; a title must
            # always claim its own row or it renders underneath the content.
            label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            label.setMinimumHeight(label.fontMetrics().height() + 2)
            self.layout_.addWidget(label)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setProperty("class", "cardSub")
            sub.setWordWrap(True)
            self.layout_.addWidget(sub)

    def add_widget(self, widget, stretch: int = 0) -> None:
        self.layout_.addWidget(widget, stretch)

    def add_layout(self, layout, stretch: int = 0) -> None:
        self.layout_.addLayout(layout, stretch)

class PageHeader(QFrame):
    def __init__(self, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(2)
        t = QLabel(title)
        t.setProperty("class", "pageTitle")
        s = QLabel(subtitle)
        s.setProperty("class", "pageSub")
        s.setWordWrap(True)
        layout.addWidget(t)
        layout.addWidget(s)


class Banner(QFrame):
    """Colored information banner (info/success/warning/danger)."""

    STYLES = {
        "info": ("#ecfeff", "#155e75", "#a5f3fc"),
        "success": ("#ecfdf5", "#065f46", "#a7f3d0"),
        "warning": ("#fffbeb", "#92400e", "#fde68a"),
        "danger": ("#fef2f2", "#991b1b", "#fecaca"),
    }

    def __init__(self, text: str = "", level: str = "info", parent=None):
        super().__init__(parent)
        bg, fg, border = self.STYLES.get(level, self.STYLES["info"])
        self.setStyleSheet(
            f"Banner {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {fg}; font-size: 12px;")
        layout.addWidget(self.label)
        self.setVisible(bool(text))

    def set_text(self, text: str, level: str | None = None) -> None:
        self.label.setText(text)
        if level:
            bg, fg, border = self.STYLES[level]
            self.setStyleSheet(
                f"Banner {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
            )
            self.label.setStyleSheet(f"color: {fg}; font-size: 12px;")
        self.setVisible(bool(text))


class StatTile(QFrame):
    def __init__(self, caption: str, value: str = "—", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 9, 14, 9)
        layout.setSpacing(3)
        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size: 18px; font-weight: 700; color: #0f172a;")
        self.caption_label = QLabel(caption)
        self.caption_label.setStyleSheet(
            "font-size: 11px; color: #64748b; letter-spacing: 0.04em; text-transform: uppercase;")
        self.caption_label.setWordWrap(True)
        layout.addWidget(self.value_label)
        layout.addWidget(self.caption_label)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full_text = text
        self.setText(text)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), 40))
        return hint
