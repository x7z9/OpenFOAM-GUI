## OpenFOAM GUI v1.1.0 — OpenFOAM v14 is now installed for you automatically

**Native Linux, and Windows via WSL2 + Ubuntu.** Create → validate → run → monitor →
post-process OpenFOAM Foundation v14 cases from a guided eight-step workflow.

### What changed since v1.0.1

- **OpenFOAM Foundation v14 is available automatically after install.** No manual
  package steps, no copy-pasting from the download page:
  - **Linux `.deb`**: a `postinst` step adds the official Foundation repository
    (`https://dl.openfoam.org/ubuntu`) and installs the `openfoam14` package at
    install time. Opt out with `AUTO_INSTALL_OPENFOAM=0` in
    `/etc/default/openfoam-gui`. Full log: `/var/log/openfoam-gui-provision.log`.
  - **Any Linux install (tarball, from source, or an offline `.deb` install) and the
    Windows build**: on first start the app detects `/opt/openfoam14`; if it is missing
    it runs the exact official install steps itself — on Linux via `pkexec` (a system
    password dialog appears) or passwordless sudo, on Windows via `wsl.exe -d <distro> -u root`
    (no password needed at all). A **Settings** toggle turns this off, and
    `OPENFOAM_GUI_DISABLE_AUTO_PROVISION=1` disables it for a launch (used by the test
    suite). It only ever installs the official `openfoam14` package, always with the
    exact commands visible and logged, and always followed by re-detection.
  - **Windows**: the app pre-selects your default (or first) WSL2 Ubuntu distro. If no
    WSL2 Ubuntu exists yet, the app tells you the one-time command
    (`wsl --install -d Ubuntu-24.04`, one reboot) and installs OpenFOAM automatically
    on the next start.
- **Complete upstream sources are vendored in this repository** under `third_party/`
  (`OpenFOAM-14` and `ThirdParty-14`, GPLv3, unmodified, upstream commits recorded in
  `third_party/README.md`) — for transparency and build-from-source use. The app itself
  always runs the official Foundation binaries at `/opt/openfoam14`.

### What honestly did not change

- Artifacts remain **unsigned** until a certificate is configured for this repository;
  Windows SmartScreen may still warn. See `packaging/SIGNING.md`.
- `integration-v14` still verifies the steady cavity archetype only.
- The automatic installer needs network access to `dl.openfoam.org`. Without it the
  `.deb` still installs fine (a warning is printed) and the app retries on first start.

---

## OpenFOAM GUI v1.0.1 — production desktop app for OpenFOAM Foundation v14

**Native Linux, and Windows via WSL2 + Ubuntu.** Create → validate → run → monitor →
post-process OpenFOAM Foundation v14 cases from a guided eight-step workflow.

This release fixes packaging/CI issues found after v1.0.0 and — directly addressing
user reports — publishes **antivirus-gated** artifacts and a release pipeline that
Authenticode-signs every Windows binary the moment a code-signing certificate is
configured (see `packaging/SIGNING.md` in the repo). **The binaries in this release
are still unsigned** (no certificate is installed for this repository yet), so
Windows SmartScreen will still show "Windows protected your PC" until one is. That
warning is not a virus detection; see the signing doc for how to make it go away,
including a free route via the SignPath Foundation for this open-source project.

### What this release contains

| File | Platform | How to use |
|---|---|---|
| `OpenFOAM-GUI-1.0.1-windows-x64.msi` | Windows 10/11 (x64) | Double-click → installs per-user into `%LocalAppData%\Programs\OpenFOAM GUI` with Start Menu shortcut; uninstall via Settings → Apps. No admin rights required. |
| `OpenFOAM-GUI-1.0.1-windows-x64.exe` | Windows 10/11 (x64) | Single-file portable — no install; first launch is slightly slower (extracts itself). |
| `OpenFOAM-GUI-1.0.1-windows-x64.zip` | Windows 10/11 (x64) | Portable one-dir bundle; extract anywhere, run `openfoam-gui.exe`. |
| `openfoam-gui_1.0.1_amd64.deb` | Debian/Ubuntu (x64) | `sudo dpkg -i openfoam-gui_1.0.1_amd64.deb` — deps: Qt base system libraries (libGL, libEGL, xkbcommon, dbus, fontconfig, glib, xcb-cursor/icccm/keysyms). Icon, `.desktop` entry, `/usr/bin/openfoam-gui` symlink. |
| `openfoam-gui-1.0.1-linux-x64.tar.gz` | Linux (x64) | Portable; extract and run `./openfoam-gui/openfoam-gui`, or `./openfoam-gui/install.sh` for a user-level install (`~/.local`). |
| `SHA256SUMS.txt` | all | Integrity checksums. |

### What changed since v1.0.0

- **Security posture & release hygiene**
  - CI now **antivirus-scans every artifact** before publishing: ClamAV (fresh
    signatures) for the Linux build tree including the `.deb`/tarball; Microsoft
    Defender (`MpCmdRun`, custom scan) for the Windows build tree. A detection
    fails the release.
  - The release pipeline can now **Authenticode-sign** the single-file exe, the
    bundle exe (so the zip and MSI payload too) and the MSI itself, with SHA-256
    + RFC-3161 timestamps and `signtool verify`, via the `packaging/sign-pe.ps1`
    step. It activates purely from repo secrets `WINDOWS_CERT_PFX_BASE64` /
    `WINDOWS_CERT_PASSWORD` (see `packaging/SIGNING.md`); without them it logs a
    loud warning and ships unsigned — it never embeds a makeshift certificate.
  - New `packaging/SIGNING.md`: why the SmartScreen/"executable file" warnings
    appear, what this repo does about them, and the three real routes to a
    trusted signature (SignPath Foundation — free for this project; Azure
    Artifact Signing — paid; classic OV/EV CA certificate — paid).
- **Fixed after v1.0.0**
  - WiX `.wxs`: removed illegal `Guid="*"` (components now auto-generate GUIDs).
  - `make_wxs.py` creates its (gitignored) output directory itself.
  - The MSI install/uninstall verification now runs under `pwsh` with hard
    timeouts and timestamped progress (the previous Git Bash invocation could
    hang indefinitely).
- Documentation: README explains the warnings and how to verify checksums;
  `docs/TESTING.md` records concrete release-run results.

### OpenFOAM itself is not bundled

OpenFOAM Foundation v14 ships Ubuntu-only packages. On Linux, install `openfoam14`
from the Foundation repository (https://openfoam.org/download/14-ubuntu/) — the
app's Environment page detects it and walks you through it. On Windows, the GUI
drives OpenFOAM inside **WSL2 + Ubuntu** (`wsl.exe -- bash -lc …`); OpenFOAM is
installed inside that WSL2 distro, never on the Windows side.

### What CI actually verified for these binaries (this tag)

- Windows: PyInstaller bundle builds; frozen `openfoam-gui.exe` passes
  `--self-check` and boots every UI page `--smoke-ui` (offscreen); the build
  tree passes a Microsoft Defender scan; single-file `.exe` passes the same
  checks; the `.msi` **installs silently on windows-latest, the installed exe
  passes the same checks, then the MSI uninstalls silently**.
- Linux: same frozen-binary checks on Ubuntu 24.04; the build tree passes a
  ClamAV scan with fresh signatures; the `.deb` is **dpkg-installed and the
  installed `openfoam-gui` passes the same checks**; tarball assembled.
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
- Binaries are **unsigned** in this release — Windows SmartScreen will warn on
  first run (More info → Run anyway), and browsers will show their standard
  "executable files may be harmful" prompt for `.exe`/`.msi` downloads (that one
  is shown for every executable file, signed or not). Verify `SHA256SUMS.txt`
  before running. The MSI installs per-user; no admin required.
- Antivirus scans prove absence of *known* malware signatures, not the absence
  of all harm; read the source (MIT) if you need certainty.
- `forces`/`forceCoeffs` parsing follows the v14 tutorial layout; not exercised
  on a live parallel run yet.
- `snappyHexMesh` authoring never auto-runs; validate STLs independently.

### Checksums

See `SHA256SUMS.txt` (attached). Verify with `sha256sum -c SHA256SUMS.txt` on
Linux or `Get-FileHash` on PowerShell.
