# Architecture — OpenFOAM GUI (Foundation v14)

Audience: maintainers and reviewers. Every decision below is deliberate; amend
here first when changing course.

## 1. Product scope and hard constraints

- **Target runtime: OpenFOAM Foundation v14 only** (openfoam.org), on Linux
  natively and on Windows through the Foundation-documented WSL2 + Ubuntu
  route. There is no official native Windows OpenFOAM; the application models
  exactly that and says so in the UI.
- **Never fake anything.** Detection, verification, solver progress, residuals,
  forces: everything rendered by the GUI comes from files and processes on the
  user's machine. If a probe fails, the reason is surfaced verbatim.
  Synthetic progress bars or "successful" banners without evidence are treated
  as defects.
- **User approval before optional tooling** (ParaView/paraview, snappyHexMesh
  meshing steps, anything requiring sudo). Nothing is installed silently.
- **FEA/FSI is out of scope** of the core product; only validated paths are
  documented (docs/FEA-FSI.md). We do not approximate structural FEM.

## 2. Technology choices

| Decision | Choice | Rationale |
|---|---|---|
| Language | Python ≥ 3.10 | v14 is C++-centric; Python is the sanctioned glue for GUIs and the ABI is stable for Qt wheels. |
| GUI toolkit | PySide6 (LGPL) | Mature, themable, fast offscreen rendering for CI smoke tests. LGPL compatible with MIT app code. |
| Plots | matplotlib (Agg/Qt) | Renders server-side style plots without a display; exports PNG directly. |
| Layout | flat layout (`openfoam_gui/` at repository root), setuptools | Single main folder; the installed package is importable from the repo root. |
| Tests | pytest + pytest-qt | Offscreen (`QT_QPA_PLATFORM=offscreen`) so CI runs UI tests headlessly. |
| Lint | ruff | Single tool for pyflakes/pycodestyle/isort/bugbear subset; line-length 110. |

## 3. Execution model (how OpenFOAM is actually invoked)

OpenFOAM is never executed "bare". Every invocation goes through the official
environment script, mirroring what a Foundation user does in a terminal:

```
Linux:    bash -lc '. /opt/openfoam14/etc/bashrc && exec <tool> <args…>'   (cwd = case dir)
Windows:  wsl.exe [-d <distro>] -- bash -lc 'cd <posix case path> && . bashrc && exec …'
```

- Argument safety: argv vectors, never `os.system`; dynamic fragments are
  `shlex.quote`d; control characters rejected; tool names restricted to
  `ALLOWED_TOOLS` (no shells, editors or network tools).
- Timeouts: every job has a hard cap (`JobOptions.timeout_s`, default 6 h for
  solves, 1 h for mesh) plus a watchdog thread that SIGTERMs, then SIGKILLs.
- Cancellation: `ProcessJob.cancel()` → SIGTERM → grace → SIGKILL; UI Cancel
  button calls it; results carry `cancelled`/`timed_out` flags that propagate
  to the Run page banner.
- Streaming: stdout/stderr are read on separate threads and re-emitted as Qt
  signals (`job_line`) so the UI thread never blocks; an incremental log
  parser consumes lines as they arrive.
- Detection is a **probe script** (`_probe_script`) run through the same
  pathway, printing `BASHRC_MISSING` / `WM_PROJECT_VERSION=…` / `TOOL <n> <path>`
  markers that the report builder parses. `foamVersion` is a secondary probe.
  Version must be exactly `14`, source_ok + bashrc_present required for
  `v14_ok`. Detection failures list concrete issues (never "unknown error").

## 4. Module map

```
openfoam_gui/
  app.py / __main__.py       entry: --self-check, --page, console script
  core/
    commands.py              allowlist, quoting, argv construction (linux + wsl)
    openfoam.py              detection, official install steps, WSL dispatch
    terminal.py              TerminalSession: PosixPtySession (Linux pty) + PipeSession (WSL/Windows) — no Qt
    runner.py                ProcessJob: threads, pumps, timeout, cancel, result
    settings.py              XDG config, atomic save, corruption self-heal
    workspace.py             case root, name sanitisation, recent cases, case_solver()
    platform_info.py/wsl.py  host probing; WSL list/translate (UNC rejected)
  casegen/
    spec.py                  CaseConfig dataclasses; v14 RAS catalogue; SI fluids
    templates.py             dictionary generators (controlDict … functions)
    foamdict.py              FoamFile header writer
    generator.py             case writer; overwrite protection; metadata
                             (case.openfoam-gui.json); regenerate_model_files()
    validator.py             structural/syntax/dimensions/patch/numerics checks
    bc_edit.py               surgical boundaryField edits (+ .bak backups)
    logparse.py              incremental solver-log parser (best effort)
    meshcheck.py             checkMesh output parser
    forceparse.py            force(Coeffs).dat / probes parsers
  ui/
    theme.py icons.py        light palette, painted line icons
    widgets/                 Card/Banner/StatTile/ElidedLabel, ConsoleWidget,
                             LivePlotPanel, StepNav
    pages/                   one page per workflow step (+ terminal.py, generator.py)
    main_window.py           sidebar + stack + status bar + menus
    context.py               AppContext (settings, jobs, signals) — no widgets!
    jobbridge.py             QThread bridge: ProcessJob → Qt signals
```

### Page inventory and navigation

`environment → case → mesh → models → validation → run → monitor → post`
(+ `generator`, `tools`, `terminal`, `reports`, `predict`, `ai`, `settings`). Pages never reach into each other; cross-page communication is
via `ContextSignals` (`navigate_to(str)`, `case_changed`, `job_*`, …). The
sidebar badge states (pending/done) are derived from context truth: environment
probe OK, case set, mesh OK verdict, config set, validation OK, run succeeded,
log contains iterations, postProcessing exists — not from "the user clicked".

## 4a. Embedded terminal

Two session classes in `core/terminal.py` behind one small interface
(`read_available` / `write` / `is_alive` / `terminate`), both Qt-free so the
logic is unit-testable:

- **`PosixPtySession`** — Linux/macOS. `fork()` + `setsid()` + `TIOCSCTTY`
  on a real pseudo-terminal (`pty.openpty`), child `execvpe`s the user's
  `$SHELL -i`. Full tty semantics: line editing, job control, Ctrl+C/Ctrl+D,
  arrow-key history.
- **`PipeSession`** — Windows. Drives `wsl.exe -d <distro> -- bash -l` over
  stdio pipes with a daemon reader thread (same pattern as
  `runner.ProcessJob`). No tty semantics — the UI says so and disables
  nothing; line commands work.

The UI (`ui/pages/terminal.py`) is a `QPlainTextEdit` dark surface with key
translation: PTY mode forwards escape sequences (Up/Down/Left/Right), ^C/^D/^L
pass through; pipe mode provides a local line editor (echo, backspace) so
half-typed WSL commands behave. Input never goes through `os.system` or
`shell=True`; `wsl.exe` gets an argv vector. If no shell can start (e.g.
Windows without WSL2), the page explains exactly what to install — it never
pretends to be a shell.

Safety: the terminal is a **real shell with the user's privileges** by design.
It is not sandboxed, proxied, or network-restricted — like any terminal. No
output leaves the machine; no telemetry is attached.

## 5. Key invariants (do not violate)

1. **Function objects live in `system/functions`** (v14 `functionObjectList`
   reads only that file). Never emit `controlDict::functions`.
2. **Steady ⇒ SIMPLE + relaxation + residualControl; transient ⇒ PIMPLE +
   Euler ddt;** inconsistent pairs are a validation error.
3. **Pressure must be anchored.** Generated closed-domain cases get
   `pRefCell 0; pRefValue 0;` in SIMPLE/PIMPLE unless a `fixedValue` p patch
   exists; the validator raises `E_PRESSURE_ANCHOR` otherwise.
4. **Incompressible, constant-viscosity only.** The wizard's assumptions card
   states this; ν is kinematic; pressure is `[kinematicPressure]` (m²/s²).
5. **Patch sets must agree across all `0/` fields and exist in blockMeshDict**,
   and `empty` patches stay `empty` in every field (2-D consistency).
6. **Writes are surgical.** BC edits touch only `boundaryField` blocks and
   back up to `*.bak`; `regenerate_model_files` rewrites only the five
   model/numerics dictionaries with `.bak-<timestamp>` backups; fields, mesh
   and functions are never rewritten by "Apply" buttons.
7. **Never overwrite silently.** `generate_case` refuses to clobber an existing
   directory unless `overwrite=True` is passed explicitly by an interactive call.

## 6. Failure policy

- Missing/corrupt settings → backed up (`.corrupt.json`), reset to defaults.
- Parsers are best-effort and never raise on hostile input; unknown lines are
  skipped, which is preferable to a crash during a long solve.
- Every spawned process ends with a `ProcessResult` carrying `returncode`,
  `timed_out`, `cancelled`, `duration_s`; UI banners render failure from that
  object, never from heuristics.
- OpenFOAM missing/partial → the header badge distinguishes *checking* (no
  probe yet), *not detected* (probe found no Foundation v14) and *ready* (real
  probe passed). The Environment page carries the concrete reason. Automatic
  install runs once per session; a failed install is never shown as verified.
- Self-check (`openfoam-gui --self-check`) never hangs: detection has a hard
  timeout; its failure is printed, not raised.

## 7. Security notes

- No `shell=True` anywhere; `bash -lc` is Linux's sanctioned mechanism for
  activating third-party environments (same as sourcing bashrc manually), with
  fully quoted, allowlisted content.
- WSL path translation rejects UNC paths; drive letters map to `/mnt/<d>`.
- Sudo is used only for the official install steps. Passwordless `sudo -n` is
  preferred (works headlessly); when the desktop session requires it, one
  masked password is piped once to `sudo -S` and never logged, persisted, or
  placed in a process argument. `pkexec` is used when no working sudo exists.
- `.openfoam-gui` stores no credentials; case metadata contains no secrets.
- Log files may contain mesh/geometry names (paths) — they stay local.

## 8. Known limitations / deliberate gaps

- The Run page chains decompose→solve→reconstruct in-process; it does not yet
  resume a partially completed chain after a crash.
- Monitor plots pull from the in-memory parser; "reload from disk" re-parses
  the newest `logs/*.log` only.
- `forces`/`forceCoeffs` `patches (…)` selection syntax is generated per the
  v14 tutorial layout but has not been exercised against a live solver run in
  this development environment (v14 is not installable on the Debian sandbox);
  CI's `integration-v14` job is the source of truth for solver behaviour.
- ParaView launch is fire-and-forget detached; no status UI beyond the banner.
- No auto-update, no telemetry (`check_updates` is stored but always false).
- **WSL2 repair actions are not executed on a real Windows 11 machine in this
  repository's CI.** The diagnosis logic is unit-tested against the documented
  output of every failure mode (`tests/test_wsl_doctor.py`), and the commands are
  the Microsoft-documented remedies, but the elevated `dism`/`bcdedit`/`wsl
  --install` invocations have not been observed on hardware here. Windows CI
  (`windows-unit`) runs the same logic, so a regression in parsing or verdict
  selection fails the build; physical firmware behaviour cannot be simulated.

## 9. v1.2.0 additions (tools & install, reports, ML prediction, AI chat)

(All paths are repository-relative; the flat layout is documented in §2.)

Four new sidebar pages under a TOOLS section; the 8-step workflow is unchanged.

- **Tool Check & Install** (`ui/pages/tools.py`, `core/toolcheck.py`, `core/venv.py`):
  a single probe script per target enumerates every tool the workflow can use
  (OpenFOAM binaries, gmsh, gnuplot, dpkg-checked build deps). Installs are
  one-click only: apt via `pkexec`/`sudo -n`/`wsl.exe -u root`, PyPI into the
  workspace venv only. The venv (`<workspace>/.venv`) is created on first
  install; packages never touch system Python. `apt_plan` is the single place
  that decides how elevation happens per target.
- **Data & Reports** (`ui/pages/reports.py`, `core/reports.py`): CSV per run, a
  self-contained HTML report (matplotlib → base64 PNGs), and an ML dataset
  builder (`dataset-runs.csv`, `dataset-series.csv` under `<workspace>/.ml/`).
  Everything derives from `<case>/logs/*.log` as parsed by
  `casegen/logparse.py`; missing logs report missing, never fabricate.
- **Predict** (`ui/pages/predict.py`, `core/predict.py`): ridge regression
  (scikit-learn if importable, else closed-form NumPy ridge) over features from
  the first `EARLY_STEPS=5` time levels. Models are JSON, mean-imputed
  column-wise, re-imputed at predict time, with a 20 % holdout metric. Saved
  under `<workspace>/.ml/model-<target>.json`. Refuses to train under 10 runs.
- **Case Generator** (`ui/pages/generator.py`, `core/webassets.py`, `core/casezip.py`):
  the pinned static export of x7z9/openfoam-case-generator (MIT, see
  `openfoam_gui/web/`) served by the app from 127.0.0.1 on an ephemeral port —
  offline; a read-only server, daemon thread, shuts down with the app. Generated
  case ZIPs are imported with upstream-parity path safety (no absolute/drive/`..`
  segments, no control chars, no reserved device names, no symlinks; ≤500 files,
  ≤64 MB uncompressed), never clobber an existing folder, keep the `All*` exec bit,
  and become the current case — flowing into Validate → Run via `ctx.set_case`.
- **Workflow tools** (`core/tools.py`): the shared, Qt-free registry behind every AI surface — JSON-Schema'd
  tool definitions wrapping detection, case generation, validation, mesh/log parsing, solver execution
  (allowlisted Foundation v14 binaries, argv-based, confined to the case, timeout-capped) and reporting.
  Action tools are gated; file access is confined to the workspace/case.
- **MCP server** (`mcp_server.py`): newline-delimited JSON-RPC 2.0 over stdio, stdlib-only. Exposed as
  `openfoam-gui-mcp` (pip) and `openfoam-gui --mcp` (frozen builds). Read-only mode via `--read-only`.
  Does not touch the Qt layer — safe for headless/agent use.
- **AI Lab** (`ui/pages/ai.py`, `core/ai.py`): opt-in chat. In tool mode (`chat_with_tools`) the model may
  call the same workflow tools through a provider-native tool loop (OpenAI/Azure `tools`, Anthropic
  `tool_use`), bounded to a few rounds; action tools require a separate explicit consent, session-only. The out-of-the-box
  default on a fresh install is **Ollama** (local, free, no key): the **⚡ Quick
  Connect** button finds a local `ollama` binary, starts `ollama serve` on
  127.0.0.1:11434, `ollama pull`s `llama3.2` once (~2 GB) when missing, verifies
  the daemon with a one-word smoke call, saves the selection, and re-uses it —
  all only on the explicit click, never at startup. Hosted providers: any
  OpenAI-compatible endpoint (OpenAI, Azure OpenAI with deployment URL + `api-key`
  header + pinned `api-version`, Groq, OpenRouter, Mistral, Gemini, DeepSeek,
  xAI, Together, Fireworks, Perplexity, Qwen, Moonshot) or Anthropic's native
  Messages API; plus a custom endpoint that may run keyless (llama.cpp/vLLM).
  Every hosted entry carries its real base URL, default model and key page URL.
  Secrets live only in `<config-dir>/ai_secrets.json` (0600, atomic replace),
  never in settings; Send-triggered only; the system prompt is v14-specialist;
  case context is attached only under the explicit checkbox. Existing secrets
  files are untouched by the new default.

Cross-cutting: `pytest tests/test_reports_predict_ai.py` covers the
non-Qt logic of the above (dataset building, train/load/predict round-trip,
key storage permissions, payload shapes against a mocked transport, probe
parsing). Qt-dependent construction/navigation is the CI smoke test's job.
## 9a. Embedded terminal page (post-v1.2.0, v1.3.0)

`ui/pages/terminal.py` adds a **Terminal** entry to the TOOLS sidebar section
(between Tool Check and Data & Reports). It reuses nothing from the read-only
`ConsoleWidget`; input handling is its own key translation on top of
`core/terminal.py` (see §4a). Design notes:

- The session is started **explicitly** (a "Start session" button) — never at
  page/window construction time. Spawning a shell during `MainWindow.__init__`
  left an orphaned `wsl.exe`/`bash` attached to CI's offscreen `--smoke-ui`
  and blocked the release build; construction must stay side-effect free.
- Output is polled on a 40 ms `QTimer` (`read_available`), so there is no
  Qt↔thread entanglement and no signal storms.
- PTY mode: keystrokes become child bytes (`\x03`, `\x7f`, `\x1b[A`…); the
  kernel/bash line discipline echoes and edits. Ctrl+C with a selection copies
  instead of interrupting; Ctrl+L clears scrollback locally and forwards `^L`.
- Pipe mode: a local line buffer provides echo/backspace/history-free line
  editing; the UI warns that full-screen programs won't render.
- "Current case" restarts the session in the open case; Home restarts
  in `$HOME`; the Start button reappears when the shell exits.

Verified locally (2026-12-01): bash launched on a pty, `echo` with command
substitution, `cd`/`pwd` round-trip, clean `exit`; 14 unit tests in
`tests/test_terminal.py` (ANSI stripping, pipe round-trip, pty echo,
terminate) all pass; offscreen smoke constructs and navigates the page in CI.

## 10. Complete project report (final workflow step)

`core/project_report.py` builds a single self-contained HTML document for the
whole case. Triggered from the **Post-processing** page (step 8, "Complete
project report" card) — `ui/pages/post.py` captures the live GUI before the
dialog closes.

Pipeline:

1. **UI capture** (`ProjectReportMixin` in `post.py`): navigates the main window
   through all eight workflow steps (`WORKFLOW_SHOTS`), grabs the window via
   `QWidget.grab()` on each step, PNG-encodes via `QBuffer`, restores the
   previous page. Missing/failed captures are listed by name — never silently
   dropped. Session facts (environment verdict, mesh-quality numbers,
   validation verdict, last run, monitor step count) are collected into an
   `extras` dict for the Input section.
2. **Gather** (`project_report._gather`): reads everything from disk —
   `system/*`, `constant/*`, `0/*` dictionaries (lossy text; binary files
   excluded), `constant/polyMesh/{boundary,points,faces,cells,owner}` (ASCII
   counts only — binary meshes are reported as such), time directories, and
   `logs/` (`*.log` app-written logs **and** `log.*` OpenFOAM-convention logs
   from manual runs). Solver logs feed `casegen/logparse.py`; charts are the
   same matplotlib helpers the Data & Reports page uses.
3. **Render**: cover → TOC → (1) input details + session extras, (2) main
   parameters parsed into dotted keys (`RAS.model`, `divSchemes.div(phi,U)`)
   by a brace-normalising dictionary parser, (3) annotated case tree, (4)
   FoamFile class/object table for every dictionary (the "type of properties"
   view), (5) per-field boundary-condition tables, (6) mesh summary, (7)
   residual/Courant/force charts (base64) + final residuals, (8) full file
   inventory, (9) the captured step screenshots (base64), (10) collapsible
   raw dictionary appendix. Every value is escaped; everything missing is
   shown as missing — nothing is invented.

Tests: `pytest tests/test_project_report.py` (18 tests, synthetic case trees,
no Qt/OpenFOAM/network). The Qt path (button presence) is asserted by the CI
offscreen smoke test; the screenshot grab itself needs a running window and is
therefore exercised manually / by packaging smoke runs.

## 11. Adaptive layout: fit the screen, scroll the page (v1.8.0)

The v1.4–v1.7 model was "never scroll, always fit": a hard 1024×800 minimum
window and **no `QScrollArea` anywhere**. That failed on real hardware — 12 of
15 pages were taller than a 1280×720 or 1366×768 viewport, so the window grew
past the display, the status bar fell off the bottom, and dense pages were
crushed until labels overlapped and buttons were cut off at the right edge.
v1.8.0 replaces the model with three composable primitives in
`openfoam_gui/ui/layout.py`:

### 11.1 Sizing — `fit_window_size(available)`

- Window = `min(PREFERRED 1440×900, available − 24px margin)`, never larger than
  the screen, never below the support floor **900×560**.
- `MainWindow._fit_to_screen()` clamps the minimum itself to the computed size,
  so on a 1024×600 netbook the window is 1000×576 — reachable, not oversized.
- Special cases: an unknown/absent screen falls back to the preferred size.
- Pure function, unit-tested across 4K → 1024×600 (`tests/test_ui_layout.py`).

### 11.2 Height — `PageScrollArea`

Every page is wrapped in a `PageScrollArea` (vertical scrolling only,
`ScrollBarAlwaysOff` horizontally). The hosted page's size policy is
`Ignored` horizontally and `Minimum` vertically, and its width is pinned to the
viewport on resize, so **layouts reflow instead of demanding a width the window
does not have** (the Post page used to require 1332px on a 1042px viewport).
Switching pages resets the scroll position to the top.

### 11.3 Width — `FlowLayout` / `WrapRow` / `ResponsiveSplit`

- `FlowLayout` wraps items into multiple rows; `WrapRow` hosts it in a widget so
  Qt's height-for-width negotiation works (a bare nested layout still received
  the whole spare height and painted over its own card title — this was a real
  overlap bug seen in screenshots).
- Button rows (Post: export actions, Results tiles) and any dense control strip
  use it, so controls wrap to a second row instead of disappearing off-screen.
- `ResponsiveSplit` puts a page's primary column beside a secondary summary
  column above ~1000px and stacks them below, so form values keep full width on
  small screens (Case Setup).

### 11.4 Chrome

- The sidebar is 238px when the window is ≥1100px wide and collapses to an
  86px icon rail below that (`StepNav.set_compact`); every entry keeps its
  tooltip, and section captions/footer hide rather than truncate.
- The top bar drops the app icon/subtitle and the "no case open" chip on narrow
  windows; the OpenFOAM runtime badge (the honest three-state indicator) is
  **always** visible.

### 11.5 Charts, inputs, DPI

- `LivePlotPanel` keeps its matplotlib figure in sync with the widget's pixel
  size; minimum 240×160 so a plot fits a 600px-tall window.
- QSS cannot draw triangles (no `transform`, no triangle borders). Spin-box
  arrows are 1x/2x PNG assets (`ui/assets`) referenced through `stylesheet()`,
  which resolves absolute paths — QSS `url()` is relative to the process CWD,
  so relative paths silently broke icons when launched from elsewhere.
- `AA_UseHighDpiPixmaps` is set in `app.py`; sizes derive from font metrics and
  device-independent units, and percentage/magic-pixel sizing is avoided
  (`height: 50%` silently collapsed a spin-button during this rebuild).

### 11.6 Verification

`tests/test_ui_layout.py` asserts, at 1366×768, 1280×720 and 1024×600, that:

1. no page is wider than its viewport (nothing clipped at the right edge),
2. no two sibling widgets in a page overlap by more than 3px,
3. every page is hosted in a `PageScrollArea` with horizontal scrolling off,
4. the sidebar collapses below the breakpoint and restores above it,
5. `fit_window_size` never returns a window larger than the screen.

Screenshots in `docs/screenshots/` are captured offscreen by
`scripts/take_screenshots.py`; they are pixel captures, never mock-ups. The
script also emits `docs/screenshots/small/{1024x600,1366x768}/` so the reflow is
visible rather than merely asserted. The `screenshots` workflow provisions and
verifies the real v14 runtime before capturing, and the script refuses to run
without that verified runtime — screenshots are never taken of a
partially-installed state.

### 11.7 Before/after measurements (1280×720, 701px viewport)

Measured with the real Qt layout engine before and after the rebuild:

| Page | v1.7 sizeHint height | v1.8 |
|---|---|---|
| Tool check | 1508 px | fits, scrolls |
| Predict | 1222 px | fits, scrolls |
| Models & BCs | 1057 px | fits, scrolls |
| Geometry & Mesh | 992 px | fits, scrolls |
| Post-processing | 928 px (1332 px wide) | 970 px at 1028 px wide — fits |
| AI Lab | 907 px | fits, scrolls |
| Validation | 837 px | fits, scrolls |

v1.7: window forced to 1024×800 on every screen (12/15 pages clipped).
v1.8: window 1256×696 on a 1280×720 screen; 0/15 pages clipped at 1024×600,
1280×720 or 1366×768, with zero sibling overlaps detected.

## 12. Windows 11 / WSL2 diagnosis and repair (v1.9.0)

### 12.1 Why this exists

OpenFOAM Foundation v14 has **no native Windows build**; the supported route is
Ubuntu inside WSL2. When WSL2 cannot start, nothing in this app can run. In
practice "WSL does not work on Windows 11" is not one failure but a small set,
each with a different fix:

| Measured state | Verdict | Fix |
|---|---|---|
| `HypervisorPresent=False`, firmware virtualization off | `virtualization-off` | BIOS/UEFI: Intel VT-x / AMD-V + NX |
| Firmware on, hypervisor absent (`HCS_E_HYPERV_NOT_INSTALLED`) | `virtualization-off` | BIOS: NX / No-Execute, then `bcdedit /set hypervisorlaunchtype Auto` |
| `Windows Subsystem for Linux` / `VirtualMachinePlatform` disabled | `features-off` | `dism ... /enable-feature` + reboot |
| `wsl.exe` absent | `wsl-missing` | `wsl --install -d Ubuntu-24.04 --no-launch` |
| WSL present, no distro registered | `no-distro` | `wsl --install -d Ubuntu-24.04` |
| Distro version 1 | `wsl1-only` | `wsl --set-default-version 2` + `--set-version` |
| Distro registered, kernel will not boot | `wsl-broken` | `wsl --update --web-download` (then reboot) |
| Distro boots a kernel | `wsl2-ready` | nothing to do — OpenFOAM installs itself |

### 12.2 `core/wsl_doctor.py`

Pure Python, no Qt, so it is testable anywhere. `Probes(run, which, powershell)`
makes every host call injectable; `diagnose()` returns a `Diagnosis` carrying
each `Check` **with its verbatim evidence**.

Honesty rules, enforced by tests:

- `unknown` is a first-class status and is never rendered as a pass. If
  PowerShell is missing, the virtualization and feature checks report `unknown`.
- A verdict is only `wsl2-ready` when the platform probe *and* an actual
  `uname -r` inside a WSL2 distro both succeed **and** the required optional
  features are not reported disabled.
- Remedies are filtered by verdict (`_VERDICT_ACTIONS`), so a working machine is
  never told to install WSL, and a BIOS fix is only offered when firmware
  virtualization is genuinely measured as off (otherwise the NX/No-Execute hint
  is offered instead — sending someone into the BIOS for the wrong setting is
  worse than saying nothing).

### 12.3 UI

A dedicated **Windows setup & WSL2** page (added to navigation only on Windows
hosts) shows: the verdict in one sentence, every precondition with evidence, the
elevated fix for that specific failure, BIOS hints per vendor, and the command
output. The Environment page gains *"WSL not working? Diagnose this PC"* exactly
where the user discovers the problem.

Elevation uses `Start-Process -Verb RunAs` so Windows shows its own UAC prompt;
commands are passed as argv vectors, never through a shell.

## 13. Notifications (v1.9.0)

`core/notifications.py` is a dependency-free bus + persisted history
(`~/.config/openfoam-gui/notifications.json`, atomic writes, 100-item cap,
30-day expiry, torn writes tolerated).

- Levels `info/success/warning/error`; the *caller* picks from measured facts.
- Repeats with the same title+level+source collapse into a counter, so a solver
  warning logged 200 times is one entry showing `×200`.
- A notification can carry an **action** (callable + label), so a failure is
  never a dead end: "install failed" offers *Open the install log*, "run failed"
  offers *Open Run*, "WSL blocked" offers *Open Windows setup*.
- The top-bar bell colours itself by the worst unread level; the Notifications
  page shows the full history.

Wired sources: runtime verification, automatic provisioning (success/failure),
solver run completion/failure, WSL diagnosis and repair.

## 14. Branding (v1.9.0)

`core/branding.py` is the single source of truth for the mark: `draw_mark()`
paints one geometry at any size, `app_icon()` builds the multi-resolution window
icon (16→512, so the taskbar is crisp on HiDPI), and `write_icon_assets()`
regenerates the committed PNG set **and** the multi-size `.ico` used by the
installers. The window sets its icon and desktop file name at startup, and
`brand_name()` produces the title.

Variant rule learned the hard way: on the teal tile the strokes are light; on a
transparent surface they must be dark, otherwise the tile-less mark is invisible
on white.
