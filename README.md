# OpenFOAM GUI

A production desktop environment for the **OpenFOAM Foundation v14** release —
the official, open-source CFD toolchain from [openfoam.org](https://openfoam.org/version/14/).

Create, validate, run, monitor and post-process incompressible CFD cases from a
single bright, step-by-step application. Native on Linux; on Windows it drives
OpenFOAM inside the Foundation's supported **WSL2 + Ubuntu** route.

> **Never substitutes another OpenFOAM.** OpenCFD / OpenFOAM.com builds, other
> versions and invented commands are rejected at detection time and never used
> as a fallback. Every claim the GUI makes about your installation, mesh,
> residuals and coefficients is computed from real files and processes.

## Download & install

Grab the latest build from [**Releases**](https://github.com/x7z9/OpenFOAM-GUI/releases/latest):

**Windows 10/11 (x64)** — OpenFOAM itself runs inside WSL2 + Ubuntu. The app detects
the Foundation `openfoam14` package on first start and **installs it automatically** into your
default WSL2 Ubuntu (via `wsl.exe -u root`, no password needed). No WSL2 Ubuntu on this
machine? The app now **installs WSL2 + Ubuntu 24.04 for you** — one button, elevated (UAC)
through `wsl.exe --install -d Ubuntu-24.04` — everything is fetched and configured automatically
(usually one reboot); on the next start OpenFOAM installs itself the same way. Manual route:
run `wsl --install -d Ubuntu-24.04` in an elevated Command Prompt, reboot, then open the app.

### WSL2 does not start? That is now a diagnosis, not a dead end

On Windows 11 the most common reason WSL2 "does not work" is **CPU virtualization being
switched off in the BIOS/UEFI** — WSL2 runs a real Linux VM and cannot start without it.
Other frequent causes are the *Windows Subsystem for Linux* / *Virtual Machine Platform*
features being disabled, a stale WSL kernel, or an old WSL1 distribution.

The app's **Windows setup & WSL2** page measures all of it (OS build, optional features,
`HypervisorPresent`, firmware virtualization, kernel boot) and gives the exact fix for *your*
machine — including the BIOS menu names per vendor when the fix cannot be automated. All
commands are Microsoft's documented remedies; administrator steps raise the normal UAC prompt.

Two things it deliberately cannot do: **enable CPU virtualization for you** (that is a
firmware setting) and **bypass a corporate policy**. In those cases it says so plainly and
shows exactly what an administrator needs to change, instead of pretending a button worked.

- `OpenFOAM-GUI-1.9.0-windows-x64.msi` — installer, no admin rights (per-user), Start Menu entry
- `OpenFOAM-GUI-1.9.0-windows-x64.exe` — single-file portable, no install
  (v1.5.1+; the portable `.exe` shipped in v1.3.0–v1.5.0 was broken and is
  superseded — use the MSI or the zip for those versions)
- `OpenFOAM-GUI-1.9.0-windows-x64.zip` — portable one-dir bundle, extract & run `openfoam-gui.exe`

**Linux (x64, Ubuntu 24.04 recommended)** — OpenFOAM Foundation v14 is provisioned automatically from the official Foundation repository; you do not download or install OpenFOAM manually. On first app launch, the `.deb` and portable builds detect a missing runtime and install it after the package-manager transaction has finished. The app then verifies `WM_PROJECT_VERSION=14` and the core solver tools. The system may request administrator authorization (`pkexec`, or a one-time masked sudo password prompt). Network access and administrator approval are required because OpenFOAM is a system package; the password is not saved or logged. A successful setup is shown as **Foundation v14 verified** only after a fresh real probe passes. The automatic install can be explicitly disabled in **Settings → Automatically install OpenFOAM Foundation v14** or `/etc/default/openfoam-gui` (`AUTO_INSTALL_OPENFOAM=0`).

The badge in the title bar is a three-state indicator, and each state means something
different: **“checking v14 runtime…”** = the first probe has not finished yet (it is not a
verdict); **“v14 not detected”** = no Foundation v14 runtime was found and the automatic
installer is handling it; **“Foundation v14 ready”** = a real probe just passed
(`WM_PROJECT_VERSION=14` plus every essential tool). A machine can run OpenFOAM perfectly
while the badge is still in the *checking* state — that is why the screenshot at the top of
this page is captured only after the installer and probe succeed.

Prefer the terminal, or running a headless server? `openfoam-gui --provision` performs the
same automatic install and verification without opening the GUI, and exits non-zero unless
Foundation v14 and all core tools are present.

- `sudo dpkg -i openfoam-gui_1.9.0_amd64.deb` — Debian/Ubuntu package (`.desktop` entry, hicolor icons)
- `openfoam-gui-1.9.0-linux-x64.tar.gz` — portable; extract and run `./openfoam-gui/openfoam-gui`,
  or `./openfoam-gui/install.sh` for a user-level install (`~/.local`)

The first-run install progress is shown in the Environment page and saved to the app configuration directory as `provision.log` (Linux default: `~/.config/openfoam-gui/provision.log`).

`SHA256SUMS.txt` covers every asset. Binaries are unsigned — Windows SmartScreen will
warn on first launch (More info → Run anyway).

## Code signing policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by SignPath Foundation.

- **What gets signed**: the Windows executables published in GitHub Releases —
  `OpenFOAM-GUI-<v>-windows-x64.exe`, `OpenFOAM-GUI-<v>-windows-x64.msi`, and the
  executables inside `OpenFOAM-GUI-<v>-windows-x64.zip`. Only artifacts built by
  GitHub Actions from a tagged commit (`.github/workflows/release.yml`) are
  submitted for signing; every artifact is antivirus-scanned in CI before publication.
- **Roles** (single-maintainer project): author/maintainer — Yadagiri (`@Yadagiri`);
  reviewer — Yadagiri; approver — Yadagiri. The maintainer's GitHub account is protected
  by MFA. Changes from non-committers are reviewed before merge. This policy changes
  only through a reviewed commit to this repository.
- **Privacy**: OpenFOAM GUI has no telemetry, no analytics and no crash reporting, and
  performs no network traffic except from the **optional AI Lab**, which
  contacts only the provider you configure, only when you press Send, and only with your
  API key (the local Quick Connect assistant never contacts an external host at
  chat time; its one-time model download happens on your explicit click). Your key is stored owner-only in `<config-dir>/ai_secrets.json`. OpenFOAM
  itself runs entirely locally (natively on Linux; inside WSL2 on Windows).
- **Security reporting**: open an issue at
  <https://github.com/x7z9/OpenFOAM-GUI/issues>. For sensitive reports, use the
  maintainer's email address listed on the GitHub profile.

## About the SmartScreen / "executable file" warnings on Windows

The warnings mean **the binaries are not code-signed yet** — they are not a virus
detection. The app itself is clean: no telemetry and no hidden network calls (the only network
use are the optional AI Lab you must configure yourself (tool use is off by default) and the bundled Case
  Generator, which is a fully static, offline site on 127.0.0.1), no `eval`/`exec`, argv-based
subprocess handling, dependencies limited to PySide6/matplotlib/numpy, and every
release build is scanned by ClamAV (Linux artifacts) and Microsoft Defender
(Windows build) in CI. The fix is an Authenticode certificate; the release
pipeline signs automatically once one is configured — see
[packaging/SIGNING.md](packaging/SIGNING.md) (including a free route for this
open-source project via the SignPath Foundation). To verify what you
downloaded: `sha256sum -c SHA256SUMS.txt` / `Get-FileHash` against the values in
`SHA256SUMS.txt`.

*Environment screenshot: captured on a clean Ubuntu runner after automatic installation of the official Foundation package and a real v14/tool verification. This reflects the verified post-install state, not the initial first-run check.*

![Environment page](docs/screenshots/01-environment.png)

## Features

- **Environment & Runtime** — verifies `/opt/openfoam14/etc/bashrc`, `WM_PROJECT_VERSION == 14`, and the core solver tools. Missing OpenFOAM is downloaded and installed automatically from the official Foundation repository after system authorization; the GUI never asks you to copy installation commands. The installer script is idempotent (a verified runtime is never reinstalled), bounded (finite network timeouts, three bounded apt attempts, one installer at a time) and self-verifying (exit 0 requires a real version/tool probe). It reports **verified** only after that probe succeeds. ([14-ubuntu](https://openfoam.org/download/14-ubuntu/), [Windows/WSL2](https://openfoam.org/download/windows/))
- **Case Setup** — wizard for 2-D planar cases: lid-driven cavity or
  inlet→outlet duct, SI-unit fluid presets, ν input, laminar or the v14-tested
  RAS models (`kEpsilon`, `realizableKE`, `ShihQuadraticKE`, `LienCubicKE`,
  `kOmega`, `kOmega2006`, `kOmegaSST`, `v2f`, `SpalartAllmaras`), steady (SIMPLE)
  or transient (PIMPLE), verification-of-blockMesh gridding, optional
  `forces`/`forceCoeffs`/`probes` function objects (written to `system/functions`).
  Opening an existing generated case reloads its full configuration.
- **Geometry & Mesh** — `blockMesh` + `checkMesh` with live output, parsed
  mesh-quality tiles (cells, aspect ratio, non-orthogonality, skewness, twist)
  and a quality verdict. `snappyHexMesh` dictionary authoring from your own
  STL is provided as an advanced, never-auto-run action.
- **Models & Boundary Conditions** — physics model and derived turbulence
  estimates (k, ε, ω at a 5 % intensity inflow, y⁺ regime), numerics mode,
  and surgical per-patch BC editing of the `0/` field files (untouched patches
  stay byte-identical; originals backed up to `*.bak`).
- **Validation** — structural, dictionary-syntax, dimension, patch-set,
  empty-patch (2-D) and pressure-anchoring checks, numerics cross-checks, plus
  mesh-quality and solver-log evidence when available. Unknown or missing
  patches, singular pressure fields, inconsistent steady/transient schemes —
  all caught before you spend CPU.
- **Run** — pre-flight validation first; serial `foamRun`, or
  `decomposePar` → `mpirun -np N foamRun -parallel` → `reconstructPar`;
  hard timeouts, SIGTERM-then-SIGKILL cancellation, live console, logs saved
  under `<case>/logs/`.
- **Monitor** — live (1 s refresh) residuals, max Courant number, force
  coefficients, cumulative continuity error — parsed incrementally from the
  solver log and `postProcessing/`; PNG/CSV export.
- **Post-processing** — results inventory (time dirs, function objects, tail-
  averaged Cd/Cl), CSV export, one-click ParaView launch, FEA/FSI guidance,
  and a jump to the reports page below.
- **Tool Check & Install** — probes every tool the workflow can use (OpenFOAM
  programs: blockMesh, snappyHexMesh, checkMesh, foamRun, decomposePar, foamToVTK,
  paraFoam, ParaView, mpirun; external: gmsh, gnuplot; build deps for compiling
  from source: g++, cmake, flex, bison, MPI, Scotch, METIS, CGAL, FFTW) and
  installs the missing ones with one click (official apt packages, elevated via
  pkexec/sudo/WSL-root; never anything else).
- **Terminal** — a real shell inside the app, one sidebar click away. On Linux a
  genuine pseudo-terminal runs `bash -i`: line editing, job control, arrow-key
  history, Ctrl+C/Ctrl+D, interactive commands — exactly like a system terminal
  (verified: `cd`, echo, pipelines all behave). On Windows it drives
  `bash -l` inside your WSL2 distro over pipes (line commands; full-screen TUI
  programs don't render). Nothing starts until you click **Start session**; it
  opens in your current case, can jump to home or back to the case, and
  interrupts/kills cleanly.
- **Data & Reports** — CSV per run (residuals + forces + runtime), a
  self-contained HTML report for sharing, a dataset CSV of all your runs for
  ML, and `foamToVTK` conversion for ParaView. Everything lands under
  `<case>/reports/` or `<workspace>/.ml/` — all files, no fabricated numbers.
- **Complete project report** (final step) — one self-contained HTML download
  with everything about the case: input details, main parameters, the
  OpenFOAM case structure with file/property types, boundary conditions,
  mesh summary, residual/force charts, a full file inventory — plus
  screenshots of all eight workflow steps, captured by the app itself.
- **Python environment** — the ML/analysis packages (numpy, matplotlib, pandas,
  scikit-learn, scipy, pyvista) live in an **isolated venv** inside your
  workspace (`<workspace>/.venv`), installed with one click from the Tool Check
  page; your system Python is never touched.
- **Predict (machine learning)** — train small regression models **on your own
  completed runs** (scikit-learn, or a NumPy ridge fallback) to predict final
  residuals or runtime from the first 5 time levels + case settings; JSON model
  files under `<workspace>/.ml/`. Honest about holdout R²/MAE; refuses to train
  with fewer than 10 runs. See [docs/ML-MODELS.md](docs/ML-MODELS.md) for the
  pretrained-model landscape (NVIDIA PhysicsNeMo-CFD/DoMINO, The Well, DeepCFD)
  and why none of them is a bundled drop-in.
- **Case Generator** — the OpenFOAM Research Masterclass bundled in the app
  (sidebar: TOOLS → *Case Generator*). A pinned, pre-built static export of the
  companion project [x7z9/openfoam-case-generator](https://github.com/x7z9/openfoam-case-generator)
  (MIT), served locally from 127.0.0.1 — fully offline, no account, no network.
  Free-form case generator (checks A–F; foundation-14 and ESI profiles), eleven
  curated projects, template catalogue, studio wizard, calculators and equation
  handbook. Generated cases arrive as ZIP downloads — import them with one click
  (safety-checked) and continue straight into Validate → Run. Nothing leaves
  your machine; pick the **foundation-14** profile in the generator for this app's
  OpenFOAM. Since v1.9.0 it opens **inside the app** (embedded web view) when
  QtWebEngine is available, and falls back to your browser with a visible note
  when it is not — the offline guarantee and the ZIP import are identical either way.
- **AI Lab** — optional CFD chat assistant (Quick Connect local Ollama or any OpenAI/Anthropic/Azure API key).
  New in v1.7.0: **tool use** — tick “Let the assistant use the app’s workflow tools” and the assistant can
  actually work your case: list/validate cases, read files, parse solver logs and mesh output — and, with the
  separate **“Allow action tools”** tick, generate/import/edit cases, run OpenFOAM and export the report.
  Tool use is off by default and session-only. The provider only ever sees the conversation you send it plus
  the tool results from that session. See [docs/MCP.md](docs/MCP.md).
- **MCP server** — the whole workflow as [Model Context Protocol](https://modelcontextprotocol.io) tools
  (`openfoam-gui-mcp`, or `python -m openfoam_gui.mcp_server`, or `openfoam-gui --mcp` on frozen builds).
  Claude Desktop, Claude Code, Cursor, VS Code or any MCP client can then drive OpenFOAM GUI end-to-end:
  environment probe → case generation/import → validation → blockMesh/checkMesh/foamRun → log analysis →
  HTML report. `--read-only` hides all action tools. See [docs/MCP.md](docs/MCP.md). **One click, out of the box:**
  press **⚡ Quick Connect** and the app sets up a free, private, local assistant
  (Ollama, `llama3.2`) — starts the local server, downloads the model once,
  verifies it, and selects it; nothing leaves your machine. Prefer a hosted
  model? Paste any real API key — OpenAI, Anthropic Claude, Azure OpenAI, Groq,
  OpenRouter, Mistral, Google Gemini, DeepSeek, xAI (Grok), Together, Fireworks,
  Perplexity, Qwen, Moonshot, or a custom OpenAI-compatible endpoint — each
  provider entry carries its real base URL and default model plus a
  **Get API key…** button. Your key is stored in `<config-dir>/ai_secrets.json`
  with 0600 permissions, never in settings, never committed. This is the only
  network-enabled part of the application and sends data only when you press
  Send (Quick Connect itself touches the network only to fetch the local model
  from the Ollama registry on your explicit click).
- **Notifications** — a persisted notification centre (sidebar: TOOLS → *Notifications*,
  plus the bell in the title bar). Install results, automatic provisioning, solver runs and
  WSL repairs all report here with a level, a timestamp and — where something went wrong —
  an **action**: *install failed* offers **Open the install log**, *run failed* offers
  **Open Run**, *WSL blocked* offers **Open Windows setup**. Repeated messages collapse into
  a counter (`×200`) instead of flooding the list; history keeps 100 entries for 30 days.
- **Windows setup & WSL2** — on Windows only: measures the OS build, the WSL /
  Virtual Machine Platform features, `HypervisorPresent`, firmware virtualization, the WSL
  kernel and a real `uname -r` inside the distro, then names **one** verdict and the fix for
  it (see the section at the top of this page). Verbatim probe evidence is always shown, and
  `unknown` is never reported as a pass.
- **Settings** — workspace location, default cores, timeouts, log policy,
  automatic OpenFOAM v14 provisioning toggle; corrupt settings self-heal
  (backed up, reset to defaults).

![Case setup](docs/screenshots/02-case-setup.png)
![Run](docs/screenshots/05-run.png)
![Monitor](docs/screenshots/06-monitor.png)
![Validation](docs/screenshots/04-validation.png)
![Terminal](docs/screenshots/07-terminal.png)
![AI Lab — Quick Connect for a free, private local assistant](docs/screenshots/08-ai-lab.png)
![Case Generator — the bundled Masterclass studio](docs/screenshots/09-case-generator.png)
![Windows setup & WSL2 — measured preconditions and the fix for this machine](docs/screenshots/10-windows-setup.png)
![Notifications — install, run and repair outcomes with actions](docs/screenshots/11-notifications.png)

## Requirements

- **Linux** (native): an Ubuntu system supported by the Foundation's v14
  packages (24.04 / 26.04). On first start the app installs `openfoam14` from
  the official Foundation repository itself, verifies it, and only then reports
  ready — the same path works for the `.deb`, the portable tarball, a plain
  `pip install -e .`, and headless servers via `openfoam-gui --provision`
  (passwordless `sudo -n` is preferred there; a desktop session may use
  `pkexec`). The installer is idempotent: an already-verified runtime is left
  untouched, so it is safe on every launch. Other distributions work if
  `/opt/openfoam14` exists (e.g. from source) — detection probes the actual
  bashrc, not the distro.
- **Windows 10/11**: WSL2 + Ubuntu. The app auto-selects your default/first
  WSL2 Ubuntu and installs `openfoam14` into it automatically on first start.
  Native Windows solvers do not exist for the Foundation's OpenFOAM; this
  application does not pretend otherwise.
- **Python ≥ 3.10**, PySide6, matplotlib, numpy (installed automatically).
  The analysis/ML extras (pandas, scikit-learn, scipy, pyvista) install into the
  isolated workspace venv from the Tool Check page — they never touch system Python.

## Install & run (from source)

```bash
git clone <this-repo> && cd OpenFOAM-GUI
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
openfoam-gui                # or: python -m openfoam_gui
openfoam-gui --self-check   # headless integrity check (no GUI)
```

### OpenFOAM Foundation v14 itself

You should never need to run these by hand — the installer and the application do it
for you — but the exact official instructions (embedded verbatim on the Environment page)
are: <https://openfoam.org/download/14-ubuntu/>

The complete, unmodified upstream sources (OpenFOAM-14 and ThirdParty-14, GPLv3) are vendored
inside this repository under `openfoam/` for transparency and build-from-source use; see
[openfoam/README.md](openfoam/README.md). The running application always uses the
official Foundation binaries at `/opt/openfoam14`, not the vendored tree.

```bash
wget -O - https://dl.openfoam.org/gpg.key | sudo tee /etc/apt/trusted.gpg.d/openfoam.asc > /dev/null
sudo rm -f /etc/apt/sources.list.d/*dl_openfoam_org*.list
sudo add-apt-repository "http://dl.openfoam.org/ubuntu main dev"
sudo apt update
sudo apt -y install openfoam14
```

Windows: <https://openfoam.org/download/windows/> (WSL2 + Ubuntu, then the same steps).

## What this application never does

- Installs only the official OpenFOAM Foundation `openfoam14` package from
  `https://dl.openfoam.org/ubuntu`. Missing runtime setup runs automatically on first app
  launch, after any `.deb` transaction has released its package-manager locks. Administrator
  authorization is required when elevation is needed (`pkexec` or a one-time sudo password
  prompt); credentials are neither saved nor logged. Provisioning output is saved in the
  user's app configuration directory and can be explicitly disabled in Settings or through
  the documented provisioning opt-outs. A failed install is never reported as verified.
- Never runs a solver or mesher you did not ask for.
- Never fabricates solver output, residual curves, progress or compatibility.
  If a probe fails, the UI says so and shows why.
- Never silently falls back to OpenCFD/openfoam.com/other versions.
- Never embeds `functions` in `controlDict` (v14 reads `system/functions`).
- Never commits a case to git, never phones home.

## Repository structure

One main folder — the repository itself — with every component neatly grouped
inside it:

```
OpenFOAM-GUI/                  ← the one and only top-level folder
├── README.md · LICENSE · SECURITY.md · pyproject.toml · requirements*.txt
├── .github/workflows/         ← CI (lint, unit matrix, windows-unit, integration-v14) + artifact-gated release pipeline (Linux/Windows smoke, MCP, AV scans)
├── openfoam_gui/              ← the complete desktop application (Python, PySide6)
│   ├── app.py · __main__.py   ← entry: console script, --self-check, --page
│   ├── casegen/               ← case generation, validation, log/mesh/force parsing
│   ├── core/                  ← OpenFOAM/WSL detection, process runner, settings,
│   │                            reports, ML predict, AI client, terminal, provisioning
│   └── ui/                    ← theme, icons, widgets, main window, pages/ (one per step)
├── openfoam/                  ← vendored, unmodified OpenFOAM Foundation v14 sources (GPLv3)
│   ├── OpenFOAM-14/           ← …for transparency & build-from-source; the app uses /opt/openfoam14
│   └── ThirdParty-14/         ← …see openfoam/README.md (pristine snapshots, do not edit)
├── tests/                     ← pytest suite (unit; UI smoke is CI/offscreen)
├── docs/                      ← architecture, testing, ML-models survey, FEA/FSI boundary
├── packaging/                 ← PyInstaller spec, WiX (.msi), .deb build, release notes, signing
└── scripts/                   ← smoke_check.py (headless verification entry)
```

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest tests/           # unit + offscreen UI tests (2 v14 integration tests skip unless v14 present)
ruff check openfoam_gui tests    # lint (line-length 110, tests exempt from assert-lint)
QT_QPA_PLATFORM=offscreen python scripts/smoke_check.py --ui
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the engineering decisions
(execution model, security, parsers, validation philosophy), [docs/TESTING.md](docs/TESTING.md)
for coverage and how CI exercises the real v14 toolchain, and
[docs/FEA-FSI.md](docs/FEA-FSI.md) for the FEA/FSI boundary.

## Verification: the automatic setup is proven, not assumed

The `e2e-first-launch` CI job starts on a **clean Ubuntu 24.04 runner that has no
OpenFOAM** (it asserts `/opt/openfoam14` and `foamRun` are absent), installs this app,
and then boots the real GUI exactly as a first launch does — auto-provisioning on, no
manual steps. The job passes only when:

1. the automatic installer finishes and the header badge reads **Foundation v14 ready**,
2. the app's own probe reports `WM_PROJECT_VERSION=14` with every core tool resolved,
3. `provision.log` shows the official `openfoam.org` repository was used,
4. a second launch is a **no-op** (idempotent — no apt churn on a working system), and
5. a real `blockMesh` → `checkMesh` → `foamRun` cavity solve completes on that
   auto-installed runtime (a skipped solver test fails the job).

That job is unconditional on `main` — you can read its evidence in the run's check
annotations ("Automatic OpenFOAM v14 setup proved", "Real solver run on auto-installed
v14"). The separate `integration-v14` job pre-installs v14 and proves solver behaviour;
this one proves the *installation and verification* path users actually hit.

## Status & limitations (read this)

- The GUI is developed and unit/offscreen-tested on Linux. **The `integration-v14`
  CI job installs `openfoam14` from the Foundation repository and runs the steady
  cavity archetype end-to-end** (blockMesh → checkMesh → foamRun, then parses the
  real solver log — all assertions pass on this branch). End-to-end execution has
  not been exercised on a Windows machine, and only the cavity archetype has been
  solver-run; other archetypes are template/parser-verified, not solver-verified.
- `snappyHexMesh` case authoring is written but the dictionary is **never
  auto-run**; validate STLs independently.
- Solver-log and `forceCoeffs`/`forces` parsing is fixture-tested against the
  documented v14 formats; exotic solver variants may not parse completely —
  unparseable lines are ignored by design and never crash a run.
- FEA / fluid–structure interaction is deliberately out of scope; see
  [docs/FEA-FSI.md](docs/FEA-FSI.md).
- **The Windows WSL2 repairs are prescribed, not hardware-verified.** The verdict
  *selection* is unit-tested and the Windows unit job runs the same logic on a real
  Windows runner, but the elevated `dism` / `bcdedit` / `wsl --install` commands have
  not been executed on physical Windows hardware from this repository's CI, and
  firmware behaviour (BIOS virtualization, NX) cannot be simulated. The diagnosis is
  measured; the fixes are Microsoft's documented remedies for each measured state.
- **The embedded Case Generator needs QtWebEngine.** When it is absent (slim installs,
  some Linux distributions) the page says so and opens your browser instead; it never
  fails and never silently changes behaviour.

## License

MIT. OpenFOAM is a registered trademark of OpenCFD Ltd; the OpenFOAM Foundation
and openfoam.org are the canonical sources of the version 14 release.
