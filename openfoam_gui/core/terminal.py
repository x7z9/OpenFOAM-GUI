"""Embedded interactive terminals — a real shell, inside the app.

Two session implementations behind one small interface:

* :class:`PosixPtySession` — a genuine POSIX pseudo-terminal (``fork`` +
  ``setsid`` + ``TIOCSCTTY``). The child sees a real tty: line editing,
  job control, Ctrl+C/Ctrl+D, arrow-key history, interactive programs.
  Used on Linux (native Ubuntu, etc.).
* :class:`PipeSession` — ``subprocess`` with piped stdio and a reader
  thread. Used on Windows to drive ``wsl.exe -d <distro> -- bash -l``, and
  as a fallback anywhere PTYs are unavailable. No tty semantics: full-screen
  programs (vim, top) won't render — the UI says so.

The UI polls :meth:`read_available` on a timer; input goes through
:meth:`write`. No Qt imports live in this module, so it is unit-testable
anywhere.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import subprocess  # noqa: S404 — session spawning is the point of this module
import threading
import time
from dataclasses import dataclass

# ---------------------------------------------------------------- ANSI scrub
_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ESC_PAIR_RE = re.compile(r"\x1b[()][0-9A-B]|\x1b[>=][0-9]?|\x1b[=>]")


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences and normalise newlines to ``\\n``."""
    text = _OSC_RE.sub("", text)
    text = _CSI_RE.sub("", text)
    text = _ESC_PAIR_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "")
    return text


# ------------------------------------------------------------------ sessions
class TerminalSession:
    """Common interface. Implementations: POSIX PTY (real tty), pipes."""

    kind: str = "abstract"

    def read_available(self, max_bytes: int = 65536) -> str:
        raise NotImplementedError

    def write(self, data: str) -> bool:
        """Send *data* to the child. Returns False when the input pipe is gone."""
        raise NotImplementedError

    def is_alive(self) -> bool:
        raise NotImplementedError

    def terminate(self, grace_s: float = 2.0) -> None:
        raise NotImplementedError

    @property
    def description(self) -> str:
        raise NotImplementedError


class PipeSession(TerminalSession):
    """stdio pipes + reader thread (Windows / WSL, or no-PTY fallback)."""

    kind = "pipe"

    def __init__(self, argv: list[str], cwd: str | None = None,
                 env: dict[str, str] | None = None) -> None:
        if not argv:
            raise ValueError("argv must not be empty")
        self.argv = list(argv)
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._eof = False
        self._proc = subprocess.Popen(  # noqa: S603 — argv vector, never a shell
            self.argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=cwd,
            env=env,
            bufsize=0,
        )
        self._reader = threading.Thread(target=self._pump, name="terminal-pump", daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        if self._proc.stdout is None:  # pragma: no cover — Popen guarantees pipe here
            return
        try:
            while True:
                chunk = self._proc.stdout.read1(65536) if hasattr(self._proc.stdout, "read1") \
                    else os.read(self._proc.stdout.fileno(), 65536)
                if not chunk:
                    break
                with self._lock:
                    self._buffer.extend(chunk)
        except (OSError, ValueError):
            pass  # pragma: no cover — best-effort reader; EOF is signalled below
        finally:
            with self._lock:
                self._eof = True

    def read_available(self, max_bytes: int = 65536) -> str:
        with self._lock:
            size = min(len(self._buffer), max_bytes)
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
        return data.decode("utf-8", errors="replace")

    def write(self, data: str) -> bool:
        try:
            if self._proc.stdin is None:
                return False
            self._proc.stdin.write(data.encode("utf-8", errors="replace"))
            self._proc.stdin.flush()
            return True
        except (OSError, ValueError, BrokenPipeError):
            return False

    def is_alive(self) -> bool:
        return self._proc.poll() is None

    @property
    def returncode(self) -> int | None:
        return self._proc.poll()

    def terminate(self, grace_s: float = 2.0) -> None:
        proc = self._proc
        if proc.poll() is not None:
            return
        with contextlib.suppress(OSError):
            proc.terminate()
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.02)
        with contextlib.suppress(OSError):
            proc.kill()

    @property
    def description(self) -> str:
        return " ".join(shlex.quote(part) for part in self.argv)


@dataclass
class PtyConfig:
    argv: list[str]
    cwd: str | None = None
    env: dict[str, str] | None = None


class PosixPtySession(TerminalSession):
    """Fork the child on a real pseudo-terminal (Linux/macOS)."""

    kind = "pty"

    def __init__(self, argv: list[str], cwd: str | None = None,
                 env: dict[str, str] | None = None) -> None:
        if os.name != "posix":
            raise OSError("PTY sessions require a POSIX host")
        if not argv:
            raise ValueError("argv must not be empty")
        import fcntl
        import pty as pty_mod
        import termios

        self.argv = list(argv)
        self._returncode: int | None = None
        self._master_fd, slave_fd = pty_mod.openpty()
        child = os.fork()
        if child == 0:  # pragma: no cover — child process
            try:
                os.close(self._master_fd)
                os.setsid()
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                for fd in (0, 1, 2):
                    os.dup2(slave_fd, fd)
                if slave_fd > 2:
                    os.close(slave_fd)
                if cwd:
                    os.chdir(cwd)
                target_env = env if env is not None else os.environ
                os.execvpe(self.argv[0], self.argv, target_env)  # noqa: S606
            except BaseException:
                os._exit(127)
            os._exit(127)  # unreachable
        os.close(slave_fd)
        self._pid = child
        flags = fcntl.fcntl(self._master_fd, fcntl.F_GETFL)
        fcntl.fcntl(self._master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

    def _reap(self) -> int | None:
        if self._returncode is not None:
            return self._returncode
        try:
            pid, status = os.waitpid(self._pid, os.WNOHANG)
        except ChildProcessError:
            self._returncode = -1
            return self._returncode
        if pid == 0:
            return None
        self._returncode = os.waitstatus_to_exitcode(status)
        return self._returncode

    def read_available(self, max_bytes: int = 65536) -> str:
        chunks: list[bytes] = []
        while True:
            try:
                chunk = os.read(self._master_fd, max_bytes)
            except BlockingIOError:
                break
            except OSError:
                break  # EIO after the child exited is normal
            if not chunk:
                break
            chunks.append(chunk)
            if sum(len(c) for c in chunks) >= max_bytes:
                break
        return b"".join(chunks).decode("utf-8", errors="replace")

    def write(self, data: str) -> bool:
        try:
            os.write(self._master_fd, data.encode("utf-8", errors="replace"))
            return True
        except OSError:
            return False

    def is_alive(self) -> bool:
        return self._reap() is None

    def terminate(self, grace_s: float = 2.0) -> None:
        import signal

        if self._reap() is not None:
            return
        try:
            os.kill(self._pid, signal.SIGTERM)
        except OSError:
            return
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            if self._reap() is not None:
                return
            time.sleep(0.02)
        with contextlib.suppress(OSError):
            os.kill(self._pid, signal.SIGKILL)
        self._reap()

    @property
    def description(self) -> str:
        return " ".join(shlex.quote(part) for part in self.argv)


def default_posix_argv() -> list[str]:
    shell = os.environ.get("SHELL") or ("/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh")
    return [shell, "-i"]


def default_wsl_argv(distro: str) -> list[str]:
    return ["wsl.exe", "-d", distro, "--", "bash", "-l"]


def make_session(argv: list[str], cwd: str | None = None,
                 env: dict[str, str] | None = None,
                 prefer_pty: bool = True) -> TerminalSession:
    """Create the best available session for this platform."""
    if prefer_pty and os.name == "posix":
        try:
            return PosixPtySession(argv, cwd=cwd, env=env)
        except OSError:
            pass
    return PipeSession(argv, cwd=cwd, env=env)


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("TERM", "xterm-256color")
    return env


def wsl_available() -> tuple[bool, str | None]:
    """(available, detail) — probes ``wsl.exe -l -q`` without blocking long."""
    try:
        result = subprocess.run(  # noqa: S603,S607 — fixed argv, no shell
            ["wsl.exe", "-l", "-q"],
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, None
    return False, f"wsl.exe -l -q exited with {result.returncode}"
