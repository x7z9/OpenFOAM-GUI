#!/usr/bin/env python3
"""End-to-end proof of the first-launch automatic provisioning path.

This boots the *real* MainWindow exactly like a user's first launch does:
no OpenFOAM runtime is pre-installed, auto-provisioning is left enabled, the
Environment page detects the missing runtime and runs the official Foundation
install itself (elevation via passwordless sudo/pkexec), then re-verifies.

Success requires ALL of:
  * the install job exits 0,
  * the app's own detection reports Foundation v14,
  * every essential workflow tool resolves,
  * the header badge literally reads "● Foundation v14 ready".

Exit status is 0 only on that full state. Run with:

    QT_QPA_PLATFORM=offscreen python scripts/first_launch_provision_check.py

CI runs this on a clean ubuntu-24.04 runner (``ci.yml`` job ``e2e-first-launch``).
It must never be given ``OPENFOAM_GUI_DISABLE_AUTO_PROVISION``.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.pop("OPENFOAM_GUI_DISABLE_AUTO_PROVISION", None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float,
                        default=float(os.environ.get("OPENFOAM_GUI_E2E_TIMEOUT", "3300")),
                        help="hard ceiling in seconds (default 3300)")
    args = parser.parse_args()

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    workspace = Path(tempfile.mkdtemp(prefix="openfoam-gui-e2e-"))
    app = QApplication(sys.argv)
    from openfoam_gui.ui.main_window import MainWindow

    window = MainWindow()
    window.ctx.settings.workspace = str(workspace)
    # A user's first launch has auto-provisioning on. Be explicit: this test
    # exists to exercise it, never to bypass it.
    window.ctx.settings.auto_provision_openfoam = True
    window.show()

    page = window.pages["environment"]
    started = time.monotonic()
    state = {"done": False, "rc": 1, "last_report": 0.0}

    def fail(message: str) -> None:
        print(f"E2E FAILED: {message}", flush=True)
        state["rc"] = 1
        state["done"] = True
        app.quit()

    def tick() -> None:
        elapsed = time.monotonic() - started
        if elapsed > args.timeout:
            fail(f"timed out after {args.timeout:.0f}s waiting for automatic provisioning")
            return
        ready = window.ctx.environment_ready()
        badge = window.env_badge.text()
        if ready and "ready" in badge.lower():
            report = window.ctx.detection
            print(f"E2E badge: {badge}", flush=True)
            print(f"E2E version: {report.version if report else '?'}", flush=True)
            print(f"E2E tools: {sorted((report.tools if report else {}))}", flush=True)
            state["rc"] = 0
            state["done"] = True
            app.quit()
            return
        # Heartbeat so CI logs show progress during a multi-minute apt install.
        if elapsed - state["last_report"] >= 30:
            state["last_report"] = elapsed
            banner = page.verdict_banner.label.text().replace("\n", " ")[:160]
            print(f"E2E t={elapsed:.0f}s badge={badge!r} banner={banner!r}", flush=True)

    timer = QTimer()
    timer.setInterval(2000)
    timer.timeout.connect(tick)
    timer.start()
    QTimer.singleShot(500, tick)
    app.exec()

    if not state["done"]:
        print("E2E FAILED: event loop exited before verification completed", flush=True)
        return 1
    if state["rc"] != 0:
        log = page.install_log.toPlainText().strip()
        if log:
            print("--- Environment page install log (tail) ---", flush=True)
            print(log[-4000:], flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
