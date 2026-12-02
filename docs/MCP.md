# MCP server & AI tool use — drive the whole workflow from any AI

OpenFOAM GUI can be driven end-to-end by AI in two complementary ways. Both use
the same tool registry (`openfoam_gui/core/tools.py`) — one definition of "what
the app can do", two front-ends.

| | In-app AI Lab (tool mode) | MCP server |
|---|---|---|
| Who connects | you, inside the app | any MCP client (Claude Desktop, Claude Code, Cursor, VS Code…) |
| Network | only to the provider **you** configured | none of its own (stdio transport) |
| Consent | two session-only checkboxes (tools / action tools) | `--read-only` flag; action tools on by default |
| Your key | the AI Lab's provider & key | the client provides its own model |

## The workflow tools

Read-only: `workspace_info` · `host_info` · `detect_environment` · `tool_check` ·
`get_case_config` · `list_case_files` · `read_case_file` · `validate_case` ·
`check_mesh_quality` · `analyze_case_log`

Action (writes / runs): `generate_case` · `import_case_zip` · `run_openfoam` ·
`write_case_file` · `export_case_report`

Notes:

* `run_openfoam` executes an **allowlist** of OpenFOAM Foundation v14 binaries
  (`blockMesh`, `checkMesh`, `snappyHexMesh`, `surfaceFeatures`, `decomposePar`,
  `reconstructPar`, `foamToVTK`, `foamRun`, `postProcess`) — argv-based, never a
  shell. Output is captured to `<case>/logs/log.<tool>` so the Monitor page and
  the report generator see it. For `foamRun` with no args, it runs
  `foamRun -solver incompressibleFluid`.
* Cases are always referenced **by folder name** and resolved inside the
  workspace. File reads/writes are confined to the case directory. Nothing can
  reach outside the workspace.
* `write_case_file` refuses to overwrite without `overwrite: true` and keeps a
  timestamped backup of anything it replaces. It is the AI's way to customise
  dictionaries (`0/U`, `system/fvSchemes`, …).
* No tool talks to the network (the only network traffic in the app remains
  the AI Lab itself).

## Option 1 — in-app (AI Lab)

1. Open **AI Lab** and configure a provider (Quick Connect/Ollama needs no key;
   any OpenAI-compatible endpoint, Anthropic or Azure OpenAI works).
2. Tick **“Let the assistant use the app’s workflow tools”**.
3. Optionally tick **“Allow action tools too”** — off by default; it enables
   generate/import/write/run for this session only.
4. Ask: “Generate a cavity case called demo, validate it, run foamRun for a few
   iterations on it and tell me if it converges.”

Tool calls execute in the local worker thread; the transcript shows each call
and a preview of its result. The provider only receives the conversation +
tool *results* you explicitly allow through the tools mode.

## Option 2 — as an MCP server

Start it:

```bash
openfoam-gui-mcp --workspace ~/OpenFOAM/cases            # action tools enabled
openfoam-gui-mcp --workspace ~/OpenFOAM/cases --read-only
```

or, from the source tree / frozen builds, the same server is reachable as:

```bash
python -m openfoam_gui.mcp_server --workspace ~/OpenFOAM/cases
openfoam-gui --mcp --mcp-workspace ~/OpenFOAM/cases [--mcp-read-only]   # frozen builds
```

The workspace defaults to `$OPENFOAM_GUI_WORKSPACE`, else the app default
(`~/OpenFOAM/cases`). The server speaks newline-delimited JSON-RPC 2.0 on
stdin/stdout (protocol revision `2024-11-05`): `initialize`, `ping`,
`tools/list`, `tools/call`, `prompts/list`, `prompts/get` (including
`validate-case` and `diagnose-solver-log`), and empty `resources/list`.

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "openfoam-gui": {
      "command": "openfoam-gui-mcp",
      "args": ["--workspace", "/home/you/OpenFOAM/cases"]
    }
  }
}
```

### Claude Code

```bash
claude mcp add openfoam-gui -- openfoam-gui-mcp --workspace ~/OpenFOAM/cases
claude mcp add --transport stdio openfoam-gui-ro -- openfoam-gui-mcp --read-only
```

### Cursor / VS Code / Continue

Point their MCP configuration at the same command. For Cursor (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "openfoam-gui": {
      "command": "openfoam-gui-mcp",
      "args": ["--workspace", "/home/you/OpenFOAM/cases"]
    }
  }
}
```

Frozen (installer) builds: replace `openfoam-gui-mcp` with
`"command": "openfoam-gui", "args": ["--mcp", "--mcp-workspace", "/home/you/OpenFOAM/cases"]`.

## Try it

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"capabilities":{}}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"workspace_info","arguments":{}}}' \
| openfoam-gui-mcp --workspace ~/OpenFOAM/cases
```

## Security notes

* The server binds **no socket** — stdio only, launched by the client.
* `--read-only` hides action tools from `tools/list` **and** refuses them in
  `tools/call`.
* Every tool argument is validated; case names cannot contain path separators;
  all paths resolve inside the workspace.
* AI tool results (e.g. file contents, logs) flow back into the model’s
  context — enable action tools only with a client you trust.
