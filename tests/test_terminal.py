"""Unit tests for the embedded terminal sessions (no Qt imports needed).

PipeSession tests are cross-platform (uses ``sys.executable``). The PTY
test is POSIX-only and skips elsewhere. All children are killed/terminated
and waits are deadline-bounded so the suite can never hang.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

from openfoam_gui.core import terminal


def wait_for(predicate, timeout: float = 10.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def collect_until(session, needle: str, timeout: float = 10.0) -> str:
    """Drain a session until *needle* appears or the deadline passes."""
    out: list[str] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = session.read_available()
        if chunk:
            out.append(chunk)
        if needle in "".join(out):
            break
        time.sleep(0.02)
    return "".join(out)


class TestStripAnsi:
    def test_color_codes_removed(self):
        assert terminal.strip_ansi("\x1b[31mred\x1b[0m plain") == "red plain"

    def test_cursor_and_erase_sequences_removed(self):
        assert terminal.strip_ansi("progress\x1b[2K\x1b[1Gdone") == "progressdone"

    def test_osc_hyperlink_removed(self):
        assert terminal.strip_ansi("\x1b]8;;https://example.org\x07link\x1b]8;;\x07") == "link"

    def test_crlf_normalised(self):
        assert terminal.strip_ansi("a\r\nb\rc") == "a\nbc"

    def test_unicode_preserved(self):
        assert terminal.strip_ansi("ν = 1.5e-05 m²/s") == "ν = 1.5e-05 m²/s"

    def test_carriage_return_only_dropped(self):
        # lone \r (progress bars) must not produce new lines
        assert terminal.strip_ansi("10%\r20%\r100%") == "10%20%100%"


class TestPipeSession:
    def test_reads_child_output(self):
        session = terminal.PipeSession(
            [sys.executable, "-u", "-c", "print('MARKER-OUTPUT-1')"],
            env=dict(os.environ),
        )
        out = collect_until(session, "MARKER-OUTPUT-1", timeout=10)
        session.terminate()
        assert "MARKER-OUTPUT-1" in out

    def test_write_roundtrip(self):
        session = terminal.PipeSession(
            [sys.executable, "-u", "-c", "print('READY', flush=True); print('ECHO:' + input())"],
            env=dict(os.environ),
        )
        collect_until(session, "READY", timeout=10)
        assert session.write("openfoam-gui-test\n")
        out = collect_until(session, "ECHO:openfoam-gui-test", timeout=10)
        session.terminate()
        assert "ECHO:openfoam-gui-test" in out

    def test_terminate_stops_process(self):
        session = terminal.PipeSession([sys.executable, "-u", "-c", "import time; time.sleep(300)"])
        assert session.is_alive()
        session.terminate(grace_s=1.0)
        assert wait_for(lambda: not session.is_alive(), timeout=5)

    def test_empty_argv_rejected(self):
        with pytest.raises(ValueError):
            terminal.PipeSession([])


@pytest.mark.skipif(os.name != "posix", reason="PTY sessions need POSIX")
class TestPosixPtySession:
    def test_pty_echo_and_output(self):
        session = terminal.PosixPtySession(["/bin/cat"], env=dict(os.environ))
        assert session.is_alive()
        session.write("hello-pty-123\n")
        out: list[str] = []
        deadline = time.monotonic() + 10
        while "hello-pty-123" not in "".join(out) and time.monotonic() < deadline:
            time.sleep(0.02)
            out.append(session.read_available())
        session.terminate(grace_s=1.0)
        assert "hello-pty-123" in "".join(out)

    def test_pty_terminate(self):
        session = terminal.PosixPtySession(["/bin/cat"], env=dict(os.environ))
        session.write("marker\n")
        deadline = time.monotonic() + 10
        while "marker" not in session.read_available() and time.monotonic() < deadline:
            time.sleep(0.02)
        session.terminate(grace_s=1.0)
        assert wait_for(lambda: not session.is_alive(), timeout=5)


class TestFactories:
    def test_make_session_returns_a_session(self):
        session = terminal.make_session([sys.executable, "-u", "-c", "print('BOOT')"], prefer_pty=False)
        assert isinstance(session, terminal.PipeSession)
        session.terminate()

    def test_child_env_has_term(self):
        env = terminal.child_env()
        assert env.get("TERM")
