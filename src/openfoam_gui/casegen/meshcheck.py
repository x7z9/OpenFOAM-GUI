"""Parser for ``checkMesh`` output (Foundation v14)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_CELLS_RE = re.compile(r"^\s*cells:\s*([0-9]+)", re.MULTILINE)
_POINTS_RE = re.compile(r"^\s*points:\s*([0-9]+)", re.MULTILINE)
_FACES_RE = re.compile(r"^\s*faces:\s*([0-9]+)", re.MULTILINE)
_ASPECT_RE = re.compile(r"Max aspect ratio\s*=\s*([0-9.eE+-]+)")
_NONORTHO_RE = re.compile(r"(?:Max\s+non-orthogonality|non-orthogonality\s+Max)[:\s=]+([0-9.eE+-]+)")
_SKEWNESS_RE = re.compile(r"Max skewness\s*=\s*([0-9.eE+-]+)")
_TWIST_RE = re.compile(r"Max twist\s*=\s*([0-9.eE+-]+)")
_FAILED_RE = re.compile(r"Failed\s+([0-9]+)\s+mesh checks?\.")
_MESH_OK_RE = re.compile(r"Mesh OK\.")


@dataclass
class MeshQuality:
    n_cells: int | None = None
    n_points: int | None = None
    n_faces: int | None = None
    max_aspect_ratio: float | None = None
    max_non_orthogonality: float | None = None
    max_skewness: float | None = None
    max_twist: float | None = None
    mesh_ok: bool | None = None
    failed_checks: int = 0
    messages: list[str] = field(default_factory=list)

    @property
    def is_acceptable(self) -> bool:
        if self.failed_checks > 0 or self.mesh_ok is False:
            return False
        if self.max_non_orthogonality is not None and self.max_non_orthogonality > 70.0:
            return False
        return not (self.max_skewness is not None and self.max_skewness > 4.0)


def parse_checkmesh(text: str) -> MeshQuality:
    quality = MeshQuality()
    if m := _CELLS_RE.search(text):
        quality.n_cells = int(m.group(1))
    if m := _POINTS_RE.search(text):
        quality.n_points = int(m.group(1))
    if m := _FACES_RE.search(text):
        quality.n_faces = int(m.group(1))
    if m := _ASPECT_RE.search(text):
        quality.max_aspect_ratio = float(m.group(1))
    if m := _NONORTHO_RE.search(text):
        quality.max_non_orthogonality = float(m.group(1))
    if m := _SKEWNESS_RE.search(text):
        quality.max_skewness = float(m.group(1))
    if m := _TWIST_RE.search(text):
        quality.max_twist = float(m.group(1))
    if m := _FAILED_RE.search(text):
        quality.failed_checks = int(m.group(1))
    if _MESH_OK_RE.search(text):
        quality.mesh_ok = True
    elif quality.failed_checks:
        quality.mesh_ok = False

    for line in text.splitlines():
        lowered = line.strip().lower()
        if lowered.startswith((">>> ", "warning:")) or "***" in lowered:
            quality.messages.append(line.strip())
    return quality
