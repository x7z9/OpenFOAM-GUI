# Packaging

This directory holds **starting points** for distribution. Status:

| Artifact | Status |
|---|---|
| `openfoam-gui.desktop` | Standard freedesktop entry; expects `openfoam-gui` on PATH (`pip install -e .` or a future wheel). |
| PyInstaller flow (below) | **Untested in this environment** — no PyInstaller run has been executed on this branch. Treat as a documented recipe, not a verified artifact. |

## PyInstaller (Linux)

```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name openfoam-gui \
  --collect-all PySide6 --collect-all matplotlib \
  -p src src/openfoam_gui/__main__.py
```

Notes and honest caveats:

- PyInstaller does not bundle system GL libraries; the target machine needs
  `libgl1`, `libegl1`, `libxkbcommon0`, `libdbus-1-3` (same as running from
  source).
- PySide6 + matplotlib collection is heavy; expect a large one-folder build.
- The frozen binary still needs OpenFOAM Foundation v14 on the target
  machine — the GUI never bundles OpenFOAM itself.
- One-dir builds are more reliable than one-file for Qt applications.

## AppImage / distro packages

Not provided. Distro packaging (deb/rpm) belongs downstream of a tagged
release and is intentionally not committed here.

## Windows

The supported Windows route is WSL2 + Ubuntu (see README). Running the GUI
itself on Windows (native, via python.exe) is expected to work with
`pip install .` — the v14 runtime still lives inside WSL2. No Windows
installer is shipped; untested on real hardware.
