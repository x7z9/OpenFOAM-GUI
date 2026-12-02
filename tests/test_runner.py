"""Runner: timeout enforcement and cooperative cancellation (real processes).

Uses ``sys.executable`` for child processes so the tests are portable across
Linux, macOS and Windows (no bash dependency).
"""

from __future__ import annotations

import sys
import time

import pytest

from openfoam_gui.core.runner import JobOptions, ProcessJob, run_quiet

PY = sys.executable


def test_quiet_success():
    result = run_quiet([PY, "-c", "print('hello')"], timeout_s=10.0)
    assert result.returncode == 0
    assert "hello" in result.stdout
    assert not result.timed_out
    assert result.succeeded


def test_quiet_nonzero_exit_is_not_success():
    result = run_quiet([PY, "-c", "import sys; sys.exit(3)"], timeout_s=10.0)
    assert result.returncode == 3
    assert not result.succeeded


def test_timeout_kills_long_process():
    started = time.monotonic()
    result = run_quiet([PY, "-c", "import time; time.sleep(30)"], timeout_s=0.5)
    elapsed = time.monotonic() - started
    assert result.timed_out
    assert not result.succeeded
    assert elapsed < 10.0  # must not wait for the sleep to finish


def test_stderr_is_captured():
    result = run_quiet([PY, "-c", "import sys; print('oops', file=sys.stderr)"], timeout_s=10.0)
    assert "oops" in result.stderr


def test_job_can_send_one_shot_stdin_without_retaining_it():
    payload = "one-shot-input"
    options = JobOptions(stdin_text=payload + "\n")
    job = ProcessJob([PY, "-c", "import sys; print(sys.stdin.read().strip())"], options)
    job.start()
    job.wait(timeout=10.0)

    result = job.result()
    assert result.returncode == 0
    assert payload in result.stdout
    assert options.stdin_text is None
    assert payload not in repr(options)
    assert payload not in job.display_command


def test_cancel_terminates_process():
    lines: list[str] = []
    job = ProcessJob([PY, "-c", "import time; print('ready', flush=True); time.sleep(30)"],
                     JobOptions(timeout_s=30.0),
                     on_line=lambda line, stream: lines.append(line))
    job.start()
    # wait for the child to actually print before cancelling
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline and not lines:
        time.sleep(0.05)
    job.cancel(grace_s=1.0)
    job.wait(timeout=10.0)
    result = job.result()
    assert result.cancelled
    assert not result.succeeded


@pytest.mark.parametrize("bad", [[]])
def test_empty_argv_rejected(bad):
    with pytest.raises(ValueError):
        ProcessJob(bad)
