"""Generate a WiX v5 .wxs for the frozen PyInstaller bundle.

Usage:
    python packaging/make_wxs.py dist/openfoam-gui packaging/windows/Product.wxs \
        --version 1.1.0 --upgrade-code 7C9E7B7A-1E2A-4F8D-9B3E-2A9F3A5B6C01

One component per file WITHOUT explicit GUIDs — WiX v4/v5 auto-generates
them (Guid="*" is rejected as an illegal GUID). Installs per-user into %LocalAppData%\\Programs\\OpenFOAM GUI
with a Start Menu shortcut; uninstall/repair handled by Windows Installer.
"""

from __future__ import annotations

import argparse
import sys
import xml.sax.saxutils as sax
from pathlib import Path

TEMPLATE = """<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">
  <Package Name="OpenFOAM GUI" Manufacturer="OpenFOAM GUI contributors"
           Version="{version}" UpgradeCode="{upgrade_code}" Scope="perUser"
           Compressed="yes">
    <MajorUpgrade DowngradeErrorMessage="A newer version of OpenFOAM GUI is already installed." />
    <MediaTemplate EmbedCab="yes" />
    <Icon Id="openfoam.ico" SourceFile="{icon}" />
    <Property Id="ARPPRODUCTICON" Value="openfoam.ico" />
    <StandardDirectory Id="LocalAppDataFolder">
      <Directory Id="ProgramsFolder" Name="Programs">
        <Directory Id="INSTALLFOLDER" Name="OpenFOAM GUI">
{dirs}
        </Directory>
      </Directory>
    </StandardDirectory>
    <StandardDirectory Id="ProgramMenuFolder">
      <Directory Id="StartMenuAppFolder" Name="OpenFOAM GUI">
        <Component Id="StartMenuShortcut">
          <Shortcut Name="OpenFOAM GUI" Description="CFD case manager for OpenFOAM Foundation v14"
                    Target="[INSTALLFOLDER]openfoam-gui.exe" WorkingDirectory="INSTALLFOLDER"
                    Icon="openfoam.ico" />
          <RegistryValue Root="HKCU" Key="Software\\OpenFOAMGUI" Name="installed"
                        Type="integer" Value="1" KeyPath="yes" />
        </Component>
      </Directory>
    </StandardDirectory>
    <Feature Id="MainFeature" Title="OpenFOAM GUI" Level="1">
      <ComponentGroupRef Id="ProductComponents" />
      <ComponentRef Id="StartMenuShortcut" />
    </Feature>
  </Package>
</Wix>
"""


def esc(value: str) -> str:
    return sax.escape(value, {'"': "&quot;"})


def build(bundle: Path, out: Path, version: str, upgrade_code: str, icon: Path) -> None:
    bundle = bundle.resolve()
    if not (bundle / "openfoam-gui.exe").is_file():
        sys.exit(f"bundle looks wrong: {bundle} has no openfoam-gui.exe")

    # The bundle root goes directly into INSTALLFOLDER (no extra nested folder).
    lines: list[str] = []
    tree: dict[str, str] = {}  # rel dir (posix) -> directory id
    file_entries: list[tuple[str, str, str, str]] = []  # file id, name, source, dir id

    next_dir = 0
    next_file = 0

    def dir_id(rel: str) -> str:
        nonlocal next_dir
        if rel not in tree:
            tree[rel] = f"DIR_{next_dir}"
            next_dir += 1
        return tree[rel]

    for path in sorted(bundle.rglob("*")):
        rel = path.relative_to(bundle)
        parent_rel = rel.parent.as_posix() if rel.parent.as_posix() != "." else ""
        parent_id = "INSTALLFOLDER" if parent_rel == "" else dir_id(parent_rel)
        if path.is_dir():
            dir_id(rel.as_posix())
            continue
        if rel.suffix.lower() == ".pyc":
            continue
        next_file += 1
        fid = f"FIL_{next_file}"
        file_entries.append((fid, path.name, path.resolve().as_posix(), parent_id))

    # Emit directory elements (nested). Build children map.
    children: dict[str, list[str]] = {}
    dir_names: dict[str, str] = {}
    for rel, _did in tree.items():
        rp = Path(rel)
        parent = "" if rp.parent.as_posix() == "." else rp.parent.as_posix()
        children.setdefault(parent, []).append(rel)
        dir_names[rel] = rp.name

    def emit_dir(rel: str, indent: int) -> list[str]:
        pad = " " * indent
        did = tree[rel]
        out_lines = [f'{pad}<Directory Id="{did}" Name="{esc(dir_names[rel])}">']
        for child in sorted(children.get(rel, [])):
            out_lines.extend(emit_dir(child, indent + 2))
        out_lines.append(f"{pad}</Directory>")
        return out_lines

    for child in sorted(children.get("", [])):
        lines.extend(emit_dir(child, 10))

    # Components + file components group
    group_lines = ['      <ComponentGroup Id="ProductComponents">']
    for fid, fname, source, parent_id in file_entries:
        group_lines.append(
            f'        <Component Id="CMP_{fid}" Directory="{parent_id}">'
        )
        key = " KeyPath=\"yes\""
        group_lines.append(
            f'          <File Id="{fid}" Name="{esc(fname)}" Source="{esc(source)}"{key} />'
        )
        group_lines.append("        </Component>")
    group_lines.append("      </ComponentGroup>")

    wxs = TEMPLATE.format(
        version=esc(version),
        upgrade_code=esc(upgrade_code),
        icon=esc(icon.as_posix()),
        dirs="\n".join(lines),
    )
    wxs = wxs.replace("  </Package>", "\n".join(group_lines) + "\n  </Package>")
    out.parent.mkdir(parents=True, exist_ok=True)  # packaging/windows/ is gitignored
    out.write_text(wxs, encoding="utf-8")
    print(f"wrote {out}: {len(file_entries)} files, {len(tree)} directories")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--upgrade-code", required=True)
    parser.add_argument("--icon", type=Path, default=Path("packaging/assets/openfoam-gui.ico"))
    args = parser.parse_args()
    build(args.bundle, args.out, args.version, args.upgrade_code, args.icon)
