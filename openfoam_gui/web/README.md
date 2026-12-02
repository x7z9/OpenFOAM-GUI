# Bundled web app: OpenFOAM Research Masterclass — Case Generator

`masterclass/` is a **pinned, pre-built static export** of
[x7z9/openfoam-case-generator](https://github.com/x7z9/openfoam-case-generator)
(MIT — see `masterclass/LICENSE.upstream`), the same application deployed at
<https://x7z9.github.io/openfoam-case-generator/>. It is bundled so the desktop
application can offer the full **Case Generator** section — curriculum, projects,
templates and the free-form case generator (checks A–F, browser-side ZIP packing) —
**completely offline**; no Node.js or network is required at run time.

- Source commit: `8fcf3dfd2cf5cea8e5ee46fa5bb4445f769354b6` (merged PR #4, 2026-11-28)
- Tested upstream: **115 vitest cases pass**; static-export build and probe pass.
- The appliance is served by the desktop app from `127.0.0.1` on an ephemeral port
  (see `openfoam_gui/core/webassets.py`). It ships no server-side API; the generator
  uses the in-browser packer, so generated ZIPs never touch a network.
- `BUILD.json` records provenance. Rebuild with `scripts/build_masterclass_web.sh`.
- Cases downloaded from the generator are imported by the app's
  **Import generated ZIP…** button (see `openfoam_gui/core/casezip.py`), after which
  they flow through the normal workflow: Validate → Run → Monitor.
