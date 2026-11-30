"""AI Lab — chat with a CFD assistant. Bring your own API key.

Privacy contract (also surfaced in the UI):
* The AI Lab is the ONLY part of this application that touches the network.
* No key configured → nothing is sent, ever. Other features work fully offline.
* When you press Send, your message goes only to the provider you selected,
  with your key. Your key is stored in <config-dir>/ai_secrets.json (0600),
  never in settings.json, never in git, never uploaded anywhere else.
* Case context is attached only when you tick the box.
"""

from __future__ import annotations

import os

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import ai
from openfoam_gui.ui.widgets import Banner, Card, PageHeader

_PRESETS = [
    ("Review my case validation",
     "Look at my current case setup and tell me what you would review "
     "before running it. Ask me for whatever you need from the case files."),
    ("Explain my solver log",
     "Explain what the last solver log says: are the residuals dropping, "
     "is it converged, any red flags? I will paste the log excerpt."),
    ("Suggest mesh refinement",
     "Given my mesh statistics and residuals, where should I refine the mesh? "
     "I will paste checkMesh output and residuals."),
    ("Is this run doomed?",
     "Given the early residual trend I paste below, will this run converge? "
     "Should I stop it and fix the case?"),
]


class AILabPage(QScrollArea):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._history: list[ai.ChatMessage] = []
        self._pending: bool = False

        root = QWidget()
        root.setObjectName("root")
        self.setWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(16)

        layout.addWidget(PageHeader(
            "AI Lab",
            "Chat with a CFD assistant that knows the OpenFOAM Foundation v14 workflow. "
            "Bring your own API key (or use Ollama locally — no key needed). "
            "Nothing leaves this machine unless you press Send.",
        ))

        self.privacy_banner = Banner(
            "Privacy: the AI Lab is the only network-enabled component. Your key is stored in "
            "<config-dir>/ai_secrets.json (permissions 0600). "
            "Case context is attached only if you tick the box. "
            "No key → no network calls, ever.",
            "info",
        )
        layout.addWidget(self.privacy_banner)

        # ------------------------------------------------------------ config
        config_card = Card("Provider & key",
                           "Any OpenAI-compatible API, or Anthropic Claude natively. "
                           "The model name can be edited; leave the key field empty to keep the stored one.")
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(8)

        self.provider_combo = QComboBox()
        for key, spec in ai.PROVIDERS.items():
            self.provider_combo.addItem(spec["label"], key)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Provider", self.provider_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("Only for 'Custom OpenAI-compatible endpoint'")
        form.addRow("Base URL", self.base_url_edit)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("model name (default from provider)")
        form.addRow("Model", self.model_edit)

        key_row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("sk-… / API key (empty = keep stored key)")
        self.clear_key_button = QPushButton("Clear stored key")
        self.clear_key_button.clicked.connect(self._clear_key)
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.clear_key_button)
        key_wrap = QWidget()
        key_wrap.setLayout(key_row)
        form.addRow("API key", key_wrap)

        self.include_context = QCheckBox("Include case context in each message "
                                         "(detection verdict, current case, latest residuals — "
                                         "sent to the provider)")
        form.addRow(self.include_context)
        config_card.add_layout(form)

        buttons = QHBoxLayout()
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self._save)
        self.test_button = QPushButton("Test connection")
        self.test_button.clicked.connect(self._test_connection)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        buttons.addStretch(1)
        config_card.add_layout(buttons)
        self.key_status = QLabel("")
        self.key_status.setStyleSheet("color:#475569; font-size:12px;")
        config_card.add_widget(self.key_status)
        layout.addWidget(config_card)

        # ------------------------------------------------------------- chat
        chat_card = Card("Chat",
                         "Enter sends (Ctrl+Enter also works). "
                         "Answers come from the provider you configured.")
        presets = QHBoxLayout()
        for label, text in _PRESETS:
            button = QPushButton(label)
            button.setObjectName("link")
            button.clicked.connect(lambda _=False, t=text: self._preset(t))
            presets.addWidget(button)
        presets.addStretch(1)
        chat_card.add_layout(presets)

        self.transcript = QPlainTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText("The conversation will appear here…")
        self.transcript.setMinimumHeight(220)
        chat_card.add_widget(self.transcript)

        input_row = QHBoxLayout()
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Ask about your case, mesh, residuals, numerics…")
        self.input_edit.returnPressed.connect(self._send)
        send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input_edit)
        send_shortcut.activated.connect(self._send)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("primary")
        self.send_button.clicked.connect(self._send)
        self.clear_chat_button = QPushButton("Clear chat")
        self.clear_chat_button.clicked.connect(self._clear_chat)
        input_row.addWidget(self.input_edit, 1)
        input_row.addWidget(self.send_button)
        input_row.addWidget(self.clear_chat_button)
        chat_card.add_layout(input_row)
        layout.addWidget(chat_card)
        layout.addStretch(1)

        self.error_banner = Banner("", "danger")
        self.error_banner.setVisible(False)
        layout.insertWidget(3, self.error_banner)

        self._load()
        self.ctx.bridge.finished.connect(self._on_bridge_finished)

    # ------------------------------------------------------------- config
    def _current_provider_key(self) -> str:
        return str(self.provider_combo.currentData())

    def _stored_config(self) -> ai.AIConfig:
        return ai.load_config()

    def _ui_config(self) -> ai.AIConfig:
        stored = self._stored_config()
        key = self.key_edit.text().strip()
        return ai.AIConfig(
            provider=self._current_provider_key(),
            model=self.model_edit.text().strip(),
            base_url=self.base_url_edit.text().strip(),
            api_key=key if key else stored.api_key,
            include_context=self.include_context.isChecked(),
        )

    def _load(self):
        cfg = self._stored_config()
        index = self.provider_combo.findData(cfg.provider)
        if index >= 0:
            self.provider_combo.setCurrentIndex(index)
        self.model_edit.setText(cfg.model)
        self.base_url_edit.setText(cfg.base_url)
        self.include_context.setChecked(cfg.include_context)
        self.key_edit.setText("")  # never echo the stored key back
        self._refresh_status()
        self._on_provider_changed()

    def _refresh_status(self):
        cfg = self._ui_config()
        env_key = os.environ.get(ai.ENV_KEY)
        if env_key:
            self.key_status.setText(f"Key source: environment variable {ai.ENV_KEY}")
        elif cfg.api_key:
            self.key_status.setText(f"Stored key: {'•' * 8}{cfg.api_key[-4:]}  (in {ai.secrets_path()})")
        else:
            self.key_status.setText("No key stored. Ollama needs none; other providers do.")

    def _on_provider_changed(self):
        provider = self._current_provider_key()
        custom = provider == "custom"
        self.base_url_edit.setEnabled(custom)
        spec = ai.PROVIDERS.get(provider, {})
        self.model_edit.setPlaceholderText(spec.get("model") or "model name")
        self._refresh_status()

    def _save(self):
        cfg = self._ui_config()
        try:
            ai.save_config(cfg)
        except OSError as exc:
            self._show_error(f"Could not save the key: {exc}")
            return
        self.key_edit.setText("")
        self._refresh_status()
        self.error_banner.setVisible(False)

    def _clear_key(self):
        cfg = self._stored_config()
        cfg.api_key = ""
        try:
            ai.save_config(cfg)
        except OSError as exc:
            self._show_error(f"Could not update the secrets file: {exc}")
            return
        self.key_edit.setText("")
        self._refresh_status()

    def _test_connection(self):
        cfg = self._ui_config()
        if not cfg.configured:
            self._show_error("Not configured yet — pick a provider, set model + key (Ollama needs no key).")
            return
        self.test_button.setEnabled(False)
        self.test_button.setText("Testing…")
        self.ctx.bridge.run("ai-test", ai.chat, cfg, [], "Reply with exactly: OK")

    def _show_error(self, text: str):
        self.error_banner.set_text(text, "danger")
        self.error_banner.setVisible(True)

    # --------------------------------------------------------------- chat
    def _append(self, role: str, text: str):
        self.transcript.appendPlainText(f"\n[{role}]\n{text}")

    def _case_context(self) -> str | None:
        if not self.include_context.isChecked():
            return None
        ctx = self.ctx
        snapshot: dict[str, str] = {}
        det = ctx.detection
        if det is not None:
            snapshot["openfoam_version"] = str(det.version) if det.version else "not detected"
            snapshot["openfoam_v14_ok"] = str(det.v14_ok)
            if det.os_pretty:
                snapshot["platform"] = det.os_pretty
        case = ctx.current_case
        if case is not None:
            snapshot["current_case"] = str(case)
        validation = ctx.last_validation
        if validation is not None:
            snapshot["validation_ok"] = str(getattr(validation, "ok", "unknown"))
        parser = ctx.log_parser
        steps = getattr(getattr(parser, "log", None), "steps", [])
        if steps:
            last = steps[-1]
            snapshot["last_time_level"] = str(last.time)
            snapshot["steps_so_far"] = str(len(steps))
            final = getattr(parser.log, "final_residuals", {})
            if final:
                snapshot["final_residuals"] = ", ".join(f"{k}={v:.3g}" for k, v in final.items())
        if not snapshot:
            return None
        return ai.build_case_context(snapshot)

    def _preset(self, text: str):
        self.input_edit.setText(text)
        self._send()

    def _send(self):
        if self._pending:
            return
        text = self.input_edit.text().strip()
        if not text:
            return
        cfg = self._ui_config()
        if not cfg.configured:
            self._show_error("Not configured yet — pick a provider, set model + key (Ollama needs no key).")
            return
        self._pending = True
        self.send_button.setEnabled(False)
        self.send_button.setText("Sending…")
        self.input_edit.setReadOnly(True)
        self._pending_user_text = text
        self._append("you", text)
        self.input_edit.clear()
        self.error_banner.setVisible(False)
        self.ctx.bridge.run("ai-send", ai.chat, cfg, list(self._history), text, self._case_context())

    def _on_bridge_finished(self, job_id: str, result) -> None:
        if job_id == "ai-test":
            self.test_button.setEnabled(True)
            self.test_button.setText("Test connection")
            if isinstance(result, Exception):
                self._show_error(f"Connection failed: {result}")
            else:
                QMessageBox.information(self, "Test connection", f"Provider replied:\n\n{result}")
            return
        if job_id != "ai-send":
            return
        self._pending = False
        self.send_button.setEnabled(True)
        self.send_button.setText("Send")
        self.input_edit.setReadOnly(False)
        self.input_edit.setFocus()
        if isinstance(result, Exception):
            # keep the user message visible in the transcript, but out of the history we send
            self._show_error(str(result))
            return
        self._history.append(ai.ChatMessage("user", getattr(self, "_pending_user_text", "")))
        self._history.append(ai.ChatMessage("assistant", result))
        self._history = self._history[-ai.MAX_HISTORY_MESSAGES:]
        self._append("assistant", result)

    def _clear_chat(self):
        self.transcript.clear()
        self._history = []
