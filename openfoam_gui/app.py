"""Application entry point."""

from __future__ import annotations

import argparse
import os
import sys

from openfoam_gui import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="openfoam-gui",
        description="Desktop GUI for the OpenFOAM Foundation v14 CFD suite.",
    )
    parser.add_argument("--version", action="version", version=f"OpenFOAM GUI {__version__}")
    parser.add_argument("--self-check", action="store_true",
                        help="Print environment checks and exit (no GUI).")
    parser.add_argument("--page", choices=[
        "environment", "case", "mesh", "models", "validation", "run",
        "monitor", "post", "settings",
    ], help="Open directly on a workflow page.")
    parser.add_argument("--smoke-ui", action="store_true",
                        help="Boot the full window, visit every page, print SMOKE_UI OK "
                             "and exit 0 (used by CI to verify frozen builds).")
    parser.add_argument("--mcp", action="store_true",
                        help="Run the OpenFOAM GUI MCP (Model Context Protocol) stdio server "
                             "instead of the GUI — full workflow tools for MCP clients.")
    parser.add_argument("--mcp-workspace", default=None, metavar="DIR",
                        help="Workspace root for --mcp (default: $OPENFOAM_GUI_WORKSPACE, "
                             "else the app default workspace).")
    parser.add_argument("--mcp-read-only", action="store_true",
                        help="With --mcp: hide and refuse action tools "
                             "(generate/import/run/write/report).")
    return parser


def run_self_check() -> int:
    """Headless integrity check: imports, detection, templates, validator."""
    import tempfile

    print(f"OpenFOAM GUI {__version__} — self check")
    print(f"  platform        : {sys.platform}")
    from openfoam_gui.core.platform_info import host_platform

    host = host_platform()
    print(f"  host            : {host.kind} ({host.detail})")
    from openfoam_gui.core.openfoam import TargetEnvironment, detect

    try:
        report = detect(TargetEnvironment(host.kind if host.kind in ("linux", "wsl") else "linux"),
                        timeout_s=20.0)
        print(f"  foundation v14  : {'OK' if report.v14_ok else 'not detected'}")
        for issue in report.issues:
            print(f"    - {issue}")
    except Exception as exc:  # detection must never hang the self-check
        print(f"  foundation v14  : probe failed ({exc})")

    from openfoam_gui.casegen.generator import generate_case
    from openfoam_gui.casegen.spec import CaseConfig
    from openfoam_gui.casegen.validator import validate_case

    with tempfile.TemporaryDirectory(prefix="openfoam-gui-selfcheck-") as tmp:
        generated = generate_case(CaseConfig(name="selfcheck"), tmp)
        report_v = validate_case(generated.root)
        print(f"  template case   : generated ({len(generated.files)} files), "
              f"validation: {report_v.verdict}")
        return 0 if report_v.ok else 1


def _disable_auto_provision_for_smoke() -> None:
    """Keep the explicit offscreen UI smoke free of first-run background work."""
    os.environ["OPENFOAM_GUI_DISABLE_AUTO_PROVISION"] = "1"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.smoke_ui:
        # The explicit smoke mode must be side-effect free: do not let the
        # normal first-run detector/provisioner start a worker QThread while
        # the offscreen window is being torn down at the end of the smoke.
        _disable_auto_provision_for_smoke()

    if args.self_check:
        return run_self_check()

    if args.mcp:
        from openfoam_gui import mcp_server

        mcp_argv = []
        if args.mcp_workspace:
            mcp_argv += ["--workspace", args.mcp_workspace]
        if args.mcp_read_only:
            mcp_argv.append("--read-only")
        return mcp_server.main(mcp_argv)

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("openfoam-gui")
    app.setApplicationDisplayName("OpenFOAM GUI")
    app.setOrganizationName("OpenFOAM GUI contributors")
    app.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps)

    from openfoam_gui.ui.main_window import MainWindow

    window = MainWindow()
    if args.page:
        window.navigate_to(args.page)
    window.show()

    if args.smoke_ui:
        # Exercise every page constructor and layout offscreen, then leave.
        from openfoam_gui.ui.main_window import PAGE_ORDER

        for key in PAGE_ORDER:
            window.navigate_to(key)
            app.processEvents()
        app.processEvents()
        print("SMOKE_UI OK")
        return 0

    return app.exec()
