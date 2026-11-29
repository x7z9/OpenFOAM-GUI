"""Integration tests against a real OpenFOAM Foundation v14 installation.

These tests are **never** run implicitly — they skip unless ``/opt/openfoam14``
exists and a solver run can be performed. Run explicitly with:

    pytest tests/test_integration_openfoam.py -v

On hosts without v14 they report the precise skip reason.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openfoam_gui.core.openfoam import TargetEnvironment, detect

WHY_SKIP = "OpenFOAM Foundation v14 not installed at /opt/openfoam14 (or WM_PROJECT_VERSION != 14)"


def _v14_available() -> bool:
    if not Path("/opt/openfoam14/etc/bashrc").is_file():
        return False
    try:
        report = detect(TargetEnvironment("linux"), timeout_s=60.0)
    except Exception:
        return False
    return bool(report.v14_ok)


requires_v14 = pytest.mark.skipif(not _v14_available(), reason=WHY_SKIP)


@requires_v14
def test_detection_reports_v14():
    report = detect(TargetEnvironment("linux"), timeout_s=60.0)
    assert report.version == "14", report.issues
    assert report.v14_ok
    assert not report.missing_tools, (
        f"missing essential tools: {report.missing_tools}\n"
        f"probe output tail: {report.probes[0].output_tail if report.probes else 'n/a'}"
    )


@requires_v14
def test_generated_cavity_actually_runs(tmp_path):
    """Generate the cavity case, mesh it, solve it, and read real output."""
    import subprocess

    from openfoam_gui.casegen.generator import generate_case
    from openfoam_gui.casegen.logparse import parse_log_text
    from openfoam_gui.casegen.spec import CaseConfig, RunSpec

    cfg = CaseConfig(name="integration_cavity",
                     run=RunSpec(steady=True, end_time=5.0, delta_t=1.0, write_interval=5))
    case = generate_case(cfg, tmp_path).root

    def run(tool: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-lc", f". /opt/openfoam14/etc/bashrc && cd {case} && exec {tool}"],
            capture_output=True, text=True, timeout=600,
        )

    mesh = run("blockMesh")
    assert mesh.returncode == 0, mesh.stdout + mesh.stderr
    check = run("checkMesh")
    assert check.returncode == 0, check.stdout + check.stderr

    solve = run("foamRun")
    assert solve.returncode == 0, solve.stdout[-2000:] + solve.stderr[-2000:]

    log = parse_log_text(solve.stdout + solve.stderr)
    assert log.steps, "no solver iterations were parsed — refusing to call this a pass"
