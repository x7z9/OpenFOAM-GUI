"""OpenFOAM Foundation v14 dictionary templates.

Every template in this module is derived from the official OpenFOAM-14
tutorial cases (OpenFOAM/OpenFOAM-14 on GitHub, tag ``version-14``):

* ``tutorials/incompressible/fluid/cavity``          — transient lid-driven cavity
* ``tutorials/incompressible/fluid/pitzDailySteady`` — steady RANS duct

Key v14 facts honoured here (verified against the sources):

* ``system/controlDict`` carries ``solver incompressibleFluid;`` (the
  standalone ``*Foam`` applications were replaced by the ``foamRun`` driver
  in OpenFOAM 11).
* Function objects live in ``system/functions`` and are read automatically;
  ``controlDict`` needs no ``functions`` entry.
* Turbulence model selection lives in ``constant/momentumTransport``
  (renamed from ``turbulenceProperties``): ``simulationType RAS;`` +
  ``RAS { model …; turbulence on; }``.
* Material properties live in ``constant/physicalProperties`` with explicit
  units, e.g. ``nu 1e-05 [m^2/s];``.
* Field dimensions use named dimensions, e.g. ``dimensions [velocity];``.
"""

from __future__ import annotations

import math

from openfoam_gui.casegen.foamdict import foam_file
from openfoam_gui.casegen.spec import RAS_BY_KEY, CaseConfig, PatchSpec

C_MU = 0.09
TURB_INTENSITY = 0.05  # 5 % — standard internal-flow estimate
LENGTH_SCALE_FACTOR = 0.07  # l ≈ 0.07·Dh


def turbulence_props(cfg: CaseConfig) -> str:
    if cfg.simulation_type.lower() == "laminar":
        body = "simulationType  laminar;\n"
    else:
        model = RAS_BY_KEY.get(cfg.ras_model)
        name = model.key if model else cfg.ras_model
        body = (
            "simulationType  RAS;\n\n"
            "RAS\n"
            "{\n"
            f"    model           {name};\n\n"
            "    turbulence      on;\n"
            "}\n"
        )
    return foam_file("dictionary", "constant", "momentumTransport", body)


def physical_properties(cfg: CaseConfig) -> str:
    nu = cfg.nu()
    return foam_file(
        "dictionary",
        "constant",
        "physicalProperties",
        f"viscosityModel  constant;\n\nnu              {nu:.6g} [m^2/s];\n",
    )


def control_dict(cfg: CaseConfig) -> str:
    steady = cfg.run.steady
    lines = [
        "solver          incompressibleFluid;",
        "",
        "startFrom       startTime;",
        "",
        f"startTime       {cfg.run.start_time:.12g};",
        "",
        "stopAt          endTime;",
        "",
        f"endTime         {cfg.run.end_time:.12g};",
        "",
        f"deltaT          {cfg.run.delta_t:.12g};",
        "",
        "writeControl    timeStep;",
        "",
        f"writeInterval   {int(cfg.run.write_interval)};",
        "",
        "purgeWrite      0;",
        "",
        "writeFormat     ascii;",
        "",
        "writePrecision  6;",
        "",
        "writeCompression off;",
        "",
        "timeFormat      general;",
        "",
        "timePrecision   6;",
        "",
        "runTimeModifiable true;",
    ]
    if not steady:
        lines += [
            "",
            "// Timestep may be adjusted manually toward a max Courant ≤ 1 target.",
        ]
    return foam_file("dictionary", "system", "controlDict", "\n".join(lines) + "\n")


def fv_schemes(cfg: CaseConfig) -> str:
    model = RAS_BY_KEY.get(cfg.ras_model)
    fields = model.fields if model else ()
    needs_v2 = "v2" in fields
    needs_nutilda = "nuTilda" in fields
    nonlinear = cfg.ras_model in ("ShihQuadraticKE", "LienCubicKE")

    if cfg.run.steady:
        ddt = "    default         steadyState;"
        div_u = "    div(phi,U)      bounded Gauss linearUpwind grad(U);"

        def div_t(f):
            return f"    div(phi,{f})  bounded Gauss limitedLinear 1;"
    else:
        ddt = "    default         Euler;"
        div_u = "    div(phi,U)      Gauss limitedLinearV 1;"

        def div_t(f):
            return f"    div(phi,{f})  Gauss limitedLinear 1;"

    div_lines = [
        "    default         none;",
        div_u,
        div_t("k") if "k" in fields else "",
        div_t("epsilon") if "epsilon" in fields else "",
        div_t("omega") if "omega" in fields else "",
        div_t("v2") if needs_v2 else "",
        div_t("nuTilda") if needs_nutilda else "",
        "    div(phi,R)      Gauss limitedLinear 1;",
        "    div((nuEff*dev2(T(grad(U))))) Gauss linear;",
    ]
    if nonlinear:
        div_lines.append("    div(nonlinearStress) Gauss linear;")
    div_block = "\n".join(line for line in div_lines if line)

    body = f"""ddtSchemes
{{
{ddt}
}}

gradSchemes
{{
    default         Gauss linear;
}}

divSchemes
{{
{div_block}
}}

laplacianSchemes
{{
    default         Gauss linear corrected;
}}

interpolationSchemes
{{
    default         linear;
}}

snGradSchemes
{{
    default         corrected;
}}

wallDist
{{
    method          meshWave;
}}
"""
    return foam_file("dictionary", "system", "fvSchemes", body)


def fv_solution(cfg: CaseConfig, closed_domain: bool) -> str:
    """steady ⇒ SIMPLE (consistent, relaxation, residualControl); transient ⇒ PIMPLE."""
    model = RAS_BY_KEY.get(cfg.ras_model)
    fields = model.fields if model else ()
    turb_regex = "|".join(fields) + ("|" if fields else "")
    turb_regex += "nut|R|v2|f"
    turb_regex = f"(U|{turb_regex})"

    solvers = f"""solvers
{{
    p
    {{
        solver          GAMG;
        tolerance       1e-06;
        relTol          0.1;
        smoother        GaussSeidel;
    }}

    pFinal
    {{
        $p;
        tolerance       1e-06;
        relTol          0;
    }}

    pcorr
    {{
        solver          GAMG;
        tolerance       1e-06;
        relTol          0;
        smoother        GaussSeidel;
    }}

    "{turb_regex}"
    {{
        solver          smoothSolver;
        smoother        GaussSeidel;
        tolerance       1e-05;
        relTol          {"0.1" if cfg.run.steady else "0"};
    }}
}}
"""

    if cfg.run.steady:
        ref = "\n    pRefCell        0;\n    pRefValue       0;" if closed_domain else ""
        body = solvers + f"""
SIMPLE
{{
    nNonOrthogonalCorrectors 0;
    consistent      yes;{ref}

    residualControl
    {{
        p               1e-2;
        U               1e-3;
        "(k|epsilon|omega|v2|nuTilda|f)" 1e-3;
    }}
}}

relaxationFactors
{{
    equations
    {{
        U               0.9;
        ".*"            0.9;
    }}
}}
"""
    else:
        ref = "    pRefCell        0;\n    pRefValue       0;\n" if closed_domain else ""
        body = solvers + f"""
PIMPLE
{{
    nCorrectors     2;
    nNonOrthogonalCorrectors 0;
{ref}}}
"""
    return foam_file("dictionary", "system", "fvSolution", body)


def block_mesh_dict(cfg: CaseConfig) -> str:
    m = cfg.mesh
    lx, ly, lz = m.lx, m.ly, m.lz
    nx, ny, nz = m.nx, m.ny, m.nz
    verts = [(0, 0, 0), (lx, 0, 0), (lx, ly, 0), (0, ly, 0), (0, 0, lz), (lx, 0, lz), (lx, ly, lz), (0, ly, lz)]
    vlist = "\n".join(f"    ({x:.12g} {y:.12g} {z:.12g})" for x, y, z in verts)
    if cfg.mesh.archetype == "cavity":
        patches = """    movingWall
    {
        type wall;
        faces
        (
            (3 7 6 2)
        );
    }
    fixedWalls
    {
        type wall;
        faces
        (
            (0 4 7 3)
            (2 6 5 1)
            (1 5 4 0)
        );
    }
    frontAndBack
    {
        type empty;
        faces
        (
            (0 3 2 1)
            (4 5 6 7)
        );
    }"""
    else:  # duct
        patches = """    inlet
    {
        type patch;
        faces
        (
            (0 4 7 3)
        );
    }
    outlet
    {
        type patch;
        faces
        (
            (2 6 5 1)
        );
    }
    upperWall
    {
        type wall;
        faces
        (
            (3 7 6 2)
        );
    }
    lowerWall
    {
        type wall;
        faces
        (
            (1 5 4 0)
        );
    }
    frontAndBack
    {
        type empty;
        faces
        (
            (0 3 2 1)
            (4 5 6 7)
        );
    }"""

    body = f"""scale 1;

vertices
(
{vlist}
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading ({m.grading_x:.6g} {m.grading_y:.6g} 1)
);

boundary
(
{patches}
);
"""
    return foam_file("dictionary", "system", "blockMeshDict", body)


def patch_specs(cfg: CaseConfig) -> list[PatchSpec]:
    """Default boundary conditions per patch, before user overrides."""
    is_cavity = cfg.mesh.archetype == "cavity"
    u_ref = cfg.mesh.lid_velocity if is_cavity else cfg.mesh.inlet_velocity
    k, omega, epsilon, v2 = turbulent_estimates(u_ref, cfg.mesh.ly)
    model = RAS_BY_KEY.get(cfg.ras_model)
    fields = model.fields if (cfg.simulation_type.upper() == "RAS" and model) else ()

    def est_bc(field: str, interior: float, wall_type: str, wall_value: float):
        return (wall_type, f"uniform {wall_value:.6g}") if interior is not None else None

    if is_cavity:
        patches = {
            "movingWall": ("wall", {
                "U": ("fixedValue", f"uniform ({u_ref:.6g} 0 0)"),
                "p": ("zeroGradient", None),
            }),
            "fixedWalls": ("wall", {
                "U": ("noSlip", None),
                "p": ("zeroGradient", None),
            }),
            "frontAndBack": ("empty", {
                "U": ("empty", None), "p": ("empty", None),
            }),
        }
    else:
        patches = {
            "inlet": ("patch", {
                "U": ("fixedValue", f"uniform ({u_ref:.6g} 0 0)"),
                "p": ("zeroGradient", None),
            }),
            "outlet": ("patch", {
                "U": ("zeroGradient", None),
                "p": ("fixedValue", "uniform 0"),
            }),
            "upperWall": ("wall", {"U": ("noSlip", None), "p": ("zeroGradient", None)}),
            "lowerWall": ("wall", {"U": ("noSlip", None), "p": ("zeroGradient", None)}),
            "frontAndBack": ("empty", {"U": ("empty", None), "p": ("empty", None)}),
        }

    # turbulence fields
    estimates = {"k": (k, "kqRWallFunction", k),
                 "omega": (omega, "omegaWallFunction", omega),
                 "epsilon": (epsilon, "epsilonWallFunction", epsilon),
                 "v2": (v2, "v2WallFunction", v2),
                 "nuTilda": (3.0 * cfg.nu(), "zeroGradient", None),
                 "f": (0.0, "fWallFunction", 0.0)}
    for fname in fields:
        est, wall_type, wall_val = estimates[fname]
        for name, (ptype, bcs) in patches.items():
            if ptype == "empty":
                bcs[fname] = ("empty", None)
            elif ptype == "wall":
                if wall_val is None:
                    bcs[fname] = (wall_type, None)
                else:
                    bcs[fname] = (wall_type, f"uniform {wall_val:.6g}")
            else:  # inlet-like
                if fname == "f":
                    bcs[fname] = ("zeroGradient", None)  # matches v14 pitzDailySteady
                elif is_cavity or name == "inlet":
                    bcs[fname] = ("fixedValue", f"uniform {est:.6g}")
                else:
                    bcs[fname] = ("zeroGradient", None)
        # nut is derived, never stored as transport field but walls need a BC
    # nut on walls/empty patches (inlet: calculated)
    for _name, (ptype, bcs) in patches.items():
        if ptype == "empty":
            bcs["nut"] = ("empty", None)
        elif ptype == "wall":
            nut_wall = "nutSpalartAllmarasWallFunction" if "nuTilda" in fields else "nutkWallFunction"
            bcs["nut"] = (nut_wall, "uniform 0")
        else:
            bcs["nut"] = ("calculated", "uniform 0")

    specs: list[PatchSpec] = []
    for name, (ptype, bcs) in patches.items():
        merged = dict(bcs)
        merged.update(cfg.patch_overrides.get(name, {}))
        specs.append(PatchSpec(name=name, patch_type=ptype, bcs=merged))
    return specs


def turbulent_estimates(u_ref: float, height: float) -> tuple[float, float, float, float]:
    """k, omega, epsilon, v2 from 5% intensity and l = 0.07·h."""
    k = 1.5 * (u_ref * TURB_INTENSITY) ** 2
    length = max(LENGTH_SCALE_FACTOR * abs(height), 1e-6)
    epsilon = C_MU**0.75 * k**1.5 / length
    omega = math.sqrt(k) / (C_MU**0.25 * length) if k > 0 else 1.0
    v2 = (2.0 / 3.0) * k
    return k, omega, epsilon, v2


def functions_file(cfg: CaseConfig, field_names: list[str]) -> str:
    parts = ["// Function objects (read automatically by foamRun from system/functions)."]
    if cfg.forces.enabled:
        f = cfg.forces
        parts.append(f"""
forces
{{
    type            forces;
    libs            (forces);
    writeControl    timeStep;
    writeInterval   10;
    log             yes;
    patches         ({f.patch});
    rho             rhoInf;
    rhoInf          {f.rho_inf:.6g};
    CofR            {f.cof_r};
}}

forceCoeffs
{{
    type            forceCoeffs;
    libs            (forces);
    writeControl    timeStep;
    writeInterval   10;
    log             yes;
    patches         ({f.patch});
    rho             rhoInf;
    rhoInf          {f.rho_inf:.6g};
    liftDir         {f.lift_dir};
    dragDir         {f.drag_dir};
    pitchAxis       {f.pitch_axis};
    magUInf         {f.mag_u_inf:.6g};
    lRef            {f.l_ref:.6g};
    Aref            {f.a_ref:.6g};
    CofR            {f.cof_r};
}}
""")
    if cfg.probes.enabled and cfg.probes.locations:
        locs = " ".join(f"({x:.12g} {y:.12g} {z:.12g})" for x, y, z in cfg.probes.locations)
        probe_fields = " ".join(f for f in ("p", "U", "k", "omega", "epsilon") if f in field_names)
        parts.append(f"""
probes
{{
    type            probes;
    libs            (sampling);
    writeControl    timeStep;
    writeInterval   10;
    log             yes;
    probeLocations  ({locs});
    fields          ({probe_fields});
}}
""")
    if len(parts) == 1:
        parts.append("// No function objects enabled — residuals and Courant number are\n"
                     "// parsed directly from the solver log by the monitor.\n")
    return foam_file("dictionary", "system", "functions", "\n".join(parts))


ALL_RUN = """#!/bin/bash
# Convenience runner generated by OpenFOAM GUI (OpenFOAM Foundation v14).
set -e
cd "${{0%/*}}"
export HWLOC_COMPONENTS=-gl
. /opt/openfoam14/etc/bashrc
runParallel=0
while getopts "p:" opt; do case $opt in p) runParallel=$OPTARG ;; esac; done
if [ "$runParallel" -gt 1 ]; then
    decomposePar -force
    mpirun -np "$runParallel" foamRun -parallel
    reconstructPar
else
    blockMesh
    foamRun
fi
"""

ALL_CLEAN = """#!/bin/bash
# Remove generated results; keeps dictionaries and the 0/ directory.
cd "${{0%/*}}"
find . -maxdepth 1 -regex './[0-9]+\\(\\.[0-9]+\\)?' -exec rm -rf {{}} +
rm -rf postProcessing
"""
