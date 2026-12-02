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


# ------------------------------------------------------------------ badge text
def test_badge_never_claims_a_verdict_before_the_first_probe():
    """The header must say 'checking', not 'not verified', before detection runs.

    The old label read 'v14 not verified' from the very first frame, which users
    (reasonably) read as 'OpenFOAM is broken' even while a working runtime existed
    or the automatic install had not finished yet.
    """
    from openfoam_gui.ui.badge import BADGE_TEXT, badge_state

    assert badge_state(ready=False, detection=None) == "checking"
    assert "checking" in BADGE_TEXT["checking"]
    assert "not verified" not in BADGE_TEXT["checking"].lower()


def test_badge_reports_ready_only_for_full_runtime_and_missing_with_reason_elsewhere():
    from openfoam_gui.ui.badge import badge_state

    assert badge_state(ready=True, detection=object()) == "ready"
    assert badge_state(ready=False, detection=_report()) == "missing"
    assert badge_state(ready=False, detection=_report(missing=("foamRun",))) == "missing"
