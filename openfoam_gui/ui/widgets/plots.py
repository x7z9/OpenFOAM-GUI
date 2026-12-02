"""Embedded matplotlib plots for live simulation monitoring (light theme)."""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtWidgets import QSizePolicy

from openfoam_gui.casegen.logparse import SolverLog

FIELD_COLORS = ["#0e7490", "#b45309", "#6d28d9", "#047857", "#b91c1c", "#1d4ed8", "#0f766e"]


def style_axes(ax, title: str) -> None:
    ax.set_title(title, fontsize=10, color="#0f172a", loc="left", fontweight="bold")
    ax.grid(True, which="both", color="#e3e8f0", linewidth=0.7)
    ax.tick_params(labelsize=8, colors="#475569")
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)


class LivePlotPanel(FigureCanvas):
    """Live convergence plots that EXPAND with the page card (no fixed pixel size).

    The figure is kept in sync with the widget's actual pixel size on every
    resize, so nothing ever gets clipped and the charts always render crisp at
    the current window size. A small minimum keeps dense layouts flexible.
    """

    def __init__(self, parent=None):
        self.figure = Figure(figsize=(8.0, 4.5), dpi=100)
        self.figure.patch.set_facecolor("#ffffff")
        super().__init__(self.figure)
        self.setParent(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        # Minimum stays small so a plot fits a 600px-tall window without
        # forcing the page wider/taller than the screen; it expands when room
        # is available.
        self.setMinimumSize(240, 160)
        self._build_empty()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        width, height = event.size().width(), event.size().height()
        if width > 50 and height > 50:
            self.figure.set_size_inches(width / 100.0, height / 100.0, forward=False)
            self.figure.tight_layout()
            self.draw()

    def _build_empty(self) -> None:
        self.figure.clear()
        axes = self.figure.subplots(2, 2)
        titles = [
            "Initial residuals (log)", "Max Courant number",
            "Force coefficients", "Cumulative continuity error",
        ]
        for ax, title in zip(axes.flat, titles, strict=True):
            style_axes(ax, title)
            ax.text(0.5, 0.5, "no data yet", ha="center", va="center",
                    color="#94a3b8", fontsize=11, transform=ax.transAxes)
        self.figure.tight_layout()
        self.draw()

    def update_from(self, log: SolverLog | None, coeffs: dict[str, list[float]] | None) -> None:
        self.figure.clear()
        axes = self.figure.subplots(2, 2)
        ax_res, ax_co, ax_fc, ax_cc = axes.flat

        # residuals
        style_axes(ax_res, "Initial residuals (log)")
        plotted = False
        if log is not None and log.steps:
            for i, field_name in enumerate(log.fields):
                xs, ys = log.residual_series(field_name)
                if xs:
                    ax_res.semilogy(xs, ys, label=field_name, linewidth=1.4,
                                    color=FIELD_COLORS[i % len(FIELD_COLORS)])
                    plotted = True
            if plotted:
                ax_res.legend(fontsize=7, loc="best", frameon=False, ncols=2)
                ax_res.set_ylabel("residual", fontsize=8, color="#475569")
                ax_res.set_xlabel("time / iteration", fontsize=8, color="#475569")
        if not plotted:
            ax_res.text(0.5, 0.5, "no residual data", ha="center", va="center",
                        color="#94a3b8", fontsize=10, transform=ax_res.transAxes)

        # courant
        style_axes(ax_co, "Max Courant number")
        if log is not None:
            xs, ys = log.courant_series()
            if xs:
                ax_co.plot(xs, ys, color="#b45309", linewidth=1.4)
                ax_co.axhline(1.0, color="#b91c1c", linestyle="--", linewidth=1.0, alpha=0.7)
                ax_co.set_ylabel("Co", fontsize=8, color="#475569")
                ax_co.set_xlabel("time / iteration", fontsize=8, color="#475569")
            else:
                ax_co.text(0.5, 0.5, "no Courant data in log", ha="center", va="center",
                           color="#94a3b8", fontsize=10, transform=ax_co.transAxes)

        # force coefficients
        style_axes(ax_fc, "Force coefficients")
        series = coeffs or {}
        times = series.get("Time") or series.get("time") or []
        drawn = False
        if times:
            for name, color in (("Cd", "#b91c1c"), ("Cl", "#1d4ed8"), ("Cm", "#047857")):
                values = series.get(name)
                if values:
                    ax_fc.plot(times[: len(values)], values, label=name, color=color, linewidth=1.4)
                    drawn = True
        if drawn:
            ax_fc.legend(fontsize=7, loc="best", frameon=False)
            ax_fc.set_xlabel("time / iteration", fontsize=8, color="#475569")
        else:
            # fall back to solver-log coefficients if function objects absent
            if log is not None:
                for name, color in (("Cd", "#b91c1c"), ("Cl", "#1d4ed8"), ("Cm", "#047857")):
                    xs, ys = log.force_coeff_series(name)
                    if xs:
                        ax_fc.plot(xs, ys, label=name, color=color, linewidth=1.4)
                        drawn = True
                if drawn:
                    ax_fc.legend(fontsize=7, loc="best", frameon=False)
                    ax_fc.set_xlabel("time / iteration", fontsize=8, color="#475569")
            if not drawn:
                ax_fc.text(0.5, 0.5, "no forceCoeffs data\n(enable forceCoeffs function object)",
                           ha="center", va="center", color="#94a3b8", fontsize=9,
                           transform=ax_fc.transAxes)

        # continuity
        style_axes(ax_cc, "Cumulative continuity error")
        if log is not None:
            xs, ys = log.continuity_series()
            if xs:
                ax_cc.semilogy(xs, np.abs(ys) + 1e-30, color="#6d28d9", linewidth=1.4)
                ax_cc.set_ylabel("|cumulative|", fontsize=8, color="#475569")
                ax_cc.set_xlabel("time / iteration", fontsize=8, color="#475569")
            else:
                ax_cc.text(0.5, 0.5, "no continuity data in log", ha="center", va="center",
                           color="#94a3b8", fontsize=10, transform=ax_cc.transAxes)

        self.figure.tight_layout()
        self.draw()

    def export_png(self, path: str) -> None:
        self.figure.savefig(path, dpi=160, facecolor="#ffffff", bbox_inches="tight")
