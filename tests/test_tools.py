"""Tool registry: schemas, gating, confinement and a full generate→validate flow."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from openfoam_gui.core import tools
from openfoam_gui.core.tools import ToolContext, ToolError


@pytest.fixture()
def ctx(tmp_path):
    return ToolContext(tmp_path / "ws")


class TestRegistry:
    def test_tool_names_unique_and_schemas_valid(self):
        names = [t.name for t in tools.WORKFLOW_TOOLS]
        assert len(names) == len(set(names))
        for tool in tools.WORKFLOW_TOOLS:
            schema = tool.input_schema
            assert schema["type"] == "object"
            assert "properties" in schema
            # every required key is defined in properties
            for key in schema.get("required", []):
                assert key in schema["properties"], (tool.name, key)

    def test_mcp_openai_anthropic_payloads(self):
        mcp = tools.tool_schemas(include_actions=True)
        assert all(set(t) == {"name", "description", "inputSchema"} for t in mcp)
        openai = tools.openai_tools(include_actions=True)
        assert all(t["type"] == "function" for t in openai)
        assert all("parameters" in t["function"] for t in openai)
        anth = tools.anthropic_tools(include_actions=True)
        assert all("input_schema" in t for t in anth)
        read_only = [t.name for t in tools.WORKFLOW_TOOLS if not t.action]
        assert len(tools.tool_schemas(include_actions=False)) == len(read_only)
        actions = [t.name for t in tools.WORKFLOW_TOOLS if t.action]
        for payload_names in (
            {t["name"] for t in tools.tool_schemas(include_actions=False)},
            {t["function"]["name"] for t in tools.openai_tools(include_actions=False)},
            {t["name"] for t in tools.anthropic_tools(include_actions=False)},
        ):
            for action in actions:
                assert action not in payload_names

    def test_unknown_tool(self, ctx):
        with pytest.raises(ToolError, match="unknown tool"):
            tools.call_tool(ctx, "nope", {}, allow_actions=True)

    def test_action_tool_requires_consent(self, ctx):
        with pytest.raises(ToolError, match="disabled"):
            tools.call_tool(ctx, "generate_case", {"name": "x"}, allow_actions=False)

    def test_arguments_must_be_object(self, ctx):
        with pytest.raises(ToolError, match="JSON object"):
            tools.call_tool(ctx, "workspace_info", [1, 2], allow_actions=True)


class TestWorkspaceAndConfinement:
    def test_workspace_info_missing_root(self, ctx):
        out = tools.call_tool(ctx, "workspace_info", {}, allow_actions=False)
        assert out["exists"] is False
        assert out["case_count"] == 0

    def test_case_name_traversal_refused(self, tmp_path):
        ctx = ToolContext(tmp_path / "ws")
        (tmp_path / "ws" / "victim").mkdir(parents=True)
        for bad in ("../victim", "../../etc", "a/b", "a\\b", ".."):
            with pytest.raises(ToolError):
                tools.call_tool(ctx, "read_case_file",
                                {"case": bad, "relpath": "system/controlDict"},
                                allow_actions=True)

    def test_read_case_file_confined_and_text(self, ctx, tmp_path):
        case = tmp_path / "ws" / "c1" / "system"
        case.mkdir(parents=True)
        (case / "controlDict").write_text("FoamFile {}\n", encoding="utf-8")
        out = tools.call_tool(ctx, "read_case_file",
                              {"case": "c1", "relpath": "system/controlDict"},
                              allow_actions=True)
        assert "FoamFile" in out["content"]
        with pytest.raises(ToolError, match="escapes"):
            tools.call_tool(ctx, "read_case_file",
                            {"case": "c1", "relpath": "../outside.txt"},
                            allow_actions=True)
        (case / "binary.bin").write_bytes(b"\x00\x01\x02abc")
        with pytest.raises(ToolError, match="binary"):
            tools.call_tool(ctx, "read_case_file",
                            {"case": "c1", "relpath": "system/binary.bin"},
                            allow_actions=True)


class TestGenerateValidateFlow:
    def test_generate_validate_analyse(self, ctx, tmp_path):
        out = tools.call_tool(ctx, "generate_case", {"name": "mcp_cavity"}, allow_actions=True)
        assert out["validation"]["ok"] is True
        verdict = tools.call_tool(ctx, "validate_case", {"case": "mcp_cavity"}, allow_actions=False)
        assert verdict["ok"] is True
        listing = tools.call_tool(ctx, "list_case_files", {"case": "mcp_cavity"}, allow_actions=False)
        assert "system/controlDict" in listing["files"]
        config = tools.call_tool(ctx, "get_case_config", {"case": "mcp_cavity"}, allow_actions=False)
        assert config["config"]["name"] == "mcp_cavity"
        # nothing to analyse yet, but the error must be graceful
        with pytest.raises(ToolError, match="no solver log"):
            tools.call_tool(ctx, "analyze_case_log", {"case": "mcp_cavity"}, allow_actions=False)
        # duplicate name is refused
        with pytest.raises(ToolError, match="already exists"):
            tools.call_tool(ctx, "generate_case", {"name": "mcp_cavity"}, allow_actions=True)

    def test_write_case_file_backup_and_overwrite(self, ctx):
        tools.call_tool(ctx, "generate_case", {"name": "editme"}, allow_actions=True)
        out = tools.call_tool(ctx, "write_case_file",
                              {"case": "editme", "relpath": "system/customDict",
                               "content": "FoamFile {}\n"},
                              allow_actions=True)
        assert out["bytes"] > 0
        # refuses overwrite without consent
        with pytest.raises(ToolError, match="overwrite=true"):
            tools.call_tool(ctx, "write_case_file",
                            {"case": "editme", "relpath": "system/customDict",
                             "content": "changed"},
                            allow_actions=True)
        out = tools.call_tool(ctx, "write_case_file",
                              {"case": "editme", "relpath": "system/customDict",
                               "content": "changed", "overwrite": True},
                              allow_actions=True)
        assert out["backup"] and Path(out["backup"]).is_file()
        current = tools.call_tool(ctx, "read_case_file",
                                  {"case": "editme", "relpath": "system/customDict"},
                                  allow_actions=True)
        assert current["content"] == "changed"
        # escaping the case dir is refused
        with pytest.raises(ToolError, match="escapes"):
            tools.call_tool(ctx, "write_case_file",
                            {"case": "editme", "relpath": "../escape.txt", "content": "x"},
                            allow_actions=True)


class TestImportCaseZip:
    def test_import_zip_roundtrip(self, ctx, tmp_path):
        archive = tmp_path / "external.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("roundtrip/system/controlDict", "FoamFile\n{}\n")
            zf.writestr("roundtrip/0/U", "FoamFile\n{}\n")
        out = tools.call_tool(ctx, "import_case_zip",
                              {"zip_path": str(archive)}, allow_actions=True)
        assert out["case"] == "roundtrip"
        assert (ctx.workspace / "roundtrip" / "system" / "controlDict").is_file()
        listed = tools.call_tool(ctx, "list_case_files",
                                 {"case": "roundtrip"}, allow_actions=False)
        assert "system/controlDict" in listed["files"]


class TestRunOpenFoam:
    def test_allowlist_enforced_before_any_spawn(self, ctx):
        tools.call_tool(ctx, "generate_case", {"name": "allowtest"}, allow_actions=True)
        with pytest.raises(ToolError, match="allowlisted"):
            tools.call_tool(ctx, "run_openfoam",
                            {"case": "allowtest", "tool": "rm", "args": ["-rf", "/"]},
                            allow_actions=True)

    def test_run_writes_log_and_tail(self, ctx, monkeypatch):
        from openfoam_gui.core import runner as runner_module

        class FakeResult:
            returncode = 0
            timed_out = False
            stdout = "fake solver output\n"
            stderr = ""
        monkeypatch.setattr(runner_module, "run_quiet",
                            lambda argv, timeout_s, cwd: FakeResult())
        tools.call_tool(ctx, "generate_case", {"name": "runtest"}, allow_actions=True)
        out = tools.call_tool(ctx, "run_openfoam",
                              {"case": "runtest", "tool": "foamRun"},
                              allow_actions=True)
        assert out["returncode"] == 0
        assert out["argv"] == ["foamRun", "-solver", "incompressibleFluid"]
        log = Path(out["log_file"])
        assert log.is_file() and "fake solver output" in log.read_text()
        assert log.name == "log.foamRun"


def test_render_tool_result_truncates():
    big = {"blob": "x" * (tools.MAX_TOOL_RESULT_CHARS + 100)}
    text = tools.render_tool_result(big)
    assert text.endswith("… [truncated]")
    assert len(text) < tools.MAX_TOOL_RESULT_CHARS + 40
    assert '"blob": "' + "x" * 100 in text
