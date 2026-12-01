"""Allow ``python -m openfoam_gui``."""

from openfoam_gui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
