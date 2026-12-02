## OpenFOAM GUI v1.9.0 — WSL2 diagnosis that finds the real fault, notifications, branding

**The release that fixes "it doesn't work on Windows 11."** OpenFOAM Foundation v14
has no native Windows build, so it runs inside Ubuntu on WSL2 — and when WSL2 cannot
start, nothing in this app can run. Until now the app offered a single `wsl --install`
button and stopped there, so a disabled BIOS virtualization setting, a stale kernel or
an old WSL1 distro all produced the same unexplained blank failure.

"WSL doesn't work" is not one failure. It is a small set of measurable states, each with
a different fix. This release measures, then advises.

### Windows setup & WSL2 — a real diagnosis

New page (Windows hosts only), plus a **Diagnose this PC** button on the Environment page
exactly where users discover the problem. It probes the OS build, the three optional
features, `HypervisorPresent`, firmware virtualization, `wsl --status`, the distro list
and a **real `uname -r` inside the distro**, then returns one verdict:

| Measured state | Verdict | Fix offered |
|---|---|---|
| `HypervisorPresent=False`, firmware virtualization off | `virtualization-off` | BIOS/UEFI: Intel VT-x / AMD-V + NX |
| Firmware on, hypervisor absent (`HCS_E_HYPERV_NOT_INSTALLED`) | `virtualization-off` | BIOS: NX / No-Execute, then `bcdedit /set hypervisorlaunchtype Auto` |
| *Windows Subsystem for Linux* / *VirtualMachinePlatform* disabled | `features-off` | `dism ... /enable-feature` + reboot |
| `wsl.exe` absent | `wsl-missing` | `wsl --install -d Ubuntu-24.04 --no-launch` |
| WSL present, no distro registered | `no-distro` | `wsl --install -d Ubuntu-24.04` |
| Distro version 1 | `wsl1-only` | `wsl --set-default-version 2` + `--set-version` |
| Distro registered, kernel will not boot | `wsl-broken` | `wsl --update --web-download` (then reboot) |
| Distro boots a kernel | `wsl2-ready` | nothing — OpenFOAM installs itself |

- **`unknown` is a first-class answer** and is never rendered as a pass — a missing
  PowerShell probe reports *unknown*, not *ok*.
- **`wsl2-ready` requires proof:** a clean platform probe *and* a real kernel boot *and*
  features not reported disabled.
- **Remedies are filtered by verdict**, so a working machine is never told to install WSL,
  and the BIOS hint appears only when firmware virtualization is genuinely measured as off
  — otherwise the NX hint is offered instead. Sending someone into the BIOS for the wrong
  setting is worse than saying nothing.
- Every precondition is shown **with its verbatim evidence**, and administrator steps raise
  the real UAC prompt (argv vectors only, never a shell string).

Two things it deliberately cannot do: **enable CPU virtualization** (a firmware setting)
and **bypass corporate policy**. It says so plainly and shows what an administrator must
change, instead of pretending a button worked.

### Notifications

A persisted notification centre (`~/.config/openfoam-gui/notifications.json`, atomic
writes, 100-item cap, 30-day expiry, torn writes tolerated).

- Levels `info/success/warning/error`; the caller picks from measured facts.
- Repeats with the same title+level+source **collapse into a counter**, so a solver
  warning logged 200 times is one entry showing `×200`.
- A notification can carry an **action**, so a failure is never a dead end:
  *install failed* offers **Open the install log**, *run failed* offers **Open Run**,
  *WSL blocked* offers **Open Windows setup**.
- The top-bar bell colours itself by the worst unread level; the Notifications page shows
  the full history.

Wired sources: runtime verification, automatic provisioning (success and failure), solver
run completion and failure, WSL diagnosis and repair.

### Case generator opens inside the app

The bundled Case Generator can now run in an embedded web view instead of being sent to an
external browser. Where QtWebEngine is unavailable (slim installs) the app **says so and
falls back to the browser** — it never fails, and the offline guarantee is unchanged.

### Branding and application icon

`core/branding.py` is now the single source of truth for the mark. It paints one geometry
at any size, builds the multi-resolution window icon (16→512, so the taskbar is crisp on
HiDPI), and regenerates the committed PNG set and multi-size `.ico` used by the installers.
The window sets its icon and desktop file name at startup. Linux `.deb`/tarball installs
gain 48/128/256/512 hicolor icons.

### Adaptive layout, carried over from v1.8.0

Every page is hosted in a vertical scroll area, the window sizes itself to the screen
(never larger than the display, floor 900×560), and the sidebar collapses to an icon rail
on narrow screens. Tested from 4K down to 1024×600.

### Real defects fixed in this release

- **Sidebar labels were clipped in half** at every window size: QSS padding does not feed
  into `sizeHint()`, so rows were allocated Qt's 24px default for ~47px of padded text.
  Height now derives from font metrics, with a regression test.
- **A widget attribute silently did nothing** — `QLabel` has a read-only `headline`
  property, so Qt dropped the assignment and left the attribute `None`.
- The sidebar keeps literal `&&` in "Geometry && Mesh" and similar titles: Qt treats a
  single `&` as a mnemonic marker and swallows it. This is intentional and documented in
  the source so it is not "fixed" again.

### Verification

304 tests pass (2 pre-existing skips), ruff clean, and no page overflows or overlaps at
1024×600, 1280×720 or 1366×768. The Windows unit job runs this same logic on a real
Windows runner.

### Honest limitation

The elevated `dism` / `bcdedit` / `wsl --install` invocations are Microsoft's documented
remedies and their **selection is unit-tested**, but they have not been executed on
physical Windows hardware from this repository's CI, and firmware behaviour (BIOS
virtualization, NX) cannot be simulated. The diagnosis is measured; the fixes are the
documented ones for each measured state. Artifacts remain **not code-signed** (see the
SmartScreen notes).

---

## OpenFOAM GUI v1.7.3 — automatic setup proven on a clean Ubuntu server

Release hardening: the published Linux `.deb` is now checked for the automatic-provisioning
path itself — `--version` must match the tag, `--help` must expose `--provision`, and
`--provision` on a host without OpenFOAM must fail honestly instead of claiming success.

- Linux first launch now automatically installs the official Foundation `openfoam14` package when missing. Passwordless `sudo -n` is preferred because it works on headless/remote servers; a desktop session may use the system authorization prompt (`pkexec`) or a one-time masked sudo password dialog whose input is sent through a one-shot stdin pipe and is never stored or logged.
- The automatic install is now idempotent, bounded and self-verifying: it exits immediately when a verified v14 runtime already exists (safe on every launch), takes a single-installer lock, retries apt at most three times with finite network timeouts, installs only missing prerequisites from Ubuntu's own archive, and exits 0 only after a real `WM_PROJECT_VERSION=14` + core-tool probe. Network failures now explain themselves in user terms instead of surfacing raw apt errors.
- `openfoam-gui --provision` runs that exact same automatic install and verification headlessly (useful for servers and for reproducible CI proof).
- A Linux `.deb` post-install hook no longer launches nested `apt-get` while `dpkg` owns package locks. Provisioning runs at first app launch, after package installation has completed; the app automatically retries after authentication, then performs a fresh version/tool verification.
- The header badge no longer shows a red "v14 not verified" from the first frame. It is honest about what it knows: **checking v14 runtime…** before the first probe, **v14 not detected** when no runtime was found (the installer handles it), and **Foundation v14 ready** only after the runtime probe passes. A perfectly working OpenFOAM installation can never be depicted as broken by a placeholder label.
- The green ready state requires `WM_PROJECT_VERSION=14` and all essential workflow tools (`blockMesh`, `checkMesh`, `foamRun`, `decomposePar`, `reconstructPar`). A directory or package name alone never counts as verification.
- Screenshots are captured only on a host whose probe actually reports v14; the capture script now refuses to run otherwise, so documentation images can never show a state that does not exist. CI gains an `e2e-first-launch` job that starts on a clean Ubuntu 24.04 runner (no OpenFOAM), boots the real GUI, requires the automatic install to reach "Foundation v14 ready", confirms a second launch is a no-op, and then runs a real cavity solve.
- Linux provisioning output is shown in the Environment page and saved in the user's app configuration directory. The app respects `/etc/default/openfoam-gui` opt-out without evaluating it as shell code.

Network access to the official Foundation repository and system administrator authorization are unavoidable requirements for automatic installation. A user without network access or permission to install system packages cannot be made to install OpenFOAM silently; failures remain visible and are not labeled verified.

---

## OpenFOAM GUI v1.7.1 — CI verification of the frozen `--mcp` path

**CI-only release-preparation update; no end-user feature changes.** The release workflow verifies real frozen and installed artifacts before publication:

- Linux frozen bundle: `--self-check`, all-page `--smoke-ui`, then MCP stdio `initialize`/`ping`.
- Installed Linux `.deb`: MCP `initialize` and `tools/list`.
- Windows frozen bundle and installed MSI: `--self-check`/`--smoke-ui`, plus installed MCP `initialize` and `tools/list`.
- Linux artifacts are scanned with ClamAV; Windows artifacts are scanned with Microsoft Defender before packaging.

The offscreen `--smoke-ui` check disables first-run detection/provisioning so it cannot start background work during process teardown; normal application launches retain the normal first-run behavior. Artifacts remain **not code-signed** (see the warnings in this document).

---

## OpenFOAM GUI v1.7.0 — the whole workflow, controllable by AI (AI tool use + MCP server)

**AI integration now reaches every part of the workflow.** Until now the AI Lab was a chat box with an
optional pasted case summary; this release turns the assistant into an operator of the app itself.

### MCP server — `openfoam-gui-mcp`
- New Model Context Protocol (stdio, newline-delimited JSON-RPC 2.0, stdlib-only) server:
  `openfoam-gui-mcp` after pip install, `python -m openfoam_gui.mcp_server`, or
  **`openfoam-gui --mcp`** on frozen builds (also `--mcp-workspace DIR`, `--mcp-read-only`).
- Serves the complete workflow as MCP tools: `workspace_info`, `host_info`, `detect_environment`,
  `tool_check`, `get_case_config`, `list_case_files`, `read_case_file`, `validate_case`,
  `check_mesh_quality`, `analyze_case_log` (read-only) plus action tools `generate_case`,
  `import_case_zip`, `run_openfoam`, `write_case_file`, `export_case_report`.
- Safety model: no sockets (stdio only); cases referenced **by name**, resolved inside the workspace;
  reads/writes confined to the case directory; `run_openfoam` executes an allowlist of Foundation v14
  binaries, argv-based, timeout-capped, logs to `<case>/logs/log.<tool>`; `write_case_file` keeps
  timestamped backups and refuses to overwrite without `overwrite: true`; `--read-only` hides *and*
  refuses action tools. `initialize`, `ping`, `tools/list`, `tools/call`, `prompts/list`,
  `prompts/get` (`validate-case`, `diagnose-solver-log`), empty `resources/list`.
- Client configs for Claude Desktop / Claude Code / Cursor / VS Code: [docs/MCP.md](../docs/MCP.md).

### AI Lab — tool use (opt-in, session-only)
- New checkboxes: **“Let the assistant use the app’s workflow tools”** (read-only tools: workspace,
  validation, mesh and solver-log analysis, reports) and, separately, **“Allow action tools too”**
  (generate/import/edit cases, run OpenFOAM). Both off by default; action consent resets on restart.
- The assistant runs a provider-native tool loop (OpenAI/Azure `tools` + `role:"tool"`; Anthropic
  `tool_use`/`tool_result`), bounded to 6 rounds, with every call and a result preview shown in the
  transcript. Tool calls run in the local worker thread — never on the GUI thread.
- Errors are fed back to the model instead of aborting the conversation; malformed model tool
  arguments are reported as tool errors.

### Also in this release
- `openfoam-gui --smoke-ui` now walks **all** pages via `PAGE_ORDER` (it silently skipped the
  tool/terminal/reports/predict/AI pages before).
- Suite grew to `189 passed, 3 skipped` (+33): tool registry schemas/gating/confinement, MCP
  protocol + a real stdio subprocess round-trip, AI tool-loop round-trips (OpenAI + Anthropic, mocked).
- Version 1.7.0; docs updated (README, ARCHITECTURE, TESTING, packaging/README, new docs/MCP.md).

### Notes
- The AI Lab remains the only component that talks to the network; in tool mode the provider receives
  tool *results* you allow through — review before enabling action tools.
- Artifacts are **not code-signed** (see the warnings in this document for v1.3.0–v1.5.0). Verify with
  `SHA256SUMS.txt` / `Get-FileHash`; `openfoam-gui --version` prints `1.7.0`.

---

## OpenFOAM GUI v1.6.0 — bundled Case Generator (OpenFOAM Research Masterclass)

**New TOOLS section: "Case Generator" — the OpenFOAM Research Masterclass web app, bundled in the installer and served offline from 127.0.0.1.**

### What's new
- New sidebar entry TOOLS → **Case Generator** (`ui/pages/generator.py`).
- The bundled static export is the pinned, pre-built output of the companion
  project [x7z9/openfoam-case-generator](https://github.com/x7z9/openfoam-case-generator)
  (MIT), upstream commit `8fcf3df…` (2026-11-28), embedded at
  `openfoam_gui/web/masterclass` (6.0 MB, 191 files) — a Next.js static export;
  no Node.js at runtime, no account, no network calls of ours. It is served by
  the app itself on an ephemeral 127.0.0.1 port (stdlib `http.server` in a daemon
  thread, read-only), and shuts down with the app. A health check is built in
  (`/` and `/generator/` must return 200) and fails closed otherwise.
- **Import generated ZIP…** safely brings a downloaded case ZIP into the
  workspace (`core/casezip.py`): rejects absolute/drive-letter/UNC paths,
  `..` segments, control characters, Windows reserved device names, symlink
  entries and excessive file counts/sizes; never clobbers an existing folder
  (auto `-2` suffix); refuses to keep partial output on failure; restores the
  exec bit for `All*` scripts. The imported case becomes the current case
  (`ctx.set_case`) and flows straight into Validate → Run like any other case.
- Bundle provenance (`openfoam_gui/web/README.md`, `BUILD.json`,
  `LICENSE.upstream`) and a reproducible rebuild script
  (`scripts/build_masterclass_web.sh`, pinned to the upstream commit) are
  included.
- Wheels, PyInstaller one-dir/onefile bundles and the Linux `.deb` all embed the
  web assets; frozen builds resolve them from `sys._MEIPASS/web`.
- 156 unit tests passed (3 skipped — Qt smoke runs in CI). New
  `tests/test_masterclass.py` covers real loopback serving of the bundled
  export, health-check failure paths, ZIP import round-trip, traversal /
  absolute-path / symlink refusal, exec-bit restore and partial-failure cleanup.

### Notes
- Pick the **foundation-14** profile in the generator — this app drives OpenFOAM
  Foundation v14.
- Artifacts are **not code-signed** (the warnings documented above still apply).
  Verify with `SHA256SUMS.txt` / `Get-FileHash`; `openfoam-gui --version` prints
  `1.6.0`.

---

## OpenFOAM GUI v1.5.1 — Windows portable (.exe) artifact fixed and CI-gated

**Fixes a real defect in the release pipeline: the single-file Windows portable exe shipped in v1.3.0–v1.5.0 was not a working portable build.**

### The problem
- `OpenFOAM-GUI-<v>-windows-x64.exe` — advertised as "single-file portable, no install" — was ~7.9 MB in v1.3.0, v1.4.0 and v1.5.0.
- A self-contained PySide6 + numpy + matplotlib executable is tens of MB by construction (the same app, shipped as the one-dir bundle, is ~77 MB as the `.zip`; the Linux tarball is ~120 MB). The ~7.9 MB exe could not contain that runtime.
- Root cause: it was built with `pyinstaller packaging/app_entry.py --onefile --windowed` — no spec, no repo-root `pathex`, none of the bundle's hiddenimports — unlike the bundle (`packaging/openfoam-gui.spec`), which also sets `pathex=[ROOT]` and `collect_submodules("matplotlib.backends") + ["numpy"]`.
- Why it shipped unnoticed: the onefile offscreen probe in the release workflow is deliberately **non-gating** (bounded `timeout 180`, `::warning::` on failure) after two v1.3.0 runs blocked ~45 minutes on this exact step (PyInstaller onefile extraction + Defender real-time scanning). Non-blocking probe + broken build = broken asset, silently published. `--self-check` imports no Qt, so even a passing probe said nothing about the GUI runtime.
- The MSI (silently installed and exercised on every release) and the `.zip` (the one-dir bundle) were always built from the verified `openfoam-gui.spec` and are **not** affected by this defect.
- **If you downloaded `OpenFOAM-GUI-<v>-windows-x64.exe` (v1.3.0–v1.5.0), switch to the MSI (recommended) or the `.zip`, or upgrade to v1.5.1.**

### The fix
- New `packaging/openfoam-gui-onefile.spec`: the portable exe is now built from the **same Analysis as the verified bundle** (`pathex=[ROOT]`, `collect_submodules("matplotlib.backends") + ["numpy"]`, same datas/excludes/icon), onefile output.
- New **hard CI gate** in the release workflow: if the portable exe is smaller than 30 MB, the release **fails** and the broken artifact is never published. (Deterministic check for exactly this failure mode — independent of the flaky onefile/Defender boot behaviour, which remains a bounded, non-blocking probe.)
- `packaging/README.md` artifact table updated: the portable exe is now listed as spec-built and size-gated.

### Compatibility / notes
- No application code changed; v1.5.1 is v1.5.0 + packaging/version bump. The AI Lab Quick Connect and any-real-API-key support from v1.5.0 are unchanged.
- SHA256SUMS.txt on v1.5.1 covers the rebuilt artifacts.

### Verification
- Release workflow on the v1.5.1 tag must show: bundle build OK → onefile build OK + **size gate ≥ 30 MB** → onefile probe (non-gating) → Defender/ClamAV scans → MSI silent install + installed-exe smoke → publish. A failing size gate stops the release by design.
- If the size gate fails on the runner, this tag will produce no release and the issue will be treated as a build-system failure (not shipped).

## OpenFOAM GUI v1.5.0 — Any real API key, plus a one-click local assistant (the new default)

**The AI Lab now works with any real, hosted API key out of the box — and a fresh install defaults to a free, private local assistant you set up with a single click.**

### What's new
- **Default integration: Ollama (local, free, no API key).** A fresh install now selects the local assistant by default. Press **⚡ Quick Connect** and the app:
  1. finds a local `ollama` binary (or tells you exactly where to install it — <https://ollama.com/download>),
  2. starts the local server on 127.0.0.1:11434 (`ollama serve`),
  3. downloads `llama3.2` once (~2 GB) when missing (`ollama pull`),
  4. verifies the daemon with a one-word smoke call,
  5. saves the selection and wires the chat up.
  After Quick Connect, chat works fully offline — no account, no key, nothing leaves your machine. Quick Connect runs only on that explicit click — never at startup, never on a timer. If Ollama is missing or the server won't start, you get a precise, actionable error instead of a silent failure.
- **Any real API key is supported.** The provider registry grew from 9 to 16 real services, each with its real base URL, a sane default model, and a **"Get API key…"** button that opens the provider's official key page:
  OpenAI · Anthropic Claude · **Azure OpenAI** (new: deployment-scoped base URL, `api-key` header, `api-version=2024-10-21` pinned automatically) · Groq · OpenRouter (many models) · Mistral · Google Gemini · DeepSeek · xAI (Grok) · Together AI · Fireworks AI · Perplexity · Qwen (DashScope) · Moonshot (Kimi) · Ollama locally · Custom OpenAI-compatible endpoint.
- Custom endpoints may run **keyless** (llama.cpp, vLLM, …) — base URL + model name is enough, as before; a key is used iff one is provided.
- Azure OpenAI: point the base URL at the deployment (`https://<resource>.openai.azure.com/openai/deployments/<deployment>`); requests carry `api-key` and pinned `api-version`. The `model` field is informational — the deployment in the URL decides the actual model.
- Failure messages now say what to do (e.g. "Ollama not running → click ⚡ Quick Connect"), and the AI Lab documents the Quick Connect privacy contract (local-only; the one-time ~2 GB model download happens only on your click).

### Compatibility / notes
- Secrets handling unchanged: `<config-dir>/ai_secrets.json`, 0600, atomic replace; `OPENFOAM_GUI_AI_KEY` environment override wins over the stored key; the stored key is never echoed back into the UI.
- The new default applies only when no secrets file exists — **your existing configuration is untouched.**
- Not-configured / connection-refused messages for the local assistant now point at Quick Connect.
- New capture `docs/screenshots/08-ai-lab.png` added to the docs (AI Lab with Quick Connect).

### Verification
- Unit suite: `143 passed, 3 skipped` locally (up from 134; +9 tests). New tests: fresh-install default is the local assistant; Azure configured semantics; Azure request shape (deployment URL, `api-version`, `api-key` header, no `Authorization`); keyless custom endpoints; Quick Connect happy path (no pull when the model exists), pull-on-missing, failed-pull error, server-not-starting timeout. Network fully mocked, per house rules.
- The Ollama smoke path itself needs a machine with Ollama installed; it is covered by mocked-transport unit tests only. Hosted providers are verified by you with your key via **Test connection** — no hosted credentials were used in testing, and none are bundled.
- Qt/libGL unavailable on the dev sandbox — offscreen UI tests and screenshots run in CI (source of truth).

## OpenFOAM GUI v1.4.0 — No-scroll, screen-fit layout · every page fits the window

**The software now behaves like a desktop application, not a website: no page scrolls, the window opens sized to your screen, and every graph fills the space it is given.**

### What changed since v1.3.0
- **Environment & Runtime refit** — host platform and OpenFOAM target now share one row; the v14 verification card subtitle fits one line; the official install commands render at 9.5 pt monospace (12 lines, no scroll bars); references are a compact inline row. Previously the page clipped its install list and reference links at the default window size.
- **Live Monitor charts are responsive** — the convergence figure re-renders at the exact pixel size of its container on every resize (no fixed `figsize` constraints), so residuals, Courant, forces and continuity plots are always fully visible and crisp.
- **Validation page refit** — one-line header; guidance text tightened; the bottom of the "What is checked" card is no longer clipped.
- Stat tiles are slightly tighter (18 pt values, smaller padding).
- **Screenshots re-captured** for every documented page — including a new **07-terminal.png** — from the adaptive no-scroll UI in CI (`screenshots` workflow).
- The no-scroll, screen-fit layout itself shipped ahead of v1.4.0 in #14–#18 (all pages stretch to the window; dominant sections expand; window opens at `min(1500, screen−48) × min(920, screen−48)` with a 1024×800 floor; Case Setup wizard uses internal sub-tabs so dense forms never squeeze).

### Verification
- Unit + UI smoke: 14 pages construct/navigate offscreen in CI; ruff clean; suite `134 passed, 3 skipped` locally (Qt/libGL not available on the dev sandbox — CI is the source of truth for the offscreen UI tests).
- Screenshots in this release are real offscreen captures of the shipped UI, not mock-ups.
- Windows→WSL2 Terminal path remains unverified on physical Windows hardware (unit/CI-tested only).

## OpenFOAM GUI v1.3.0 — Single-folder layout, embedded Terminal, complete project report

**One clean main folder, and a real shell inside the app — plus the complete-project-report feature merged since v1.2.0.**

### Single-folder layout (structure cleanup)
- The repository is now a single, cleanly grouped **OpenFOAM GUI** main folder.
  No more split `src/` and `third_party/`:
  - `openfoam_gui/` — the complete application, at the repository root (flat
    setuptools layout; editable installs and the console script work from the root).
  - `openfoam/` — the vendored, unmodified OpenFOAM Foundation v14 + ThirdParty-14
    sources (GPLv3), moved from `third_party/` (pure renames, content-identical).
  - Everything else (`tests/`, `docs/`, `packaging/`, `scripts/`, `.github/`) sits
    alongside them in the same root. README now documents the full tree.
  - CI lint command updated to the flat layout (`ruff check openfoam_gui tests`).

### Embedded Terminal (new page, TOOLS section)
- **Linux**: `bash -i` on a genuine POSIX pseudo-terminal (fork/setsid/TIOCSCTTY) —
  full tty semantics: line editing, job control, arrow-key history, Ctrl+C/Ctrl+D,
  interactive commands. Verified: arithmetic echo, `cd`/`pwd` round-trip, clean exit.
- **Windows**: `wsl.exe -d <distro> -- bash -l` over stdio pipes — line commands work;
  full-screen TUIs (vim/top/less) don't render (the page says so). Distro: from the
  Environment selection, else the first WSL2 Ubuntu.
- Nothing starts until you click **Start session** — no shell is spawned when the
  app launches. Opens in your current case; buttons for Current case / Home /
  Restart; interrupt and kill wired to Ctrl+C / Kill; Ctrl+L clears scrollback,
  Ctrl+D sends EOF, Ctrl+V / Shift+Insert pastes, arrow keys forwarded as escape
  sequences (PTY), local echo/backspace line editing (pipe mode).
- `core/terminal.py` is Qt-free and covered by 14 new unit tests (`tests/test_terminal.py`);
  the UI smoke test now covers 14 pages.
- Honest status: Unix PTY path verified live on this branch; the Windows→WSL pipe
  path is unit-tested and mirrors the app's existing wsl.exe usage but has NOT been
  run on a Windows machine — please report issues.
- Safety: the Terminal is a real shell with your user's privileges (like a system
  terminal). It is not sandboxed; nothing is sent anywhere.

### Complete project report (merged after v1.2.0)

- **Post-processing → "Complete project report" card** (step 8 of the workflow).
  One click downloads a single self-contained HTML file — no dependencies,
  prints to PDF via the browser — covering the whole case:
  - input details: case path, created/modified, solver banner, logs, time dirs,
    OpenFOAM version + everything the app captured this session (environment
    verdict, case configuration, mesh quality, validation, last run, monitor);
  - main parameters parsed from every `system/*` and `constant/*` dictionary
    (flat keys and nesting — `RAS.model`, `divSchemes.div(phi,U)`);
  - the OpenFOAM case structure as an annotated tree (`0/`, `constant/`,
    `system/`) with the role of every known file;
  - property files & types: FoamFile `class`/`object`/format/size/lines table;
  - boundary conditions patch-by-patch for every field in `0/`;
  - mesh: polyMesh patch table + ASCII point/face/cell counts (binary reported
    as binary);
  - results: embedded residual/Courant/force charts + final residuals (from the
    solver logs);
  - full file inventory with sizes;
  - screenshots of all eight workflow steps, captured by the app itself at
    download time;
  - collapsible appendix with the verbatim dictionaries.
- Reports now also consider OpenFOAM-convention `log.<tool>` logs (e.g.
  `log.foamRun`) in addition to app-written `*.log` files — manual runs are no
  longer invisible to the reports/Predict tooling.
- matplotlib figures are closed after rendering (no more "too many open figures"
  warnings during long sessions).
- Verification: 18 new unit tests (`tests/test_project_report.py`); suite now
  `120 passed, 3 skipped` locally (UI smoke still needs libGL — runs in CI).

## OpenFOAM GUI v1.2.0 — Tool Check, Data & Reports, Predict (ML), AI Lab, one-shot Windows setup

**Native Linux, and Windows via WSL2 + Ubuntu — and on a fresh Windows machine the app now bootstraps WSL2 itself.**

### What changed since v1.1.0

- **One-shot Windows setup (item 2).** If no WSL2 Ubuntu exists, the Environment page shows
  **"Install WSL2 + Ubuntu 24.04 automatically"** — one click, elevated via UAC, running the
  official `wsl.exe --install -d Ubuntu-24.04`. The elevated installer enables WSL2 +
  Virtual Machine Platform, installs the WSL2 kernel and the distro; the app drives
  OpenFOAM's own install automatically on the next start (one reboot usually required).
  Nothing downloads manually, ever.
- **Tool Check & Install page (items 3–5, 7).** Probes every tool the workflow can use on
  the same target the app uses (native Linux or the selected WSL2 Ubuntu): OpenFOAM
  programs (blockMesh, snappyHexMesh, checkMesh, foamRun, decomposePar, reconstructPar,
  foamToVTK, paraFoam, ParaView, mpirun/OpenMPI), external tools (gmsh, gnuplot), build
  dependencies for compiling from source (g++/build-essential, cmake, flex, bison,
  libopenmpi-dev, libscotch-dev, libmetis-dev, libcgal-dev, libfftw3-dev, zlib1g-dev),
  and the isolated Python environment. Missing pieces install with one click via
  pkexec/sudo (`sudo -n`) or `wsl.exe -u root` (no password on Windows).
  Only official Ubuntu packages — no PPAs, no random tarballs.
- **Isolated Python environment (item 7).** numpy, matplotlib, pandas, scikit-learn,
  scipy and pyvista install into `<workspace>/.venv` — never your system Python —
  created and installed with one click from the Tool Check page.
- **Data & Reports page (item 6).** CSV per run (residuals + force coefficients + runtime),
  a **self-contained HTML report** (one file, images embedded — share with anyone),
  **dataset CSV** for ML (`dataset-runs.csv` one row per run, `dataset-series.csv` long
  per-time-level format, under `<workspace>/.ml/`), and **foamToVTK** (VTK export for
  ParaView). Numbers, never fabricated — everything comes from your logs.
- **Predict (machine learning) page (items 8–9).** Trains ridge-regression models
  **on your own completed runs** (scikit-learn, or a NumPy ridge fallback; JSON models
  under `<workspace>/.ml/`). Features = residuals at the first 5 time levels + early max
  Courant + mesh cells when the logs record them. Targets: execution time, time levels,
  final residual of each field. 20% holdout reported honestly; refuses to train with
  fewer than 10 runs. v1.2 ships no bundled pretrained models — none exist that automate
  arbitrary v14 cases; see `docs/ML-MODELS.md` for the full survey (NVIDIA
  PhysicsNeMo-CFD/DoMINO, The Well, DeepCFD) and why.
- **AI Lab (item 12).** Optional chat assistant for CFD/OpenFOAM Foundation v14 — bring
  your own API key (OpenAI, Anthropic Claude, Groq, OpenRouter, Mistral, Gemini,
  DeepSeek, Ollama locally, or any custom OpenAI-compatible endpoint) or run fully local
  with Ollama (no key). v14-specialist system prompt. Your key is stored owner-only
  (0600) in `<config-dir>/ai_secrets.json` — never in settings.json, never committed.
  Off by default; **no key → no network traffic of any kind from the app**. This is the
  only network-enabled component and it talks only to the provider you configure, only
  on Send. Privacy note updated in README and SECURITY.md.
- **Sidebar reorganization.** The workflow steps are unchanged (1–8); the four new pages
  live under a new **TOOLS** section below them (Tool Check, Data & Reports, Predict (ML),
  AI Lab). Workflow menu gained the new entries.

### Fixes

- `logparse`: force-coefficient lines with solver prefixes (e.g. `forces::Cd = 0.48`)
  were never parsed — now matched anywhere in the line.
- AI Lab: fixed duplicate user messages being sent to providers (user text was appended
  twice); history bounded at 40 messages; failed sends no longer corrupt history.
- Tool check: dpkg `un`/`pn`/… status codes now read as "not installed" with the raw
  status shown (was displayed raw, e.g. `un`).

### Notes for CI / packagers

- Version bump to 1.2.0 (`pyproject.toml`, `openfoam_gui.__version__`).
- New unit tests: `tests/test_reports_predict_ai.py` (26 tests) — dataset building,
  training/loading/predict round-trip, secret storage permissions, provider payload
  shapes with a mocked transport, probe-output parsing, venv layout. Suite:
  102 passed, 3 skipped (2 v14 integration tests + the offscreen UI smoke when Qt
  runtime libraries are unavailable on the host).
- The UI smoke test now covers 13 pages (was 9). Qt-dependent tests run in CI
  (offscreen) with real system Qt libraries.

---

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
