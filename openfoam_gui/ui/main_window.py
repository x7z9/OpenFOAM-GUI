"""Main application window: top bar, sidebar workflow navigation, page stack."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui import __version__
from openfoam_gui.core.branding import app_icon, brand_name, logo_pixmap
from openfoam_gui.ui.badge import (
    BADGE_CHECKING_TEXT,
    BADGE_STYLES,
    BADGE_TEXT,
    badge_state,
)
from openfoam_gui.ui.context import AppContext
from openfoam_gui.ui.layout import (
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    PageScrollArea,
    fit_window_size,
)
from openfoam_gui.ui.pages.ai import AILabPage
from openfoam_gui.ui.pages.case_setup import CaseSetupPage
from openfoam_gui.ui.pages.environment import EnvironmentPage
from openfoam_gui.ui.pages.generator import GeneratorPage
from openfoam_gui.ui.pages.mesh import MeshPage
from openfoam_gui.ui.pages.models import ModelsPage
from openfoam_gui.ui.pages.monitor import MonitorPage
from openfoam_gui.ui.pages.notifications import NotificationsPage
from openfoam_gui.ui.pages.post import PostPage
from openfoam_gui.ui.pages.predict import PredictPage
from openfoam_gui.ui.pages.reports import ReportsPage
from openfoam_gui.ui.pages.run import RunPage
from openfoam_gui.ui.pages.settings import SettingsPage
from openfoam_gui.ui.pages.terminal import TerminalPage
from openfoam_gui.ui.pages.tools import ToolCheckPage
from openfoam_gui.ui.pages.validation import ValidationPage
from openfoam_gui.ui.pages.windows_setup import WindowsSetupPage
from openfoam_gui.ui.theme import stylesheet
from openfoam_gui.ui.widgets.notifications import (
    NotificationBell,
    NotificationCenterPanel,
)
from openfoam_gui.ui.widgets.step_nav import EXTRA_TOOLS, HOST_PAGES, STEPS, StepNav

PAGE_ORDER = (
    [key for key, _, _ in STEPS]
    + [key for key, _ in EXTRA_TOOLS]
    + ["settings"]
)
# Host-specific pages are appended at construction when the host qualifies.

PAGE_TITLES = {
    "environment": "Environment & Runtime",
    "case": "Case Setup",
    "mesh": "Geometry & Mesh",
    "models": "Models & Boundary Conditions",
    "validation": "Validation",
    "run": "Run",
    "monitor": "Monitor",
    "post": "Post-processing & Export",
    "tools": "Tool Check & Install",
    "terminal": "Terminal",
    "reports": "Data & Reports",
    "predict": "Predict (Machine Learning)",
    "generator": "Case Generator",
    "ai": "AI Lab — CFD chat",
    "settings": "Settings",
    "notifications": "Notifications",
    "windows": "Windows setup & WSL2",
}


def _available_geometry():
    screen = QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else None


class MainWindow(QMainWindow):
    def _fit_to_screen(self) -> None:
        """Open sized to the screen — always smaller than the display.

        The previous implementation floored the window at 1024x800, so on a
        1280x720 or 1366x768 screen the window was *taller than the display*
        and everything below the fold (status bar, action buttons) was
        unreachable. The minimum is now a support floor that fits common
        laptops, and the size is clamped to the real available geometry.
        """
        available = _available_geometry()
        size = fit_window_size(available.size() if available is not None else None)
        self.resize(size)
        self.setMinimumSize(
            min(MIN_WINDOW_WIDTH, size.width()),
            min(MIN_WINDOW_HEIGHT, size.height()),
        )

    def __init__(self):
        super().__init__()
        self.ctx = AppContext()
        self.setWindowTitle(brand_name(__version__))
        self.setWindowIcon(app_icon())
        self._fit_to_screen()
        self.setStyleSheet(stylesheet())

        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_topbar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.nav = StepNav()
        self.nav.navigated.connect(self.navigate_to)
        body.addWidget(self.nav)

        self.stack = QStackedWidget()
        self.page_hosts: dict[str, PageScrollArea] = {}
        self.pages = {
            "environment": EnvironmentPage(self.ctx),
            "case": CaseSetupPage(self.ctx),
            "mesh": MeshPage(self.ctx),
            "models": ModelsPage(self.ctx),
            "validation": ValidationPage(self.ctx),
            "run": RunPage(self.ctx),
            "monitor": MonitorPage(self.ctx),
            "post": PostPage(self.ctx),
            "tools": ToolCheckPage(self.ctx),
            "terminal": TerminalPage(self.ctx),
            "reports": ReportsPage(self.ctx),
            "predict": PredictPage(self.ctx),
            "generator": GeneratorPage(self.ctx),
            "ai": AILabPage(self.ctx),
            "notifications": NotificationsPage(self.ctx),
            "settings": SettingsPage(self.ctx),
        }
        # The WSL2 doctor only makes sense on Windows; on Linux this app runs
        # OpenFOAM natively, so the entry is simply not created there.
        if self.ctx.host.is_windows:
            self.pages["windows"] = WindowsSetupPage(self.ctx)
        self.page_order = list(PAGE_ORDER)
        if "windows" in self.pages:
            self.page_order.insert(self.page_order.index("notifications") + 1, "windows")
            self.nav.add_host_page("windows", HOST_PAGES["windows"][0])
            self.nav.set_host_caption_visible(True)
        for key in self.page_order:
            host = PageScrollArea(self.pages[key], self.stack)
            host.viewport().installEventFilter(host)
            self.page_hosts[key] = host
            self.stack.addWidget(host)
        body.addWidget(self.stack, 1)

        body_wrap = QWidget()
        body_wrap.setLayout(body)
        outer.addWidget(body_wrap, 1)

        self._build_menus()
        self._build_statusbar()

        # wiring
        self.ctx.signals.navigate_to.connect(self.navigate_to)
        self.ctx.signals.status_message.connect(self._set_status)
        self.ctx.signals.environment_changed.connect(self._refresh_env_badge)
        self.ctx.signals.case_changed.connect(self._refresh_case_chip)
        self.ctx.signals.job_finished.connect(lambda *_: self._refresh_step_states())
        self.ctx.signals.environment_changed.connect(lambda *_: self._refresh_step_states())
        self.ctx.signals.case_changed.connect(lambda *_: self._refresh_step_states())
        self.ctx.signals.mesh_quality_changed.connect(lambda *_: self._refresh_step_states())
        self.ctx.signals.validation_done.connect(lambda *_: self._refresh_step_states())

        self._badge_timer = QTimer(self)
        self._badge_timer.setInterval(500)
        self._badge_timer.timeout.connect(self._update_running_indicator)
        self._badge_timer.start()

        self._current_key = "environment"
        self._apply_responsive_layout()
        self.nav.set_current("environment")
        self.stack.setCurrentWidget(self.page_hosts["environment"])
        self._refresh_step_states()
        self._set_status("Ready — start with Environment & Runtime (Ctrl+1).")
        # First-run experience: verify the runtime and, when OpenFOAM Foundation
        # v14 is missing, install it automatically (user opt-out in Settings;
        # OPENFOAM_GUI_DISABLE_AUTO_PROVISION=1 force-disables for tests/CI).
        QTimer.singleShot(600, self._auto_setup_openfoam)

    def _auto_setup_openfoam(self) -> None:
        from openfoam_gui.core import provision

        if provision.auto_provision_disabled():
            return
        page = self.pages.get("environment")
        if page is None:
            return
        try:
            page.auto_setup_if_needed()
        except Exception as exc:  # auto-setup must never crash startup
            self._set_status(f"OpenFOAM auto-setup could not start: {exc}")

    # ------------------------------------------------------- responsiveness
    # Below this client width the 238px rail plus a dense page leaves too little
    # room for content, so the rail collapses to icons (tooltips keep it usable).
    COMPACT_SIDEBAR_BELOW = 1100

    def _apply_responsive_layout(self) -> None:
        """Adapt chrome to the current width: icon rail + compact header chips."""
        width = self.width()
        compact = width < self.COMPACT_SIDEBAR_BELOW
        if getattr(self, "nav", None) is not None:
            self.nav.set_compact(compact)
        # The runtime badge must always stay readable (it reports whether
        # OpenFOAM works); secondary chips shrink or drop their text instead.
        if getattr(self, "case_chip", None) is not None:
            self.case_chip.setVisible(not compact)
        if getattr(self, "subtitle", None) is not None:
            self.subtitle.setVisible(not compact)
        if getattr(self, "app_icon", None) is not None:
            self.app_icon.setVisible(not compact)

    def resizeEvent(self, event):  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._apply_responsive_layout()

    # ------------------------------------------------------------- top bar
    def _build_topbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(58)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(logo_pixmap(30))
        logo.setFixedSize(30, 30)
        self.app_icon = logo
        layout.addWidget(logo)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 6, 0, 6)
        title_col.setSpacing(0)
        self.title_label = QLabel("OpenFOAM GUI")
        self.title_label.setObjectName("appTitle")
        subtitle = QLabel("FOUNDATION v14 · CFD WORKFLOW")
        subtitle.setObjectName("appSubtitle")
        self.subtitle = subtitle
        title_col.addWidget(self.title_label)
        title_col.addWidget(subtitle)
        layout.addLayout(title_col)
        layout.addStretch(1)

        self.case_chip = QLabel("no case open")
        self.case_chip.setObjectName("chipInfo")
        self.case_chip.setStyleSheet(
            "background:#f1f5f9; border:1px solid #e3e8f0; border-radius:12px;"
            "padding: 4px 12px; font-size: 12px; color:#334155;"
        )
        layout.addWidget(self.case_chip)

        self.env_badge = QLabel(BADGE_CHECKING_TEXT)
        self.env_badge.setObjectName("chipInfo")
        self.env_badge.setToolTip(
            "Runtime status. 'checking' means the app has not finished probing yet — "
            "it is not a verdict. The app installs Foundation v14 automatically on first "
            "launch; 'ready' appears only after a real version and tool probe passes."
        )
        self.env_badge.setStyleSheet(BADGE_STYLES["checking"])
        layout.addWidget(self.env_badge)

        # Notification bell: always present, colours itself by the worst unread
        # level so a failed run is visible from any page.
        self.bell = NotificationBell(self.ctx.notifications)
        self.bell.clicked_center.connect(self._toggle_notifications)
        layout.addWidget(self.bell)
        self._notification_popup = None
        return bar

    # ------------------------------------------------------- notifications UI
    def _toggle_notifications(self) -> None:
        """Show the notification history in a popup anchored under the bell."""
        if self._notification_popup is not None and self._notification_popup.isVisible():
            self._notification_popup.close()
            return
        popup = QFrame(self, Qt.WindowType.Popup)
        popup.setObjectName("notifyPopup")
        popup.setStyleSheet(
            "QFrame#notifyPopup { background:#ffffff; border:1px solid #e3e8f0;"
            " border-radius:12px; }"
        )
        popup.setMinimumWidth(460)
        popup.setMaximumWidth(560)
        layout = QVBoxLayout(popup)
        layout.setContentsMargins(0, 0, 0, 0)
        panel = NotificationCenterPanel(self.ctx.notifications)
        layout.addWidget(panel, 1)
        view = QPushButton("Open the full history →")
        view.setObjectName("link")
        view.clicked.connect(
            lambda: (popup.close(), self.navigate_to("notifications"))
        )
        layout.addWidget(view)
        popup.adjustSize()
        anchor = self.bell.mapToGlobal(self.bell.rect().bottomLeft())
        popup.move(anchor.x() - max(0, popup.width() - self.bell.width()), anchor.y() + 6)
        popup.setMaximumHeight(min(560, self.height() - 90))
        popup.show()
        self._notification_popup = popup

    # ------------------------------------------------------------ menus
    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        open_action = QAction("Open case…", self)
        open_action.setShortcut(QKeySequence("Ctrl+O"))
        open_action.triggered.connect(lambda: self.navigate_to("case"))
        file_menu.addAction(open_action)
        file_menu.addSeparator()
        exit_action = QAction("Exit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        nav_menu = self.menuBar().addMenu("&Workflow")
        for i, key in enumerate(getattr(self, "page_order", PAGE_ORDER)):
            action = QAction(PAGE_TITLES[key], self)
            if i < 9:  # Ctrl+1 … Ctrl+9 (no Ctrl+10 keys exist)
                action.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            action.triggered.connect(lambda _=False, k=key: self.navigate_to(k))
            nav_menu.addAction(action)

        help_menu = self.menuBar().addMenu("&Help")
        about = QAction("About OpenFOAM GUI", self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)
        docs = QAction("OpenFOAM v14 — official site", self)
        docs.triggered.connect(lambda: self._open_url("https://openfoam.org/version/14/"))
        help_menu.addAction(docs)
        download = QAction("OpenFOAM 14 — Ubuntu packages", self)
        download.triggered.connect(lambda: self._open_url("https://openfoam.org/download/14-ubuntu/"))
        help_menu.addAction(download)
        windows = QAction("OpenFOAM 14 — Windows (WSL2)", self)
        windows.triggered.connect(lambda: self._open_url("https://openfoam.org/download/windows/"))
        help_menu.addAction(windows)

    # --------------------------------------------------------- status bar
    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        self.status_label = QLabel("Ready")
        bar.addWidget(self.status_label, 1)
        self.running_label = QLabel("")
        self.running_label.setStyleSheet("color:#b45309; font-weight:600;")
        bar.addPermanentWidget(self.running_label)
        version_label = QLabel(f"Qt {self._qt_version()}  ·  OpenFOAM GUI {__version__}")
        version_label.setStyleSheet("color:#94a3b8;")
        bar.addPermanentWidget(version_label)

    @staticmethod
    def _qt_version() -> str:
        from PySide6.QtCore import qVersion

        return qVersion()

    # ------------------------------------------------------------ navigation
    def navigate_to(self, key: str) -> None:
        page = self.pages.get(key)
        host = self.page_hosts.get(key)
        if page is None or host is None:
            return
        self.stack.setCurrentWidget(host)
        host.scroll_to_top()  # never land mid-page after switching sections
        self.nav.set_current(key)
        self._current_key = key
        self._refresh_step_states()

    def _refresh_step_states(self) -> None:
        ctx = self.ctx
        self.nav.set_state("environment", "done" if ctx.environment_ready() else "pending")
        self.nav.set_state("case", "done" if ctx.current_case is not None else "pending")
        mesh_ok = bool(ctx.mesh_quality is not None and ctx.mesh_quality.mesh_ok)
        self.nav.set_state("mesh", "done" if mesh_ok else "pending")
        self.nav.set_state("models", "done" if ctx.case_config is not None else "pending")
        validation = ctx.last_validation
        self.nav.set_state("validation", "done" if (validation is not None and validation.ok) else "pending")
        result = ctx.last_run_result
        run_ok = result is not None and getattr(result, "succeeded", False)
        self.nav.set_state("run", "done" if run_ok else "pending")
        monitor_done = bool(ctx.log_parser.log.steps)
        self.nav.set_state("monitor", "done" if monitor_done else "pending")
        post_done = ctx.current_case is not None and (ctx.current_case / "postProcessing").is_dir()
        self.nav.set_state("post", "done" if post_done else "pending")

    def _refresh_env_badge(self, report=None) -> None:
        """Three honest states: checking, ready, not detected (with the reason in the page).

        "not detected" is deliberately not phrased as "not verified": it means no
        Foundation v14 runtime was found by the probe, which is the state the app
        repairs automatically. It never implies a working install is broken.
        """
        state = badge_state(self.ctx.environment_ready(), self.ctx.detection)
        self.env_badge.setText(BADGE_TEXT[state])
        self.env_badge.setObjectName("chipOk" if state == "ready" else
                                     "chipInfo" if state == "checking" else "chipBad")
        self.env_badge.setStyleSheet(BADGE_STYLES[state])

    def _refresh_case_chip(self, path) -> None:
        if path is None:
            self.case_chip.setText("no case open")
        else:
            self.case_chip.setText(f"case: {path.name}")
            self.case_chip.setToolTip(str(path))

    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def _update_running_indicator(self) -> None:
        if self.ctx.is_job_running():
            self.running_label.setText("● job running…")
        else:
            self.running_label.setText("")

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About OpenFOAM GUI",
            f"<h3>OpenFOAM GUI {__version__}</h3>"
            "<p>A production desktop environment for the "
            "<b>OpenFOAM Foundation v14</b> release.</p>"
            "<p>Linux: native. Windows: via the Foundation's supported WSL2 + Ubuntu route.</p>"
            "<p>No solver output is ever fabricated. Every claim the application makes about your "
            "installation, mesh, residuals and coefficients is computed from real files and processes.</p>",
        )

    def _open_url(self, url: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(url))
