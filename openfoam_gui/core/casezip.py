"""Safe import of case ZIPs produced by the bundled Case Generator.

Mirrors the safety model of the upstream packer (fflate-based, deterministic,
path-traversal-proof):

* absolute paths, Windows drive letters, UNC roots, control characters,
  empty/``.``/``..`` segments and Windows reserved device names are rejected;
* total uncompressed size and file count are capped;
* symlink entries are refused;
* files are only ever written inside the chosen workspace;
* scripts named ``All*`` (Allrun/Allclean/…) keep their executable bit.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import zipfile
from pathlib import Path

MAX_FILES = 500
MAX_TOTAL_BYTES = 64 * 1024 * 1024  # 64 MB uncompressed
MAX_PATH_LENGTH = 255
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _unsafe_reason(name: str) -> str | None:
    if _CONTROL.search(name):
        return "control characters in path"
    p = name.replace("\\", "/").strip()
    if not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return f"unsafe absolute path: {name!r}"
    if len(p) > MAX_PATH_LENGTH:
        return f"path too long: {name!r}"
    for seg in p.split("/"):
        if seg in ("", "."):
            return f"empty/dot segment in path: {name!r}"
        if seg == "..":
            return f"path traversal: {name!r}"
        if _RESERVED.match(seg):
            return f"reserved device name {seg!r} in path: {name!r}"
    return None


def _split_root(names: list[str]) -> tuple[str, str] | None:
    """Return (root_prefix, case_root_in_zip) for a well-formed case ZIP.

    Upstream zips prefix everything with a ``<slug>/`` directory. Flat case zips
    (system/… at archive root) are also accepted. Returns None when no
    ``system/controlDict`` exists anywhere sensible.
    """
    files = [n for n in names if n and not n.endswith("/")]
    candidate = "system/controlDict"
    if candidate in files:  # flat case ZIP: archive root is the case root
        return "", ""
    prefix = f"/{candidate}"
    for n in files:
        if n.endswith(prefix):
            root = n[: -len(prefix)].rstrip("/")
            if "/" not in root:  # exactly one top-level folder (the slug)
                return root + "/", root
    return None


def import_case_zip(zip_path: str | Path, workspace: str | Path) -> Path:
    """Extract a generator ZIP into ``workspace``; return the case root path.

    Raises RuntimeError (never writes a partial, unsafe tree knowingly — any
    failure aborts and best-effort cleans the target).
    """
    zip_path = Path(zip_path)
    workspace = Path(workspace)
    if not zip_path.is_file():
        raise RuntimeError(f"File not found: {zip_path}")

    target: Path | None = None
    try:
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            files = [i for i in infos if not i.is_dir()]
            if not files:
                raise RuntimeError("The ZIP is empty.")
            if len(files) > MAX_FILES:
                raise RuntimeError(f"Too many files in ZIP ({len(files)} > {MAX_FILES}).")
            total = sum(i.file_size for i in files)
            if total > MAX_TOTAL_BYTES:
                raise RuntimeError(
                    f"ZIP uncompressed size {total / 1e6:.1f} MB exceeds "
                    f"the {MAX_TOTAL_BYTES / 1e6:.0f} MB limit."
                )
            for info in infos:
                reason = _unsafe_reason(info.filename)
                if reason:
                    raise RuntimeError(f"Refusing unsafe ZIP member {info.filename!r}: {reason}")
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise RuntimeError(f"Refusing symlink entry in ZIP: {info.filename!r}")

            names = [i.filename.replace("\\", "/") for i in infos]
            split = _split_root(names)
            if split is None:
                raise RuntimeError(
                    "No system/controlDict found in the ZIP — this does not look like an OpenFOAM case."
                )
            prefix, case_rel = split
            folder = case_rel if case_rel else Path(zip_path).stem
            folder = re.sub(r"[^A-Za-z0-9._-]+", "-", folder).strip("-") or "case"

            base = (workspace / folder).resolve()
            workspace_resolved = workspace.resolve()
            if workspace_resolved not in base.parents and base != workspace_resolved:
                raise RuntimeError("Resolved target escapes the workspace.")
            target = base
            suffix = 2
            while target.exists() and any(target.iterdir()):
                target = workspace_resolved / f"{folder}-{suffix}"
                suffix += 1
            target.mkdir(parents=True, exist_ok=True)

            for info in files:
                rel = info.filename.replace("\\", "/")
                if prefix and rel.startswith(prefix):
                    rel = rel[len(prefix):]
                rel = rel.lstrip("/")
                if not rel:
                    continue
                dest = (target / rel).resolve()
                if target not in dest.parents and dest != target:
                    raise RuntimeError(f"Refusing to write outside the target directory: {rel!r}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        dst.write(chunk)
                name = dest.name
                if name.startswith("All"):
                    with contextlib.suppress(OSError):
                        if os.name != "nt":
                            os.chmod(dest, 0o755)  # noqa: S103 — All* run scripts are meant to be executable

        if not (target / "system" / "controlDict").is_file():
            raise RuntimeError("Extracted tree has no system/controlDict — not a complete case.")
        return target
    except Exception:
        if target is not None and target.is_dir():
            import shutil
            shutil.rmtree(target, ignore_errors=True)
        raise

