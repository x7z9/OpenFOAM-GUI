#!/usr/bin/env python3
"""Capture docs/screenshots/*.png from the real UI, offscreen, no network.

Builds a synthetic demo cavity case + solver log in a temporary workspace,
opens it in the main window, and grabs each documented page:

    QT_QPA_PLATFORM=offscreen python scripts/take_screenshots.py

CI runs this in the ``screenshots`` workflow (workflow_dispatch) on a runner
with the Qt system libraries installed, because the development sandbox has
no libGL. Screenshots are never fabricated — they are pixel captures of the
live UI in the exact state described.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
# Screenshot capture must never modify its host; the workflow provisions its
# test runtime explicitly before this script starts.
os.environ["OPENFOAM_GUI_DISABLE_AUTO_PROVISION"] = "1"

PAGES = [
    ("environment", "01-environment"),
    ("case", "02-case-setup"),
    ("models", "03-models"),
    ("validation", "04-validation"),
    ("run", "05-run"),
    ("monitor", "06-monitor"),
    ("terminal", "07-terminal"),
    ("ai", "08-ai-lab"),
    ("generator", "09-case-generator"),
]


def _synth_solver_log(path: Path) -> None:
    lines: list[str] = []
    for step, t in enumerate([100, 200, 300, 400, 500, 600], start=1):
        lines.append(f"Time = {t}\n\n")
        for field in ("U", "p", "k", "omega"):
            lines.append(
                f"smoothSolver:  Solving for {field}, "
                f"Initial residual = {9e-3 / step:.3e}, "
                f"Final residual = {8e-5 / step:.3e}, No Iterations 3\n"
            )
        lines.append("Courant Number mean: 0.02 max: 0.9\n")
        lines.append(
            "continuity errors : sum local = 1e-14, global = 1e-05, cumulative = 2e-05\n"
        )
    lines.append("ExecutionTime = 12.5 s  ClockTime = 15 s\nEnd\n")
    path.write_text("".join(lines), encoding="utf-8")


def prepare_screenshot_window(window, workspace: Path) -> None:
    """Set up demo content and real detection state, then assert the badge is honest.

    The screenshot workflow already installed and verified Foundation v14, so the
    capture must show the verified badge (never a placeholder). If the host does
    not actually have v14, this fails loudly instead of silently shipping a
    screenshot labelled with a state the host never reached.
    """
    from openfoam_gui.casegen.generator import generate_case
    from openfoam_gui.casegen.spec import CaseConfig
    from openfoam_gui.core.openfoam import TargetEnvironment, detect

    # The screenshots workflow provisions the official Foundation package first.
    # Probe the real host so the environment screenshot reflects verified runtime
    # state, rather than the window's initial (not yet checked) placeholder badge.
    window.ctx.set_detection(detect(TargetEnvironment("linux"), timeout_s=45.0))

    case = generate_case(CaseConfig(name="demo_cavity"), workspace)
    (case.root / "logs").mkdir(exist_ok=True)
    _synth_solver_log(case.root / "logs" / "foamRun-demo.log")
    window.ctx.set_case(case.root)

    if not window.ctx.environment_ready():
        raise SystemExit(
            "refusing to capture screenshots: the host does not have a verified "
            f"OpenFOAM Foundation v14 runtime (detection={window.ctx.detection!r}); "
            "the screenshot workflow must provision v14 before capture"
        )
    if "ready" not in window.env_badge.text().lower():
        raise SystemExit(
            f"refusing to capture screenshots: badge reads {window.env_badge.text()!r} "
            "after a verified detection"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", default="docs/screenshots")
    parser.add_argument("--width", type=int, default=1500)
    parser.add_argument("--height", type=int, default=920)
    parser.add_argument(
        "--small-dir", default="docs/screenshots/small",
        help="Also capture a laptop/netbook set here (1024x600 and 1366x768).",
    )
    parser.add_argument(
        "--skip-small", action="store_true",
        help="Only capture the primary size.",
    )
    args = parser.parse_args()

    from PySide6.QtWidgets import QApplication

    from openfoam_gui.ui.main_window import MainWindow

    workspace = Path(tempfile.mkdtemp(prefix="openfoam-gui-shots-"))
    app = QApplication(sys.argv)
    window = MainWindow()
    window.ctx.settings.workspace = str(workspace)

    prepare_screenshot_window(window, workspace)
    window.resize(args.width, args.height)
    window.show()
    app.processEvents()

    validation = window.pages["validation"]
    validation._run_checks()  # verdict banner shows real PASS/0 findings
    app.processEvents()

    monitor = window.pages["monitor"]
    monitor.refresh()  # parses the synthetic log: residuals + charts
    app.processEvents()

    def capture(outdir: Path, names: list[tuple[str, str]]) -> None:
        outdir.mkdir(parents=True, exist_ok=True)
        for key, name in names:
            window.navigate_to(key)
            app.processEvents()
            app.processEvents()  # flush layout + timers
            pixmap = window.grab()
            target = outdir / f"{name}.png"
            pixmap.save(str(target))
            print("saved", target)

    outdir = Path(args.outdir)
    capture(outdir, PAGES)

    if not args.skip_small:
        # Small-screen set: the same pages at the sizes the v1.7 layout clipped.
        # These are evidence that the redesign reflows rather than clips.
        small = [("environment", "01-environment"), ("case", "02-case-setup"),
                 ("tools", "10-tool-check"), ("post", "11-post-processing")]
        for width, height in ((1024, 600), (1366, 768)):
            window.resize(width, height)
            app.processEvents()
            app.processEvents()
            capture(Path(args.small_dir) / f"{width}x{height}", small)

    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
