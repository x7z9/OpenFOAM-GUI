## OpenFOAM GUI v1.0.0 — production desktop app for OpenFOAM Foundation v14

**Native Linux, and Windows via WSL2 + Ubuntu.** Create → validate → run → monitor →
post-process OpenFOAM Foundation v14 cases from a guided eight-step workflow.

### What this release contains

| File | Platform | How to use |
|---|---|---|
| `OpenFOAM-GUI-1.0.0-windows-x64.msi` | Windows 10/11 (x64) | Double-click → installs per-user into `%LocalAppData%\Programs\OpenFOAM GUI` with Start Menu shortcut; uninstall via Settings → Apps. No admin rights required. |
| `OpenFOAM-GUI-1.0.0-windows-x64.exe` | Windows 10/11 (x64) | Single-file portable — no install; first launch is slightly slower (extracts itself). |
| `OpenFOAM-GUI-1.0.0-windows-x64.zip` | Windows 10/11 (x64) | Portable one-dir bundle; extract anywhere, run `openfoam-gui.exe`. |
| `openfoam-gui_1.0.0_amd64.deb` | Debian/Ubuntu (x64) | `sudo dpkg -i openfoam-gui_1.0.0_amd64.deb` — deps: Qt base system libraries (libGL, libEGL, xkbcommon, dbus, fontconfig, glib, xcb-cursor/icccm/keysyms). Icon, `.desktop` entry, `/usr/bin/openfoam-gui` symlink. |
| `openfoam-gui-1.0.0-linux-x64.tar.gz` | Linux (x64) | Portable; extract and run `./openfoam-gui/openfoam-gui`, or `./openfoam-gui/install.sh` for a user-level install (`~/.local`). |
| `SHA256SUMS.txt` | all | Integrity checksums. |

### OpenFOAM itself is not bundled

OpenFOAM Foundation v14 ships Ubuntu-only packages. On Linux, install `openfoam14`
from the Foundation repository (https://openfoam.org/download/14-ubuntu/) — the
app's Environment page detects it and walks you through it. On Windows, the GUI
drives OpenFOAM inside **WSL2 + Ubuntu** (`wsl.exe -- bash -lc …`); OpenFOAM is
installed inside that WSL2 distro, never on the Windows side.

### What CI actually verified for these binaries (this tag)

- Windows: PyInstaller bundle builds; frozen `openfoam-gui.exe` passes
  `--self-check` and boots every UI page `--smoke-ui` (offscreen); single-file
  `.exe` passes the same; the `.msi` **installs silently on windows-latest, the
  installed exe passes the same checks, then the MSI uninstalls silently**.
- Linux: same frozen-binary checks on Ubuntu 24.04; the `.deb` is **dpkg-installed
  and the installed `openfoam-gui` passes the same checks**; tarball assembled.
- Unit matrix (py3.10–3.12), windows-unit, lint, and `integration-v14` (real
  `openfoam14` on Ubuntu 24.04: generated steady cavity meshed → solved by
  `foamRun` → solver log parsed) all pass — see
  [docs/TESTING.md](../blob/arena/4329587a-openfoam-gui/docs/TESTING.md) for scope
  and limits.

### Honestly not verified

- Solver behavior is verified for **one generated steady cavity case** in CI;
  the duct archetype and other RAS models are template/parser-verified only.
- No Windows machine was used to run the GUI interactively; Windows checks run
  offscreen on CI runners.
- Binaries are **unsigned** — Windows SmartScreen will warn on first run
  (More info → Run anyway). MSI installs per-user; no admin required.
- `forces`/`forceCoeffs` parsing follows the v14 tutorial layout; not exercised
  on a live parallel run yet.
- `snappyHexMesh` authoring never auto-runs; validate STLs independently.

### Checksums

See `SHA256SUMS.txt` (attached). Verify with `sha256sum -c SHA256SUMS.txt` on
Linux or `Get-FileHash` on PowerShell.
