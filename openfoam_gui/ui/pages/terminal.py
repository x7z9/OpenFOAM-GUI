"""Terminal page — a real shell embedded in the app.

* Linux: ``bash -i`` on a genuine POSIX pseudo-terminal — line editing, job
  control, Ctrl+C/Ctrl+D and arrow-key history all behave, because a pty is
  what sits behind it.
* Windows: ``wsl.exe -d <distro> -- bash -l`` over stdio pipes — no tty
  semantics; line commands work, full-screen programs (vim/top) don't render.
  Pick the distro in Environment first.

Security: this is a real shell with your user's privileges. It exists so the
workflow's CLI tools (blockMesh, foamRun, paraFoam, git, …) are a keystroke
away. Nothing is proxied or sandboxed — treat it like a system terminal.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QKeyEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import terminal
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

_MAX_BLOCKS = 5000
_POLL_MS = 40
_MONO_FONT = "DejaVu Sans Mono,JetBrains Mono,Menlo,Consolas,monospace"


class TerminalView(QPlainTextEdit):
    """Dark terminal surface. Renders child output; translates keys to writes."""

    def __init__(self, page: TerminalPage) -> None:
        super().__init__()
        self._page = page
        self.setObjectName("terminalView")
        self.setMaximumBlockCount(_MAX_BLOCKS)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setUndoRedoEnabled(False)
        self.setPlaceholderText("Press “Start session” to launch your shell here…")
        self.setStyleSheet(
            "QPlainTextEdit#terminalView {"
            " background: #0f172a; color: #e2e8f0; border-radius: 10px;"
            " padding: 10px; selection-background-color: #155e75;"
            "}"
        )
        font = QFont("DejaVu Sans Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSizeF(10.0)
        self.setFont(font)

    # ------------------------------------------------------------- output
    def append_output(self, text: str) -> None:
        if not text:
            return
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)
        self.ensureCursorVisible()

    def insert_local_echo(self, text: str) -> None:
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)
        self.ensureCursorVisible()

    # --------------------------------------------------------------- keys
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt override)
        page = self._page
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        text = event.text()

        # Ctrl+C with an active selection → copy, otherwise interrupt (PTY)/ETX
        if ctrl and key == Qt.Key.Key_C:
            if self.textCursor().hasSelection():
                self.copy()
                return
            page.interrupt()
            return
        # Ctrl+L → clear the scrollback view (and forward ^L to the shell)
        if ctrl and key == Qt.Key.Key_L:
            self.clear()
            page.send_raw("\x0c")
            return
        # Ctrl+D → EOF (exits the shell on an empty line)
        if ctrl and key == Qt.Key.Key_D:
            page.send_raw("\x04")
            return
        # Ctrl+V or Shift+Insert → paste into the session
        if (ctrl and key == Qt.Key.Key_V) or (shift and key == Qt.Key.Key_Insert):
            clipboard = QApplication.clipboard()
            data = clipboard.text() if clipboard is not None else ""
            if data:
                page.paste(data)
            return
        # Arrow keys: PTY forwards escape sequences (line discipline handles history)
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right):
            page.send_raw({
                Qt.Key.Key_Up: "\x1b[A",
                Qt.Key.Key_Down: "\x1b[B",
                Qt.Key.Key_Right: "\x1b[C",
                Qt.Key.Key_Left: "\x1b[D",
            }[key])
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            page.send_line()
            return
        if key == Qt.Key.Key_Backspace:
            page.send_backspace()
            return
        if key == Qt.Key.Key_Tab:
            page.send_raw("\t")
            return
        if text and text.isprintable():
            page.send_text(text)
            return
        # swallow everything else (function keys, Alt combos …)


class TerminalPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._session: terminal.TerminalSession | None = None
        self._pty_mode = False
        self._cwd: Path | None = None
        self._line_buffer = ""  # pipe mode only — local line editor
        self._session_dead_announced = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)

        layout.addWidget(PageHeader(
            "Terminal",
            "A real shell inside the app — bash on a pseudo-terminal (Linux), or bash "
            "inside WSL2 (Windows). Everything the CLI can do, one keystroke away.",
        ))

        # ------------------------------------------------------- target card
        target_card = Card("Session target")
        target_row = QHBoxLayout()
        target_col = QVBoxLayout()
        target_col.setContentsMargins(0, 0, 0, 0)
        target_col.setSpacing(2)
        self.target_label = QLabel("—")
        self.target_label.setStyleSheet("font-weight: 650; font-size: 13px; color:#0f172a;")
        self.cwd_label = QLabel("—")
        self.cwd_label.setStyleSheet("color:#475569; font-size: 11px;")
        self.cwd_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        target_col.addWidget(self.target_label)
        target_col.addWidget(self.cwd_label)
        target_row.addLayout(target_col)
        target_row.addStretch(1)
        self.case_cwd_btn = QPushButton("Current case")
        self.case_cwd_btn.setToolTip("Restart the session in the open case directory")
        self.case_cwd_btn.clicked.connect(lambda: self._relaunch(self._case_dir()))
        self.home_btn = QPushButton("Home")
        self.home_btn.setToolTip("Restart the session in your home directory")
        self.home_btn.clicked.connect(lambda: self._relaunch(Path.home()))
        self.restart_btn = QPushButton("Restart session")
        self.restart_btn.clicked.connect(lambda: self._relaunch(self._cwd))
        for button in (self.case_cwd_btn, self.home_btn, self.restart_btn):
            target_row.addWidget(button)
        target_card.add_layout(target_row)
        layout.addWidget(target_card)

        self.mode_banner = Banner("", "warning")
        layout.addWidget(self.mode_banner)
        self.ended_banner = Banner("", "info")
        layout.addWidget(self.ended_banner)

        # ---------------------------------------------------------- terminal
        self.view = TerminalView(self)
        self.view.setMinimumHeight(430)
        layout.addWidget(self.view, 1)

        # ----------------------------------------------------------- actions
        action_row = QHBoxLayout()
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setToolTip("Clear the scrollback (Ctrl+L)")
        self.clear_btn.clicked.connect(self.view.clear)
        self.interrupt_btn = QPushButton("Interrupt (Ctrl+C)")
        self.interrupt_btn.clicked.connect(self.interrupt)
        self.kill_btn = QPushButton("Kill session")
        self.kill_btn.setObjectName("danger")
        self.kill_btn.clicked.connect(self._kill)
        action_row.addWidget(self.clear_btn)
        action_row.addWidget(self.interrupt_btn)
        action_row.addWidget(self.kill_btn)
        action_row.addStretch(1)
        hint = QLabel("Ctrl+C interrupts · Ctrl+C copies with a selection · Ctrl+L clears · Ctrl+D exits")
        hint.setStyleSheet("color:#64748b; font-size: 11px;")
        action_row.addWidget(hint)
        layout.addLayout(action_row)

        self.start_row = QHBoxLayout()
        self.start_btn = QPushButton("Start session")
        self.start_btn.setObjectName("primary")
        self.start_btn.setToolTip("Launch bash in the current case (pty on Linux / WSL2 on Windows)")
        self.start_btn.clicked.connect(lambda: self._relaunch(self._case_dir()))
        self.start_row.addStretch(1)
        self.start_row.addWidget(self.start_btn)
        self.start_row.addStretch(1)
        layout.addLayout(self.start_row)

        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self._poll_output)
        self._timer.start()

        self.target_label.setText("Not started — nothing is running yet")
        self.cwd_label.setText("The shell starts in your current case when you click Start session.")
        self.mode_banner.set_text("", "info")
        self.ended_banner.set_text("", "info")
        self.view.setEnabled(False)
        self.ctx.signals.case_changed.connect(lambda _path: self._update_case_button())
        self._update_case_button()

    # ----------------------------------------------------- session control
    def _case_dir(self) -> Path:
        case = getattr(self.ctx, "current_case", None)
        if case is not None:
            path = Path(case)
            if path.is_dir():
                return path
        try:
            return Path(self.ctx.workspace())
        except Exception:
            return Path.home()

    def _update_case_button(self) -> None:
        case = getattr(self.ctx, "current_case", None)
        self.case_cwd_btn.setEnabled(case is not None)
        if case is not None:
            self.case_cwd_btn.setToolTip(f"Restart the session in {case}")

    def _target_argv(self) -> tuple[list[str] | None, str, bool]:
        """Return (argv, target_description, needs_wsl). argv None → cannot launch."""
        if os.name == "posix":
            return terminal.default_posix_argv(), "Native Linux · pseudo-terminal (pty)", False
        distro = getattr(self.ctx, "selected_distro", None)
        if not distro:
            try:
                from openfoam_gui.core import wsl

                distros, _error = wsl.list_distros(timeout=10.0)
                wsl2 = [d for d in distros if d.is_wsl2]
                chosen = next((d for d in wsl2 if d.is_default), None) or (wsl2[0] if wsl2 else None)
                distro = chosen.name if chosen else None
            except Exception:
                distro = None
        if not distro:
            return None, "Windows · no WSL2 Ubuntu found — install one from the Environment page", True
        return terminal.default_wsl_argv(distro), f"WSL2 · {distro} · pipe (no tty)", True

    def _relaunch(self, cwd: Path | None) -> None:
        self._kill(announce=False)
        self.start_btn.setEnabled(False)
        self.start_btn.setText("Starting…")
        QApplication.processEvents()  # paint the busy state before the probe runs
        argv, description, needs_wsl = self._target_argv()
        self.target_label.setText(description)
        if argv is None:
            self.cwd_label.setText("")
            self.mode_banner.set_text(
                "No shell available. On Windows, install WSL2 + Ubuntu 24.04 from the "
                "Environment page first, then come back to the Terminal page.",
                "warning",
            )
            self.view.setEnabled(False)
            self.start_btn.setEnabled(True)
            self.start_btn.setText("Start session")
            return
        self.view.setEnabled(True)
        launch_cwd = cwd if (cwd and Path(cwd).is_dir()) else Path.home()
        self._cwd = launch_cwd
        self.cwd_label.setText(f"cwd  {launch_cwd}")
        env = terminal.child_env()
        try:
            if os.name == "posix":
                self._session = terminal.make_session(argv, cwd=str(launch_cwd), env=env)
            else:
                self._session = terminal.PipeSession(argv, cwd=str(launch_cwd), env=env)
        except Exception as exc:
            self._session = None
            self.mode_banner.set_text(f"Could not start the shell: {exc}", "danger")
            self.start_btn.setEnabled(True)
            self.start_btn.setText("Start session")
            return
        self.start_btn.setVisible(False)
        self._pty_mode = self._session.kind == "pty"
        self._line_buffer = ""
        self._session_dead_announced = False
        if self._pty_mode:
            self.mode_banner.set_text("", "info")
        else:
            self.mode_banner.set_text(
                "This session runs over stdio pipes (Windows → WSL2): line commands work; "
                "full-screen programs (vim, top, less) will not render correctly.",
                "warning",
            )
        self.ended_banner.set_text("", "info")
        self.view.clear()
        self.view.append_output(f"── connected: {self._session.description}\n")
        self.view.setFocus()

    def _kill(self, announce: bool = True) -> None:
        session, self._session = self._session, None
        if session is not None:
            with contextlib.suppress(Exception):
                session.terminate(grace_s=1.0)
        if announce:
            self.view.append_output("\n── session ended (killed)\n")

    def _poll_output(self) -> None:
        session = self._session
        if session is None:
            return
        try:
            text = session.read_available()
        except Exception as exc:
            text = f"\n── read error: {exc}\n"
        if text:
            self.view.append_output(terminal.strip_ansi(text))
        if not session.is_alive() and not self._session_dead_announced:
            self._session_dead_announced = True
            self.start_btn.setVisible(True)
            self.start_btn.setEnabled(True)
            self.start_btn.setText("Start session")
            self.ended_banner.set_text(
                "The shell exited. Click “Start session” to start a new one.",
                "info",
            )

    # --------------------------------------------------------------- input
    def send_raw(self, data: str) -> None:
        session = self._session
        if session is not None:
            session.write(data)

    def send_line(self) -> None:
        if self._session is None:
            return
        if self._pty_mode:
            self.send_raw("\r")
            return
        self.view.insert_local_echo("\n")
        line, self._line_buffer = self._line_buffer, ""
        self.send_raw(line + "\n")

    def send_text(self, text: str) -> None:
        if self._session is None:
            return
        if self._pty_mode:
            self.send_raw(text)
            return
        self._line_buffer += text
        self.view.insert_local_echo(text)

    def send_backspace(self) -> None:
        if self._pty_mode:
            self.send_raw("\x7f")
            return
        if not self._line_buffer:
            return
        self._line_buffer = self._line_buffer[:-1]
        cursor = self.view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.deletePreviousChar()
        self.view.setTextCursor(cursor)

    def paste(self, data: str) -> None:
        data = data.replace("\r\n", "\n").replace("\r", "\n")
        if self._pty_mode:
            self.send_raw(data)
            return
        for piece in data.split("\n"):
            if piece:
                self._line_buffer += piece
                self.view.insert_local_echo(piece)
            self.send_line()

    def interrupt(self) -> None:
        if self._pty_mode:
            self.send_raw("\x03")
            return
        self.view.insert_local_echo("^C\n")
        self._line_buffer = ""
        self.send_raw("\x03")
