# Packaging

Real, CI-built artifacts for [GitHub Releases](https://github.com/x7z9/OpenFOAM-GUI/releases).
Everything in this directory is executed — not merely documented — by
`.github/workflows/release.yml` on every `v*` tag, on real runners, and the
frozen binaries are exercised before anything is published. Release artifacts
are also antivirus-gated in CI (ClamAV for the Linux dist tree; Microsoft
Defender `MpCmdRun` for the Windows build tree) and are Authenticode-signed
when the signing secrets from `packaging/SIGNING.md` are configured (otherwise
shipped unsigned, with a loud warning in the log — see SIGNING.md).

| Artifact | Built by | Verified by (CI, on the tagged commit) |
|---|---|---|
| `OpenFOAM-GUI-<v>-windows-x64.msi` | WiX v5 (`dotnet tool wix`) from the PyInstaller bundle; `packaging/make_wxs.py` generates the `.wxs` | Silent install (`msiexec /qn`) on windows-latest → installed `openfoam-gui.exe` runs `--self-check` + `--smoke-ui` (offscreen) → silent uninstall |
| `OpenFOAM-GUI-<v>-windows-x64.exe` | PyInstaller **onefile spec** (`packaging/openfoam-gui-onefile.spec`, same Analysis as the bundle) | Hard size gate (≥ 30 MB — catches a onefile built without its runtime) + a bounded, non-gating offscreen probe; the bundle + MSI gates remain authoritative |
| `OpenFOAM-GUI-<v>-windows-x64.zip` | `mkzip` of the one-dir bundle | One-dir bundle passes the same two checks |
| `openfoam-gui_<v>_amd64.deb` | `packaging/linux/build_deb.sh` (dpkg-deb) | `sudo dpkg -i` on Ubuntu 24.04 → `openfoam-gui` on PATH runs `--self-check` + `--smoke-ui` |
| `openfoam-gui-<v>-linux-x64.tar.gz` | tar of the bundle + `install.sh` | One-dir bundle passes the same two checks; `install.sh` does a user-level (`~/.local`) install |
| `SHA256SUMS.txt` | sha256 of all assets | — |

What the two smoke commands prove and what they do not:

- `--self-check` — imports, detection probe (reports honestly when v14 is
  absent — expected on a clean runner), template case generation + validation.
  Exit 0 = the bundle is fundamentally sound on that OS.
- `--smoke-ui` — boots the real `MainWindow`, walks all 15 pages
  (environment → settings), prints `SMOKE_UI OK`, exits 0. Offscreen, but the
  real Qt plugins from the bundle are loaded — this is what catches "Qt plugin
  missing from the installer" class of bugs.
- Neither command proves solver behavior; that is the `integration-v14` CI job
  (real `openfoam14`, cavity archetype end-to-end). Neither command exercises
  the interactive GUI with a human; no robot can claim "looks right".
- On Windows the frozen apps print no console output (`--windowed`); the CI
  asserts exit codes. On Linux they print normally.

## Layout

- `app_entry.py` — PyInstaller entry (`openfoam_gui.app:main`).
- `openfoam-gui.spec` — one-dir spec (Linux + Windows). Build from repo root:
  `pyinstaller packaging/openfoam-gui.spec --noconfirm`.
- Frozen builds also serve the **MCP server** in-process: `openfoam-gui --mcp [--mcp-workspace DIR]
  [--mcp-read-only]` (point any MCP client at the frozen exe with those args — see docs/MCP.md).
  The `openfoam-gui-mcp` script is installed by pip builds.
- All frozen artifacts (and the wheel) embed the offline Masterclass **Case Generator**
  static export at `openfoam_gui/web/masterclass` — no network is used to serve it.
- `openfoam-gui-onefile.spec` — portable single-file exe (Windows). Same Analysis as
  the one-dir spec; onefile output. Build with:
  `OPENFOAM_GUI_ONEFILE_NAME=OpenFOAM-GUI-<v>-windows-x64 pyinstaller packaging/openfoam-gui-onefile.spec --noconfirm --distpath dist-onefile`.
  NOTE: the pre-v1.5.1 command-line onefile build produced a ~7.9 MB exe missing its
  runtime; v1.5.1 both rebuilds it from this spec and hard-gates the size in CI.
- `openfoam-gui.desktop` — freedesktop entry (installed by the `.deb` and `install.sh`).
- `assets/` — application icon (PNG/ICO, drawn in-repo; MIT).
- `make_wxs.py` — generates `packaging/windows/Product.wxs` for WiX (one
  component per file, per-user install into `%LocalAppData%\Programs\OpenFOAM GUI`).
- `sign-pe.ps1` — Authenticode-signs the Windows binaries (SHA-256 + RFC-3161
  timestamp) when the `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD`
  repository secrets are set; otherwise a loud no-op. See `packaging/SIGNING.md`.
- `SIGNING.md` — why SmartScreen warns, what this repo does about it, and the
  three real routes to a trusted signature (incl. free signing for this OSS project).
- `linux/build_deb.sh` — builds the `.deb` from the bundle.
- `linux/install.sh` — user-level installer for the tarball (`~/.local`, no root).
- `RELEASE_NOTES.md` — release notes used for the GitHub Release.

## Honest caveats

- Binaries are unsigned; SmartScreen will warn on first run.
- The MSI is per-user (no admin needed). Upgrades are handled by a fixed
  `UpgradeCode` + `MajorUpgrade`; uninstall removes the install directory and
  the Start Menu shortcut (verified in CI via `msiexec /x <msi> /qn`).
- OpenFOAM is **not** bundled (license-compatible but distributional-size and
  Foundation packaging belong to the user's own install); requirements and
  WSL2 guidance live in the README and in-app.
- A Windows interactive run by a human has never been performed for this release.
