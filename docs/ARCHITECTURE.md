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

## 11. No-scroll, screen-fit layout (v1.4.0)

The application never scrolls a page. Layout model:

- The main window opens sized to the screen: `min(1500, sw−48) × min(920, sh−48)`
  (floor 1024×800); `_fit_to_screen()` reads `primaryScreen().availableGeometry()`.
- Every page is a plain widget (no `QScrollArea` anywhere). The dominant card of
  each page carries `stretch=1`; everything else keeps its natural size. Dense
  reference text (install commands, guidance) uses compact typography instead of
  scrollbars.
- Fixed children are budgeted against the client height (920px window ⇒ ~808px
  page area): pages that exceeded the budget were refit (Environment: single-row
  host/target row, 9.5 pt monospace install list; Validation: one-line header,
  tighter guidance). Minimum window 1024×800 is the floor below which dense
  pages would squeeze — raised deliberately in #18.
- `LivePlotPanel` keeps its matplotlib figure in sync with the widget's pixel
  size (`resizeEvent` → `set_size_inches` + `tight_layout()` + redraw) — charts
  fill the card at any size and stay crisp.
- Case Setup uses internal sub-tabs (identity/physics · mesh & run · function
  objects) so a 1400px-tall form fits an 800px window.
- Screenshots are captured offscreen in CI (`screenshots` workflow) and committed
  to the repo; they are pixel captures, never mock-ups.
