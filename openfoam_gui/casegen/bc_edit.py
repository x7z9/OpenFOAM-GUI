"""Surgical boundary-condition edits inside OpenFOAM field files.

Only the ``boundaryField`` section is rewritten; everything else (dimensions,
internalField, header) is preserved. Patch blocks being edited are re-rendered
with canonical 4-space indentation; untouched blocks are left byte-identical.
"""

from __future__ import annotations

import re
from pathlib import Path

from openfoam_gui.casegen.validator import _balanced_section

PATCH_RE = re.compile(r"^([ ]*)([A-Za-z_][\w.-]*)[ \t]*\n([ ]*)\{([^{}]*)\}", re.MULTILINE)


def apply_bc_edits(text: str, edits: dict[str, tuple[str, str | None]]) -> str:
    """Return *text* with boundaryField patch blocks replaced per *edits*."""
    spans = list(_balanced_section(text, "boundaryField", "{", "}"))
    if not spans:
        raise ValueError("no boundaryField block found")

    start, end = spans[0]
    head, middle, tail = text[:start], text[start:end], text[end:]

    def replace_patch(match: re.Match) -> str:
        indent, name = match.group(1), match.group(2)
        if name not in edits:
            return match.group(0)
        new_type, new_value = edits[name]
        body_indent = indent + "    "
        lines = [f"{indent}{name}", f"{indent}{{"]
        lines.append(f"{body_indent}type            {new_type};")
        if new_value is not None and new_value != "":
            value = new_value.strip()
            if not value.startswith(("uniform", "nonuniform")):
                value = f"uniform {value}"
            lines.append(f"{body_indent}value           {value};")
        lines.append(f"{indent}}}")
        return "\n".join(lines)

    new_middle = PATCH_RE.sub(replace_patch, middle)
    return head + new_middle + tail


def unmatched_patches(text: str, edits: dict[str, tuple[str, str | None]]) -> list[str]:
    found = {m.group(2) for m in PATCH_RE.finditer(text)}
    return [name for name in edits if name not in found]


def apply_bc_edits_to_file(path: str | Path, edits: dict[str, tuple[str, str | None]]) -> None:
    file_path = Path(path)
    original = file_path.read_text(encoding="utf-8")
    missing = unmatched_patches(original, edits)
    if missing:
        raise ValueError(f"patches not found in {file_path.name}: {', '.join(missing)}")
    new_text = apply_bc_edits(original, edits)
    if new_text != original:
        backup = file_path.with_suffix(file_path.suffix + ".bak")
        backup.write_text(original, encoding="utf-8")
        file_path.write_text(new_text, encoding="utf-8")


def read_boundary_bcs(field_path: str | Path) -> dict[str, tuple[str, str | None]]:
    """Read current (type, value|None) per patch from a field file."""
    from openfoam_gui.casegen.validator import _parse_boundary_field

    text = Path(field_path).read_text(encoding="utf-8", errors="replace")
    raw = _parse_boundary_field(text)
    result: dict[str, tuple[str, str | None]] = {}
    for patch, entry in raw.items():
        result[patch] = (entry.get("type", "zeroGradient"), entry.get("value"))
    return result
