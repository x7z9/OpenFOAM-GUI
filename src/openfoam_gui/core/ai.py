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
* Providers: OpenAI-compatible endpoints (OpenAI, Groq, OpenRouter, Mistral,
  Google Gemini, DeepSeek, Ollama locally) + Anthropic's native Messages API.

Nothing here sends data anywhere unless you press Send.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from openfoam_gui.core import settings as _settings

REQUEST_TIMEOUT_S = 90.0
MAX_CONTEXT_CHARS = 6000
MAX_HISTORY_MESSAGES = 40

PROVIDERS: dict[str, dict] = {
    "openai": {
        "label": "OpenAI (GPT)",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "kind": "openai",
    },
    "anthropic": {
        "label": "Anthropic (Claude)",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-haiku-4-5-20251001",
        "kind": "anthropic",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "kind": "openai",
    },
    "openrouter": {
        "label": "OpenRouter (many models)",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "kind": "openai",
    },
    "mistral": {
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "kind": "openai",
    },
    "gemini": {
        "label": "Google Gemini (OpenAI-compatible)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.0-flash",
        "kind": "openai",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "kind": "openai",
    },
    "ollama": {
        "label": "Ollama (local, no key needed)",
        "base_url": "http://localhost:11434/v1",
        "model": "llama3.2",
        "kind": "openai",
    },
    "custom": {
        "label": "Custom OpenAI-compatible endpoint",
        "base_url": "",
        "model": "",
        "kind": "openai",
    },
}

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
    provider: str = "openai"
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    include_context: bool = False

    @property
    def resolved_base_url(self) -> str:
        if self.provider == "custom":
            return self.base_url.strip()
        return PROVIDERS.get(self.provider, PROVIDERS["openai"])["base_url"]

    @property
    def resolved_model(self) -> str:
        return self.model.strip() or PROVIDERS.get(self.provider, PROVIDERS["openai"])["model"]

    @property
    def resolved_kind(self) -> str:
        return PROVIDERS.get(self.provider, PROVIDERS["openai"])["kind"]

    @property
    def key_needed(self) -> bool:
        return self.provider != "ollama"

    @property
    def configured(self) -> bool:
        if self.provider == "custom":
            return bool(self.resolved_base_url)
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
    response = _request_json(
        cfg.resolved_base_url.rstrip("/") + "/chat/completions",
        payload,
        headers,
        timeout_s,
    )
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError(f"Provider response had no choices: {str(response)[:300]}")
    text = ((choices[0] or {}).get("message") or {}).get("content", "").strip()
    if not text:
        raise RuntimeError("Provider returned an empty reply.")
    return text
