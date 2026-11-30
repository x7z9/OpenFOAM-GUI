# Security policy

## Reporting a vulnerability

Open an issue at <https://github.com/x7z9/OpenFOAM-GUI/issues>. For sensitive
reports, use the maintainer's email address listed on the GitHub profile instead
of a public issue.

## Scope and intent

OpenFOAM GUI is a desktop application for **OpenFOAM Foundation v14** cases. It:

- contains **no telemetry and no hidden network code** — the only network
  component is the **optional, off-by-default AI Lab** (`ui/pages/ai.py` +
  `core/ai.py`): it contacts only the provider you configure, only when you
  press Send, with your own API key (stored `0600` in
  `<config-dir>/ai_secrets.json`, never in settings or this repository).
  Without a key it makes zero network requests of any kind;
- runs OpenFOAM **locally** (natively on Linux; inside WSL2 on Windows);
- executes external tools via argv vectors with validated inputs
  (`src/openfoam_gui/core/commands.py`) — never through a shell;
- is MIT-licensed; the complete source is public and auditable.

## Release integrity

- Release artifacts are built by GitHub Actions directly from the tagged commit
  (`.github/workflows/release.yml`) and are antivirus-scanned in CI before
  publication: Microsoft Defender (`MpCmdRun`) on the Windows build tree, ClamAV
  with fresh signatures on the Linux build tree.
- `SHA256SUMS.txt` is published with every release; verify downloads with
  `sha256sum -c SHA256SUMS.txt` (Linux) or `Get-FileHash` (PowerShell).
- Windows binaries may be Authenticode-signed; see `packaging/SIGNING.md`.
