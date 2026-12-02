"""MCP server: JSON-RPC handshake, tool listing/calling, read-only mode — Qt-free.

Includes a real stdio subprocess session to prove the framing end to end.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from openfoam_gui.mcp_server import PROTOCOL_VERSION, McpServer, main

REPO_ROOT = Path(__file__).resolve().parents[1]


def _msg(method, params=None, msg_id=1):
    body = {"jsonrpc": "2.0", "method": method, "id": msg_id}
    if params is not None:
        body["params"] = params
    return body


@pytest.fixture()
def server(tmp_path):
    return McpServer(tmp_path / "ws")


class TestProtocol:
    def test_initialize(self, server):
        resp = server.handle(_msg("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        }))
        assert resp["id"] == 1
        result = resp["result"]
        assert result["protocolVersion"] == PROTOCOL_VERSION
        assert result["serverInfo"]["name"] == "openfoam-gui"
        assert "tools" in result["capabilities"]

    def test_ping_and_notifications(self, server):
        assert server.handle(_msg("ping"))["result"] == {}
        assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
        assert server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                              "params": {"requestId": "x"}}) is None

    def test_unknown_method_error(self, server):
        resp = server.handle(_msg("bogus/method", {}))
        assert resp["error"]["code"] == -32601

    def test_tools_list_shape(self, server):
        resp = server.handle(_msg("tools/list"))
        tools_ = resp["result"]["tools"]
        names = {t["name"] for t in tools_}
        assert {"workspace_info", "validate_case", "run_openfoam", "generate_case"} <= names
        for t in tools_:
            assert set(t) == {"name", "description", "inputSchema"}
            assert t["inputSchema"]["type"] == "object"

    def test_tools_call_roundtrip(self, server):
        resp = server.handle(_msg("tools/call", {"name": "workspace_info", "arguments": {}}))
        result = resp["result"]
        assert result["isError"] is False
        payload = json.loads(result["content"][0]["text"])
        assert payload["exists"] is False  # nothing created yet

    def test_tools_call_error_is_iserror_not_protocol_error(self, server):
        resp = server.handle(_msg("tools/call", {"name": "no_such_tool", "arguments": {}}))
        assert "error" not in resp
        assert resp["result"]["isError"] is True
        assert "unknown tool" in resp["result"]["content"][0]["text"]

    def test_prompts_list_and_get(self, server):
        resp = server.handle(_msg("prompts/list"))
        names = {p["name"] for p in resp["result"]["prompts"]}
        assert {"validate-case", "diagnose-solver-log"} <= names
        resp = server.handle(_msg("prompts/get", {
            "name": "validate-case", "arguments": {"case": "cavity"}}))
        msg = resp["result"]["messages"][0]
        assert msg["role"] == "user"
        assert "cavity" in msg["content"]["text"]

    def test_bad_params(self, server):
        resp = server.handle(_msg("tools/call", {"name": 42}))
        assert resp["error"]["code"] == -32602


class TestReadOnlyMode:
    def test_action_tools_hidden_and_refused(self, tmp_path):
        server = McpServer(tmp_path / "ws", read_only=True)
        names = {t["name"] for t in server.handle(_msg("tools/list"))["result"]["tools"]}
        assert "run_openfoam" not in names and "generate_case" not in names
        resp = server.handle(_msg("tools/call", {"name": "generate_case", "arguments": {"name": "x"}}))
        assert resp["result"]["isError"] is True
        # but read-only tools still work
        resp = server.handle(_msg("tools/call", {"name": "workspace_info", "arguments": {}}))
        assert resp["result"]["isError"] is False


class TestGenerateAndValidateOverMcp:
    def test_full_flow(self, tmp_path):
        server = McpServer(tmp_path / "ws")
        resp = server.handle(_msg("tools/call", {
            "name": "generate_case", "arguments": {"name": "via_mcp"}}))
        payload = json.loads(resp["result"]["content"][0]["text"])
        assert payload["validation"]["ok"] is True
        resp = server.handle(_msg("tools/call", {
            "name": "validate_case", "arguments": {"case": "via_mcp"}}))
        payload = json.loads(resp["result"]["content"][0]["text"])
        assert payload["ok"] is True
        resp = server.handle(_msg("tools/call", {
            "name": "write_case_file",
            "arguments": {"case": "via_mcp", "relpath": "system/mcpNote.txt",
                          "content": "customised by AI\n"}}))
        assert resp["result"]["isError"] is False


class TestStdioSession:
    def test_real_subprocess_session(self, tmp_path):
        workspace = tmp_path / "ws"
        request_lines = [
            json.dumps(_msg("initialize", {"protocolVersion": PROTOCOL_VERSION,
                                           "capabilities": {},
                                           "clientInfo": {"name": "test", "version": "0"}})),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps(_msg("tools/list", {}, msg_id=2)),
            json.dumps(_msg("tools/call",
                            {"name": "workspace_info", "arguments": {}}, msg_id=3)),
            "this is not json",
        ]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        proc = subprocess.run(
            [sys.executable, "-m", "openfoam_gui.mcp_server",
             "--workspace", str(workspace), "--read-only"],
            input="\n".join(request_lines) + "\n",
            capture_output=True, text=True, timeout=60, cwd=REPO_ROOT,
            env=env,
        )
        responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        by_id = {r.get("id"): r for r in responses if "id" in r}
        assert by_id[1]["result"]["serverInfo"]["name"] == "openfoam-gui"
        names = {t["name"] for t in by_id[2]["result"]["tools"]}
        assert "generate_case" not in names  # --read-only
        assert by_id[3]["result"]["isError"] is False
        parse_errors = [r for r in responses if r.get("error", {}).get("code") == -32700]
        assert parse_errors, "expected a parse-error response for the invalid line"

    def test_main_read_only_flag(self, tmp_path, capsys, monkeypatch):
        import io

        monkeypatch.setattr(sys, "stdin", io.StringIO(""))
        assert main(["--workspace", str(tmp_path / "ws"), "--read-only"]) == 0
