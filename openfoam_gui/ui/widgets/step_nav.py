"""Left sidebar navigation with per-step status badges."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QLabel, QPushButton, QVBoxLayout

from openfoam_gui.ui.icons import icon

# NOTE on "&&": Qt buttons treat a single "&" as a mnemonic marker and do not
# render it. To show a literal ampersand the text must contain "&&". These
# titles are correct as written — do not "clean up" the doubled ampersands.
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
    ("notifications", "Notifications"),
]

# Pages that only make sense on some hosts. "windows" is injected on Windows
# only, because diagnosing WSL2 on Linux would be noise.
HOST_PAGES: dict[str, tuple[str, str]] = {
    "windows": ("Windows setup", "Diagnose and fix WSL2 so OpenFOAM can run"),
}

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
    "notifications": "Notification history — install, run and repair outcomes",
    "windows": "WSL2 diagnosis and repair — the route to OpenFOAM on Windows 10/11",
    "terminal": "Embedded shell — bash on a pty (Linux) / bash in WSL2 (Windows)",
}

class StepNav(QFrame):
    navigated = Signal(str)

    WIDE_WIDTH = 238
    COMPACT_WIDTH = 86

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(self.WIDE_WIDTH)
        self._compact = False
        self._buttons: dict[str, QPushButton] = {}
        self._dots: dict[str, QLabel] = {}
        self._states: dict[str, str] = {key: "pending" for key, _, _ in STEPS}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 18, 12, 12)
        layout.setSpacing(4)

        caption = QLabel("WORKFLOW")
        caption.setObjectName("navCaption")
        self._captions = [caption]
        layout.addWidget(caption)
        layout.addSpacing(4)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, number, title in STEPS:
            self._add_step(layout, key, number, title)

        layout.addSpacing(8)
        caption2 = QLabel("TOOLS")
        caption2.setObjectName("navCaption")
        self._captions.append(caption2)
        layout.addWidget(caption2)
        for key, title in EXTRA_TOOLS:
            self._add_tool(layout, key, title)

        # Host-specific section (Windows only). Created empty so toggling a
        # host never needs the sidebar rebuilt.
        self._host_caption = QLabel("THIS PC")
        self._host_caption.setObjectName("navCaption")
        self._captions.append(self._host_caption)
        self._host_caption.hide()
        layout.addWidget(self._host_caption)
        self._host_layout = QVBoxLayout()
        self._host_layout.setSpacing(4)
        layout.addLayout(self._host_layout)

        layout.addStretch(1)
        layout.addSpacing(8)

        self.footer = QLabel("OpenFOAM Foundation\nv14 · MIT licensed")
        self.footer.setWordWrap(True)
        self.footer.setStyleSheet("font-size: 10px; color:#94a3b8; padding: 0 14px;")
        layout.addWidget(self.footer)

    @staticmethod
    def _size_nav_button(button: QPushButton) -> None:
        """Give a nav row enough height for its QSS padding.

        QSS padding does not feed into sizeHint(), so a 13px font with 11px
        vertical padding was allocated Qt's 24px default and the text was
        clipped top and bottom. Derive the height from the font metrics
        instead of hard-coding pixels, so it also holds at large DPI.
        """
        metrics = button.fontMetrics()
        button.setMinimumHeight(metrics.height() + 24)  # 2 x 11px padding + border

    def _add_tool(self, layout, key: str, title: str) -> None:
        button = QPushButton()
        button.setObjectName("navItem")
        button.setCheckable(True)
        button.setCursor(self.cursor())
        button.setToolTip(TOOLTIPS[key])
        button.setIcon(icon(key, "#334155", 18))
        button.setText(f"  {title}")
        button.setProperty("fullText", f"  {title}")
        self._size_nav_button(button)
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
        button.setProperty("fullText", f"  {number}.  {title}")
        self._size_nav_button(button)
        button.clicked.connect(lambda _=False, k=key: self.navigated.emit(k))
        self.group.addButton(button)
        layout.addWidget(button)
        self._buttons[key] = button

    def set_host_caption_visible(self, visible: bool) -> None:
        """Show the caption only when a host page exists and layout is wide."""
        self._host_caption.setVisible(
            bool(visible) and not self._compact and bool(self._host_layout.count())
        )

    def add_host_page(self, key: str, title: str) -> None:
        """Expose a page that only exists on this host (e.g. Windows setup)."""
        if key in self._buttons:
            return
        self._add_tool(self._host_layout, key, title)
        self._host_caption.setVisible(not self._compact)

    def remove_host_page(self, key: str) -> None:
        button = self._buttons.pop(key, None)
        if button is not None:
            self.group.removeButton(button)
            button.setParent(None)
            button.deleteLater()

    def set_current(self, key: str) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)

    def set_state(self, key: str, state: str) -> None:
        """state: pending | done"""
        self._states[key] = state
        self._refresh_icons()

    def set_compact(self, compact: bool) -> None:
        """Narrow layout: icons only, every entry still reachable and tooltipped.

        Collapsing the sidebar (instead of letting it eat the content width) is
        what keeps pages readable on 1024-1366px screens; the old fixed
        238px rail plus a wide page was a large part of the clipping.
        """
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(self.COMPACT_WIDTH if compact else self.WIDE_WIDTH)
        if self.footer is not None:
            self.footer.setVisible(not compact)
        for caption in getattr(self, "_captions", []):
            if caption is getattr(self, "_host_caption", None):
                self.set_host_caption_visible(not compact)
            else:
                caption.setVisible(not compact)
        if compact:
            for button in self._buttons.values():
                button.setText("")
                button.setToolTip(button.toolTip() or button.property("fullText"))
        else:
            self._refresh_icons()
            for key, button in self._buttons.items():
                if key not in {s[0] for s in STEPS}:
                    button.setText(button.property("fullText") or "")

    @property
    def is_compact(self) -> bool:
        return self._compact

    def _refresh_icons(self) -> None:
        steps_by_key = {s[0]: s for s in STEPS}
        for key, button in self._buttons.items():
            if key not in steps_by_key:
                continue  # tool buttons carry no completion badge
            state = self._states.get(key, "pending")
            mark = " ✓" if state == "done" else ""
            number = steps_by_key[key][1]
            title = steps_by_key[key][2]
            full = f"  {number}.  {title}{mark}"
            button.setProperty("fullText", full)
            if not self._compact:
                button.setText(full)
            button.setStyleSheet(
                "QPushButton#navItem { color:#0f172a; }" if state == "done"
                else "QPushButton#navItem { color:#334155; }"
            )
