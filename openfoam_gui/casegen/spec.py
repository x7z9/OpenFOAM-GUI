"""Case configuration model for generated OpenFOAM Foundation v14 cases.

The spec is deliberately JSON-serialisable (dataclasses with plain types) so
cases can be saved, reloaded and re-generated. Dictionaries are written by
:mod:`openfoam_gui.casegen.generator` and match the official v14 tutorial
formats exactly.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


# --------------------------------------------------------------- fluids (SI)
@dataclass(frozen=True)
class FluidPreset:
    key: str
    name: str
    nu: float  # kinematic viscosity [m^2/s]
    density: float | None  # informational; incompressible solver uses kinematic p
    note: str


FLUID_PRESETS: tuple[FluidPreset, ...] = (
    FluidPreset("air_20c", "Air @ 20 °C, 1 atm", 1.5e-05, 1.204, "ν ≈ 1.5e-05 m²/s"),
    FluidPreset("air_0c", "Air @ 0 °C, 1 atm", 1.33e-05, 1.293, "ν ≈ 1.33e-05 m²/s"),
    FluidPreset("water_20c", "Water @ 20 °C", 1.0e-06, 998.2, "ν ≈ 1.0e-06 m²/s"),
    FluidPreset("water_60c", "Water @ 60 °C", 0.475e-06, 983.2, "ν ≈ 0.475e-06 m²/s"),
    FluidPreset("engine_oil", "SAE 30 oil @ 40 °C", 3.0e-04, 876.0, "ν ≈ 3.0e-04 m²/s — verify before use"),
    FluidPreset("custom", "Custom (enter ν)…", 1.5e-05, None, "User-supplied kinematic viscosity"),
)


# ---------------------------------------------------- v14 RAS model catalogue
# From the OpenFOAM 14 incompressible/pitzDailySteady tutorial annotation:
# "Tested with kEpsilon, realizableKE, kOmega, kOmega2006, kOmegaSST, v2f,
#  ShihQuadraticKE, LienCubicKE."
@dataclass(frozen=True)
class TurbulenceModel:
    key: str
    label: str
    fields: tuple[str, ...]  # extra transport fields required in 0/


RAS_MODELS: tuple[TurbulenceModel, ...] = (
    TurbulenceModel("kEpsilon", "k–ε (standard)", ("k", "epsilon")),
    TurbulenceModel("realizableKE", "k–ε (realizable)", ("k", "epsilon")),
    TurbulenceModel("ShihQuadraticKE", "k–ε (Shih quadratic)", ("k", "epsilon")),
    TurbulenceModel("LienCubicKE", "k–ε (Lien cubic)", ("k", "epsilon")),
    TurbulenceModel("kOmega", "k–ω (standard)", ("k", "omega")),
    TurbulenceModel("kOmega2006", "k–ω (Wilcox 2006)", ("k", "omega")),
    TurbulenceModel("kOmegaSST", "k–ω SST (Menter)", ("k", "omega")),
    TurbulenceModel("v2f", "k–ε–v²–f", ("k", "epsilon", "v2", "f")),
    TurbulenceModel("SpalartAllmaras", "Spalart–Allmaras", ("nuTilda",)),
)

RAS_BY_KEY = {m.key: m for m in RAS_MODELS}


# ------------------------------------------------------------ boundary types
BC_TYPES = [
    "fixedValue",
    "noSlip",
    "zeroGradient",
    "inletOutlet",
    "pressureInletOutletVelocity",
    "slip",
    "symmetryPlane",
    "empty",
    "calculated",
    "fixedFluxPressure",
    "nutkWallFunction",
    "kqRWallFunction",
    "omegaWallFunction",
    "epsilonWallFunction",
    "v2WallFunction",
    "nutSpalartAllmarasWallFunction",
    "freestream",
    "outletInlet",
]


@dataclass
class PatchSpec:
    """One boundary patch of the case."""

    name: str
    patch_type: str  # wall | inlet | outlet | empty | symmetry | patch
    # field name -> (type, value) where value is the raw OpenFOAM token(s),
    # e.g. "uniform (1 0 0)". None means "no value entry".
    bcs: dict[str, tuple[str, str | None]] = field(default_factory=dict)

    def bc(self, field_name: str) -> tuple[str, str | None] | None:
        return self.bcs.get(field_name)


@dataclass
class MeshSpec:
    archetype: str = "cavity"  # cavity | duct
    lx: float = 0.1
    ly: float = 0.1
    lz: float = 0.01
    nx: int = 40
    ny: int = 40
    nz: int = 1
    lid_velocity: float = 1.0  # cavity: moving wall velocity [m/s]
    inlet_velocity: float = 10.0  # duct: inlet velocity [m/s]
    # expansion ratio in x/y (blockMesh simpleGrading), 1 = uniform
    grading_x: float = 1.0
    grading_y: float = 1.0

    @property
    def cell_count(self) -> int:
        return self.nx * self.ny * self.nz

    @property
    def planar_2d(self) -> bool:
        return self.nz == 1


@dataclass
class RunSpec:
    steady: bool = True
    end_time: float = 2000.0  # steady: iterations; transient: seconds
    delta_t: float = 1.0  # steady: 1 (pseudo-iteration); transient: seconds
    write_interval: int = 200
    start_time: float = 0.0
    n_subdomains: int = 1


@dataclass
class ForcesSpec:
    enabled: bool = False
    patch: str = "movingWall"  # patch to integrate on (cavity: movingWall; duct: a body wall)
    rho_inf: float = 1.204  # [kg/m^3] used only by the function objects
    a_ref: float = 1.0  # reference area [m^2]
    l_ref: float = 0.1  # reference length [m]
    mag_u_inf: float = 1.0  # free-stream speed for forceCoeffs [m/s]
    drag_dir: str = "(1 0 0)"
    lift_dir: str = "(0 1 0)"
    pitch_axis: str = "(0 0 1)"
    cof_r: str = "(0 0 0)"


@dataclass
class ProbesSpec:
    enabled: bool = False
    locations: list[tuple[float, float, float]] = field(default_factory=lambda: [(0.05, 0.05, 0.005)])


@dataclass
class CaseConfig:
    """Everything needed to generate a complete, runnable v14 case."""

    name: str
    mesh: MeshSpec = field(default_factory=MeshSpec)
    fluid_key: str = "air_20c"
    custom_nu: float = 1.5e-05
    simulation_type: str = "RAS"  # laminar | RAS
    ras_model: str = "kOmegaSST"
    run: RunSpec = field(default_factory=RunSpec)
    forces: ForcesSpec = field(default_factory=ForcesSpec)
    probes: ProbesSpec = field(default_factory=ProbesSpec)
    notes: str = ""

    # patch model is derived from archetype by the generator; the UI can
    # override through `patch_overrides` (field -> (type, value) per patch name)
    patch_overrides: dict[str, dict[str, tuple[str, str | None]]] = field(default_factory=dict)

    def fluid(self) -> FluidPreset:
        for preset in FLUID_PRESETS:
            if preset.key == self.fluid_key:
                return preset
        return FLUID_PRESETS[-1]

    def nu(self) -> float:
        preset = self.fluid()
        return preset.nu if preset.key != "custom" else float(self.custom_nu)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> CaseConfig:
        def sub(cls, key, default):
            raw = data.get(key)
            return cls(**raw) if isinstance(raw, dict) else default

        cfg = CaseConfig(name=str(data.get("name", "unnamed")))
        cfg.mesh = sub(MeshSpec, "mesh", MeshSpec())
        cfg.fluid_key = data.get("fluid_key", "air_20c")
        cfg.custom_nu = float(data.get("custom_nu", 1.5e-05))
        cfg.simulation_type = data.get("simulation_type", "RAS")
        cfg.ras_model = data.get("ras_model", "kOmegaSST")
        cfg.run = sub(RunSpec, "run", RunSpec())
        cfg.forces = sub(ForcesSpec, "forces", ForcesSpec())
        probes = data.get("probes")
        if isinstance(probes, dict):
            locs = probes.get("locations", [[0.05, 0.05, 0.005]])
            cfg.probes = ProbesSpec(
                enabled=bool(probes.get("enabled", False)),
                locations=[tuple(map(float, p)) for p in locs],
            )
        cfg.notes = str(data.get("notes", ""))
        overrides = data.get("patch_overrides")
        if isinstance(overrides, dict):
            cfg.patch_overrides = {
                p: {f: tuple(v) for f, v in fields.items()}  # type: ignore[misc]
                for p, fields in overrides.items()
                if isinstance(fields, dict)
            }
        return cfg
