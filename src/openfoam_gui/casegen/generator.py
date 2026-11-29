"""Materialise a :class:`CaseConfig` into a complete OpenFOAM case on disk."""

from __future__ import annotations

import json
import stat
from dataclasses import dataclass, field
from pathlib import Path

from openfoam_gui import __version__
from openfoam_gui.casegen import templates
from openfoam_gui.casegen.foamdict import foam_field_file
from openfoam_gui.casegen.spec import RAS_BY_KEY, CaseConfig, PatchSpec
from openfoam_gui.core.workspace import ensure_workspace, sanitize_case_name

FIELD_DIMENSIONS = {
    "U": "[velocity]",
    "p": "[kinematicPressure]",
    "k": "[turbulentKineticEnergy]",
    "epsilon": "[turbulentEpsilon]",
    "omega": "[turbulentOmega]",
    "v2": "[turbulentKineticEnergy]",
    "f": "[rate]",
    "nuTilda": "[turbulentViscosity]",
    "nut": "[turbulentViscosity]",
}

FIELD_CLASSES = {
    "U": "volVectorField",
    "p": "volScalarField",
    "k": "volScalarField",
    "epsilon": "volScalarField",
    "omega": "volScalarField",
    "v2": "volScalarField",
    "f": "volScalarField",
    "nuTilda": "volScalarField",
    "nut": "volScalarField",
}

METADATA_FILE = "case.openfoam-gui.json"


@dataclass
class GeneratedCase:
    root: Path
    files: list[Path] = field(default_factory=list)

    @property
    def field_names(self) -> list[str]:
        return [p.name for p in (self.root / "0").iterdir()] if (self.root / "0").is_dir() else []


def _internal_field(cfg: CaseConfig, fname: str) -> str:
    u_ref = cfg.mesh.lid_velocity if cfg.mesh.archetype == "cavity" else cfg.mesh.inlet_velocity
    k, omega, epsilon, v2 = templates.turbulent_estimates(u_ref, cfg.mesh.ly)
    if fname == "U":
        return "uniform (0 0 0)"
    if fname == "p":
        return "uniform 0"
    if fname == "k":
        return f"uniform {k:.6g}"
    if fname == "epsilon":
        return f"uniform {epsilon:.6g}"
    if fname == "omega":
        return f"uniform {omega:.6g}"
    if fname == "v2":
        return f"uniform {v2:.6g}"
    if fname == "nuTilda":
        return f"uniform {3.0 * cfg.nu():.6g}"
    return "uniform 0"


def _boundary_block(patches: list[PatchSpec], fname: str) -> str:
    lines = ["boundaryField", "{"]
    for patch in patches:
        bc = patch.bc(fname)
        if bc is None:
            bc = ("zeroGradient", None)
        btype, value = bc
        lines.append(f"    {patch.name}")
        lines.append("    {")
        lines.append(f"        type            {btype};")
        if value:
            lines.append(f"        value           {value};")
        lines.append("    }")
        lines.append("")
    lines.append("}")
    return "\n".join(lines)


def field_file(cfg: CaseConfig, fname: str, patches: list[PatchSpec]) -> str:
    body = (
        f"dimensions      {FIELD_DIMENSIONS[fname]};\n\n"
        f"internalField   {_internal_field(cfg, fname)};\n\n"
        f"{_boundary_block(patches, fname)}\n"
    )
    return foam_field_file(FIELD_CLASSES[fname], "0", fname, body)


def field_names_for(cfg: CaseConfig) -> list[str]:
    names = ["U", "p"]
    if cfg.simulation_type.upper() == "RAS":
        model = RAS_BY_KEY.get(cfg.ras_model)
        if model:
            names.extend(model.fields)
        names.append("nut")
    return names


def decompose_par_dict(n_subdomains: int) -> str:
    from openfoam_gui.casegen.foamdict import foam_file

    body = f"""numberOfSubdomains {int(max(1, n_subdomains))};

method          scotch;

"""
    return foam_file("dictionary", "system", "decomposeParDict", body)


def generate_case(cfg: CaseConfig, workspace: str | Path, *, overwrite: bool = False) -> GeneratedCase:
    """Write the case; refuse to clobber an existing case unless ``overwrite``."""
    name = sanitize_case_name(cfg.name)
    root = ensure_workspace(workspace) / name
    if root.exists() and not overwrite:
        raise FileExistsError(
            f"Case directory already exists: {root}. Choose another name or delete it first."
        )
    root.mkdir(parents=True, exist_ok=True)

    patches = templates.patch_specs(cfg)
    closed_domain = patches_closed_domain(patches)

    written: list[Path] = []

    def write(rel: str, content: str) -> None:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(target)

    write("system/controlDict", templates.control_dict(cfg))
    write("system/fvSchemes", templates.fv_schemes(cfg))
    write("system/fvSolution", templates.fv_solution(cfg, closed_domain))
    write("system/blockMeshDict", templates.block_mesh_dict(cfg))
    write("system/decomposeParDict", decompose_par_dict(cfg.run.n_subdomains))
    write("system/functions", templates.functions_file(cfg, field_names_for(cfg)))
    write("constant/physicalProperties", templates.physical_properties(cfg))
    write("constant/momentumTransport", templates.turbulence_props(cfg))

    for fname in field_names_for(cfg):
        write(f"0/{fname}", field_file(cfg, fname, patches))

    # Convenience runner scripts (POSIX; CRLF tolerant shebang for convenience)
    allrun = root / "Allrun"
    allrun.write_text(templates.ALL_RUN, encoding="utf-8")
    allclean = root / "Allclean"
    allclean.write_text(templates.ALL_CLEAN, encoding="utf-8")
    for script in (allrun, allclean):
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    written += [allrun, allclean]

    # Reloadable metadata
    metadata = {
        "generator": f"openfoam-gui {__version__}",
        "foam_version_target": "14",
        "config": cfg.to_dict(),
    }
    write(METADATA_FILE, json.dumps(metadata, indent=2))

    return GeneratedCase(root=root, files=written)


def patches_closed_domain(patches: list[PatchSpec]) -> bool:
    """True when no patch has a fixedValue pressure BC (pressure needs an anchor)."""
    for patch in patches:
        bc = patch.bc("p")
        if bc and bc[0] == "fixedValue":
            return False
    return True


def load_case_config(case_dir: str | Path) -> CaseConfig | None:
    """Load a previously generated case configuration (None if absent/corrupt)."""
    meta = Path(case_dir) / METADATA_FILE
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        config = data.get("config")
        if isinstance(config, dict):
            return CaseConfig.from_dict(config)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return None


def regenerate_model_files(cfg: CaseConfig, case_dir: str | Path) -> list[Path]:
    """Rewrite only the model/numerics files of an existing case.

    Touches: constant/physicalProperties, constant/momentumTransport,
    system/{controlDict,fvSchemes,fvSolution}. Field files, meshes and
    functions are left untouched. Originals are backed up next to the file
    with a ``.bak-<timestamp>`` suffix on first write.
    """
    import shutil
    import time

    root = Path(case_dir)
    targets = {
        root / "constant" / "physicalProperties": templates.physical_properties(cfg),
        root / "constant" / "momentumTransport": templates.turbulence_props(cfg),
        root / "system" / "controlDict": templates.control_dict(cfg),
        root / "system" / "fvSchemes": templates.fv_schemes(cfg),
    }
    patches = templates.patch_specs(cfg)
    closed_domain = patches_closed_domain(patches)
    targets[root / "system" / "fvSolution"] = templates.fv_solution(cfg, closed_domain)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    written: list[Path] = []
    for path, content in targets.items():
        if path.exists():
            backup = path.with_suffix(path.suffix + f".bak-{stamp}")
            shutil.copy2(path, backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
