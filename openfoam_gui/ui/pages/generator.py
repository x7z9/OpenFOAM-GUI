"""Case Generator — the bundled OpenFOAM Research Masterclass web app.

``openfoam_gui/web/masterclass`` is a pinned, pre-built static export of
x7z9/openfoam-case-generator (MIT). It is served by the app itself from
127.0.0.1 on an ephemeral port — fully offline, no account, no Node.js.
Generated cases arrive as ZIP downloads (packed in the browser); the
**Import generated ZIP…** flow brings them into the workspace, where they go
through the normal workflow: Validate → Run → Monitor.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import casezip, webassets
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

UPSTREAM_REPO = "https://github.com/x7z9/openfoam-case-generator"


def webengine_available() -> bool:
    """Is QtWebEngine importable? Checked lazily, never required to import the app."""
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:  # noqa: BLE001 - absent on slim installs by design
        return False
    return True


class GeneratorPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._httpd = None
        self._base_url = ""
        self._imported_case = None

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(8)

        layout.addWidget(PageHeader(
            "Case Generator",
            "The OpenFOAM Research Masterclass case generator, bundled with this app and served "
            "locally — free-form cases with static checks A–F (foundation-14 and ESI profiles). "
            "Generator output flows straight into the workflow.",
        ))

        self.privacy_banner = Banner(
            "Offline by construction: a static site on 127.0.0.1, no account, no network. "
            "Case ZIPs are packed in the browser and stay on this machine. "
            "Nothing is sent anywhere unless you explicitly navigate away.",
            "info",
        )
        layout.addWidget(self.privacy_banner)

        # ------------------------------------------------------- launcher
        launch_card = Card(
            "Bundled Masterclass web app",
            "Pinned static export (MIT) of the upstream repository — the same generator "
            "that powers the hosted site, running here without a network.",
        )
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size:12px; color:#475569;")
        launch_card.add_widget(self.status_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.launch_button = QPushButton("Launch Case Generator (browser)")
        self.launch_button.setObjectName("primary")
        self.launch_button.clicked.connect(self._launch)
        self.check_button = QPushButton("Check it works")
        self.check_button.clicked.connect(self._check)
        self.copy_url_button = QPushButton("Copy local URL")
        self.copy_url_button.clicked.connect(self._copy_url)
        self.upstream_button = QPushButton("Upstream project…")
        self.upstream_button.setObjectName("link")
        self.upstream_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(UPSTREAM_REPO)))
        self.embed_button = QPushButton("Open embedded")
        self.embed_button.setToolTip(
            "Show the generator inside this window — no browser tab, no "
            "external app."
        )
        self.embed_button.clicked.connect(self._toggle_embed)
        buttons.addWidget(self.launch_button)
        buttons.addWidget(self.embed_button)
        buttons.addWidget(self.check_button)
        buttons.addWidget(self.copy_url_button)
        buttons.addStretch(1)
        buttons.addWidget(self.upstream_button)
        launch_card.add_layout(buttons)

        self.embed_hint = QLabel("")
        self.embed_hint.setWordWrap(True)
        self.embed_hint.setStyleSheet("font-size:11px; color:#64748b;")
        launch_card.add_widget(self.embed_hint)

        # Embedded browser host: created on demand so machines without
        # QtWebEngine never pay for it (and never fail to start the app).
        self._web = None
        self._web_host = QWidget()
        self._web_host.setVisible(False)
        self._web_layout = QVBoxLayout(self._web_host)
        self._web_layout.setContentsMargins(0, 0, 0, 0)
        launch_card.add_widget(self._web_host)
        layout.addWidget(launch_card)

        # ---------------------------------------------------------- import
        import_card = Card(
            "Bring the generated case into the workflow",
            "1) In the generator pick the foundation-14 profile (this app's OpenFOAM), "
            "export/download your case ZIP. 2) Import it here — safety-checked. "
            "3) Continue to Validate.",
        )
        import_row = QHBoxLayout()
        import_row.setSpacing(8)
        self.import_button = QPushButton("Import generated ZIP…")
        self.import_button.setObjectName("primary")
        self.import_button.clicked.connect(self._import_zip)
        self.continue_button = QPushButton("Continue to Validation →")
        self.continue_button.setEnabled(False)
        self.continue_button.clicked.connect(
            lambda: self.ctx.signals.navigate_to.emit("validation"))
        self.open_folder_button = QPushButton("Open case folder")
        self.open_folder_button.setEnabled(False)
        self.open_folder_button.clicked.connect(self._open_folder)
        import_row.addWidget(self.import_button)
        import_row.addWidget(self.continue_button)
        import_row.addWidget(self.open_folder_button)
        import_row.addStretch(1)
        import_card.add_layout(import_row)
        self.import_hint = QLabel("ZIP safety is enforced on import: no absolute paths, no '..', "
                                  "no symlinks, ≤500 files, ≤64 MB uncompressed.")
        self.import_hint.setStyleSheet("font-size:11px; color:#64748b;")
        import_card.add_widget(self.import_hint)
        layout.addWidget(import_card)

        # ----------------------------------- Real-Time Code Editor (Dynamic Columns)
        editor_card = Card(
            "Real-Time Case Code Editor",
            "Click any case file one by one to edit in real time. Drag the divider to adjust columns.",
        )
        ed_toolbar = QHBoxLayout()
        self.ed_refresh_btn = QPushButton("↻ Refresh Case Files")
        self.ed_refresh_btn.clicked.connect(self._refresh_case_files)
        ed_toolbar.addWidget(self.ed_refresh_btn)

        self.ed_file_label = QLabel("No file selected")
        self.ed_file_label.setStyleSheet("color:#475569; font-weight:600;")
        ed_toolbar.addWidget(self.ed_file_label, 1)

        self.ed_save_btn = QPushButton("Save File")
        self.ed_save_btn.setObjectName("primary")
        self.ed_save_btn.clicked.connect(self._save_current_code_file)
        ed_toolbar.addWidget(self.ed_save_btn)
        editor_card.add_layout(ed_toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.case_files_list = QListWidget()
        self.case_files_list.setMinimumWidth(180)
        self.case_files_list.currentTextChanged.connect(self._load_code_file)
        splitter.addWidget(self.case_files_list)

        self.code_editor = QPlainTextEdit()
        self.code_editor.setPlaceholderText("Select a case file on the left to edit its code in real time…")
        self.code_editor.setStyleSheet("font-family: Consolas, Monaco, monospace; font-size: 12px;")
        splitter.addWidget(self.code_editor)
        splitter.setSizes([240, 660])
        editor_card.add_widget(splitter, 1)
        layout.addWidget(editor_card, 1)

        # ------------------------------------------------------------- log
        log_card = Card("Activity", "Local server status and import results.")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(70)
        self.log.setPlaceholderText("Nothing yet. Press Launch, then Check it works.")
        log_card.add_widget(self.log, 1)
        layout.addWidget(log_card, 1)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown)

        self._load_build_info()
        self.ctx.bridge.finished.connect(self._on_bridge_finished)

    # ------------------------------------------------------------- launch
    def _load_build_info(self):
        info = webassets.build_info()
        if webassets.masterclass_available():
            commit = str(info.get("source_commit", "?"))[:12] if info else "?"
            self.status_label.setText(
                f"✓ Bundled and ready — upstream commit {commit} (MIT). "
                "Click Launch; the exact local URL is logged below."
            )
            self.launch_button.setEnabled(True)
            self.embed_button.setEnabled(True)
            self.check_button.setEnabled(True)
            self.copy_url_button.setEnabled(True)
            self.embed_button.setText(
                "Open embedded" if webengine_available() else "Open in browser"
            )
        else:
            self.status_label.setText(
                "✗ Bundled web app not found (source checkout without the web build). "
                "Rebuild it with scripts/build_masterclass_web.sh."
            )
            self.launch_button.setEnabled(False)
            self.check_button.setEnabled(False)
            self.copy_url_button.setEnabled(False)

    def _log(self, text: str):
        self.log.appendPlainText(text)

    def _ensure_server(self) -> bool:
        if self._httpd is not None:
            return True
        try:
            self._httpd, self._base_url = webassets.start_local_server()
        except Exception as exc:  # noqa: BLE001 — surface, never crash
            self._log(f"Could not start the local server: {exc}")
            return False
        self._log(f"Local server on {self._base_url} (127.0.0.1 only, read-only).")
        return True

    def _launch(self):
        if not self._ensure_server():
            return
        QDesktopServices.openUrl(QUrl(self._base_url))
        self._log(f"Opened {self._base_url} in the default browser.")

    def _toggle_embed(self):
        """Open the generator inside the app, or explain why that is not possible."""
        if self._web is not None and self._web_host.isVisible():
            self._web_host.setVisible(False)
            self.embed_button.setText("Open embedded")
            return
        if not self._ensure_server():
            return
        if not webengine_available():
            self.embed_hint.setText(
                "This build has no QtWebEngine, so the generator opens in your "
                "default browser instead — same app, same offline server. Install "
                "'PySide6-Addons' (or the full PySide6) to enable the embedded view."
            )
            self._launch()
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtWebEngineWidgets import QWebEngineView

        if self._web is None:
            self._web = QWebEngineView()
            self._web.setMinimumHeight(420)
            self._web.urlChanged.connect(
                lambda url: self._log(f"Embedded view → {url.toString()}")
            )
            self._web_layout.addWidget(self._web)
        self._web.setUrl(QUrl(self._base_url))
        self._web_host.setVisible(True)
        self.embed_button.setText("Hide embedded")
        self.embed_hint.setText(
            "Running inside the app from the local read-only server. Downloads "
            "go to your normal Downloads folder; import the ZIP below."
        )
        self._log(f"Embedded view loaded {self._base_url}")

    def _copy_url(self):
        if not self._ensure_server():
            return
        QApplication.clipboard().setText(self._base_url)
        self._log("URL copied to the clipboard.")

    def _check(self):
        if not self._ensure_server():
            return
        self.check_button.setEnabled(False)
        self.check_button.setText("Checking…")
        self.ctx.bridge.run("mc-health", webassets.health_check, self._base_url)

    # ------------------------------------------------------------- import
    def _import_zip(self):
        start_dir = str(self.ctx.settings.workspace)
        path, _ = QFileDialog.getOpenFileName(
            self, "Select the case ZIP downloaded from the Case Generator",
            start_dir, "Case archives (*.zip)",
        )
        if not path:
            return
        self.import_button.setEnabled(False)
        self.import_button.setText("Importing…")
        workspace = self.ctx.settings.workspace
        self.ctx.bridge.run("mc-import", casezip.import_case_zip, path, workspace)

    def _open_folder(self):
        if self._imported_case is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._imported_case)))

    def _on_bridge_finished(self, job_id: str, result):
        if job_id == "mc-health":
            self.check_button.setEnabled(True)
            self.check_button.setText("Check it works")
            if isinstance(result, Exception):
                self._log(f"Health check failed: {result}")
                return
            ok, details = result
            self._log(("✓ Working: " if ok else "✗ Problem: ") + details)
            return
        if job_id != "mc-import":
            return
        self.import_button.setEnabled(True)
        self.import_button.setText("Import generated ZIP…")
        if isinstance(result, Exception):
            self._log(f"Import failed: {result}")
            QMessageBox.warning(self, "Import failed", str(result))
            return
        case_root = result
        self._imported_case = case_root
        self.ctx.set_case(case_root)
        self.ctx.load_case_config(case_root)
        self._log(f"Imported case: {case_root}")
        self._log("Ready — press 'Continue to Validation →' to check it, or open mesh/run directly.")
        self.continue_button.setEnabled(True)
        self.open_folder_button.setEnabled(True)
        self.ctx.signals.status_message.emit(f"Imported case '{case_root.name}' from the Case Generator.")

    def _shutdown(self):
        webassets.stop_local_server(self._httpd)
        self._httpd = None

    def _refresh_case_files(self) -> None:
        self.case_files_list.clear()
        case_dir = getattr(self.ctx, "case_dir", None)
        if not case_dir:
            return
        from pathlib import Path as _P
        root = _P(case_dir)
        if not root.exists():
            return
        for sub in ("0", "constant", "system"):
            d = root / sub
            if d.is_dir():
                for f in sorted(d.rglob("*")):
                    if f.is_file():
                        self.case_files_list.addItem(str(f.relative_to(root)))

    def _load_code_file(self, rel_path: str) -> None:
        if not rel_path:
            return
        case_dir = getattr(self.ctx, "case_dir", None)
        if not case_dir:
            return
        from pathlib import Path as _P
        target = _P(case_dir) / rel_path
        if target.is_file():
            self.ed_file_label.setText(rel_path)
            self.code_editor.setPlainText(target.read_text(encoding="utf-8", errors="replace"))

    def _save_current_code_file(self) -> None:
        rel_path = self.ed_file_label.text()
        case_dir = getattr(self.ctx, "case_dir", None)
        if not case_dir or not rel_path or rel_path == "No file selected":
            return
        from pathlib import Path as _P
        target = _P(case_dir) / rel_path
        target.write_text(self.code_editor.toPlainText(), encoding="utf-8")
        self._log(f"Saved {rel_path}")
