"""Command construction and argument validation tests."""

from __future__ import annotations

import pytest

from openfoam_gui.core.commands import (
    ALLOWED_TOOLS,
    ArgumentError,
    OpenFoamCommand,
    posix_invocation,
    validate_arg,
    validate_tool,
)


class TestArgValidation:
    def test_plain_value_ok(self):
        assert validate_arg("-np") == "-np"
        assert validate_arg("4") == "4"
        assert validate_arg("0.05") == "0.05"
        assert validate_arg("constant/polyMesh/points") == "constant/polyMesh/points"

    def test_rejects_empty(self):
        with pytest.raises(ArgumentError):
            validate_arg("")

    def test_rejects_empty_allowed_when_asked(self):
        assert validate_arg("", allow_empty=True) == ""

    @pytest.mark.parametrize("bad", ["\x00", "a\nb", "a\rb"])
    def test_rejects_control_chars(self, bad):
        with pytest.raises(ArgumentError):
            validate_arg(bad)

    def test_rejects_unknown_tool(self):
        with pytest.raises(ArgumentError):
            validate_tool("rm")
        with pytest.raises(ArgumentError):
            validate_tool("; rm -rf /")
        with pytest.raises(ArgumentError):
            validate_tool("bash")

    def test_known_tools_accepted(self):
        for tool in ("blockMesh", "checkMesh", "foamRun", "decomposePar", "reconstructPar", "mpirun"):
            assert validate_tool(tool) == tool

    def test_allowlist_has_no_shells_or_editors(self):
        for tool in ALLOWED_TOOLS:
            assert tool not in ("bash", "sh", "dash", "rm", "vi", "nano", "perl", "python")


class TestPosixInvocation:
    def test_linux(self):
        assert posix_invocation("echo hi", is_windows=False) == ["bash", "-lc", "echo hi"]

    def test_windows_without_distro(self):
        argv = posix_invocation("echo hi", is_windows=True, wsl_distro=None)
        assert argv == ["wsl.exe", "--", "bash", "-lc", "echo hi"]

    def test_windows_with_distro(self):
        argv = posix_invocation("echo hi", is_windows=True, wsl_distro="Ubuntu-24.04")
        assert argv == ["wsl.exe", "-d", "Ubuntu-24.04", "--", "bash", "-lc", "echo hi"]


class TestOpenFoamCommand:
    def test_script_sources_bashrc_and_execs(self):
        cmd = OpenFoamCommand("blockMesh", [])
        script = cmd.script()
        assert ". /opt/openfoam14/etc/bashrc" in script
        assert "exec blockMesh" in script

    def test_script_quotes_dangerous_args(self):
        cmd = OpenFoamCommand("checkMesh", ["-cells", "x; rm -rf /"])
        script = cmd.script()
        # shlex.quote must neutralise the semicolon — it stays one quoted token
        assert "'x; rm -rf /'" in script
        assert "x; rm -rf /" not in script.replace("'x; rm -rf /'", "")

    def test_argv_and_cwd_linux(self):
        cmd = OpenFoamCommand("foamRun", [], case_dir="/cases/cavity")
        argv, cwd = cmd.argv_and_cwd(is_windows=False)
        assert argv[:2] == ["bash", "-lc"]
        assert cwd == "/cases/cavity"

    def test_argv_and_cwd_windows_translates_path(self):
        cmd = OpenFoamCommand("foamRun", [], case_dir=r"C:\Users\cfd\case")
        argv, cwd = cmd.argv_and_cwd(is_windows=True)
        assert argv[0] == "wsl.exe"
        joined = " ".join(argv)
        assert "/mnt/c/Users/cfd/case" in joined
        assert cwd is None

    def test_refuses_unapproved_tool(self):
        with pytest.raises(ArgumentError):
            OpenFoamCommand("wget", ["http://example.invalid"]).script()

    def test_cd_prefix_added_for_wsl(self):
        cmd = OpenFoamCommand("foamRun", [], case_dir=r"C:\Users\cfd\case")
        argv, _ = cmd.argv_and_cwd(is_windows=True, wsl_distro="Ubuntu-24.04")
        assert argv == [
            "wsl.exe", "-d", "Ubuntu-24.04", "--", "bash", "-lc",
            "cd /mnt/c/Users/cfd/case && . /opt/openfoam14/etc/bashrc && exec foamRun",
        ]
