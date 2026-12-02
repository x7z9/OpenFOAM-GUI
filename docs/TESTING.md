# Testing — what is verified, how, and what is not

Every number below comes from actually running the suite on this branch. If a
check was not run, that is stated explicitly rather than implied.

## Test pyramid

| Layer | Command | Verifies | Status on this branch |
|---|---|---|---|
| Unit: commands/args | `pytest tests/test_commands.py` | allowlist, quoting, injection rejection, WSL path translation | PASS |
| Unit: settings | `pytest tests/test_settings.py` | round-trip, corruption self-heal, clamps, recents | PASS |
| Unit: generator | `pytest tests/test_generator.py` | complete file set, overwrite refusal, metadata round-trip, v2f field isolation, model-file regeneration backups | PASS |
| Unit: validator | `pytest tests/test_validator.py` | known-good passes; sabotage of each check class is caught (patches, 2-D empty, pressure anchor, numerics) | PASS |
| Unit: parsers | `pytest tests/test_parsers.py` | solver log steps/residuals/Courant, checkMesh OK/bad, force .dat formats, `bc_edit` round-trip + backups | PASS |
| Unit: runner | `pytest tests/test_runner.py` | timeout kills process, cancel terminates, non-zero rc reported, empty argv rejected | PASS |
| Unit: embedded terminal | `pytest tests/test_terminal.py` | ANSI stripping; pipe session output/input round-trip; session terminate; empty argv rejected; POSIX PTY echo + terminate; factory/env helpers (14 tests) | PASS |
| Unit: reports/predict/ai/toolcheck probes | `pytest tests/test_reports_predict_ai.py` | dataset build + CSV/HTML export on synthetic runs; ridge train/save/load/predict round-trip (numpy path) + refusal under 10 runs; AI key storage (0600, round-trip, corrupt-file inert), provider payload shapes (mocked transport); probe-output parsing; venv layout | PASS |
| Unit: complete project report | `pytest tests/test_project_report.py` | Foam dict parser (flat+nested keys), boundary/mesh parsing, all 10 report sections render on synthetic cases, screenshots embed as base64, escaping, missing-content honesty, default output path | PASS |
| UI: offscreen smoke | `pytest tests/test_ui_smoke.py` | all 15 pages construct + navigate (Environment … Post-processing + Case Generator, Tool Check, Terminal, Data & Reports, Predict (ML), AI Lab + Settings); complete-project-report button present on the final step; honest env report; case→validation flow | PASS in CI (Qt libs installed); SKIPS on hosts without libGL — this Debian sandbox included |
| UI: wizard end-to-end (offscreen) | manual run, see below | case created via the wizard UI; navigation switches to Mesh page; Models page loads 15 BC rows for the cavity template; BC Apply rewrites only changed fields + `.bak`; numerics Apply regenerates the 5 model files with timestamped backups | PASS |
| UI: mesh/checkMesh handlers | manual run (synthetic checkMesh output) | OK verdict tiles (cells/non-orthogonality/skew), FAILED verdict on 75° non-orthogonality, `ctx.mesh_quality` propagated; blockMeshDict preview loads; snappyHexMeshDict refused without ack, written correctly with it | PASS |
| UI: run pre-flight refusal | manual run | Start with no mesh → danger banner, **no process spawned**; override checkbox required | PASS |
| Monitor log ingestion | manual run (synthetic `logs/*.log`) | parsed 2 timesteps, Courant 0.9, final residuals shown, plot panel updated | PASS |

Manual offscreen flows were executed with `LD_LIBRARY_PATH=<stub-dir> QT_QPA_PLATFORM=offscreen python -` heredocs; the two "manual run" rows above are not part of the automated suite and may drift — promote them into `tests/test_ui_smoke.py` when convenient.
| Integration: real v14 | `pytest tests/test_integration_openfoam.py` | detection OK; generated cavity meshes, solves, logs parse | **SKIPPED locally** (v14 not installable on this Debian sandbox); **PASSES in CI** (`integration-v14`, Ubuntu 24.04, real `openfoam14`; run 46246564387 on `adb9025`) |
| Workflow tools | `pytest tests/test_tools.py` | registry schemas, read-only/action gating, case-name & path confinement, generate→validate flow, workspace isolation, run_openfoam allowlist + log capture (faked runner) | PASS locally |
| MCP server | `pytest tests/test_mcp_server.py` | JSON-RPC initialize/ping/tools list+call/prompts, isError mapping, `--read-only` hiding action tools, and a real stdio subprocess round-trip | PASS locally |
| AI tool loop | `pytest tests/test_tool_use.py` | OpenAI + Anthropic tool-call round-trips (mocked), error feedback, max-rounds guard | PASS locally |
| Masterclass bundle | `pytest tests/test_masterclass.py` | bundled export served over a real loopback socket (`/` + `/generator/` → 200); health check fails closed; ZIP round-trip, traversal/absolute/symlink refusal, exec bit, cleanup | PASS locally |
| Lint | `ruff check openfoam_gui tests` | pycodestyle/pyflakes/isort/bugbear subset | PASS, 0 findings |
| Packaging | `pip install -e .` + `python -m openfoam_gui --self-check` | editable install, console script, headless check | PASS |
| CI | `.github/workflows/ci.yml` | lint; unit matrix py3.10–3.12 on Ubuntu (offscreen); windows-unit on windows-latest (offscreen); integration-v14 on Ubuntu 24.04 with real `openfoam14` | **GREEN** — all 6 jobs pass on `main` (run 46833327912 on `178ed3ab`). integration-v14 caches apt's `.deb` archive (actions/cache, exact key `apt-archives-ubuntu-2404-v1`; cached debs are still checksum-verified by apt against the signed repo index at install time, so the full apt install path runs — deps included — minus the network), plus a 60-min ceiling and per-connection apt timeouts; CDN stalls no longer cancel the job mid-download. A miss does the real install; a hit skips downloads entirely. Caching the installed `/opt/openfoam14` tree instead was tried and rejected: it bypassed dpkg, dropped the system runtime deps (`libmpi.so.40`), and the solver integration tests failed — the verify steps are the contract, never the cache. If verification ever fails, bump the key suffix |

Latest local run (2026-12-02, v1.7.0 branch): `189 passed, 3 skipped` (UI smoke runs in CI — see below)
(2 skips are the v14 integration tests; the third is the offscreen UI smoke module,
which needs libGL/EGL/xkbcommon/dbus system libraries that this offline Debian sandbox
cannot install — the suite runs it for real in CI, which installs those packages. A
hand-built stub `libGL.so.1`/`libEGL.so.1`/`libxkbcommon.so.0`/`libdbus-1.so.3` gets Qt
to import, but Debian 12's hardened glibc refuses the stubbed-dbus version binding, so
the GUI could not be booted locally; CI is the source of truth for the UI smoke test.)
Headless check output:

```
$ python -m openfoam_gui --self-check
OpenFOAM GUI 1.0.0 — self check
  platform        : linux
  host            : linux (Native Linux)
  foundation v14  : not detected
    - OpenFOAM Foundation v14 is not installed: /opt/openfoam14/etc/bashrc does not exist. ...
  template case   : generated (16 files), validation: PASS — case is consistent
```

## Release artifacts (v1.0.0)

`.github/workflows/release.yml` builds every artifact on the tagged commit and
exercises it before the release is published. What each artifact proves:

Release run for tag `v1.0.0`:
[46256874313](https://github.com/x7z9/OpenFOAM-GUI/actions/runs/46256874313)
— all three jobs green (build-linux, build-windows, release) and the release is
published at <https://github.com/x7z9/OpenFOAM-GUI/releases/tag/v1.0.0>.

| Artifact | OS (runner) | Verified by | Result |
|---|---|---|---|
| `OpenFOAM-GUI-1.0.0-windows-x64.msi` | windows-latest | `msiexec /qn` install → installed exe `--self-check` + `--smoke-ui` → `msiexec /x /qn` uninstall | PASS (run 46256874313; install+smoke+uninstall in ~16 s via `pwsh`) |
| `OpenFOAM-GUI-1.0.0-windows-x64.exe` | windows-latest | `--self-check` + `--smoke-ui` offscreen on the exe | PASS |
| `OpenFOAM-GUI-1.0.0-windows-x64.zip` | windows-latest | bundle `--self-check` + `--smoke-ui` | PASS |
| `openfoam-gui_1.0.0_amd64.deb` | ubuntu-24.04 | `sudo dpkg -i` → `openfoam-gui` on PATH `--self-check` + `--smoke-ui` | PASS |
| `openfoam-gui-1.0.0-linux-x64.tar.gz` | ubuntu-24.04 | bundle `--self-check` + `--smoke-ui`; `install.sh` for user-level install | PASS |

Known flaky detail worth recording: invoking `msiexec` from Git Bash under
`timeout`/`||` semantics hung indefinitely in run 46253934949 (the per-user MSI
itself was fine). The install/uninstall verification now runs under `pwsh` with
timestamped progress and hard timeouts; it passes.

## Release artifacts (v1.0.1)

Release run for tag `v1.0.1`:
[46272214496](https://github.com/x7z9/OpenFOAM-GUI/actions/runs/46272214496)
— build-windows ✅, build-linux ✅, release ✅; published at
<https://github.com/x7z9/OpenFOAM-GUI/releases/tag/v1.0.1>.

v1.0.1 adds security gating and a signing-ready pipeline over v1.0.0:

- **Microsoft Defender** (`MpCmdRun`, custom scan, exit 0 = clean) scanned the
  bundle exe, the single-file exe, the zip, the full `dist/` tree and the
  packaging assets — **all clean**. (Lesson recorded: `MpCmdRun` silently
  fails on a *relative* `-File` path with a misleading exit code 2; the scan
  must use an absolute path. That was the root cause of two false "threat
  found" failures, not malware.)
- **ClamAV** with freshly downloaded signatures found **no known malware** in
  the Linux build tree (bundle, `.deb`, tarball).
- MSI install/smoke/uninstall (pwsh, hard timeouts) passed on windows-latest;
  `dpkg -i` + installed-app smoke passed on ubuntu-24.04.
- Artifacts are Authenticode-**unsigned**: `packaging/sign-pe.ps1` signs the
  two exes and the MSI (SHA-256 + RFC-3161 timestamp, `signtool verify`) once
  the `WINDOWS_CERT_PFX_BASE64` / `WINDOWS_CERT_PASSWORD` repo secrets exist
  (see `packaging/SIGNING.md`, incl. the free SignPath Foundation route for
  this OSS project). Without a certificate this is a loud no-op and the
  SmartScreen "Windows protected your PC" prompt will keep appearing — there
  is no legitimate way to suppress it otherwise.

`--smoke-ui` boots the real `MainWindow` offscreen and visits every page, so
Qt plugin bundling is genuinely exercised. It does not prove interactive UX or
solver behavior (solver: `integration-v14`, cavity archetype only). Windows
binaries print nothing (`--windowed`); CI asserts exit codes there.

## What the integration job does (source of truth for solver behaviour)

1. Adds `dl.openfoam.org` apt repository (official 14-ubuntu steps),
   2. installs `openfoam14`,
   3. sources bashrc and asserts `WM_PROJECT_VERSION == 14`,
   4. runs `tests/test_integration_openfoam.py`, which generates the steady
      cavity, meshes it, runs `foamRun`, and parses real solver output.

## What is deliberately not claimed

- Solver behaviour observed by CI is limited to one generated steady cavity
  case (blockMesh → checkMesh → foamRun, solver log parsed: assertions on
  detection, tool presence, return codes and non-empty timestep parsing all
  pass). `foamRun` flags, `decomposeParDict` `scotch` method and
  function-object output paths are grounded in the v14 tutorial sources and
  this single CI execution — other archetypes have not been solver-run.
- Windows/WSL2 behaviour (path translation `C:\…` → `/mnt/c/…`, `wsl.exe`
  dispatch) is unit-tested for the argv construction only; no Windows machine
  was available to this task.
- `checkMesh` failure thresholds (70 non-orthogonality, 4 skewness) are
  industry-typical heuristics presented as advisory quality verdicts, not as
  Foundation acceptance criteria.
- Live-plot rendering itself is smoke-tested for construction, not for visual
  correctness over a multi-hour run.

## Screenshot provenance

`docs/screenshots/*.png` are captured offscreen (`QT_QPA_PLATFORM=offscreen`)
from the real application pointed at a freshly generated demo case — not taken
from documentation or mockups.
