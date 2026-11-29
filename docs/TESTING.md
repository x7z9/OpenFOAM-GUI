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
| UI: offscreen smoke | `pytest tests/test_ui_smoke.py` | all 9 pages construct + navigate; honest env report; case→validation flow | PASS |
| Integration: real v14 | `pytest tests/test_integration_openfoam.py` | detection OK; generated cavity meshes, solves, logs parse | **SKIPPED here** (v14 not installable on this Debian sandbox); runs in CI `integration-v14` job on Ubuntu 24.04 |
| Lint | `ruff check src tests` | pycodestyle/pyflakes/isort/bugbear subset | PASS, 0 findings |
| Packaging | `pip install -e .` + `python -m openfoam_gui --self-check` | editable install, console script, headless check | PASS |
| CI | `.github/workflows/ci.yml` | lint; unit matrix py3.10–3.12 on Ubuntu (offscreen); windows-unit on windows-latest (offscreen); integration-v14 on Ubuntu 24.04 with real `openfoam14` | **authored, not executed** (no merge to a CI-enabled branch in this environment) |

Latest local run: `77 passed, 2 skipped` (the 2 skips are the v14 integration
tests, with the explicit reason printed by pytest). Headless check output:

```
$ python -m openfoam_gui --self-check
OpenFOAM GUI 1.0.0 — self check
  platform        : linux
  host            : linux (Native Linux)
  foundation v14  : not detected
    - OpenFOAM Foundation v14 is not installed: /opt/openfoam14/etc/bashrc does not exist. ...
  template case   : generated (16 files), validation: PASS — case is consistent
```

## What the integration job does (source of truth for solver behaviour)

1. Adds `dl.openfoam.org` apt repository (official 14-ubuntu steps),
   2. installs `openfoam14`,
   3. sources bashrc and asserts `WM_PROJECT_VERSION == 14`,
   4. runs `tests/test_integration_openfoam.py`, which generates the steady
      cavity, meshes it, runs `foamRun`, and parses real solver output.

## What is deliberately not claimed

- No solver run has been observed on the development machine; solver behaviour
  (`foamRun` flags, `decomposeParDict` `scotch` method, function-object
  output paths) is grounded in the v14 tutorial sources and the CI job, not in
  local execution.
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
