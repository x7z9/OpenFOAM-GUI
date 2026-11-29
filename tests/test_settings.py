"""Settings persistence and corruption recovery tests."""

from __future__ import annotations

import json

from openfoam_gui.core.settings import Settings, SettingsStore, add_recent_case


def test_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    settings = Settings(workspace="ws", default_cores=8, job_timeout_s=1234)
    store.save(settings)
    loaded = store.load()
    assert loaded.workspace == "ws"
    assert loaded.default_cores == 8
    assert loaded.job_timeout_s == 1234


def test_missing_file_returns_defaults(tmp_path):
    store = SettingsStore(tmp_path / "nope.json")
    loaded = store.load()
    assert loaded.default_cores >= 1
    assert loaded.job_timeout_s >= 30


def test_corrupt_file_is_backed_up_and_reset(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{ not valid json !!!", encoding="utf-8")
    store = SettingsStore(path)
    loaded = store.load()
    assert loaded.default_cores >= 1  # defaults, not a crash
    assert (tmp_path / "settings.corrupt.json").exists()


def test_unknown_keys_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"default_cores": 4, "nonsense": "drop me"}), encoding="utf-8")
    loaded = SettingsStore(path).load()
    assert loaded.default_cores == 4


def test_normalized_clamps_extremes(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"default_cores": 100000, "job_timeout_s": 1}), encoding="utf-8")
    loaded = SettingsStore(path).load()
    assert loaded.default_cores == 256
    assert loaded.job_timeout_s == 30


def test_recent_cases_move_to_front(tmp_path):
    settings = Settings(recent_cases=["/a", "/b"], max_recent=4)
    settings = add_recent_case(settings, "/b")
    assert settings.recent_cases[0] == "/b"
    settings = add_recent_case(settings, "/c")
    assert settings.recent_cases[0] == "/c"
    assert list(dict.fromkeys(settings.recent_cases)) == settings.recent_cases


def test_save_is_atomic_and_leaves_no_tmp(tmp_path):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings())
    assert not (tmp_path / "settings.tmp").exists()
    assert (tmp_path / "settings.json").exists()
