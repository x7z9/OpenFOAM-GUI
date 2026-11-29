"""PyInstaller entry point (frozen ``openfoam-gui`` binary)."""
from openfoam_gui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
