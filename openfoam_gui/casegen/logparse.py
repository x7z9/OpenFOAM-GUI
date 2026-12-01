"""Incremental parser for OpenFOAM v14 solver logs (foamRun / foamMultiRun).

Parses the standard lines emitted by Foundation solvers:

    Time = 12
    smoothSolver:  Solving for Ux, Initial residual = 0.001, Final residual = 1e-07, No Iterations 4
    GAMG:  Solving for p, Initial residual = 0.1, Final residual = 1e-06, No Iterations 12
    Courant Number mean: 0.05 max: 0.4
    time step continuity errors : sum local = 1e-06, global = 1e-09, cumulative = 3.2e-07

All regexes tolerate extra whitespace, solver-prefixes (GAMG, smoothSolver,
PCG, PBiCG…) and scientific notation. Unknown lines are ignored — parsing is
best effort and never throws.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_TIME_RE = re.compile(r"^\s*Time\s*=\s*([0-9.eE+-]+)")
_RESIDUAL_RE = re.compile(
    r"Solving for (?P<field>[A-Za-z_][\w]*)\s*,\s*"
    r"Initial residual\s*=\s*(?P<initial>[0-9.eE+-]+)\s*,\s*"
    r"Final residual\s*=\s*(?P<final>[0-9.eE+-]+)\s*,\s*"
    r"No Iterations\s+(?P<iters>\d+)"
)
_COURANT_RE = re.compile(
    r"Courant Number mean:\s*(?P<mean>[0-9.eE+-]+)\s+max:\s*(?P<max>[0-9.eE+-]+)"
)
_CONTINUITY_RE = re.compile(
    r"continuity errors\s*:\s*sum local\s*=\s*(?P<local>[0-9.eE+-]+)\s*,\s*"
    r"global\s*=\s*(?P<global>[0-9.eE+-]+)\s*,\s*"
    r"cumulative\s*=\s*(?P<cumulative>[0-9.eE+-]+)"
)
_EXEC_TIME_RE = re.compile(r"ExecutionTime\s*=\s*(?P<exec>[0-9.eE+-]+)\s*s")
_CLOCK_TIME_RE = re.compile(r"ClockTime\s*=\s*(?P<clock>[0-9.eE+-]+)\s*s")
_FORCE_COEFF_RE = re.compile(r"\b(Cm|Cd|Cl|Cl\(f\)|Cl\(r\))\b\s*[:=]\s*([-0-9.eE+]+)")


@dataclass
class ResidualReading:
    field: str
    initial: float
    final: float
    iterations: int


@dataclass
class TimeStep:
    index: int
    time: float
    residuals: dict[str, ResidualReading] = field(default_factory=dict)
    courant_mean: float | None = None
    courant_max: float | None = None
    continuity_local: float | None = None
    continuity_global: float | None = None
    continuity_cumulative: float | None = None
    force_coeffs: dict[str, float] = field(default_factory=dict)


@dataclass
class SolverLog:
    steps: list[TimeStep] = field(default_factory=list)
    ended_ok: bool = False
    execution_time_s: float | None = None
    clock_time_s: float | None = None
    seen_lines: int = 0

    # ------------------------------------------------------------- access
    @property
    def fields(self) -> list[str]:
        ordered: list[str] = []
        for step in self.steps:
            for name in step.residuals:
                if name not in ordered:
                    ordered.append(name)
        return ordered

    @property
    def final_residuals(self) -> dict[str, float]:
        if not self.steps:
            return {}
        last = self.steps[-1]
        return {name: r.final for name, r in last.residuals.items()}

    @property
    def initial_residuals(self) -> dict[str, float]:
        if not self.steps:
            return {}
        first = self.steps[0]
        return {name: r.initial for name, r in first.residuals.items()}

    @property
    def max_courant(self) -> float | None:
        values = [s.courant_max for s in self.steps if s.courant_max is not None]
        return max(values) if values else None

    def residual_series(self, field_name: str) -> tuple[list[float], list[float]]:
        xs: list[float] = []
        ys: list[float] = []
        for step in self.steps:
            reading = step.residuals.get(field_name)
            if reading is not None:
                xs.append(step.time)
                ys.append(max(reading.initial, math.ulp(1.0)))
        return xs, ys

    def courant_series(self) -> tuple[list[float], list[float]]:
        xs = [s.time for s in self.steps if s.courant_max is not None]
        ys = [s.courant_max for s in self.steps if s.courant_max is not None]
        return xs, ys  # type: ignore[return-value]

    def continuity_series(self) -> tuple[list[float], list[float]]:
        xs = [s.time for s in self.steps if s.continuity_cumulative is not None]
        ys = [s.continuity_cumulative for s in self.steps if s.continuity_cumulative is not None]
        return xs, ys  # type: ignore[return-value]

    def force_coeff_series(self, coeff: str) -> tuple[list[float], list[float]]:
        xs = [s.time for s in self.steps if coeff in s.force_coeffs]
        ys = [s.force_coeffs[coeff] for s in self.steps if coeff in s.force_coeffs]
        return xs, ys


class LogParser:
    """Stateful, incremental parser — feed lines as they arrive."""

    def __init__(self) -> None:
        self.log = SolverLog()
        self._current: TimeStep | None = None

    def feed(self, line: str) -> None:
        log = self.log
        log.seen_lines += 1

        match = _TIME_RE.match(line)
        if match:
            step = TimeStep(index=len(log.steps), time=float(match.group(1)))
            log.steps.append(step)
            self._current = step
            return

        if self._current is not None:
            match = _RESIDUAL_RE.search(line)
            if match:
                self._current.residuals[match.group("field")] = ResidualReading(
                    field=match.group("field"),
                    initial=float(match.group("initial")),
                    final=float(match.group("final")),
                    iterations=int(match.group("iters")),
                )
                return
            match = _COURANT_RE.search(line)
            if match:
                self._current.courant_mean = float(match.group("mean"))
                self._current.courant_max = float(match.group("max"))
                return
            match = _CONTINUITY_RE.search(line)
            if match:
                self._current.continuity_local = float(match.group("local"))
                self._current.continuity_global = float(match.group("global"))
                self._current.continuity_cumulative = float(match.group("cumulative"))
                return
            match = _FORCE_COEFF_RE.search(line)
            if match:
                self._current.force_coeffs[match.group(1)] = float(match.group(2))
                return

        match = _EXEC_TIME_RE.search(line)
        if match:
            log.execution_time_s = float(match.group("exec"))
            return
        match = _CLOCK_TIME_RE.search(line)
        if match:
            log.clock_time_s = float(match.group("clock"))
            return

        stripped = line.strip()
        if stripped == "End" or stripped.startswith("Finalising parallel run"):
            log.ended_ok = True

    def result(self) -> SolverLog:
        return self.log


def parse_log_text(text: str) -> SolverLog:
    parser = LogParser()
    for line in text.splitlines():
        parser.feed(line)
    return parser.result()
