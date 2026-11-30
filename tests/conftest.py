"""Shared pytest fixtures. UI tests force Qt's offscreen platform."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLBACKEND", "Agg")
# Tests must never install packages on the host.
os.environ.setdefault("OPENFOAM_GUI_DISABLE_AUTO_PROVISION", "1")
