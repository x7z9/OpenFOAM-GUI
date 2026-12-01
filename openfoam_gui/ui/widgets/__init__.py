"""Reusable UI widgets."""

from openfoam_gui.ui.widgets.cards import Banner, Card, ElidedLabel, PageHeader, StatTile
from openfoam_gui.ui.widgets.console import ConsoleWidget
from openfoam_gui.ui.widgets.plots import LivePlotPanel
from openfoam_gui.ui.widgets.step_nav import StepNav

__all__ = [
    "Banner",
    "Card",
    "ConsoleWidget",
    "ElidedLabel",
    "LivePlotPanel",
    "PageHeader",
    "StatTile",
    "StepNav",
]
