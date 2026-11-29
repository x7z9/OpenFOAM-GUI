"""Read-only console widget with line-tag coloring and log export."""

from __future__ import annotations

import re

from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

STREAM_COLORS = {
    "stdout": "#1e293b",
    "stderr": "#b45309",
    "error": "#b91c1c",
    "system": "#0e7490",
}

MAX_BLOCKS = 20000


class ConsoleWidget(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("console")
        self.setReadOnly(True)
        self.setMaximumBlockCount(MAX_BLOCKS)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("Output from OpenFOAM will appear here…")
        self.auto_scroll = True
        QShortcut(QKeySequence.StandardKey.Copy, self, activated=self.copy)

    def append_line(self, line: str, stream: str = "stdout") -> None:
        line = ANSI_RE.sub("", line.rstrip("\n"))
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(STREAM_COLORS.get(stream, "#1e293b")))
        cursor.insertText(line + "\n", fmt)
        if self.auto_scroll:
            self.moveCursor(QTextCursor.MoveOperation.End)
            self.ensureCursorVisible()

    def append_system(self, line: str) -> None:
        self.append_line(f"── {line}", "system")

    def text_value(self) -> str:
        return self.toPlainText()

    def save_to(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(self.toPlainText())

    def copy_all(self) -> None:
        QApplication.clipboard().setText(self.toPlainText())

    def set_auto_scroll(self, enabled: bool) -> None:
        self.auto_scroll = enabled
