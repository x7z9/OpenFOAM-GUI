"""The app's ready/green state requires v14 and all core workflow tools."""

from __future__ import annotations

from types import SimpleNamespace

from openfoam_gui.core.openfoam import DetectionReport, TargetEnvironment
from openfoam_gui.ui.context import AppContext

CORE_TOOLS = ("blockMesh", "checkMesh", "foamRun", "decomposePar", "reconstructPar")


def _report(*, version: str = "14", missing: tuple[str, ...] = ()) -> DetectionReport:
    tools = {name: f"/opt/openfoam14/bin/{name}" for name in CORE_TOOLS}
    for name in missing:
        tools[name] = ""
    return DetectionReport(
        target=TargetEnvironment("linux"),
        bashrc_present=True,
        source_ok=True,
        version=version,
        tools=tools,
    )


def test_environment_ready_requires_version_and_every_essential_tool():
    assert AppContext.environment_ready(SimpleNamespace(detection=_report()))
    assert not AppContext.environment_ready(SimpleNamespace(detection=_report(missing=("foamRun",))))
    assert not AppContext.environment_ready(SimpleNamespace(detection=_report(version="13")))
    assert not AppContext.environment_ready(SimpleNamespace(detection=None))
