# Vendored third-party source

## OpenFOAM-14 (OpenFOAM Foundation, version 14)

- Upstream: <https://github.com/openfoam/OpenFOAM-14> (`master` branch = version 14)
- Upstream commit vendored: `50c794f9ba07636e02e1c3a3ffbe6523b257fcce` (2026-11-27)
- Downloaded as the source tarball from `codeload.github.com/openfoam/OpenFOAM-14` (2026-11-30),
  unmodified, complete tree (17,597 files at vendoring time; see `git log` for exact contents).
- License: **GNU General Public License v3** — see `third_party/OpenFOAM-14/COPYING`.
  OpenFOAM is a work of the OpenFOAM Foundation; it is vendored here unmodified as
  an aggregate, alongside (not merged into) this MIT-licensed application.
- Purpose: complete OpenFOAM Foundation v14 source kept in-repo for transparency,
  verification, and build-from-source workflows. The application does **not**
  require building it: at install/first-run it sets up the official
  `openfoam14` package (see README "Automatic setup") or uses an existing
  `/opt/openfoam14`. Building the suite from this tree follows upstream's
  documented `Allwmake` process (see `third_party/OpenFOAM-14/README.org`).
## ThirdParty-14 (OpenFOAM Foundation v14)

- Upstream: <https://github.com/openfoam/ThirdParty-14> (`master` branch = version 14)
- Upstream commit vendored: `6f75cb6aa1a3d8f1ba768840f9ee535244b4c70a` (2026-07-10)
- Downloaded as the source tarball from `codeload.github.com/openfoam/ThirdParty-14` (2026-11-30),
  unmodified (4,574 files).
- License: **GNU General Public License v3** — see `third_party/ThirdParty-14/COPYING.md` or `COPYING`.
  Contains build scripts and sources for optional third-party components (ParaView,
  Scotch, OpenMPI, etc.) used by advanced builds; the packaged application does not
  require building it. Vendored for completeness of the v14 source release.

- Do not edit either tree; treat them as pristine snapshots of upstream.
