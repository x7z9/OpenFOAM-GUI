"""Fixture-based parser tests (solver log, checkMesh, function objects)."""

from __future__ import annotations

import math

from openfoam_gui.casegen.forceparse import (
    find_fo_files,
    parse_force_coeffs_dat,
    parse_force_dat,
    summarize_postprocessing,
)
from openfoam_gui.casegen.logparse import parse_log_text
from openfoam_gui.casegen.meshcheck import parse_checkmesh

SOLVER_LOG = """\
Build  : ...
Exec   : foamRun
Time = 0
smoothSolver:  Solving for Ux, Initial residual = 0.5, Final residual = 0.01, No Iterations 5
smoothSolver:  Solving for p, Initial residual = 0.8, Final residual = 0.05, No Iterations 8
Courant Number mean: 0.05 max: 0.45
time step continuity errors : sum local = 1e-05, global = 1e-08, cumulative = 1e-08
Time = 1
GAMG:  Solving for p, Initial residual = 0.05, Final residual = 1e-06, No Iterations 12
smoothSolver:  Solving for Ux, Initial residual = 0.01, Final residual = 1e-07, No Iterations 3
Courant Number mean: 0.12 max: 0.95
time step continuity errors : sum local = 1e-06, global = 9.9999e-10, cumulative = 1.1e-08
ExecutionTime = 3.25 s  ClockTime = 4 s
End
"""


def test_log_parser_steps_and_fields():
    log = parse_log_text(SOLVER_LOG)
    assert len(log.steps) == 2
    assert log.fields == ["Ux", "p"]
    assert log.steps[0].courant_max == 0.45
    assert log.max_courant == 0.95


def test_log_parser_final_residuals_and_courant():
    log = parse_log_text(SOLVER_LOG)
    finals = log.final_residuals
    assert finals["Ux"] == 1e-07
    assert log.ended_ok is True
    assert log.execution_time_s == 3.25


def test_log_parser_residual_series_floor_is_positive():
    log = parse_log_text(SOLVER_LOG)
    xs, ys = log.residual_series("Ux")
    assert xs == [0.0, 1.0]
    assert all(y > 0 for y in ys)


def test_log_parser_never_raises_on_junk():
    log = parse_log_text(
        "garbage\n\x00\x7f\nTime = 0.5\nTime = nan??\n\x1b[31mcolor\x1b[0m\n"
    )
    # junk lines are ignored; the well-formed step is kept
    assert [s.time for s in log.steps] == [0.5]


CHECKMESH_OK = """\
Mesh stats
    points:           1681
    faces:            3280
    cells:            1600

Checking topology...
    Boundary definition OK.
    Max aspect ratio = 1.2 OK.
    Mesh non-orthogonality Max: 12.5 average: 1.5
    Max skewness = 0.03 OK.
    Mesh OK.
End
"""

CHECKMESH_BAD = """\
Mesh stats
    points:           1681
    faces:            3280
    cells:            1600

    Max aspect ratio = 6.5 OK.
    Mesh non-orthogonality Max: 73.2 average: 10.1
    Max skewness = 5.1 OK.
    ***Error in face pyramids
    Failed 2 mesh checks.
End
"""


def test_checkmesh_ok():
    q = parse_checkmesh(CHECKMESH_OK)
    assert q.n_cells == 1600
    assert q.n_points == 1681
    assert q.max_non_orthogonality == 12.5
    assert q.max_skewness == 0.03
    assert q.mesh_ok is True
    assert q.is_acceptable


def test_checkmesh_bad_flags_unacceptable():
    q = parse_checkmesh(CHECKMESH_BAD)
    assert q.mesh_ok is False
    assert q.failed_checks == 2
    assert q.max_aspect_ratio == 6.5
    assert not q.is_acceptable
    assert q.messages


FORCE_COEFFS = """\
# Force coefficients
# dragDir : (1 0 0)
# Time         Cm          Cd          Cl          Cl(f)       Cl(r)
10  0.001   0.500   0.100   0.050   0.050
20  0.001   0.450   0.120   0.060   0.060
30  0.001   0.400   0.130   0.065   0.065
"""


def test_parse_force_coeffs(tmp_path):
    dat = tmp_path / "forceCoeffs.dat"
    dat.write_text(FORCE_COEFFS, encoding="utf-8")
    series = parse_force_coeffs_dat(dat)
    assert series["time"] == [10.0, 20.0, 30.0]
    assert series["Cd"] == [0.5, 0.45, 0.4]
    assert series["Cl"] == [0.1, 0.12, 0.13]


def test_parse_force_coeffs_case_insensitive_header(tmp_path):
    dat = tmp_path / "forceCoeffs.dat"
    dat.write_text("# time cm cd cl\n1 0.0 0.9 0.1\n", encoding="utf-8")
    series = parse_force_coeffs_dat(dat)
    assert series["Cd"] == [0.9]
    assert series["time"] == [1.0]


def test_parse_force_dat_vectors(tmp_path):
    dat = tmp_path / "force.dat"
    dat.write_text(
        "# Time  forces (pressure viscous)  moments (pressure viscous)\n"
        "10 (1 0 0) (0.1 0 0) (0 0 0.5) (0 0 0.05)\n",
        encoding="utf-8",
    )
    records = parse_force_dat(dat)
    assert len(records) == 1
    rec = records[0]
    assert rec["force_pressure"] == [1.0, 0.0, 0.0]
    assert rec["force_viscous"] == [0.1, 0.0, 0.0]
    assert rec["force_total"] == [1.1, 0.0, 0.0]
    assert rec["moment_pressure"] == [0.0, 0.0, 0.5]


def test_summarize_postprocessing(tmp_path):
    fo = tmp_path / "postProcessing" / "forceCoeffs" / "30"
    fo.mkdir(parents=True)
    (fo / "forceCoeffs.dat").write_text(FORCE_COEFFS, encoding="utf-8")
    summary = summarize_postprocessing(tmp_path)
    assert summary.function_objects == ["forceCoeffs"]
    assert summary.coeff_files.get("forceCoeffs.dat") == 3
    assert math.isclose(summary.latest_coeffs["Cd"], 0.4)


def test_find_fo_files_missing(tmp_path):
    assert find_fo_files(tmp_path, "forceCoeffs") == []


FLATFIELD = """\
//*******************************************************************************
dimensions      [velocity];

internalField   uniform (0 0 0);

boundaryField
{
    movingWall
    {
        type            fixedValue;
        value           uniform (1 0 0);
    }

    fixedWalls
    {
        type            slip;
    }
}
"""


def test_bc_parse_and_roundtrip(tmp_path):
    from openfoam_gui.casegen import bc_edit

    edits = {"movingWall": ("fixedValue", "uniform (2 0 0)")}
    updated = bc_edit.apply_bc_edits(FLATFIELD, edits)
    target = tmp_path / "U"
    target.write_text(updated, encoding="utf-8")
    bcs = bc_edit.read_boundary_bcs(target)
    assert bcs["movingWall"] == ("fixedValue", "uniform (2 0 0)")
    assert bcs["fixedWalls"] == ("slip", None)
    # untouched patch is preserved byte-for-byte
    assert "    fixedWalls\n    {\n        type            slip;\n    }" in updated


def test_bc_edit_unknown_patch_raises(tmp_path):
    import pytest

    from openfoam_gui.casegen import bc_edit

    assert bc_edit.unmatched_patches(FLATFIELD, {"nope": ("empty", None)}) == ["nope"]
    target = tmp_path / "U"
    target.write_text(FLATFIELD, encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        bc_edit.apply_bc_edits_to_file(target, {"nope": ("empty", None)})
    assert "nope" in str(exc.value)


def test_bc_edit_file_writes_backup(tmp_path):
    from openfoam_gui.casegen import bc_edit

    target = tmp_path / "U"
    target.write_text(FLATFIELD, encoding="utf-8")
    bc_edit.apply_bc_edits_to_file(target, {"movingWall": ("noSlip", None)})
    assert (tmp_path / "U.bak").exists()
    assert "noSlip" in target.read_text(encoding="utf-8")
