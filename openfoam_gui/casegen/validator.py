"""Case validation for OpenFOAM Foundation v14 cases.

The validator is deliberately conservative: it only reports problems it can
prove from the files (or from checkMesh / solver-log evidence supplied by the
caller). Every finding carries a severity, a stable code, a message and a
hint. Nothing here silently "fixes" anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from openfoam_gui.casegen.logparse import SolverLog
from openfoam_gui.casegen.meshcheck import MeshQuality

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"


@dataclass
class Finding:
    level: str
    code: str
    message: str
    hint: str = ""

    def __str__(self) -> str:
        return f"[{self.level.upper()}] {self.code}: {self.message}"


@dataclass
class ValidationReport:
    case_dir: Path
    findings: list[Finding] = field(default_factory=list)
    mesh: MeshQuality | None = None
    log: SolverLog | None = None

    def add(self, level: str, code: str, message: str, hint: str = "") -> None:
        self.findings.append(Finding(level, code, message, hint))

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == SEVERITY_ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == SEVERITY_WARNING]

    @property
    def infos(self) -> list[Finding]:
        return [f for f in self.findings if f.level == SEVERITY_INFO]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def verdict(self) -> str:
        if self.errors:
            return f"FAIL — {len(self.errors)} error(s), {len(self.warnings)} warning(s)"
        if self.warnings:
            return f"PASS with {len(self.warnings)} warning(s)"
        return "PASS — case is consistent"


# ---------------------------------------------------------------- utilities

def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _brace_balance(text: str) -> int:
    """Net { } balance ignoring quoted strings and // comments."""
    depth = 0
    in_string = False
    for line in text.splitlines():
        line = _strip_comment(line)
        for ch in line:
            if ch == '"':
                in_string = not in_string
            elif in_string:
                continue
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
    return depth


def _strip_comment(line: str) -> str:
    out: list[str] = []
    i = 0
    in_string = False
    while i < len(line):
        ch = line[i]
        if ch == '"':
            in_string = not in_string
            out.append(ch)
        elif not in_string and line.startswith("//", i):
            break
        elif not in_string and line.startswith("/*", i):
            end = line.find("*/", i + 2)
            if end == -1:
                break
            i = end + 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _balanced_section(text: str, keyword: str, open_ch: str, close_ch: str) -> list[tuple[int, int]]:
    """Spans of balanced sections starting after `keyword` (e.g. boundary (...))."""
    spans = []
    for match in re.finditer(re.escape(keyword), text):
        i = match.end()
        while i < len(text) and text[i] in " \t\r\n":
            i += 1
        if i >= len(text) or text[i] != open_ch:
            continue
        depth = 0
        for j in range(i, len(text)):
            if text[j] == open_ch:
                depth += 1
            elif text[j] == close_ch:
                depth -= 1
                if depth == 0:
                    spans.append((match.start(), j + 1))
                    break
    return spans


def _parse_boundary_patches(blockmesh_text: str) -> dict[str, str]:
    """Return {patch_name: patch_type} from the blockMeshDict boundary section."""
    result: dict[str, str] = {}
    for start, end in _balanced_section(blockmesh_text, "boundary", "(", ")"):
        section = blockmesh_text[start:end]
        # blocks like: name\n {\n type X;\n ...
        for m in re.finditer(r"([A-Za-z_][\w.-]*)\s*\{([^{}]*)\}", section):
            body = m.group(2)
            type_match = re.search(r"type\s+([A-Za-z0-9_]+)\s*;", body)
            result[m.group(1)] = type_match.group(1) if type_match else "patch"
    return result


def _parse_boundary_field(field_text: str) -> dict[str, dict[str, str]]:
    """Return {patch: {type, value?, has_value}} from a 0/ field file."""
    result: dict[str, dict[str, str]] = {}
    for start, end in _balanced_section(field_text, "boundaryField", "{", "}"):
        section = field_text[start:end]
        i = section.find("{")
        inner = section[i + 1: -1]
        for m in re.finditer(r"([A-Za-z_][\w.-]*)\s*\{([^{}]*)\}", inner):
            body = m.group(2)
            entry: dict[str, str] = {}
            type_match = re.search(r"type\s+([A-Za-z0-9_]+)\s*;", body)
            if type_match:
                entry["type"] = type_match.group(1)
            value_match = re.search(r"value\s+([^;]+);", body)
            if value_match:
                entry["value"] = value_match.group(1).strip()
            result[m.group(1)] = entry
    return result


def _dimensions_ok(raw: str | None, accepted: set[tuple]) -> bool:
    if not raw:
        return False
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        named = {
            "velocity": (0, 1, -1, 0, 0, 0, 0),
            "kinematicPressure": (0, 2, -2, 0, 0, 0, 0),
            "turbulentKineticEnergy": (0, 2, -2, 0, 0, 0, 0),
            "turbulentEpsilon": (0, 2, -3, 0, 0, 0, 0),
            "turbulentOmega": (0, 0, -1, 0, 0, 0, 0),
            "turbulentViscosity": (0, 2, -1, 0, 0, 0, 0),
            "rate": (0, 0, -1, 0, 0, 0, 0),
        }
        if inner in named:
            return named[inner] in accepted
        try:
            values = tuple(float(x) for x in inner.split())
        except ValueError:
            return False
        return values in accepted
    return False


def _find_field_dimensions(text: str) -> str | None:
    m = re.search(r"dimensions\s+(\[[^\]]+\])\s*;", text)
    return m.group(1) if m else None


def _parse_number(text: str, pattern: str) -> float | None:
    m = re.search(pattern, text, re.MULTILINE)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


# ---------------------------------------------------------------- main entry

def validate_case(
    case_dir: str | Path,
    mesh: MeshQuality | None = None,
    log: SolverLog | None = None,
) -> ValidationReport:
    case = Path(case_dir)
    report = ValidationReport(case_dir=case, mesh=mesh, log=log)

    if not case.is_dir():
        report.add(SEVERITY_ERROR, "E_NOTDIR", f"Case directory does not exist: {case}")
        return report

    required = [
        "system/controlDict",
        "system/fvSchemes",
        "system/fvSolution",
        "system/blockMeshDict",
        "constant/physicalProperties",
        "0/U",
        "0/p",
    ]
    texts: dict[str, str] = {}
    for rel in required:
        text = _read(case / rel)
        if text is None:
            report.add(SEVERITY_ERROR, "E_MISSING", f"Required file is missing: {rel}",
                       hint="Generate the case with the wizard, or restore the file.")
        else:
            texts[rel] = text

    # ---------------- dictionary hygiene
    for rel, text in texts.items():
        if "FoamFile" not in text:
            report.add(SEVERITY_WARNING, "W_NO_FOAMFILE", f"{rel}: no FoamFile header found — "
                       "OpenFOAM tolerates it but other tools may not.")
        if _brace_balance(text) != 0:
            report.add(SEVERITY_ERROR, "E_BRACES", f"{rel}: unbalanced braces {{ }}; "
                       "the dictionary is not parseable.")

    # ---------------- controlDict
    control = texts.get("system/controlDict")
    if control:
        solver = re.search(r"^\s*solver\s+([A-Za-z0-9_]+)\s*;", control, re.MULTILINE)
        if not solver:
            report.add(SEVERITY_ERROR, "E_NO_SOLVER",
                       "controlDict has no `solver` entry.",
                       hint="Foundation v14 requires `solver incompressibleFluid;` "
                            "(the standalone *Foam applications were removed in v11).")
        elif solver.group(1) != "incompressibleFluid":
            report.add(SEVERITY_ERROR, "E_SOLVER_MODULE",
                       f"controlDict declares solver {solver.group(1)!r}; this GUI generates "
                       "incompressibleFluid cases only.",
                       hint="Set `solver incompressibleFluid;`.")
        if re.search(r"^\s*application\s", control, re.MULTILINE):
            report.add(SEVERITY_INFO, "I_APPLICATION",
                       "controlDict still contains an `application` entry — it is a pre-v11 "
                       "leftover and is ignored by foamRun.")
        start = _parse_number(control, r"^\s*startTime\s+([0-9.eE+-]+)\s*;")
        end = _parse_number(control, r"^\s*endTime\s+([0-9.eE+-]+)\s*;")
        delta_t = _parse_number(control, r"^\s*deltaT\s+([0-9.eE+-]+)\s*;")
        write_interval = _parse_number(control, r"^\s*writeInterval\s+([0-9]+)\s*;")
        if start is not None and end is not None and end <= start:
            report.add(SEVERITY_ERROR, "E_TIME_RANGE",
                       f"endTime ({end:g}) must be greater than startTime ({start:g}).")
        if delta_t is not None and delta_t <= 0:
            report.add(SEVERITY_ERROR, "E_DELTAT", "deltaT must be positive.")
        if write_interval is not None and write_interval < 1:
            report.add(SEVERITY_ERROR, "E_WRITEINTERVAL", "writeInterval must be ≥ 1.")

    # ---------------- fvSchemes / fvSolution consistency
    schemes = texts.get("system/fvSchemes")
    solution = texts.get("system/fvSolution")
    for name in ("ddtSchemes", "gradSchemes", "divSchemes", "laplacianSchemes",
                 "interpolationSchemes", "snGradSchemes"):
        if schemes and f"{name}" not in schemes:
            report.add(SEVERITY_ERROR, "E_SCHEMES_MISSING", f"fvSchemes is missing `{name}`.")

    ddt_steady = bool(schemes and re.search(r"steadyState", schemes))
    has_simple = bool(solution and re.search(r"\bSIMPLE\s*\{", solution))
    has_pimple = bool(solution and re.search(r"\bPIMPLE\s*\{", solution))
    if schemes and solution:
        if ddt_steady and not has_simple:
            report.add(SEVERITY_ERROR, "E_STEADY_SIMPLE",
                       "fvSchemes selects steadyState but fvSolution has no SIMPLE block.",
                       hint="Steady incompressible runs in v14 use consistent SIMPLE.")
        if not ddt_steady and not has_pimple:
            report.add(SEVERITY_ERROR, "E_TRANSIENT_PIMPLE",
                       "fvSchemes selects a transient ddt scheme but fvSolution has no "
                       "PIMPLE block.")
        if has_simple and re.search(r"\bPIMPLE\s*\{", solution):
            report.add(SEVERITY_WARNING, "W_SIMPLE_PIMPLE",
                       "fvSolution contains both SIMPLE and PIMPLE blocks; only one is used.")
        if has_simple and not re.search(r"\brelaxationFactors\b", solution):
            report.add(SEVERITY_WARNING, "W_NO_RELAX",
                       "SIMPLE without relaxationFactors is fragile — add under-relaxation "
                       "for U and the transport equations (0.7–0.9).")
        if has_simple and not re.search(r"\bresidualControl\b", solution):
            report.add(SEVERITY_INFO, "I_NO_RESIDUAL_CONTROL",
                       "No residualControl in SIMPLE — the solver will iterate to endTime "
                       "regardless of convergence.")
        if not re.search(r"\bp\s*\{", solution) and "pFinal" not in (solution or ""):
            report.add(SEVERITY_WARNING, "W_NO_P_SOLVER",
                       "fvSolution does not obviously configure a solver for p — check the "
                       "solvers sub-dictionary.")
        if not re.search(r"\bdiv\(phi,U\)", schemes):
            report.add(SEVERITY_ERROR, "E_DIV_PHI_U", "fvSchemes has no div(phi,U) entry.")

    # ---------------- physicalProperties
    phys = texts.get("constant/physicalProperties")
    if phys:
        if not re.search(r"\bviscosityModel\s+\w+\s*;", phys):
            report.add(SEVERITY_WARNING, "W_VISCOSITY_MODEL",
                       "physicalProperties: no viscosityModel entry.")
        nu = _parse_number(phys, r"^\s*nu\s+([0-9.eE+-]+)")
        if nu is None:
            report.add(SEVERITY_ERROR, "E_NU_MISSING", "physicalProperties: could not parse `nu`.")
        elif nu <= 0:
            report.add(SEVERITY_ERROR, "E_NU_RANGE", f"kinematic viscosity nu={nu:g} must be > 0.")

    # ---------------- momentumTransport (RAS) + fvSchemes cross-check
    momentum_text = _read(case / "constant/momentumTransport")
    model = None
    if momentum_text:
        m = re.search(r"simulationType\s+(\w+)\s*;", momentum_text)
        sim_type = m.group(1) if m else None
        if sim_type and sim_type.upper() in ("RAS", "LES"):
            m2 = re.search(r"\bmodel\s+(\w+)\s*;", momentum_text)
            model = m2.group(1) if m2 else None
            if model:
                known = {"kEpsilon", "realizableKE", "ShihQuadraticKE", "LienCubicKE",
                         "kOmega", "kOmega2006", "kOmegaSST", "v2f", "SpalartAllmaras"}
                if model not in known:
                    report.add(SEVERITY_WARNING, "W_RAS_MODEL",
                               f"RAS model {model!r} is not one of the models exercised by the "
                               "v14 tutorials (kEpsilon, realizableKE, kOmega, kOmega2006, "
                               "kOmegaSST, v2f, ShihQuadraticKE, LienCubicKE).")
        if schemes and model in ("kOmega", "kOmega2006", "kOmegaSST") \
                and "div(phi,omega)" not in schemes:
            report.add(SEVERITY_ERROR, "E_DIV_OMEGA",
                       f"RAS model {model} requires div(phi,omega) in fvSchemes.")
        if schemes and model in ("kEpsilon", "realizableKE", "ShihQuadraticKE",
                                 "LienCubicKE", "v2f") and "div(phi,epsilon)" not in schemes:
            report.add(SEVERITY_ERROR, "E_DIV_EPSILON",
                       f"RAS model {model} requires div(phi,epsilon) in fvSchemes.")
        if schemes and model == "v2f" and "div(phi,v2)" not in schemes:
            report.add(SEVERITY_ERROR, "E_DIV_V2", "RAS model v2f requires div(phi,v2) in fvSchemes.")
        if schemes and model in ("ShihQuadraticKE", "LienCubicKE") \
                and "div(nonlinearStress)" not in schemes:
            report.add(SEVERITY_ERROR, "E_DIV_NLSTRESS",
                       f"RAS model {model} is cubic — it requires div(nonlinearStress) in fvSchemes.")
        if schemes and model == "SpalartAllmaras" and "div(phi,nuTilda)" not in schemes:
            report.add(SEVERITY_ERROR, "E_DIV_NUTILDA",
                       "RAS model SpalartAllmaras requires div(phi,nuTilda) in fvSchemes.")
    elif (case / "0" / "k").exists():
        report.add(SEVERITY_WARNING, "W_MOMENTUM_TRANSPORT",
                   "Turbulent fields are present but constant/momentumTransport is missing.")

    # ---------------- mesh patches & field/BC consistency
    bmd = texts.get("system/blockMeshDict")
    mesh_patches = _parse_boundary_patches(bmd) if bmd else {}
    empty_patches = {name for name, ptype in mesh_patches.items() if ptype == "empty"}

    field_files = sorted((case / "0").glob("*")) if (case / "0").is_dir() else []
    patch_sets: dict[str, set[str]] = {}
    field_bcs: dict[str, dict[str, dict[str, str]]] = {}
    for field_path in field_files:
        if not field_path.is_file():
            continue
        text = _read(field_path)
        if text is None:
            continue
        bcs = _parse_boundary_field(text)
        patch_sets[field_path.name] = set(bcs)
        field_bcs[field_path.name] = bcs

        if field_path.name == "U":
            dims = _find_field_dimensions(text)
            if not _dimensions_ok(dims, {(0, 1, -1, 0, 0, 0, 0)}):
                report.add(SEVERITY_ERROR, "E_U_DIMS",
                           f"0/U: expected dimensions [velocity] (or [0 1 -1 0 0 0 0]); got {dims}.")
        elif field_path.name == "p":
            dims = _find_field_dimensions(text)
            if not _dimensions_ok(dims, {(0, 2, -2, 0, 0, 0, 0)}):
                report.add(SEVERITY_ERROR, "E_P_DIMS",
                           f"0/p: expected dimensions [kinematicPressure] (or [0 2 -2 0 0 0 0]); "
                           f"got {dims}.",
                           hint="Incompressible p is kinematic pressure [m²/s²].")

        # fixedValue requires a value entry
        for patch, entry in bcs.items():
            if entry.get("type") == "fixedValue" and "value" not in entry:
                report.add(SEVERITY_ERROR, "E_FIXEDVALUE_NO_VALUE",
                           f"0/{field_path.name}: patch {patch!r} is fixedValue without a `value` entry.")

        # empty patches must use empty BC everywhere
        for patch in empty_patches:
            entry = bcs.get(patch)
            if entry is None:
                report.add(SEVERITY_ERROR, "E_PATCH_MISSING",
                           f"0/{field_path.name}: no boundary condition for empty patch {patch!r}.")
            elif entry.get("type") != "empty":
                report.add(SEVERITY_ERROR, "E_NOT_EMPTY",
                           f"0/{field_path.name}: patch {patch!r} is `empty` in blockMeshDict but "
                           f"uses BC {entry.get('type')!r} — 2D/planar runs need empty everywhere.")

    # patch set consistency across fields
    names = list(patch_sets)
    if names:
        reference = patch_sets[names[0]]
        for name in names[1:]:
            if patch_sets[name] != reference:
                missing = reference - patch_sets[name]
                extra = patch_sets[name] - reference
                report.add(SEVERITY_ERROR, "E_PATCH_MISMATCH",
                           f"Patch sets differ between 0/ fields ({names[0]!r} vs {name!r}): "
                           f"missing {sorted(missing)}, extra {sorted(extra)}.")

    # mesh patch names vs field patch names
    if mesh_patches:
        mesh_names = set(mesh_patches)
        for fname, bcs in field_bcs.items():
            unknown = set(bcs) - mesh_names
            if unknown:
                report.add(SEVERITY_ERROR, "E_PATCH_UNKNOWN",
                           f"0/{fname}: boundary patch(es) {sorted(unknown)} not found in "
                           "blockMeshDict.")

    # closed domain ⇒ pressure anchor required
    p_bcs = field_bcs.get("p", {})
    closed = p_bcs and all(entry.get("type") != "fixedValue" for entry in p_bcs.values())
    if closed and solution and "pRefCell" not in solution:
        report.add(SEVERITY_ERROR, "E_PRESSURE_ANCHOR",
                   "No patch sets absolute pressure (all p BCs are non-fixedValue) and fvSolution "
                   "has no pRefCell/pRefValue — the pressure field is singular.",
                   hint="Set pRefCell 0; pRefValue 0; in the PIMPLE/SIMPLE block, or give one "
                        "patch a fixedValue p.")

    # ---------------- mesh quality evidence
    if mesh is not None:
        if mesh.n_cells is not None and mesh.n_cells < 50:
            report.add(SEVERITY_WARNING, "W_TINY_MESH", f"Only {mesh.n_cells} cells — "
                       "fine for smoke tests, not for physics.")
        if mesh.max_non_orthogonality is not None:
            if mesh.max_non_orthogonality > 70:
                report.add(SEVERITY_ERROR, "E_NONORTHO_70",
                           f"Max non-orthogonality {mesh.max_non_orthogonality:.1f} > 70° — "
                           "the mesh will not run reliably.")
            elif mesh.max_non_orthogonality > 60:
                report.add(SEVERITY_WARNING, "W_NONORTHO_60",
                           f"Max non-orthogonality {mesh.max_non_orthogonality:.1f} > 60° — "
                           "consider corrected snGrad and non-orthogonal correctors.")
        if mesh.max_skewness is not None:
            if mesh.max_skewness > 4:
                report.add(SEVERITY_ERROR, "E_SKEW_4",
                           f"Max skewness {mesh.max_skewness:.2f} > 4 — cells are unusable.")
            elif mesh.max_skewness > 2:
                report.add(SEVERITY_WARNING, "W_SKEW_2",
                           f"Max skewness {mesh.max_skewness:.2f} > 2 — quality is marginal.")
        if mesh.max_aspect_ratio is not None and mesh.max_aspect_ratio > 100:
            report.add(SEVERITY_WARNING, "W_ASPECT_100",
                       f"Max aspect ratio {mesh.max_aspect_ratio:.1f} > 100.")
        if mesh.mesh_ok is False:
            report.add(SEVERITY_ERROR, "E_MESH_NOT_OK", "checkMesh reports the mesh is not OK.")
        if mesh.failed_checks:
            report.add(SEVERITY_ERROR, "E_MESH_FAILED",
                       f"checkMesh reports {mesh.failed_checks} failed check(s).")

    # ---------------- solver-log evidence
    if log is not None and log.steps:
        max_co = log.max_courant
        if max_co is not None and max_co > 1.0:
            report.add(SEVERITY_WARNING, "W_COURANT",
                       f"Max Courant number reached {max_co:.2f} (> 1). Transient accuracy and "
                       "stability suffer; reduce deltaT or enable an adjustable timestep.")
        finals = log.final_residuals
        stalled = [f for f, v in finals.items() if v > 1e-3]
        if stalled and ddt_steady:
            report.add(SEVERITY_WARNING, "W_NOT_CONVERGED",
                       f"Final residuals above 1e-3 for {sorted(stalled)} — the last written "
                       "state may not be converged.")
        if not log.ended_ok:
            report.add(SEVERITY_INFO, "I_NO_END_MARKER",
                       "Solver log does not contain the 'End' marker — treating the run as "
                       "incomplete/crashed (good, monitoring should be checked).")

    return report
