"""Unit tests for the bundled Case Generator (masterclass) web assets and ZIP import.

Runs fully offline. The bundled static export itself is exercised over a real
loopback socket — the same mechanism the GUI uses.
"""

from __future__ import annotations

import os
import stat
import zipfile
from pathlib import Path

import pytest

from openfoam_gui.core import casezip, webassets


# ---------------------------------------------------------------------------
# web assets
# ---------------------------------------------------------------------------
class TestMasterclassAssets:
    def test_bundled_export_present_and_identified(self):
        assert webassets.masterclass_available()
        info = webassets.build_info()
        assert info is not None
        assert info.get("source_repo", "").endswith("openfoam-case-generator")
        assert len(str(info.get("source_commit", ""))) >= 7

    def test_missing_bundle_reports_unavailable(self, tmp_path, monkeypatch):
        monkeypatch.setattr(webassets, "masterclass_dir", lambda: tmp_path / "nope")
        assert not webassets.masterclass_available()
        assert webassets.build_info() is None

    def test_local_server_serves_generator_offline(self):
        httpd, url = webassets.start_local_server()
        try:
            ok, details = webassets.health_check(url, timeout_s=5.0)
            assert ok, details
            assert "200" in details
        finally:
            webassets.stop_local_server(httpd)

    def test_health_check_fails_closed(self):
        ok, details = webassets.health_check("http://127.0.0.1:9/", timeout_s=0.5)
        assert not ok
        assert "unreachable" in details

    def test_server_refuses_missing_directory(self, tmp_path):
        with pytest.raises(RuntimeError, match="not found"):
            webassets.start_local_server(tmp_path / "missing")


# ---------------------------------------------------------------------------
# ZIP import
# ---------------------------------------------------------------------------
def _write_case_zip(path: Path, prefix: str = "cavity-2026-11-29/", root_files: bool = False) -> Path:
    entries = {
        "system/controlDict": "FoamFile\n{\n    version 2.0;\n}\napplication  foamRun;\n",
        "system/fvSchemes": "FoamFile\n{\n}\n",
        "constant/polyMesh/blockMeshDict": "FoamFile\n{\n}\n",
        "0/U": "FoamFile\n{\n}\n",
        "Allrun": "#!/bin/bash\nfoamRun\n",
    }
    with zipfile.ZipFile(path, "w") as zf:
        for rel, content in entries.items():
            name = rel if root_files else prefix + rel
            info = zipfile.ZipInfo(name)
            if rel == "Allrun":
                info.external_attr = (0o755 & 0xFFFF) << 16 | 0o100000 << 16
            zf.writestr(info, content)
    return path


class TestImportCaseZip:
    def test_prefixed_case_zip_roundtrip(self, tmp_path):
        archive = _write_case_zip(tmp_path / "case.zip")
        case = casezip.import_case_zip(archive, tmp_path / "ws")
        assert case == (tmp_path / "ws" / "cavity-2026-11-29").resolve()
        assert (case / "system" / "controlDict").is_file()
        # other files came along
        assert (case / "0" / "U").is_file()
        # All* script kept its executable bit on POSIX
        if os.name != "nt":
            mode = stat.S_IMODE(os.stat(case / "Allrun").st_mode)
            assert mode & 0o111, oct(mode)

    def test_flat_case_zip_uses_archive_stem(self, tmp_path):
        archive = _write_case_zip(tmp_path / "my-case.zip", root_files=True)
        case = casezip.import_case_zip(archive, tmp_path / "ws2")
        assert case.name == "my-case"
        assert (case / "system" / "controlDict").is_file()

    def test_existing_folder_is_not_clobbered(self, tmp_path):
        archive = _write_case_zip(tmp_path / "case.zip")
        ws = tmp_path / "ws"
        (ws / "cavity-2026-11-29").mkdir(parents=True)
        (ws / "cavity-2026-11-29" / "keep.txt").write_text("keep")
        case = casezip.import_case_zip(archive, ws)
        assert case.name == "cavity-2026-11-29-2"
        assert (ws / "cavity-2026-11-29" / "keep.txt").is_file()

    def test_path_traversal_is_refused(self, tmp_path):
        archive = tmp_path / "evil.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("cavity/system/controlDict", "FoamFile\n")
            zf.writestr("cavity/../../escape.txt", "pwned")
        with pytest.raises(RuntimeError, match="traversal|unsafe"):
            casezip.import_case_zip(archive, tmp_path / "ws")
        assert not (tmp_path / "escape.txt").exists()

    def test_absolute_path_is_refused(self, tmp_path):
        archive = tmp_path / "abs.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("/tmp/abs-escape.txt", "pwned")  # noqa: S108 — zip member name, not a real fs path
        with pytest.raises(RuntimeError, match="unsafe"):
            casezip.import_case_zip(archive, tmp_path / "ws")

    def test_symlink_entry_is_refused(self, tmp_path):
        archive = tmp_path / "link.zip"
        info = zipfile.ZipInfo("cavity/system/controlDict")
        info.external_attr = (stat.S_IFLNK & 0o170000) << 16
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("cavity/Allrun", "#!/bin/bash\n")
            zf.writestr(info, "/etc/passwd")
        with pytest.raises(RuntimeError, match="symlink"):
            casezip.import_case_zip(archive, tmp_path / "ws")

    def test_non_case_zip_is_refused(self, tmp_path):
        archive = tmp_path / "notes.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("readme.txt", "hello")
        with pytest.raises(RuntimeError, match="controlDict"):
            casezip.import_case_zip(archive, tmp_path / "ws")

    def test_failed_import_cleans_up(self, tmp_path):
        archive = tmp_path / "evil.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("cavity/../escape.txt", "pwned")
            zf.writestr("cavity/system/controlDict", "ok")
        ws = tmp_path / "ws"
        with pytest.raises(RuntimeError):
            casezip.import_case_zip(archive, ws)
        # nothing partial left behind
        assert not (ws / "cavity").exists() or not any((ws / "cavity").iterdir())
