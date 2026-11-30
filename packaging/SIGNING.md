# Code signing & the SmartScreen / "executable file" warnings (v1.0.1+)

## Why you see those prompts

When you download `OpenFOAM-GUI-*-windows-x64.exe` or the `.msi`, Windows and
your browser show warnings such as:

- **"Windows protected your PC — Microsoft Defender SmartScreen prevented an
  unrecognized app from starting."** This means the file is **unsigned** or its
  publisher has no accrued reputation with Microsoft. It is **not** a virus
  detection and says nothing about malicious content (see "What was checked"
  below).
- **"…is an executable file. Executable files may contain viruses…"** This
  prompt is shown by Chrome/Edge/Firefox for **every** `.exe`/`.msi` download,
  including ones signed by Microsoft-trusted CAs. It cannot be removed by the
  publisher.

Neither warning can be legitimately switched off from inside this repo. The
only fix for the SmartScreen "unrecognized app" case is an **Authenticode
signature from a CA Microsoft trusts**. Any project that claims to have "removed
the warning" without a trusted certificate is guessing, lying, or disabling
your security settings — we don't do that.

## What was checked (v1.0.1)

- **Source audit** — the entire codebase was audited: no `eval`/`exec`,
  no `shell=True`, no telemetry and no hidden network code anywhere (the
  only network component is the optional AI Lab, off by default and inert
  without a key), subprocess usage is argv-based with validation
  (`core/commands.py`), dependencies limited to well-known packages
  (PySide6, matplotlib, numpy).
- **CI antivirus gates** — every release build is now scanned in CI:
  ClamAV (with fresh signatures) scans the bundle, zip, onefile exe, `.deb` and
  tarball on Ubuntu; Microsoft Defender's command-line scanner scans the build
  output on Windows. A detection fails the release.
- **Integrity** — `SHA256SUMS.txt` is published with every release; GitHub also
  records a per-asset SHA-256 digest via its API.

Antivirus scans prove absence of *known* malware signatures, not the absence
of all possible harm. Read the source — it's MIT-licensed and public.

## How to make the SmartScreen warning actually go away

Pick one route. Option A is free for this project.

### Option A — SignPath Foundation (free, for open-source projects)

Prerequisites — all already in place in this repo (verified 2026-11-29):

- OSI-approved license (MIT) and public, actively maintained project with public releases (v1.0.0, v1.0.1).
- Binaries built from source in CI by GitHub Actions from the tagged commit.
- This repository now carries the **Code signing policy** (see the README section of
  the same name): artifacts covered, CI build origin, roles (single-maintainer
  roles disclosed), and a privacy statement (no telemetry; no hidden network code —
  the optional AI Lab is the only network component, off by default).
- `SECURITY.md` is present.

What only the repository owner can do:

1. Create the application at <https://signpath.org> (choose the Foundation's OSS program).
2. Ensure the owner's GitHub account has MFA enabled (SignPath requires MFA for all members).
3. Complete their verification and approval. Approval is manual and may take some time.
4. Once approved: signing happens per release with your manual approval; the
   release workflow can then be wired to their GitHub Action (their docs), or you
   keep requesting manual signing for GitHub-built artifacts.

Certificate is issued to **"SignPath Foundation"** (not to you personally). SmartScreen
reputation for brand-new signing identities still accrues over time; signing plus
reputable download volume (more users, more releases) is what retires the prompt
permanently. EV-class certificates bypass it immediately.

### Option B — Azure Artifact Signing (formerly Trusted Signing, paid, Microsoft)

~US$9.99/month, Basic plan (5,000 signatures). Requires a paid Azure
subscription and identity validation; organizations in the USA/Canada/EU/UK,
individuals in the USA/Canada only. No hardware token; signs in CI.
Publisher name is your validated Azure identity. SmartScreen reputation builds
as signed releases accumulate — it is **not** an instant bypass (EV-class
certificates mitigate this).

### Option C — Traditional OV/EV code-signing certificate (paid, CA)

DigiCert, Sectigo, SSL.com etc. OV ≈ US$200–$500/year; EV roughly US$400–$700/year
and clears SmartScreen immediately. You receive a PFX (OV) or a token (EV).
This repo's pipeline can sign with a PFX today:

1. `base64 -w0 certificate.pfx > cert.b64`
2. Add repo secrets (Settings → Secrets and variables → Actions):
   - `WINDOWS_CERT_PFX_BASE64` = contents of `cert.b64`
   - `WINDOWS_CERT_PASSWORD` = the PFX password
3. `git tag v1.0.2 && git push origin v1.0.2`

Both exes and the MSI are then Authenticode-signed (SHA-256, RFC-3161
timestamp) automatically and verified with `signtool verify /pa /v`.
`packaging/sign-pe.ps1` is the signing step; it is a no-op with a loud warning
when the secrets are absent (it never fabricates or embeds a certificate).

## What users should do until signing lands

1. Verify the SHA-256 of what you downloaded against `SHA256SUMS.txt`:
   - Linux/macOS: `sha256sum -c SHA256SUMS.txt`
   - Windows PowerShell: `Get-FileHash .\OpenFOAM-GUI-1.0.1-windows-x64.msi -Algorithm SHA256`
     and compare with the `SHA256SUMS.txt` value
   (If you see a mismatch, do not run the file; re-download from the Releases page.)
2. Only then, for the SmartScreen prompt: **More info → Run anyway**.
3. If your browser blocks the download, choose "Keep" — that is the browser's
   blanket policy for executable files, not a verdict on this software.
