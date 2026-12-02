"""AI chat integration — bring your own API key.

Design & privacy contract
-------------------------
* **Off by default.** No key configured → the AI Lab is inert, every other part
  of the app works exactly as before, and no network traffic of any kind occurs.
* When you chat, the request goes **only** to the provider you selected, with
  **your** API key, and is initiated only when you press Send.
* Keys are stored in ``<config-dir>/ai_secrets.json`` with owner-only
  permissions on POSIX systems (0600). Windows has no POSIX mode bits — there the
  file inherits the user's profile ACLs (the config dir is per-user), and
  ``chmod`` is a no-op. Keys are never stored in ``settings.json`` and never
  committed to the repository.
* The system prompt is v14-specialist; optional case context (detection verdict,
  residuals, mesh info) is included only when you tick the box.
* Streamed tokens are not used — one request, one answer, 90 s timeout, TLS.
* Providers: ANY OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter, Mistral,
  Google Gemini, DeepSeek, xAI, Together, Fireworks, Perplexity, Qwen/DashScope,
  Moonshot, Ollama locally, or a custom base URL) + Anthropic's native Messages API
  + Azure OpenAI (deployment-scoped, api-version pinned).
* The out-of-the-box default for a fresh install is **Ollama** (local, no key):
  one click in the AI Lab downloads the model and wires the chat up.

Nothing here sends data anywhere unless you press Send.
"""

from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess  # noqa: S404 — starting `ollama serve`/`ollama pull` on explicit user click is the point
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openfoam_gui.core import settings as _settings

REQUEST_TIMEOUT_S = 90.0
MAX_CONTEXT_CHARS = 6000
MAX_HISTORY_MESSAGES = 40
AZURE_API_VERSION = "2024-10-21"
OLLAMA_BASE = "http://localhost:11434"
OLLAMA_DEFAULT_MODEL = "llama3.2"
DEFAULT_PROVIDER = "ollama"

PROVIDERS: dict[str, dict] = {
    "ollama": {
        "label": "Ollama — local, free, no API key (recommended)",
        "base_url": OLLAMA_BASE + "/v1",
        "model": OLLAMA_DEFAULT_MODEL,
        "kind": "openai",
        "key_url": "https://ollama.com/download",
    },
    "openai": {
        "label": "OpenAI (GPT)",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "kind": "openai",
        "key_url": "https://platform.openai.com/api-keys",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-haiku-4-5-20251001",
        "kind": "anthropic",
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "kind": "openai",
        "key_url": "https://console.groq.com/keys",
    },
    "openrouter": {
        "label": "OpenRouter (many models)",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "kind": "openai",
        "key_url": "https://openrouter.ai/keys",
    },
    "mistral": {
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "kind": "openai",
        "key_url": "https://console.mistral.ai/api-keys",
    },
    "gemini": {
        "label": "Google Gemini (OpenAI-compatible)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.0-flash",
        "kind": "openai",
        "key_url": "https://aistudio.google.com/apikey",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "kind": "openai",
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    "azure": {
        "label": "Azure OpenAI",
        "base_url": "",  # https://<resource>.openai.azure.com/openai/deployments/<deployment>
        "model": "gpt-4o-mini",
        "kind": "azure",
        "key_url": "https://portal.azure.com",
    },
    "xai": {
        "label": "xAI (Grok)",
        "base_url": "https://api.x.ai/v1",
        "model": "grok-3-mini",
        "kind": "openai",
        "key_url": "https://console.x.ai",
    },
    "together": {
        "label": "Together AI",
        "base_url": "https://api.together.xyz/v1",
        "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        "kind": "openai",
        "key_url": "https://api.together.ai",
    },
    "fireworks": {
        "label": "Fireworks AI",
        "base_url": "https://api.fireworks.ai/inference/v1",
        "model": "accounts/fireworks/models/llama-v3p3-70b-instruct",
        "kind": "openai",
        "key_url": "https://app.fireworks.ai",
    },
    "perplexity": {
        "label": "Perplexity",
        "base_url": "https://api.perplexity.ai",
        "model": "sonar",
        "kind": "openai",
        "key_url": "https://www.perplexity.ai/settings/api",
    },
    "qwen": {
        "label": "Qwen (DashScope, OpenAI-compatible)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-max",
        "kind": "openai",
        "key_url": "https://dashscope.console.aliyun.com/apiKey",
    },
    "moonshot": {
        "label": "Moonshot (Kimi)",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "kind": "openai",
        "key_url": "https://platform.moonshot.cn/console/api-keys",
    },
    "custom": {
        "label": "Custom OpenAI-compatible endpoint",
        "base_url": "",
        "model": "",
        "kind": "openai",
        "key_url": "",
    },
}


def provider_key_url(provider: str) -> str:
    return str(PROVIDERS.get(provider, {}).get("key_url", ""))

SYSTEM_PROMPT = """You are a senior CFD engineer specialising in the OpenFOAM Foundation v14
release (openfoam.org) — NOT any OpenFOAM.com/OpenCFD variant. v14 facts you rely on:

- The solver entry point is foamRun (e.g. foamRun -solver incompressibleFluid); solvers are modules.
- function objects live in system/functions (v14 removed the functions{} block from controlDict).
- fvSchemes/fvSolution dictionaries, constant/turbulenceProperties (RAS/LES, model names like kEpsilon).
- Meshing: blockMesh, snappyHexMesh (+surfaceFeatures), checkMesh —
  quality metrics: maxNonOrtho, maxSkewness, minVolume.
- Pre-processing validation before running, monitoring residuals, executionTime, ClockTime.
- ParaView (paraview/paraFoam), foamToVTK for VTK output.
- Parallel: decomposePar, mpirun -np N foamRun -parallel, reconstructPar.

You help the user understand and fix OpenFOAM cases: validate setups, interpret logs and
checkMesh output, suggest mesh/BC/numerics improvements, and explain physics decisions.
Be concrete: name files (0/U, constant/polyMesh/blockMeshDict, system/fvSchemes), exact
keywords, and numbers. If something cannot be determined from what the user shows you, say
so — never invent residual values, file contents or command output. Keep answers focused.
If the question is unrelated to CFD/OpenFOAM, answer briefly but say you are a CFD assistant.
"""

ENV_KEY = "OPENFOAM_GUI_AI_KEY"  # optional override, handy for CI/demos


@dataclass
class AIConfig:
    provider: str = DEFAULT_PROVIDER
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    include_context: bool = False

    @property
    def resolved_base_url(self) -> str:
        if self.provider in {"custom", "azure"}:
            # Azure: point at the deployment, e.g.
            # https://<resource>.openai.azure.com/openai/deployments/<deployment>
            return self.base_url.strip()
        return PROVIDERS.get(self.provider, PROVIDERS[DEFAULT_PROVIDER])["base_url"]

    @property
    def resolved_model(self) -> str:
        return self.model.strip() or PROVIDERS.get(self.provider, PROVIDERS[DEFAULT_PROVIDER])["model"]

    @property
    def resolved_kind(self) -> str:
        return PROVIDERS.get(self.provider, PROVIDERS[DEFAULT_PROVIDER])["kind"]

    @property
    def key_needed(self) -> bool:
        return self.provider != "ollama"

    @property
    def configured(self) -> bool:
        if self.provider == "custom":
            # Local OpenAI-compatible servers (llama.cpp, vLLM…) often need no key:
            # base URL + a model name is enough. Key is used iff provided.
            return bool(self.resolved_base_url) and bool(self.resolved_model)
        if self.provider == "azure":
            # Azure OpenAI: deployment lives in the base URL; the key is mandatory.
            # `model` defaults to gpt-4o-mini (ignored by the API; deployment rules).
            return bool(self.resolved_base_url) and bool(self.effective_key)
        if self.provider == "ollama":
            return bool(self.resolved_model)
        key = self.effective_key
        return bool(key and self.resolved_model)

    @property
    def effective_key(self) -> str:
        return os.environ.get(ENV_KEY) or self.api_key


@dataclass
class ChatMessage:
    role: str  # 'user' | 'assistant'
    content: str


def secrets_path() -> Path:
    return Path(_settings.config_dir()) / "ai_secrets.json"


def load_config() -> AIConfig:
    path = secrets_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return AIConfig(
                provider=str(raw.get("provider", "openai")),
                model=str(raw.get("model", "")),
                base_url=str(raw.get("base_url", "")),
                api_key=str(raw.get("api_key", "")),
                include_context=bool(raw.get("include_context", False)),
            )
    except FileNotFoundError:
        pass
    except (json.JSONDecodeError, OSError):
        # Unreadable secrets file → start unconfigured rather than crash startup.
        pass
    return AIConfig()


def save_config(cfg: AIConfig) -> None:
    path = secrets_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({
        "provider": cfg.provider,
        "model": cfg.model,
        "base_url": cfg.base_url,
        "api_key": cfg.api_key,
        "include_context": cfg.include_context,
    }, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# One-click local assistant (Ollama): detection + setup helpers. Network and
# subprocess only ever run inside these functions, and only when the user
# explicitly clicks the setup buttons in the AI Lab or during first-run setup.
# ---------------------------------------------------------------------------

def ollama_binary() -> str | None:
    return shutil.which("ollama")


def _ollama_tags(base: str = OLLAMA_BASE, timeout_s: float = 3.0) -> list[dict]:
    req = urllib.request.Request(base.rstrip("/") + "/api/tags", method="GET")  # noqa: S310 — local service
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
    return list(body.get("models") or [])


def ollama_status(model: str = OLLAMA_DEFAULT_MODEL, timeout_s: float = 3.0) -> dict:
    """Probe the local Ollama daemon. Returns a plain dict, never raises."""
    info = {"installed": ollama_binary() is not None, "running": False,
            "model_pulled": False, "models": [], "error": ""}
    try:
        tags = _ollama_tags(OLLAMA_BASE, timeout_s)
        info["running"] = True
        names = [m.get("model") or m.get("name") or "" for m in tags]
        info["models"] = [n for n in names if n]
        info["model_pulled"] = any(n == model or n.startswith(model + ":") for n in info["models"])
    except Exception as exc:  # noqa: BLE001 — probe must never crash the caller
        info["error"] = str(exc)
    return info


def start_ollama_server() -> subprocess.Popen | None:
    """Launch ``ollama serve`` detached. Returns the Popen handle, or None if ollama is missing."""
    exe = ollama_binary()
    if exe is None:
        return None
    creationflags = 0
    if os.name == "nt":  # detach so the daemon outlives the app window
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
    return subprocess.Popen(  # noqa: S603
        [exe, "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=creationflags,
        start_new_session=(os.name != "nt"),
    )


def ollama_smoke(model: str = OLLAMA_DEFAULT_MODEL, timeout_s: float = 15.0) -> str:
    """Ask the local daemon for a one-word reply; raises RuntimeError on failure."""
    payload = {"model": model, "prompt": "Reply with exactly: OK",
               "stream": False, "options": {"num_predict": 8}}
    req = urllib.request.Request(OLLAMA_BASE.rstrip("/") + "/api/generate",  # noqa: S310 — local service
                                 data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Ollama is not responding on {OLLAMA_BASE}: {exc.reason}") from None
    text = str(body.get("response", "")).strip()
    if not text:
        raise RuntimeError("Ollama returned an empty reply.")
    return text


def quick_connect(model: str = OLLAMA_DEFAULT_MODEL) -> dict:
    """One-click local assistant setup (Ollama). Raises RuntimeError with an actionable
    message on failure; returns a summary dict on success. Only ever runs on explicit
    user action — never at import or startup."""
    exe = ollama_binary()
    if exe is None:
        raise RuntimeError(
            "Ollama is not installed on this machine. Install it once from "
            "https://ollama.com/download (on Linux: curl -fsSL https://ollama.com/install.sh | sh), "
            "then click Quick Connect again. Alternatively, pick any hosted provider above, "
            "paste its API key and press Save."
        )
    info = ollama_status(model)
    if not info["running"]:
        start_ollama_server()
        deadline = time.time() + 15.0
        while time.time() < deadline:
            time.sleep(0.5)
            info = ollama_status(model)
            if info["running"]:
                break
        if not info["running"]:
            raise RuntimeError(
                "Ollama is installed but the server did not come up on localhost:11434 within 15s. "
                "Try running 'ollama serve' in a terminal, then click Quick Connect again."
            )
    if not info["model_pulled"]:
        proc = subprocess.run(  # noqa: S603 — argv is fixed, no shell
            [exe, "pull", model],
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:400]
            raise RuntimeError(f"'ollama pull {model}' failed: {detail}")
    reply = ollama_smoke(model)
    return {"model": model, "base_url": OLLAMA_BASE + "/v1", "smoke_reply": reply}


def build_case_context(ctx_snapshot: dict) -> str:
    """Render a bounded case-context block from a plain dict snapshot."""
    lines = ["--- CASE CONTEXT (from the local app) ---"]
    for key, value in ctx_snapshot.items():
        if value is None or value == "":
            continue
        lines.append(f"{key}: {value}")
    text = "\n".join(lines)
    if len(text) > MAX_CONTEXT_CHARS:
        text = text[:MAX_CONTEXT_CHARS] + "\n… [truncated]"
    return text


def _request_json(url: str, payload: dict, headers: dict[str, str], timeout_s: float):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise RuntimeError(f"Refusing to send a request to a non-HTTP(S) URL: {url!r}")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")  # noqa: S310  # scheme validated above
    req.add_header("Content-Type", "application/json")
    for key, value in headers.items():
        req.add_header(key, value)
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s, context=context) as resp:  # noqa: S310
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        message = ""
        try:
            parsed = json.loads(raw)
            err = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(err, dict):
                message = err.get("message") or err.get("msg") or ""
            elif isinstance(err, str):
                message = err
            if not message:
                message = parsed.get("message") or parsed.get("error_description") or raw[:300]
        except (json.JSONDecodeError, AttributeError):
            message = raw[:300] or str(exc)
        raise RuntimeError(f"HTTP {exc.code} from provider: {message}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach the provider: {exc.reason}") from None
    except TimeoutError:
        raise RuntimeError(f"Provider did not respond within {timeout_s:.0f}s.") from None


def chat(cfg: AIConfig, history: list[ChatMessage], user_text: str,
         case_context: str | None = None, timeout_s: float = REQUEST_TIMEOUT_S) -> str:
    """One Send button press → one provider call. Returns the assistant reply."""
    if not cfg.configured:
        raise RuntimeError(
            "AI is not configured yet. Pick a provider, paste an API key (or use Ollama locally), "
            "and press Save — then Send your message."
        )
    history = history[-MAX_HISTORY_MESSAGES:]
    messages = [{"role": m.role, "content": m.content} for m in history]

    if cfg.resolved_kind == "azure":
        system_text = SYSTEM_PROMPT + (("\n\n" + case_context) if case_context else "")
        payload_messages = [{"role": "system", "content": system_text}]
        payload_messages.extend(messages)
        payload_messages.append({"role": "user", "content": user_text})
        payload = {
            "messages": payload_messages,
            "temperature": 0.3,
            "max_tokens": 2048,
        }
        url = (
            cfg.resolved_base_url.rstrip("/")
            + f"/chat/completions?api-version={AZURE_API_VERSION}"
        )
        response = _request_json(
            url, payload, {"api-key": cfg.effective_key}, timeout_s,
        )
        choices = response.get("choices") or []
        if not choices:
            raise RuntimeError(f"Provider response had no choices: {str(response)[:300]}")
        text = ((choices[0] or {}).get("message") or {}).get("content", "").strip()
        if not text:
            raise RuntimeError("Provider returned an empty reply.")
        return text

    if cfg.resolved_kind == "anthropic":
        system = SYSTEM_PROMPT + (("\n\n" + case_context) if case_context else "")
        payload = {
            "model": cfg.resolved_model,
            "max_tokens": 2048,
            "system": system,
            "messages": messages + [{"role": "user", "content": user_text}],
        }
        response = _request_json(
            cfg.resolved_base_url.rstrip("/") + "/messages",
            payload,
            {"x-api-key": cfg.effective_key, "anthropic-version": "2023-06-01"},
            timeout_s,
        )
        parts = response.get("content") or []
        texts = [
            block["text"]
            for block in parts
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
        ]
        reply = "\n".join(t for t in texts if t).strip()
        if not reply:
            raise RuntimeError("Provider returned an empty reply.")
        return reply

    # OpenAI-compatible (OpenAI, Groq, OpenRouter, Mistral, Gemini, DeepSeek, Ollama, custom)
    system_text = SYSTEM_PROMPT + (("\n\n" + case_context) if case_context else "")
    payload_messages = [{"role": "system", "content": system_text}]
    payload_messages.extend(messages)
    payload_messages.append({"role": "user", "content": user_text})
    headers = {"Authorization": f"Bearer {cfg.effective_key}"} if cfg.effective_key else {}
    payload = {
        "model": cfg.resolved_model,
        "messages": payload_messages,
        "temperature": 0.3,
        "max_tokens": 2048,
    }
    try:
        response = _request_json(
            cfg.resolved_base_url.rstrip("/") + "/chat/completions",
            payload,
            headers,
            timeout_s,
        )
    except RuntimeError as exc:
        if cfg.provider == "ollama" and "Could not reach" in str(exc):
            raise RuntimeError(
                "Could not reach Ollama on localhost:11434 — the local server is not running. "
                "Click ⚡ Quick Connect in the AI Lab (it starts the server and downloads the model), "
                "or run 'ollama serve' in a terminal."
            ) from None
        raise
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError(f"Provider response had no choices: {str(response)[:300]}")
    text = ((choices[0] or {}).get("message") or {}).get("content", "").strip()
    if not text:
        raise RuntimeError("Provider returned an empty reply.")
    return text


# ===========================================================================
# Tool use — the assistant drives the app's workflow tools (opt-in)
# ===========================================================================
TOOL_CALL_MAX_ROUNDS = 6
MAX_TOOL_RESULT_CHARS = 12_000

TOOL_SYSTEM_APPENDIX = """

TOOL USE — you can call the OpenFOAM GUI tools (JSON schemas are provided):
- Prefer tool calls over asking the user to paste logs or file contents.
- Never invent tool results: state only what a tool actually returned.
- If the user asks to create, import, edit or RUN something, use the matching
  action tool when it is available to you. If it is not available (disabled),
  tell the user which consent they need to tick.
- After acting, summarise what you did with the tool outputs as evidence.
"""


def _tool_system_prompt(case_context: str | None) -> str:
    return SYSTEM_PROMPT + TOOL_SYSTEM_APPENDIX + (("\n\n" + case_context) if case_context else "")


def _parse_json_object(raw: Any, where: str) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or "{}"))
    except json.JSONDecodeError:
        raise RuntimeError(
            f"the model returned malformed tool arguments for {where}: {str(raw)[:200]!r}"
        ) from None
    return parsed if isinstance(parsed, dict) else {}


def _run_tool(executor, name: str, arguments: dict, calls: list) -> tuple[str, bool]:
    try:
        text = executor(name, arguments)
        text = str(text)
        is_error = False
    except Exception as exc:  # noqa: BLE001 — feed the failure back so the model can recover
        text = f"Error: {exc}"
        is_error = True
    calls.append({
        "name": name,
        "arguments": arguments,
        "is_error": is_error,
        "result_preview": text[:400],
    })
    return text[:MAX_TOOL_RESULT_CHARS], is_error


def chat_with_tools(
    cfg: AIConfig,
    history: list[ChatMessage],
    user_text: str,
    case_context: str | None = None,
    *,
    include_actions: bool,
    executor,
    max_rounds: int = TOOL_CALL_MAX_ROUNDS,
    timeout_s: float = REQUEST_TIMEOUT_S,
) -> tuple[str, list[dict]]:
    """Like ``chat`` but the model may call the app's workflow tools first.

    ``executor(name, arguments) -> str`` executes one tool (the caller decides
    which tools are allowed — e.g. via ``allow_actions``). Returns
    ``(reply, calls)`` where ``calls`` records every tool invocation
    (name, arguments, is_error, result_preview) for display.
    """
    from openfoam_gui.core import tools as _tools

    if not cfg.configured:
        raise RuntimeError(
            "AI is not configured yet. Pick a provider, paste an API key (or use Ollama locally), "
            "and press Save — then Send your message."
        )
    history = history[-MAX_HISTORY_MESSAGES:]
    messages = [{"role": m.role, "content": m.content} for m in history]
    system_text = _tool_system_prompt(case_context)
    calls: list[dict] = []

    if cfg.resolved_kind in {"openai", "azure"}:
        if cfg.resolved_kind == "azure":
            url = (
                cfg.resolved_base_url.rstrip("/")
                + f"/chat/completions?api-version={AZURE_API_VERSION}"
            )
            headers = {"api-key": cfg.effective_key}
        else:
            url = cfg.resolved_base_url.rstrip("/") + "/chat/completions"
            headers = {"Authorization": f"Bearer {cfg.effective_key}"} if cfg.effective_key else {}
        msgs = [{"role": "system", "content": system_text}, *messages,
                {"role": "user", "content": user_text}]
        for _ in range(max_rounds):
            payload = {
                "model": cfg.resolved_model,
                "messages": msgs,
                "temperature": 0.3,
                "max_tokens": 2048,
                "tools": _tools.openai_tools(include_actions=include_actions),
            }
            response = _request_json(url, payload, headers, timeout_s)
            choice = (response.get("choices") or [{}])[0] or {}
            message = choice.get("message") or {}
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                text = str(message.get("content") or "").strip()
                if not text:
                    raise RuntimeError(f"Provider response had no content: {str(response)[:300]}")
                return text, calls
            msgs.append({"role": "assistant",
                         "content": message.get("content"),
                         "tool_calls": tool_calls})
            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "")
                arguments = _parse_json_object(fn.get("arguments"), name)
                result_text, _ = _run_tool(executor, name, arguments, calls)
                msgs.append({"role": "tool",
                             "tool_call_id": tc.get("id") or "",
                             "content": result_text})
        raise RuntimeError(f"stopped after {max_rounds} tool-call rounds — ask a narrower question.")

    if cfg.resolved_kind == "anthropic":
        msgs = messages + [{"role": "user", "content": user_text}]
        for _ in range(max_rounds):
            payload = {
                "model": cfg.resolved_model,
                "max_tokens": 2048,
                "system": system_text,
                "messages": msgs,
                "tools": _tools.anthropic_tools(include_actions=include_actions),
            }
            response = _request_json(
                cfg.resolved_base_url.rstrip("/") + "/messages",
                payload,
                {"x-api-key": cfg.effective_key, "anthropic-version": "2023-06-01"},
                timeout_s,
            )
            blocks = response.get("content") or []
            tool_uses = [b for b in blocks
                         if isinstance(b, dict) and b.get("type") == "tool_use"]
            if response.get("stop_reason") == "tool_use" and tool_uses:
                msgs.append({"role": "assistant", "content": blocks})
                results = []
                for tu in tool_uses:
                    name = str(tu.get("name") or "")
                    arguments = tu.get("input") if isinstance(tu.get("input"), dict) else {}
                    result_text, is_error = _run_tool(executor, name, arguments, calls)
                    results.append({"type": "tool_result",
                                    "tool_use_id": tu.get("id") or "",
                                    "content": result_text,
                                    "is_error": is_error})
                msgs.append({"role": "user", "content": results})
                continue
            texts = [str(b.get("text")) for b in blocks
                     if isinstance(b, dict) and b.get("type") == "text" and b.get("text")]
            reply = "\n".join(texts).strip()
            if not reply:
                raise RuntimeError("Provider returned an empty reply.")
            return reply, calls
        raise RuntimeError(f"stopped after {max_rounds} tool-call rounds — ask a narrower question.")

    raise RuntimeError(f"unsupported provider kind for tool use: {cfg.resolved_kind!r}")
