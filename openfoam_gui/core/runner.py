"""Safe, streaming external-process execution.

Design rules
------------
* Argument vectors are passed directly to :class:`subprocess.Popen` with
  ``shell=False`` — no shell is involved anywhere on the host side.
* Commands that need the OpenFOAM environment are wrapped in
  ``bash -lc '. <bashrc> && exec <cmd> <args...>'`` where *every* dynamic
  fragment is :func:`shlex.quote`-ed by the builder (see
  :func:`openfoam_gui.core.commands.openfoam_script`).
* Output is streamed line-by-line through a callback; the full stream is
  retained (bounded) for the job transcript.
* Every job supports a hard timeout (watchdog thread) and cooperative
  cancellation (``terminate()`` → grace period → ``kill()``).

The module is Qt-free so it is fully unit-testable; the UI bridges it to
signals in ``openfoam_gui.ui.jobbridge``.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field

MAX_RETAINED_CHARS = 4 * 1024 * 1024  # keep at most 4 MB of output per stream


@dataclass
class ProcessResult:
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    cancelled: bool = False

    @property
    def succeeded(self) -> bool:
        return not self.timed_out and not self.cancelled and self.returncode == 0


@dataclass
class JobOptions:
    timeout_s: float | None = None
    cwd: str | None = None
    env: dict[str, str] | None = None
    # One-shot stdin input (e.g. a sudo password). Never include in repr/logs;
    # ProcessJob clears it immediately after writing to the child pipe.
    stdin_text: str | None = field(default=None, repr=False)


class ProcessJob:
    """A single monitored external process."""

    def __init__(
        self,
        argv: list[str],
        options: JobOptions | None = None,
        on_line=None,
        on_finished=None,
    ):
        if not argv:
            raise ValueError("argv must not be empty")
        self.argv = list(argv)
        self.options = options or JobOptions()
        self._on_line = on_line  # callable(line: str, stream: str)
        self._on_finished = on_finished  # callable(ProcessResult)
        self._proc: subprocess.Popen | None = None
        self._started = False
        self._lock = threading.Lock()
        self._cancel_requested = False
        self._timed_out = False
        self._start_time = 0.0
        self._stdout_chunks: deque[str] = deque()
        self._stderr_chunks: deque[str] = deque()
        self._stdout_bytes = 0
        self._stderr_bytes = 0
        self._threads: list[threading.Thread] = []
        self._watchdog: threading.Thread | None = None
        self._done = threading.Event()
        self._returncode: int | None = None

    # ------------------------------------------------------------------ API
    @property
    def display_command(self) -> str:
        if os.name == "nt":
            return subprocess.list2cmdline(self.argv)
        return shlex.join(self.argv)

    def start(self) -> None:
        with self._lock:
            if self._started:
                raise RuntimeError("job already started")
            self._started = True
            self._start_time = time.monotonic()
            env = None
            if self.options.env is not None:
                env = {**os.environ, **self.options.env}
            stdin_text = self.options.stdin_text
            # Do not retain privileged input on the options object after this point.
            self.options.stdin_text = None
            try:
                self._proc = subprocess.Popen(
                    self.argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=self.options.cwd,
                    env=env,
                )
            except FileNotFoundError as exc:
                self._emit_line(f"error: executable not found: {self.argv[0]} ({exc})", "stderr")
                self._fail_fast(127)
                return
            except PermissionError as exc:
                self._emit_line(f"error: permission denied executing {self.argv[0]} ({exc})", "stderr")
                self._fail_fast(126)
                return
            except OSError as exc:
                self._emit_line(f"error: failed to launch {self.argv[0]}: {exc}", "stderr")
                self._fail_fast(125)
                return

            if stdin_text is not None:
                try:
                    stdin_pipe = self._proc.stdin
                    if stdin_pipe is not None:
                        stdin_pipe.write(stdin_text)
                        stdin_pipe.flush()
                except (BrokenPipeError, OSError):
                    pass  # child may have exited before consuming its one-shot input
                finally:
                    if self._proc.stdin is not None:
                        with contextlib.suppress(OSError):
                            self._proc.stdin.close()
                    stdin_text = None

            for stream_name, pipe in (("stdout", self._proc.stdout), ("stderr", self._proc.stderr)):
                thread = threading.Thread(
                    target=self._pump, args=(stream_name, pipe), daemon=True,
                    name=f"job-pump-{stream_name}",
                )
                thread.start()
                self._threads.append(thread)

            if self.options.timeout_s and self.options.timeout_s > 0:
                self._watchdog = threading.Thread(
                    target=self._watch, args=(self.options.timeout_s,), daemon=True,
                    name="job-watchdog",
                )
                self._watchdog.start()

            monitor = threading.Thread(
                target=self._monitor, daemon=True, name="job-monitor",
            )
            monitor.start()
            self._threads.append(monitor)

    def start_and_wait(self, timeout_s: float | None = None) -> ProcessResult:
        """Synchronous convenience wrapper (used by probes/tests)."""
        if timeout_s is not None:
            self.options.timeout_s = timeout_s
        self.start()
        self.wait()
        return self.result()

    def cancel(self, grace_s: float = 3.0) -> None:
        with self._lock:
            self._cancel_requested = True
            proc = self._proc
        if proc is None:
            return
        if proc.poll() is not None:
            return
        self._emit_line("cancellation requested — terminating process…", "stderr")
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        deadline = time.monotonic() + max(0.2, grace_s)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        self._emit_line("process did not exit — sending kill (SIGKILL)", "stderr")
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            proc.kill()

    def wait(self, timeout: float | None = None) -> int | None:
        self._done.wait(timeout)
        return self._returncode

    def is_running(self) -> bool:
        proc = self._proc
        return bool(proc) and proc.poll() is None

    def result(self) -> ProcessResult:
        duration = time.monotonic() - self._start_time if self._start_time else 0.0
        returncode = self._returncode
        if self._cancel_requested and returncode is None:
            returncode = -1
        return ProcessResult(
            argv=self.argv,
            returncode=returncode,
            stdout="".join(self._stdout_chunks),
            stderr="".join(self._stderr_chunks),
            duration_s=duration,
            timed_out=self._timed_out,
            cancelled=self._cancel_requested,
        )

    # ------------------------------------------------------------ internals
    def _pump(self, stream_name: str, pipe) -> None:
        try:
            for line in iter(pipe.readline, ""):
                if line:
                    self._store(stream_name, line)
                    self._emit_line(line.rstrip("\n"), stream_name)
        except (OSError, ValueError):
            pass  # pump exiting because the pipe closed is normal
        finally:
            with contextlib.suppress(OSError, ValueError):
                pipe.close()

    def _store(self, stream_name: str, chunk: str) -> None:
        target = self._stdout_chunks if stream_name == "stdout" else self._stderr_chunks
        size_attr = f"_{stream_name}_bytes"
        current = getattr(self, size_attr)
        if current > MAX_RETAINED_CHARS:
            return
        target.append(chunk)
        setattr(self, size_attr, current + len(chunk))

    def _emit_line(self, line: str, stream: str) -> None:
        if self._on_line:
            with contextlib.suppress(Exception):
                # consumer callbacks must never kill the pump thread
                self._on_line(line, stream)

    def _watch(self, timeout_s: float) -> None:
        proc = self._proc
        if proc is None:
            return
        if self._done.wait(timeout_s):
            return  # finished on its own
        self._timed_out = True
        self._emit_line(f"timeout after {timeout_s:.0f}s — terminating process", "stderr")
        self.cancel(grace_s=2.0)

    def _fail_fast(self, returncode: int) -> None:
        self._proc = None
        self._returncode = returncode
        # synthesize a minimal result path
        self._threads = []
        self._finalize()

    def _monitor(self) -> None:
        proc = self._proc
        if proc is not None:
            with contextlib.suppress(Exception):
                proc.wait()  # reap the dead child
            self._returncode = proc.returncode
        self._finalize()

    def _finalize(self) -> None:
        # Wait for pumps to drain so result() captures all output.
        for thread in list(self._threads):
            if thread is not threading.current_thread():
                thread.join(timeout=2.0)
        self._done.set()
        if self._on_finished:
            with contextlib.suppress(Exception):
                # a failing completion hook must not corrupt the job state
                self._on_finished(self.result())


def run_quiet(
    argv: list[str],
    timeout_s: float = 30.0,
    cwd: str | None = None,
) -> ProcessResult:
    """Blocking helper for probes and detection (no streaming UI)."""
    job = ProcessJob(argv, JobOptions(timeout_s=timeout_s, cwd=cwd))
    return job.start_and_wait(timeout_s=timeout_s)
