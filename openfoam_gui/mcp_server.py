"""OpenFOAM GUI — Model Context Protocol (MCP) server, stdio transport.

Exposes the OpenFOAM GUI workflow as MCP tools so any MCP-capable assistant
(Claude Desktop, Claude Code, Cursor, VS Code, Continue, …) can drive the
complete flow: discover the environment, generate/import a case, validate it,
run blockMesh/checkMesh/foamRun, inspect logs, export the report.

Protocol notes (stdlib-only implementation, no dependencies):
* framing: newline-delimited JSON-RPC 2.0 on stdin/stdout, UTF-8;
* logging goes to stderr — stdout is the protocol channel;
* implements ``initialize``, ``ping``, ``tools/list``, ``tools/call``,
  ``prompts/list``, ``prompts/get``, plus empty ``resources/list``;
* tool failures are reported as ``tools/call`` results with ``isError: true``
  (per the MCP spec), not as protocol errors;
* ``--read-only`` hides every action tool (generate_case, import_case_zip,
  run_openfoam, write_case_file, export_case_report) and refuses them at call
  time — identical to the in-app 'Allow actions' consent, off by default there.

Run it:
    openfoam-gui-mcp [--workspace DIR] [--read-only]
    python -m openfoam_gui.mcp_server
    openfoam-gui --mcp                (frozen/Electron-style single entry point)

The workspace root defaults to ``OPENFOAM_GUI_WORKSPACE`` if set, else the app
default workspace (~/OpenFOAM/cases). Cases are always referenced by name —
nothing may read or write outside the workspace (and case files are confined
to each case directory).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from openfoam_gui import __version__
from openfoam_gui.core import tools
from openfoam_gui.core.settings import default_workspace

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "openfoam-gui"

log = logging.getLogger("openfoam-gui-mcp")

_PROMPTS: dict[str, dict[str, Any]] = {
    "validate-case": {
        "name": "validate-case",
        "description": "Deep-check an OpenFOAM case with the app's validator and summarise findings.",
        "arguments": [
            {"name": "case", "description": "case folder name inside the workspace", "required": True},
        ],
    },
    "diagnose-solver-log": {
        "name": "diagnose-solver-log",
        "description": "Analyse the latest solver log of a case and say whether it is converging.",
        "arguments": [
            {"name": "case", "description": "case folder name inside the workspace", "required": True},
        ],
    },
}


def _prompt_messages(name: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
    case = str(arguments.get("case", "")).strip()
    if name == "validate-case":
        text = (
            f"Use the OpenFOAM GUI tools on the case `{case}`:\n"
            f"1) call validate_case(case=\"{case}\");\n"
            f"2) if a checkMesh log exists, also call check_mesh_quality;\n"
            f"3) summarise: verdict, every error (with its hint), and your top 3 concrete fixes. "
            f"Quote exact file names and keywords; do not invent numbers you did not read."
        )
    elif name == "diagnose-solver-log":
        text = (
            f"Analyse the latest solver log of case `{case}` with the OpenFOAM GUI tools:\n"
            f"1) call analyze_case_log(case=\"{case}\");\n"
            f"2) if the residuals are not dropping, also list_case_files and read the relevant "
            f"dictionaries (e.g. system/fvSchemes, system/fvSolution, 0/) before suggesting changes;\n"
            f"3) conclude: converged / still going / diverging — with the evidence you actually saw."
        )
    else:
        raise KeyError(name)
    return [{"role": "user", "content": {"type": "text", "text": text}}]


class McpServer:
    def __init__(self, workspace: Path, *, read_only: bool = False) -> None:
        self.ctx = tools.ToolContext(Path(workspace).expanduser())
        self.read_only = read_only

    # ---------------------------------------------------------------- core
    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one JSON-RPC message; returns the response dict or None for notifications."""
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message
        if not isinstance(method, str):
            if is_notification:
                return None
            return self._error(msg_id, -32600, "invalid request: 'method' must be a string")

        if is_notification:
            # initialized / cancelled / progress / … — nothing to answer.
            log.debug("notification ignored: %s", method)
            return None

        handler = {
            "initialize": self._initialize,
            "ping": lambda params: {},
            "tools/list": self._tools_list,
            "tools/call": self._tools_call,
            "prompts/list": self._prompts_list,
            "prompts/get": self._prompts_get,
            "resources/list": lambda params: {"resources": []},
        }.get(method)
        if handler is None:
            return self._error(msg_id, -32601, f"method not found: {method!r}")
        try:
            params = message.get("params") or {}
            if not isinstance(params, dict):
                raise ValueError("'params' must be an object")
            return self._ok(msg_id, handler(params))
        except tools.ToolError as exc:
            # Tool-level failure → tool result with isError, per MCP spec.
            return self._ok(msg_id, {
                "content": [{"type": "text", "text": f"Error: {exc}"}],
                "isError": True,
            })
        except (ValueError, KeyError) as exc:
            return self._error(msg_id, -32602, f"invalid params: {exc}")
        except Exception as exc:  # noqa: BLE001 — a bug in a handler must not kill the server
            log.exception("internal error in %s", method)
            return self._error(msg_id, -32603, f"internal error: {type(exc).__name__}: {exc}")

    @staticmethod
    def _ok(msg_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    # ------------------------------------------------------------- methods
    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {
                "tools": {"listChanged": False},
                "prompts": {"listChanged": False},
            },
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": (
                "OpenFOAM GUI MCP server. The workspace root is fixed for this session; "
                "cases are referenced by folder name. Call workspace_info first to see what "
                "exists, then validate_case / analyze_case_log / run_openfoam as needed. "
                + ("This server is in READ-ONLY mode — action tools are hidden."
                   if self.read_only else
                   "Action tools (generate/import/write/run) are enabled — confirm intent with the user.")
            ),
        }

    def _tools_list(self, params: dict[str, Any]) -> dict[str, Any]:
        return {"tools": tools.tool_schemas(include_actions=not self.read_only)}

    def _tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str):
            raise ValueError("'name' must be a string")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise ValueError("'arguments' must be an object")
        result = tools.call_tool(
            self.ctx, name, arguments, allow_actions=not self.read_only,
        )
        return {
            "content": [{"type": "text", "text": tools.render_tool_result(result)}],
            "isError": False,
        }

    def _prompts_list(self, params: dict[str, Any]) -> dict[str, Any]:
        return {"prompts": list(_PROMPTS.values())}

    def _prompts_get(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str):
            raise ValueError("'name' must be a string")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise ValueError("'arguments' must be an object")
        if name not in _PROMPTS:
            raise ValueError(f"unknown prompt: {name!r}")
        return {
            "description": _PROMPTS[name]["description"],
            "messages": _prompt_messages(name, arguments),
        }


def serve_stdio(server: McpServer) -> int:
    """Read newline-delimited JSON-RPC messages from stdin until EOF."""
    stream_in = getattr(sys.stdin, "buffer", None) or sys.stdin
    for raw in stream_in:
        line = raw.decode("utf-8", errors="replace").strip() if isinstance(raw, bytes) else str(raw).strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = McpServer._error(None, -32700, f"parse error: {exc}")
            _write_line(response)
            continue
        if not isinstance(message, dict):
            response = McpServer._error(None, -32600, "invalid request: expected a JSON object")
            _write_line(response)
            continue
        response = server.handle(message)
        if response is not None:
            _write_line(response)
    return 0


def _write_line(message: dict[str, Any]) -> None:
    text = json.dumps(message, ensure_ascii=False) + "\n"
    stream_out = getattr(sys.stdout, "buffer", None)
    if stream_out is not None:
        stream_out.write(text.encode("utf-8"))
        stream_out.flush()
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--workspace",
        default=None,
        help="workspace root (default: $OPENFOAM_GUI_WORKSPACE, else the app default workspace)",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="hide and refuse action tools (generate/import/run/write/report)",
    )
    parser.add_argument("--verbose", action="store_true", help="debug logging to stderr")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="openfoam-gui-mcp: %(levelname)s %(message)s",
        stream=sys.stderr,
    )

    import os

    workspace = (
        Path(args.workspace).expanduser()
        if args.workspace
        else Path(os.environ.get("OPENFOAM_GUI_WORKSPACE", str(default_workspace()))).expanduser()
    )
    server = McpServer(workspace, read_only=args.read_only)
    log.info("serving MCP on stdio; workspace=%s read_only=%s", workspace, args.read_only)
    return serve_stdio(server)


if __name__ == "__main__":
    raise SystemExit(main())
