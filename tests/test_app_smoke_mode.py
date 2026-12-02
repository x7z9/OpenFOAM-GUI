"""The explicit UI smoke must not start first-run background workers."""

from __future__ import annotations

import os


def test_smoke_mode_disables_auto_provision(monkeypatch):
    from openfoam_gui.app import _disable_auto_provision_for_smoke

    monkeypatch.setenv("OPENFOAM_GUI_DISABLE_AUTO_PROVISION", "0")
    _disable_auto_provision_for_smoke()

    assert os.environ["OPENFOAM_GUI_DISABLE_AUTO_PROVISION"] == "1"
