"""Case generation: structure, overwrite safety, metadata round-trip."""

from __future__ import annotations

from pathlib import Path

import pytest

from openfoam_gui.casegen.generator import (
    METADATA_FILE,
    generate_case,
    load_case_config,
    regenerate_model_files,
)
from openfoam_gui.casegen.spec import CaseConfig, MeshSpec, RunSpec


def test_sanitize_case_name():
    from openfoam_gui.core.workspace import WorkspaceError
    from openfoam_gui.core.workspace import sanitize_case_name as sanitize

    assert sanitize("cavity") == "cavity"
    assert sanitize("case-1.2_ok") == "case-1.2_ok"
    for bad in ("../../etc", "a/b", "a b", "", ".hidden", "-flag", "!!!"):
        with pytest.raises(WorkspaceError):
            sanitize(bad)


def test_generate_writes_complete_case(tmp_path):
    cfg = CaseConfig(name="demo")
    generated = generate_case(cfg, tmp_path)
    root = Path(generated.root)
    expected = {
        "system/controlDict", "system/fvSchemes", "system/fvSolution",
        "system/blockMeshDict", "system/decomposeParDict", "system/functions",
        "constant/physicalProperties", "constant/momentumTransport",
        "0/U", "0/p", "0/k", "0/omega", "0/nut",
        "Allrun", "Allclean", METADATA_FILE,
    }
    assert expected <= {p.relative_to(root).as_posix() for p in generated.files}
    assert (root / "system" / "functions").is_file()
    # Executable bits on runner scripts (POSIX only)
    import os

    if os.name == "posix":
        assert (root / "Allrun").stat().st_mode & 0o100


def test_generate_refuses_to_clobber(tmp_path):
    cfg = CaseConfig(name="demo")
    generate_case(cfg, tmp_path)
    with pytest.raises(FileExistsError):
        generate_case(cfg, tmp_path)
    # explicit overwrite is allowed
    generate_case(cfg, tmp_path, overwrite=True)


def test_metadata_roundtrip(tmp_path):
    cfg = CaseConfig(name="demo", mesh=MeshSpec(archetype="duct", nx=32, ny=16),
                     run=RunSpec(steady=False, end_time=10.0, delta_t=0.005))
    generated = generate_case(cfg, tmp_path)
    loaded = load_case_config(generated.root)
    assert loaded is not None
    assert loaded.mesh.archetype == "duct"
    assert loaded.mesh.nx == 32
    assert loaded.run.steady is False
    assert loaded.run.delta_t == pytest.approx(0.005)


def test_metadata_absent_or_corrupt(tmp_path):
    assert load_case_config(tmp_path) is None
    (tmp_path / METADATA_FILE).write_text("not json", encoding="utf-8")
    assert load_case_config(tmp_path) is None


def test_geometry_isolation_v2f_fields(tmp_path):
    """The v2f model must produce k, epsilon, v2 and f transport files."""
    cfg = CaseConfig(name="v2fcase", ras_model="v2f")
    generated = generate_case(cfg, tmp_path)
    root = Path(generated.root)
    for field_name in ("k", "epsilon", "v2", "f", "omega"):
        if field_name == "omega":
            assert not (root / "0" / "omega").exists()  # v2f does not use omega
        else:
            assert (root / "0" / field_name).is_file(), field_name


def test_regenerate_model_files_backs_up_and_preserves_fields(tmp_path):
    cfg = CaseConfig(name="demo")
    generated = generate_case(cfg, tmp_path)
    root = Path(generated.root)
    backups_before = list(root.glob("**/*.bak-*"))
    assert not backups_before

    marker = "// FIELD-EDIT-MARKER-DO-NOT-LOSE\n"
    u_path = root / "0" / "U"
    u_path.write_text(marker + u_path.read_text(encoding="utf-8"), encoding="utf-8")

    changed = regenerate_model_files(cfg, root)
    assert changed, "expected model files to be rewritten"
    assert (root / "0" / "U").read_text(encoding="utf-8").startswith(marker)
    backups = list(root.glob("**/*.bak-*"))
    assert backups, "expected .bak-<timestamp> backups to be written"
    names = {p.name.split(".bak-")[0] for p in backups}
    assert names <= {
        "physicalProperties", "momentumTransport",
        "controlDict", "fvSchemes", "fvSolution",
    }


def test_generated_control_dict_never_embeds_function_objects(tmp_path):
    cfg = CaseConfig(name="demo")
    generated = generate_case(cfg, tmp_path)
    control = (Path(generated.root) / "system" / "controlDict").read_text(encoding="utf-8")
    assert "functions" not in control  # v14 requires system/functions
    functions = (Path(generated.root) / "system" / "functions").read_text(encoding="utf-8")
    assert "FoamFile" in functions
