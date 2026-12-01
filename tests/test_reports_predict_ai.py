"""Unit tests for the new core modules: reports, predict, ai, toolcheck probes.

Everything runs against synthetic logs/case trees in tmp dirs — no OpenFOAM,
no network, no elevation. The ML tests train on trivially learnable synthetic
data; they verify the plumbing (dataset build → train → save → load → predict),
not physical insight.
"""

from __future__ import annotations

import json
import math
import os
import stat
from pathlib import Path

import pytest

from openfoam_gui.casegen.logparse import parse_log_text
from openfoam_gui.core import ai as ai_mod
from openfoam_gui.core import predict, reports, toolcheck
from openfoam_gui.core.ai import AIConfig, ChatMessage, build_case_context, load_config, save_config


def ai_chat(*args, **kwargs):
    return ai_mod.chat(*args, **kwargs)

ALL_FIELDS = ("Ux", "Uy", "Uz", "p", "k", "epsilon", "omega", "nut")


def _make_log(steps: int = 12, base: float = 0.5, cells: int | None = 12000,
              exec_time: float = 123.0, fields=ALL_FIELDS, end: bool = True) -> str:
    lines = []
    if cells is not None:
        lines.append(f"cells {cells}")
    for i in range(steps):
        t = (i + 1) * 0.01
        lines.append(f"Time = {t:g}")
        res = base * (0.6 ** i)
        for field in fields:
            lines.append(
                f"smoothSolver:  Solving for {field}, Initial residual = {res:.4g}, "
                f"Final residual = {res * 1e-6:.4g}, No Iterations 3"
            )
        lines.append(f"Courant Number mean: 0.05 max: {0.3 + 0.01 * i:.4f}")
        lines.append(
            f"time step continuity errors : sum local = 1e-06, "
            f"global = 1e-09, cumulative = {3.2e-07 + i * 1e-08:.3g}"
        )
    lines.append(f"ExecutionTime = {exec_time} s")
    lines.append(f"ClockTime = {exec_time + 5} s")
    if end:
        lines.append("End")
    return "\n".join(lines) + "\n"


def _make_workspace(tmp_path: Path, n_runs: int = 12, field_swap: bool = False) -> Path:
    """Create n_runs fake cases under tmp_path/workspace with correlated data."""
    ws = tmp_path / "workspace"
    for i in range(n_runs):
        case = ws / f"case-{i:02d}"
        (case / "logs").mkdir(parents=True)
        base = 0.2 + 0.13 * i          # initial residual correlates with exec time
        exec_time = 50.0 + 25.0 * i    # perfectly learnable from nothing, but sane
        fields = ("Ux", "p") if (field_swap and i % 2 == 0) else ALL_FIELDS
        (case / "logs" / "run-1.log").write_text(
            _make_log(steps=12, base=base, cells=10000 + 1000 * i, exec_time=exec_time, fields=fields),
            encoding="utf-8",
        )
    return ws


# --------------------------------------------------------------------------
# logparse (regression: prefixed force-coefficients lines)
# --------------------------------------------------------------------------
class TestForceCoeffs:
    def test_prefixed_force_coeff_line_parses(self):
        log = parse_log_text(
            "Time = 1\n"
            "forces::Cd = 0.48\n"
            "forces::Cl = -0.21\n"
        )
        step = log.steps[0]
        assert step.force_coeffs["Cd"] == pytest.approx(0.48)
        assert step.force_coeffs["Cl"] == pytest.approx(-0.21)


# --------------------------------------------------------------------------
# reports.py
# --------------------------------------------------------------------------
class TestReports:
    def test_collect_run_samples_and_dataset(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=3)
        samples = reports.collect_run_samples(ws)
        assert len(samples) == 3
        for s in samples:
            assert s.early_window_complete
            assert s.n_steps == 12
            assert s.ended_ok
            assert set(s.fields) == set(ALL_FIELDS)
            assert s.exec_time_s is not None

        result = reports.build_ml_dataset(ws)
        assert result["n_runs"] == 3
        assert result["n_series_rows"] > 0  # long format, one row per (run, time level)
        runs_csv = Path(result["runs_csv"])
        series_csv = Path(result["series_csv"])
        assert runs_csv.exists() and series_csv.exists()
        header = runs_csv.read_text().splitlines()[0]
        assert "exec_time_s" in header and "n_steps" in header

    def test_export_case_csvs(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=1)
        case = ws / "case-00"
        paths = reports.export_case_csvs(case)
        names = {p.name for p in paths}
        assert "residuals.csv" in names
        assert "runtime.csv" in names
        res_csv = (case / "reports" / "residuals.csv").read_text().splitlines()
        assert "time" in res_csv[0] and "Ux_initial" in res_csv[0]

    def test_export_without_logs_writes_nothing(self, tmp_path):
        case = tmp_path / "empty"
        case.mkdir()
        assert reports.export_case_csvs(case) == []

    def test_html_report_is_self_contained(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=1)
        case = ws / "case-00"
        path = reports.generate_html_report(case)
        html = path.read_text(encoding="utf-8")
        assert path.suffix == ".html"
        assert "base64" in html  # images embedded, not linked
        assert "case-00" in html
        assert "http://" not in html.split("<", 1)[0]  # no external refs in head

    def test_vector_from_names_none_when_incomplete(self, tmp_path):
        # truncate the log to fewer than EARLY_STEPS time levels
        log = parse_log_text("Time = 0.01\nsmoothSolver:  Solving for Ux, Initial residual = 0.1, Final residual = 1e-7, No Iterations 2\n")
        from openfoam_gui.core.reports import RunSample

        sample = RunSample(case="x", log="x", n_steps=1, ended_ok=False, fields=["Ux"],
                           times=[0.01], exec_time_s=None, clock_time_s=None, max_courant=None,
                           cells=None, initial=log.steps and [{f: r.initial for f, r in log.steps[0].residuals.items()}] or [],
                           finals={})
        assert sample.early_window_complete is False
        assert reports.vector_from_names(sample, ["cells"]) is None


# --------------------------------------------------------------------------
# predict.py
# --------------------------------------------------------------------------
class TestPredict:
    def test_train_refuses_insufficient_data(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=4)
        with pytest.raises(RuntimeError, match="Not enough usable runs"):
            predict.train_model(ws, "exec_time_s")

    def test_train_save_load_predict_roundtrip(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=14)
        result = predict.train_model(ws, "exec_time_s")
        assert result.n_samples == 14
        assert result.model_path.exists()
        assert result.model_path.suffix == ".json"
        payload = json.loads(result.model_path.read_text())
        assert payload["format"] == predict.MODEL_FORMAT
        assert "api_key" not in payload  # never secrets

        models = predict.list_models(ws)
        assert [m.target for m in models] == ["exec_time_s"]

        sample = reports.collect_run_samples(ws)[-1]
        value = predict.predict_with_model(result.model_path, sample)
        assert math.isfinite(value)
        assert 0 < value < 10000

    def test_unknown_target_rejected(self, tmp_path):
        with pytest.raises(ValueError):
            predict.train_model(tmp_path, "not_a_target")

    def test_all_targets_train(self, tmp_path):
        ws = _make_workspace(tmp_path, n_runs=14)
        for target in predict.TARGETS:
            predict.train_model(ws, target)
        models = predict.list_models(ws)
        assert len(models) == len(predict.TARGETS)

    def test_mixed_field_layouts_are_imputed(self, tmp_path):
        # alternate Ux-p and U-p layouts: the model must still train (imputed), never crash
        ws = _make_workspace(tmp_path, n_runs=14, field_swap=True)
        result = predict.train_model(ws, "exec_time_s")
        assert result.n_samples >= predict.MIN_SAMPLES


# --------------------------------------------------------------------------
# ai.py — configuration, key storage, payload building (network fully mocked)
# --------------------------------------------------------------------------
class TestAIConfig:
    def test_ollama_needs_no_key(self):
        assert AIConfig(provider="ollama", model="llama3.2").configured

    def test_openai_needs_key(self):
        assert not AIConfig(provider="openai", model="gpt-4o-mini").configured
        assert AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-test").configured

    def test_custom_needs_base_url(self):
        assert not AIConfig(provider="custom", model="m").configured
        assert AIConfig(provider="custom", model="m", base_url="http://127.0.0.1:8080/v1").configured

    def test_env_key_wins_over_stored(self, monkeypatch):
        monkeypatch.setenv("OPENFOAM_GUI_AI_KEY", "sk-env")
        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-stored")
        assert cfg.effective_key == "sk-env"

    def test_save_and_load_config_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.setattr("openfoam_gui.core.settings.config_dir", lambda: tmp_path)
        cfg = AIConfig(provider="groq", model="llama-3.3-70b-versatile",
                       base_url="", api_key="sk-secret", include_context=True)
        save_config(cfg)
        path = tmp_path / "ai_secrets.json"
        assert path.exists()
        import sys
        if not sys.platform.startswith(("win", "cygwin", "msys")):
            mode = stat.S_IMODE(os.stat(path).st_mode)
            assert mode == 0o600, oct(mode)
        raw = json.loads(path.read_text())
        assert raw["api_key"] == "sk-secret"
        loaded = load_config()
        assert loaded.api_key == "sk-secret"
        assert loaded.provider == "groq"
        assert loaded.include_context is True

    def test_unreadable_secrets_file_starts_unconfigured(self, tmp_path, monkeypatch):
        monkeypatch.setattr("openfoam_gui.core.settings.config_dir", lambda: tmp_path)
        (tmp_path / "ai_secrets.json").write_text("{not json", encoding="utf-8")
        cfg = load_config()
        assert cfg.provider == "ollama" and cfg.api_key == ""  # default = local assistant, no key

    def test_build_case_context_bounds_length(self):
        text = build_case_context({f"key{i}": "x" * 100 for i in range(500)})
        assert len(text) <= 6100


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class TestAIChat:
    def _capture(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout=None, context=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["payload"] = json.loads(req.data.decode())
            if "messages" in captured["payload"] and "max_tokens" in captured["payload"]:
                if "system" in captured["payload"]:
                    captured["shape"] = "anthropic"
                    return _FakeResponse({"content": [{"type": "text", "text": "OK-reply"}]})
                captured["shape"] = "openai"
                return _FakeResponse({"choices": [{"message": {"role": "assistant", "content": "OK-reply"}}]})
            raise AssertionError("unexpected payload")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        return captured

    def test_openai_payload_has_system_and_single_user_message(self, monkeypatch):
        captured = self._capture(monkeypatch)
        cfg = AIConfig(provider="openai", model="gpt-4o-mini", api_key="sk-x")
        history = [ChatMessage("user", "first question"), ChatMessage("assistant", "first answer")]
        reply = __import__("openfoam_gui.core.ai", fromlist=["chat"]).chat(cfg, history, "second question")
        assert reply == "OK-reply"
        messages = captured["payload"]["messages"]
        assert messages[0]["role"] == "system"
        assert [m["role"] for m in messages[1:]] == ["user", "assistant", "user"]
        assert messages[-1]["content"] == "second question"
        assert captured["headers"]["Authorization"] == "Bearer sk-x"

    def test_anthropic_payload_native_messages_api(self, monkeypatch):
        captured = self._capture(monkeypatch)
        cfg = AIConfig(provider="anthropic", model="claude-haiku-4-5-20251001", api_key="ant-key")
        reply = __import__("openfoam_gui.core.ai", fromlist=["chat"]).chat(
            cfg, [], "hello", case_context="case context here")
        assert reply == "OK-reply"
        assert captured["shape"] == "anthropic"
        assert captured["url"].endswith("/messages")
        assert captured["payload"]["system"].startswith("You are a senior CFD engineer")
        assert "case context here" in captured["payload"]["system"]
        assert captured["headers"]["X-api-key"] == "ant-key"
        assert captured["payload"]["messages"] == [{"role": "user", "content": "hello"}]

    def test_chat_refuses_when_unconfigured(self):
        with pytest.raises(RuntimeError, match="not configured"):
            __import__("openfoam_gui.core.ai", fromlist=["chat"]).chat(
                AIConfig(provider="openai", model="gpt-4o-mini"), [], "hi")


class TestAzureAndDefaults:
    def test_fresh_install_default_is_local_assistant(self):
        cfg = AIConfig()
        assert cfg.provider == "ollama"
        assert cfg.configured  # no key required — ready by default

    def test_azure_requires_url_key_and_model(self):
        base = "https://res.openai.azure.com/openai/deployments/dep"
        assert not AIConfig(provider="azure", base_url=base, model="gpt-4o-mini").configured
        cfg = AIConfig(provider="azure", base_url=base, model="gpt-4o-mini", api_key="azure-key")
        assert cfg.configured
        assert not AIConfig(provider="azure", base_url="", model="gpt-4o-mini",
                            api_key="azure-key").configured

    def test_custom_endpoint_works_without_key(self):
        cfg = AIConfig(provider="custom", base_url="http://127.0.0.1:8080/v1", model="my-local-model")
        assert cfg.configured  # llama.cpp/vLLM style: no key required

    def test_azure_payload_uses_api_key_header_and_api_version(self, monkeypatch):
        captured = {}

        def fake_urlopen(req, timeout=None, context=None):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["payload"] = json.loads(req.data.decode())
            return _FakeResponse({"choices": [{"message": {"role": "assistant", "content": "azure-ok"}}]})

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        cfg = AIConfig(provider="azure",
                       base_url="https://res.openai.azure.com/openai/deployments/dep",
                       model="gpt-4o-mini", api_key="azure-key")
        reply = ai_chat(cfg, [], "hello")
        assert reply == "azure-ok"
        assert f"api-version={ai_mod.AZURE_API_VERSION}" in captured["url"]
        assert captured["url"].startswith("https://res.openai.azure.com/openai/deployments/dep/")
        assert captured["headers"].get("api-key") == "azure-key"
        assert captured["headers"].get("authorization") is None
        assert captured["payload"]["messages"][-1] == {"role": "user", "content": "hello"}


class TestQuickConnect:
    def test_missing_ollama_raises_actionable_error(self, monkeypatch):
        monkeypatch.setattr(ai_mod, "ollama_binary", lambda: None)
        with pytest.raises(RuntimeError, match="not installed"):
            ai_mod.quick_connect()

    def test_happy_path_model_already_pulled(self, monkeypatch):
        monkeypatch.setattr(ai_mod, "ollama_binary", lambda: "/usr/bin/ollama")
        monkeypatch.setattr(ai_mod, "ollama_status",
                            lambda model, timeout_s=3.0: {
                                "installed": True, "running": True,
                                "model_pulled": True, "models": [model], "error": ""})

        def boom(*a, **k):
            raise AssertionError("subprocess.run must not run when the model is already pulled")

        monkeypatch.setattr(ai_mod.subprocess, "run", boom)
        monkeypatch.setattr(ai_mod, "ollama_smoke", lambda model, timeout_s=15.0: "OK")
        result = ai_mod.quick_connect("llama3.2")
        assert result["model"] == "llama3.2"
        assert result["base_url"].endswith(":11434/v1")
        assert result["smoke_reply"] == "OK"

    def test_pulls_model_when_missing(self, monkeypatch):
        monkeypatch.setattr(ai_mod, "ollama_binary", lambda: "/usr/bin/ollama")
        monkeypatch.setattr(ai_mod, "ollama_status",
                            lambda model, timeout_s=3.0: {
                                "installed": True, "running": True,
                                "model_pulled": False, "models": [], "error": ""})
        calls = []

        class _Proc:
            returncode = 0
            stdout = "pulled"
            stderr = ""

        monkeypatch.setattr(ai_mod.subprocess, "run",
                            lambda argv, **kw: calls.append(argv) or _Proc())
        monkeypatch.setattr(ai_mod, "ollama_smoke", lambda model, timeout_s=15.0: "OK")
        ai_mod.quick_connect("llama3.2")
        assert calls == [["/usr/bin/ollama", "pull", "llama3.2"]]

    def test_failed_pull_raises(self, monkeypatch):
        monkeypatch.setattr(ai_mod, "ollama_binary", lambda: "/usr/bin/ollama")
        monkeypatch.setattr(ai_mod, "ollama_status",
                            lambda model, timeout_s=3.0: {
                                "installed": True, "running": True,
                                "model_pulled": False, "models": [], "error": ""})

        class _Proc:
            returncode = 1
            stdout = ""
            stderr = "manifests/ns: file not found"

        monkeypatch.setattr(ai_mod.subprocess, "run", lambda argv, **kw: _Proc())
        with pytest.raises(RuntimeError, match="pull"):
            ai_mod.quick_connect("llama3.2")

    def test_server_not_starting_raises(self, monkeypatch):
        monkeypatch.setattr(ai_mod, "ollama_binary", lambda: "/usr/bin/ollama")
        monkeypatch.setattr(ai_mod, "start_ollama_server", lambda: None)
        monkeypatch.setattr(ai_mod, "ollama_status",
                            lambda model, timeout_s=3.0: {
                                "installed": True, "running": False,
                                "model_pulled": False, "models": [], "error": "conn refused"})
        monkeypatch.setattr(ai_mod.time, "sleep", lambda s: None)

        class _Mono:
            def __init__(self):
                self.t = 0.0

            def __call__(self):
                self.t += 6.0  # jump past the 15s deadline in a few iterations
                return self.t

        monkeypatch.setattr(ai_mod.time, "time", _Mono())
        with pytest.raises(RuntimeError, match="server did not come up"):
            ai_mod.quick_connect("llama3.2")


# --------------------------------------------------------------------------
# toolcheck probes (no elevation, no network)
# --------------------------------------------------------------------------
class TestToolCheck:
    def test_probe_script_covers_every_spec(self):
        script = toolcheck.probe_script()
        for group in toolcheck.ALL_GROUPS:
            for spec in group:
                assert spec.key in script

    def test_parse_probe_output_found_missing_and_dpkg(self):
        out = (
            "CHECK blockMesh /opt/openfoam14/platforms/linux64GccDPInt32Opt/bin/blockMesh\n"
            "CHECK paraview MISSING\n"
            "CHECK libopenmpi-dev ii\n"
            "CHECK libmetis-dev pd\n"
        )
        statuses = toolcheck.parse_probe_output(out)
        assert statuses["blockMesh"].found
        assert not statuses["paraview"].found
        assert statuses["libopenmpi-dev"].found
        assert not statuses["libmetis-dev"].found

    def test_missing_apt_packages_collects_only_missing(self):
        from openfoam_gui.core.toolcheck import ToolCheckReport, ToolStatus

        report = ToolCheckReport(
            target_label="linux",
            statuses={"paraview": ToolStatus("paraview", True, "/usr/bin/paraview"),
                      "gnuplot": ToolStatus("gnuplot", False, "not installed")},
        )
        assert toolcheck.missing_apt_packages(toolcheck.EXTERNAL_TOOLS, report) == ["gmsh", "gnuplot-nox"]


# --------------------------------------------------------------------------
# venv paths (no interpreter invocations)
# --------------------------------------------------------------------------
class TestVenv:
    def test_venv_layout(self, tmp_path):
        from openfoam_gui.core import venv

        assert venv.venv_path(tmp_path) == tmp_path / ".venv"
        assert venv.interpreter_path(tmp_path / ".venv").name in {"python", "python.exe"}
        info = venv.venv_info(tmp_path)  # missing venv → no subprocess spawn
        assert not info.exists
        assert str(tmp_path / ".venv") in str(info.path)

    def test_pkg_specs_cover_the_requested_set(self):
        from openfoam_gui.core.venv import PKG_SPECS

        names = {name for name, _why, _optional in PKG_SPECS}
        assert {"numpy", "matplotlib", "pandas", "scikit-learn", "scipy", "pyvista"} <= names
