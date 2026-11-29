"""Headless smoke script: imports, editable install check, template case round-trip.

Usage:
    python scripts/smoke_check.py            # same as `openfoam-gui --self-check`
    QT_QPA_PLATFORM=offscreen python scripts/smoke_check.py --ui   # also construct all pages
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true", help="also construct every Qt page offscreen")
    args = parser.parse_args()

    from openfoam_gui.app import run_self_check

    rc = run_self_check()

    if args.ui:
        import os

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("MPLBACKEND", "Agg")
        from PySide6.QtWidgets import QApplication

        app = QApplication([])
        from openfoam_gui.ui.main_window import MainWindow

        window = MainWindow()
        for key in ("environment", "case", "mesh", "models", "validation",
                    "run", "monitor", "post", "settings"):
            window.navigate_to(key)
            print(f"  page OK: {key}")
        window.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
