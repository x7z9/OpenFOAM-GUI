"""AI tool-use loop (chat_with_tools): OpenAI + Anthropic paths, fully mocked."""

from __future__ import annotations

import json

import pytest

from openfoam_gui.core import ai
from openfoam_gui.core.ai import AIConfig, ChatMessage


def _openai_reply(content=None, tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message}]}


def _tool_call(name, arguments, call_id="call_1"):
    return {"id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


class RecordingExecutor:
    def __init__(self):
        self.calls = []

    def __call__(self, name, arguments):
        self.calls.append((name, arguments))
        return json.dumps({"tool": name, "ok": True, "echo": arguments})


class TestOpenAIToolLoop:
    def test_tool_roundtrip_then_final_answer(self, monkeypatch):
        responses = [
            _openai_reply(tool_calls=[_tool_call("workspace_info", {})]),
            _openai_reply(content="Your workspace is ready."),
        ]
        captured = []

        def fake_request(url, payload, headers, timeout_s):
            captured.append(payload)
            return responses.pop(0)

        monkeypatch.setattr(ai, "_request_json", fake_request)
        executor = RecordingExecutor()
        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-x")
        reply, calls = ai.chat_with_tools(
            cfg, [ChatMessage("user", "where is my workspace?")],
            "and what's inside?", include_actions=False, executor=executor)
        assert reply == "Your workspace is ready."
        assert executor.calls == [("workspace_info", {})]
        assert calls[0]["name"] == "workspace_info"
        assert calls[0]["is_error"] is False
        # second request included the tool result message
        second = captured[1]["messages"]
        roles = [m["role"] for m in second]
        assert "tool" in roles
        tool_msg = next(m for m in second if m["role"] == "tool")
        assert tool_msg["tool_call_id"] == "call_1"
        assert json.loads(tool_msg["content"])["ok"] is True
        # tools were declared to the provider
        assert captured[0]["tools"]

    def test_executor_error_is_fed_back_not_raised(self, monkeypatch):
        responses = [
            _openai_reply(tool_calls=[_tool_call("validate_case", {"case": "nope"})]),
            _openai_reply(content="The case does not exist."),
        ]
        monkeypatch.setattr(ai, "_request_json",
                            lambda *a, **k: responses.pop(0))

        def failing(name, arguments):
            raise RuntimeError("case not found")

        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-x")
        reply, calls = ai.chat_with_tools(
            cfg, [], "validate case nope", include_actions=False, executor=failing)
        assert reply == "The case does not exist."
        assert calls[0]["is_error"] is True
        assert "case not found" in calls[0]["result_preview"]

    def test_max_rounds_guard(self, monkeypatch):
        monkeypatch.setattr(
            ai, "_request_json",
            lambda *a, **k: _openai_reply(tool_calls=[_tool_call("workspace_info", {})]))
        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-x")
        with pytest.raises(RuntimeError, match="tool-call rounds"):
            ai.chat_with_tools(cfg, [], "loop forever", include_actions=False,
                               executor=RecordingExecutor(), max_rounds=3)

    def test_openai_tool_names_match_registry(self, monkeypatch):
        from openfoam_gui.core import tools as _tools

        monkeypatch.setattr(
            ai, "_request_json", lambda *a, **k: _openai_reply(content="hi"))
        captured = {}
        original_openai_tools = _tools.openai_tools
        monkeypatch.setattr(_tools, "openai_tools",
                            lambda include_actions: captured.setdefault(
                                "include_actions", include_actions) or original_openai_tools(include_actions=include_actions))
        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-x")
        ai.chat_with_tools(cfg, [], "hi", include_actions=True, executor=RecordingExecutor())
        assert captured["include_actions"] is True


class TestAnthropicToolLoop:
    def test_tool_use_roundtrip(self, monkeypatch):
        responses = [
            {"stop_reason": "tool_use",
             "content": [{"type": "tool_use", "id": "tu_1",
                          "name": "workspace_info", "input": {}}]},
            {"stop_reason": "end_turn",
             "content": [{"type": "text", "text": "All good."}]},
        ]
        captured = []

        def fake_request(url, payload, headers, timeout_s):
            captured.append(payload)
            return responses.pop(0)

        monkeypatch.setattr(ai, "_request_json", fake_request)
        executor = RecordingExecutor()
        cfg = AIConfig(provider="anthropic", model="claude-haiku-4-5-20251001", api_key="ant-key")
        reply, calls = ai.chat_with_tools(
            cfg, [], "status?", include_actions=False, executor=executor)
        assert reply == "All good."
        assert executor.calls == [("workspace_info", {})]
        # assistant content blocks were echoed back, then the tool_result
        second = captured[1]["messages"]
        assert second[-1]["role"] == "user"
        tool_result = second[-1]["content"][0]
        assert tool_result["type"] == "tool_result"
        assert tool_result["tool_use_id"] == "tu_1"
        assert tool_result["is_error"] is False
        assert captured[0]["tools"][0]["input_schema"]["type"] == "object"

    def test_plain_reply_without_tools(self, monkeypatch):
        monkeypatch.setattr(
            ai, "_request_json",
            lambda *a, **k: {"stop_reason": "end_turn",
                             "content": [{"type": "text", "text": "hello there"}]})
        cfg = AIConfig(provider="anthropic", model="claude-haiku-4-5-20251001", api_key="ant-key")
        reply, calls = ai.chat_with_tools(cfg, [], "hi", include_actions=False,
                                          executor=RecordingExecutor())
        assert reply == "hello there"
        assert calls == []


class TestUnconfigured:
    def test_refuses_when_unconfigured(self):
        cfg = AIConfig(provider="openai", model="gpt-4o-mini")  # no key
        with pytest.raises(RuntimeError, match="not configured"):
            ai.chat_with_tools(cfg, [], "hi", include_actions=False, executor=RecordingExecutor())
