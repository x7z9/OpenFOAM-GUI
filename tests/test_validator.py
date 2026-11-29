"""Validator: known-good cases pass; each check class catches its sabotage."""

from __future__ import annotations

from pathlib import Path

import pytest

from openfoam_gui.casegen.generator import generate_case
from openfoam_gui.casegen.spec import CaseConfig, MeshSpec, RunSpec
from openfoam_gui.casegen.validator import (
    ValidationReport,
    validate_case,
)


@pytest.fixture()
def good_case(tmp_path):
    generated = generate_case(CaseConfig(name="good"), tmp_path)
    return Path(generated.root)


def _codes(report: ValidationReport) -> set[str]:
    return {f.code for f in report.findings}


def test_good_case_passes(good_case):
    report = validate_case(good_case)
    assert report.ok, [str(f) for f in report.findings]
    assert report.verdict.startswith("PASS")


def test_missing_control_dict_fails(good_case):
    (good_case / "system" / "controlDict").unlink()
    report = validate_case(good_case)
    assert not report.ok
    assert any("controlDict" in f.message or f.code == "E_MISSING_FILE" for f in report.errors)


def test_patch_removed_from_one_field_detected(good_case):
    u_path = good_case / "0" / "U"
    text = u_path.read_text(encoding="utf-8")
    # drop the movingWall block entirely from 0/U only
    start = text.index("    movingWall")
    end = text.index("    fixedWalls")
    u_path.write_text(text[:start] + text[end:], encoding="utf-8")
    report = validate_case(good_case)
    assert not report.ok
    assert any(f.code.startswith("E_PATCH") for f in report.errors)


def test_unknown_patch_in_field_detected(good_case):
    p_path = good_case / "0" / "p"
    text = p_path.read_text(encoding="utf-8")
    text = text.replace("fixedWalls", "wallz", 1)
    p_path.write_text(text, encoding="utf-8")
    report = validate_case(good_case)
    assert not report.ok
    assert any(f.code.startswith("E_PATCH") for f in report.errors)


def test_non_empty_empty_patch_detected(good_case):
    # give the 2-D 'empty' patch a fixedValue in 0/U — violates 2-D consistency
    u_path = good_case / "0" / "U"
    text = u_path.read_text(encoding="utf-8")
    text = text.replace(
        "frontAndBack\n    {\n        type            empty;\n    }",
        "frontAndBack\n    {\n        type            fixedValue;\n        value           uniform (0 0 0);\n    }",
    )
    if text == u_path.read_text(encoding="utf-8"):
        pytest.skip("template layout changed; empty-patch sabotage not applied")
    u_path.write_text(text, encoding="utf-8")
    report = validate_case(good_case)
    assert not report.ok
    assert any("empty" in f.message.lower() or f.code.startswith("E_PATCH") for f in report.errors)


def test_closed_domain_without_anchor_detected(good_case):
    """fvSolution losing both pRefCell and every fixedValue p BC => singular p."""
    fv = good_case / "system" / "fvSolution"
    text = fv.read_text(encoding="utf-8")
    for token in ("pRefCell", "pRefValue"):
        text = "\n".join(line for line in text.splitlines() if token not in line) + "\n"
    fv.write_text(text, encoding="utf-8")
    p_path = good_case / "0" / "p"
    p_text = p_path.read_text(encoding="utf-8")
    p_text = p_text.replace("type            fixedValue;", "type            zeroGradient;")
    p_text = "\n".join(line for line in p_text.splitlines()
                       if "value" not in line or "uniform" not in line) + "\n"
    p_path.write_text(p_text, encoding="utf-8")
    report = validate_case(good_case)
    assert not report.ok
    assert any(f.code == "E_PRESSURE_ANCHOR" for f in report.errors)


def test_steady_case_carries_pressure_anchor(good_case):
    """Generated steady cavity must be anchored (pRefCell in SIMPLE)."""
    fv = (good_case / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "pRefCell" in fv


def test_laminar_case_passes(tmp_path):
    cfg = CaseConfig(name="lam", simulation_type="laminar")
    generated = generate_case(cfg, tmp_path)
    report = validate_case(generated.root)
    assert report.ok, [str(f) for f in report.findings]


def test_transient_v2f_passes(tmp_path):
    cfg = CaseConfig(name="v2f", ras_model="v2f",
                     run=RunSpec(steady=False, end_time=1.0, delta_t=0.005))
    generated = generate_case(cfg, tmp_path)
    report = validate_case(generated.root)
    assert report.ok, [str(f) for f in report.findings]


def test_duct_with_fixed_outlet_passes(tmp_path):
    cfg = CaseConfig(name="duct", mesh=MeshSpec(archetype="duct"))
    generated = generate_case(cfg, tmp_path)
    report = validate_case(generated.root)
    assert report.ok, [str(f) for f in report.findings]


def test_report_serialisable(good_case):
    report = validate_case(good_case)
    assert isinstance(report.verdict, str)
    assert isinstance(report.findings, list)
