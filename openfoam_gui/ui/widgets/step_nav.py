"""Left sidebar navigation with per-step status badges."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QLabel, QPushButton, QVBoxLayout

from openfoam_gui.ui.icons import icon

STEPS: list[tuple[str, str, str]] = [
    ("environment", "1", "Environment"),
    ("case", "2", "Case Setup"),
    ("mesh", "3", "Geometry && Mesh"),
    ("models", "4", "Models && BCs"),
    ("validation", "5", "Validation"),
    ("run", "6", "Run"),
    ("monitor", "7", "Monitor"),
    ("post", "8", "Post-processing"),
]

# Non-workflow pages shown below the numbered steps (no completion badges).
EXTRA_TOOLS: list[tuple[str, str]] = [
    ("generator", "Case Generator"),
    ("tools", "Tool Check"),
    ("terminal", "Terminal"),
    ("reports", "Data && Reports"),
    ("predict", "Predict (ML)"),
    ("ai", "AI Lab"),
]

TOOLTIPS = {
    "generator": "OpenFOAM Research Masterclass — offline case generator; import the ZIP and run",
    "environment": "Detect, install and verify OpenFOAM Foundation v14",
    "case": "New case wizard or open existing",
    "mesh": "blockMesh, checkMesh, mesh quality",
    "models": "ν, turbulence model, numerics, boundary conditions",
    "validation": "Structural, numeric and mesh checks",
    "run": "Serial / parallel foamRun with live console",
    "monitor": "Live residuals, Courant, forces, continuity",
    "post": "Inventory, CSV/PNG export, ParaView",
    "tools": "Every tool the workflow can use — detect, install, verify",
    "reports": "CSV per run, dataset CSV for ML, self-contained HTML report, foamToVTK",
    "predict": "Train on your own runs — predict final residuals / runtime early",
    "ai": "CFD assistant — bring your own API key (OpenAI, Claude, Groq, …) or Ollama",
    "terminal": "Embedded shell — bash on a pty (Linux) / bash in WSL2 (Windows)",
}

class StepNav(QFrame):
    navigated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(238)
        self._buttons: dict[str, QPushButton] = {}
        self._dots: dict[str, QLabel] = {}
        self._states: dict[str, str] = {key: "pending" for key, _, _ in STEPS}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 18, 12, 12)
        layout.setSpacing(4)

        caption = QLabel("WORKFLOW")
        caption.setObjectName("navCaption")
        layout.addWidget(caption)
        layout.addSpacing(4)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, number, title in STEPS:
            self._add_step(layout, key, number, title)

        layout.addSpacing(8)
        caption2 = QLabel("TOOLS")
        caption2.setObjectName("navCaption")
        layout.addWidget(caption2)
        for key, title in EXTRA_TOOLS:
            self._add_tool(layout, key, title)

        layout.addStretch(1)
        layout.addSpacing(8)

        footer = QLabel("OpenFOAM Foundation\nv14 · MIT licensed")
        footer.setStyleSheet("font-size: 10px; color:#94a3b8; padding: 0 14px;")
        layout.addWidget(footer)

    def _add_tool(self, layout, key: str, title: str) -> None:
        button = QPushButton()
        button.setObjectName("navItem")
        button.setCheckable(True)
        button.setCursor(self.cursor())
        button.setToolTip(TOOLTIPS[key])
        button.setIcon(icon(key, "#334155", 18))
        button.setText(f"  {title}")
        button.clicked.connect(lambda _=False, k=key: self.navigated.emit(k))
        self.group.addButton(button)
        layout.addWidget(button)
        self._buttons[key] = button

    def _add_step(self, layout, key: str, number: str, title: str) -> None:
        button = QPushButton()
        button.setObjectName("navItem")
        button.setCheckable(True)
        button.setCursor(self.cursor())
        button.setToolTip(TOOLTIPS[key])
        button.setIcon(icon(key, "#334155", 18))
        button.setText(f"  {number}.  {title}")
        button.clicked.connect(lambda _=False, k=key: self.navigated.emit(k))
        self.group.addButton(button)
        layout.addWidget(button)
        self._buttons[key] = button

    def set_current(self, key: str) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)

    def set_state(self, key: str, state: str) -> None:
        """state: pending | done"""
        self._states[key] = state
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        steps_by_key = {s[0]: s for s in STEPS}
        for key, button in self._buttons.items():
            if key not in steps_by_key:
                continue  # tool buttons carry no completion badge
            state = self._states.get(key, "pending")
            mark = " ✓" if state == "done" else ""
            number = steps_by_key[key][1]
            title = steps_by_key[key][2]
            button.setText(f"  {number}.  {title}{mark}")
            button.setStyleSheet(
                "QPushButton#navItem { color:#0f172a; }" if state == "done"
                else "QPushButton#navItem { color:#334155; }"
            )
