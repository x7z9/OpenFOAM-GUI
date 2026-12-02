"""AI Lab — chat with a CFD assistant. Bring your own API key.

Privacy contract (also surfaced in the UI):
* The AI Lab is the ONLY part of this application that touches the network.
* No key configured → nothing is sent, ever. Other features work fully offline.
* When you press Send, your message goes only to the provider you selected,
  with your key. Your key is stored in <config-dir>/ai_secrets.json (0600),
  never in settings.json, never in git, never uploaded anywhere else.
* Case context is attached only when you tick the box.
* 'Quick Connect' sets up a private local assistant (Ollama) on this machine:
  it may download the Ollama model once (~2 GB) and starts a local server on
  127.0.0.1:11434. Nothing is sent to any external host in that mode.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from openfoam_gui.core import ai, tools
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


class AILabPage(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._history: list[ai.ChatMessage] = []
        self._pending: bool = False

        self.setObjectName("root")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 12, 22, 12)
        layout.setSpacing(8)

        layout.addWidget(PageHeader(
            "AI Lab",
            "CFD assistant for OpenFOAM Foundation v14 — Quick Connect for a free local assistant, "
            "or paste any real API key. Nothing leaves this machine unless you press Send.",
        ))

        self.privacy_banner = Banner(
            "Privacy: only this page touches the network. Key stored in <config-dir>/ai_secrets.json (0600). "
            "Case context is attached only if you tick the box. Workflow tools are OFF by default; they run "
            "on this machine, and action tools (writes/runs) need the separate 'Allow actions' tick.",
            "info",
        )
        layout.addWidget(self.privacy_banner)

        # ------------------------------------------------------------ config
        config_card = Card("Provider & key",
                           "Any OpenAI-compatible API, Azure OpenAI, Anthropic Claude, or a custom endpoint. "
                           "Leave the key field empty to keep the stored key.")
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(6)

        self.provider_combo = QComboBox()
        for key, spec in ai.PROVIDERS.items():
            self.provider_combo.addItem(spec["label"], key)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Provider", self.provider_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("Only for Custom / Azure providers")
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
        self.get_key_button = QPushButton("Get API key…")
        self.get_key_button.setObjectName("link")
        self.get_key_button.clicked.connect(self._open_key_page)
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.get_key_button)
        key_row.addWidget(self.clear_key_button)
        key_wrap = QWidget()
        key_wrap.setLayout(key_row)
        form.addRow("API key", key_wrap)

        self.include_context = QCheckBox("Include case context in each message "
                                         "(detection verdict, current case, latest residuals — "
                                         "sent to the provider)")
        form.addRow(self.include_context)
        self.allow_tools = QCheckBox("Let the assistant use the app's workflow tools "
                                     "(workspace, validation, mesh and solver-log analysis, reports)")
        self.allow_tools.setToolTip(
            "Read-only tool calls happen in the local worker thread; nothing is uploaded. "
            "The assistant still only talks to the provider you configured.")
        self.allow_tools.toggled.connect(self._on_tools_toggled)
        form.addRow(self.allow_tools)
        self.allow_actions = QCheckBox("Allow action tools too — generate/import/edit cases, run OpenFOAM")
        self.allow_actions.setEnabled(False)
        self.allow_actions.setToolTip(
            "Action tools write into the workspace and execute allowlisted OpenFOAM Foundation v14 "
            "binaries (blockMesh, checkMesh, foamRun…). Session-only; resets on restart.")
        form.addRow(self.allow_actions)
        config_card.add_layout(form)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.save_button = QPushButton("Save")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self._save)
        self.test_button = QPushButton("Test connection")
        self.test_button.clicked.connect(self._test_connection)
        self.quick_button = QPushButton("⚡ Quick Connect (free, private)")
        self.quick_button.setObjectName("primary")
        self.quick_button.setToolTip(
            "One click: finds Ollama on this machine, starts the local server, "
            "downloads the llama3.2 model once (~2 GB), verifies it, and selects it.")
        self.quick_button.clicked.connect(self._quick_connect)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.test_button)
        buttons.addWidget(self.quick_button)
        buttons.addStretch(1)
        config_card.add_layout(buttons)

        self.key_status = QLabel("")
        self.key_status.setStyleSheet("color:#475569; font-size:12px;")
        config_card.add_widget(self.key_status)
        layout.addWidget(config_card)

        # ------------------------------------------------------------- chat
        chat_card = Card("Chat",
                         "Enter sends (Ctrl+Enter works). Answers come from your provider.")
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
        self.transcript.setMinimumHeight(96)
        chat_card.add_widget(self.transcript, 1)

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
        layout.addWidget(chat_card, 1)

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

    def _on_tools_toggled(self, checked: bool):
        self.allow_actions.setEnabled(bool(checked))
        if not checked:
            self.allow_actions.setChecked(False)

    def _refresh_status(self):
        cfg = self._ui_config()
        provider = self._current_provider_key()
        env_key = os.environ.get(ai.ENV_KEY)
        if provider == "ollama":
            self.key_status.setText("No API key needed — runs locally on localhost:11434.")
        elif env_key:
            self.key_status.setText(f"Key source: environment variable {ai.ENV_KEY}")
        elif cfg.api_key:
            self.key_status.setText(f"Stored key: {'•' * 8}{cfg.api_key[-4:]}  (in {ai.secrets_path()})")
        elif provider == "azure":
            self.key_status.setText("Azure OpenAI needs the deployment base URL and your Azure key.")
        else:
            self.key_status.setText("No key stored. Ollama needs none; other providers do.")

    def _open_key_page(self):
        url = ai.provider_key_url(self._current_provider_key())
        if url:
            QDesktopServices.openUrl(QUrl(url))
        else:
            self._show_error("This provider has no key page — paste the base URL and key you already have.")

    def _on_provider_changed(self):
        provider = self._current_provider_key()
        editable_url = provider in {"custom", "azure"}
        self.base_url_edit.setEnabled(editable_url)
        if provider == "azure":
            self.base_url_edit.setPlaceholderText(
                "https://<resource>.openai.azure.com/openai/deployments/<deployment>")
        elif provider == "custom":
            self.base_url_edit.setPlaceholderText("http://127.0.0.1:8080/v1")
        else:
            self.base_url_edit.setPlaceholderText("Fixed by the provider — switch to Custom to override")
        local = provider == "ollama"
        self.key_edit.setEnabled(not local)
        self.clear_key_button.setEnabled(not local)
        self.get_key_button.setEnabled(bool(ai.provider_key_url(provider)) and provider != "ollama")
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
            hint = ("Azure OpenAI needs base URL (…/openai/deployments/<deployment>) + key."
                    if self._current_provider_key() == "azure"
                    else "pick a provider, set model + key (Ollama needs no key).")
            self._show_error(f"Not configured yet — {hint}")
            return
        self.test_button.setEnabled(False)
        self.test_button.setText("Testing…")
        self.ctx.bridge.run("ai-test", ai.chat, cfg, [], "Reply with exactly: OK")

    def _quick_connect(self):
        self.quick_button.setEnabled(False)
        self.quick_button.setText("Setting up local AI…")
        self.error_banner.setVisible(False)
        self.ctx.bridge.run("ai-quickconnect", ai.quick_connect, ai.OLLAMA_DEFAULT_MODEL)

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
            hint = ("Azure OpenAI needs base URL (…/openai/deployments/<deployment>) + key."
                    if self._current_provider_key() == "azure"
                    else "pick a provider — or click Quick Connect for a free local assistant.")
            self._show_error(f"Not configured yet — {hint}")
            return
        self._pending = True
        self.send_button.setEnabled(False)
        self.send_button.setText("Sending…")
        self.input_edit.setReadOnly(True)
        self._pending_user_text = text
        self._append("you", text)
        self.input_edit.clear()
        self.error_banner.setVisible(False)
        self._tool_mode = self.allow_tools.isChecked()
        if self._tool_mode:
            allow_actions = self.allow_actions.isChecked()
            tctx = tools.ToolContext(Path(str(self.ctx.settings.workspace)))

            def executor(name, arguments):
                result = tools.call_tool(tctx, name, arguments, allow_actions=allow_actions)
                return tools.render_tool_result(result)

            self.ctx.bridge.run("ai-send", ai.chat_with_tools, cfg, list(self._history), text,
                                self._case_context(),
                                include_actions=self.allow_actions.isChecked(), executor=executor)
        else:
            self.ctx.bridge.run("ai-send", ai.chat, cfg, list(self._history), text, self._case_context())

    def _on_bridge_finished(self, job_id: str, result) -> None:
        if job_id == "ai-quickconnect":
            self.quick_button.setEnabled(True)
            self.quick_button.setText("⚡ Quick Connect (free, private)")
            if isinstance(result, Exception):
                self._show_error(f"Quick Connect failed: {result}")
                return
            try:
                ai.save_config(ai.AIConfig(provider="ollama", model=result["model"],
                                           include_context=self.include_context.isChecked()))
            except OSError as exc:
                self._show_error(f"Local AI is ready but the selection could not be saved: {exc}")
                return
            index = self.provider_combo.findData("ollama")
            if index >= 0:
                self.provider_combo.setCurrentIndex(index)
            self.model_edit.setText("")
            self.base_url_edit.setText("")
            self.key_edit.setText("")
            self._load()
            self.key_status.setText(
                f"✓ Local assistant ready — {result['model']} on 127.0.0.1:11434. Press Send to chat.")
            return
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
        calls = []
        if isinstance(result, tuple) and len(result) == 2:
            reply, calls = result
        else:
            reply = result
        for call in calls:
            args_preview = json.dumps(call.get("arguments", {}), ensure_ascii=False)
            preview = call.get("result_preview", "")
            self._append("tool", f"{call.get('name')}({args_preview[:160]})\n{preview[:300]}")
        self._history.append(ai.ChatMessage("user", getattr(self, "_pending_user_text", "")))
        self._history.append(ai.ChatMessage("assistant", str(reply)))
        self._history = self._history[-ai.MAX_HISTORY_MESSAGES:]
        self._append("assistant", reply)

    def _clear_chat(self):
        self.transcript.clear()
        self._history = []
