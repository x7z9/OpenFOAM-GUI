# FEA / FSI — scope boundary of OpenFOAM GUI

**Short version:** this application is a CFD (OpenFOAM Foundation v14) GUI. It
does not ship, embed, approximate or silently substitute a structural FEA
code or an FSI coupling. Below are the honest, supported paths, none of which
are automated by this GUI today.

## What OpenFOAM Foundation v14 can do itself

Foundation v14 includes solver modules for several physics, executed with
`foamRun` / `foamMultiRun` (see the official reference at
https://openfoam.org/version/14/ and the tutorials tree in the release):

- **Solid mechanics** — the release ships solid-mechanics solver modules and
  tutorials aimed at (near-)linear elastic solid problems. These cover a
  narrow scope: small-strain, essentially linear materials. They are not a
  general-purpose nonlinear structural FEM code (no contact, no plasticity
  library, no large-deformation formulation on par with dedicated FEM tools).
- **Fluid–structure interaction** — Foundation releases have included FSI
  tutorials built on module coupling. These are reference demonstrations with
  strict assumptions, not a turnkey industrial FSI workbench.
- **Rigid-body motion (6-DoF)** — infrequently-used but present; see the
  official release notes and tutorials.

If your structure is linear-elastic and simple, read the solid-mechanics
tutorials in the v14 distribution first — they run inside this same runtime.
This GUI does not yet generate solid-module cases; treat that as a gap, not a
feature.

## What OpenFOAM Foundation v14 cannot do (and this GUI neither)

- Nonlinear structural analysis, contact, fracture, buckling, composites,
  eigenvalue analysis, code-check workflows.
- Co-simulation with a separate structural solver out of the box.

## The supported coupling route: preCICE

[preCICE](https://precice.org/) is the community-standard open coupling
library for partitioned multi-physics. OpenFOAM is a first-class preCICE
adapter (preCICE's site documents the OpenFOAM coupling), and structural
codes with preCICE adapters include CalculiX, FEniCS, deal.II, Code_Aster —
plus commercial codes (Abaqus, ANSYS, …) via vendor or third-party adapters.
A typical arrangement:

1. Install OpenFOAM Foundation v14 (as this GUI expects), the preCICE
   library, and the preCICE OpenFOAM adapter per preCICE's documentation.
2. Choose a structural participant (e.g. CalculiX — free) and its preCICE
   adapter.
3. Configure the coupling interface (`precice-config.xml`, mesh exchange,
   coupling scheme — implicit Gauss–Seidel/Newton for strong coupling).
4. Launch both participants from your own orchestration (preCICE ships two
   runners). **This is deliberately outside this GUI** — coupling setup is
   study-specific and a misconfigured FSI is worse than none.

## Exporting loads from this GUI for external FEA

If you prefer post-hoc coupling (uncoupled one-way mapping):

- Enable the `forces` / `forceCoeffs` function objects in **Case Setup →
  Function objects**, run the case, then use **Post-processing → Export
  force coefficients CSV** to get time-resolved Cd/Cl/Cm series, or
  `postProcessing/forces/*/forces.dat` for raw force/moment vectors.
- These can be read by your FEA pre/postprocessor or a short script and
  mapped onto structural boundaries. Dimensional caveats:
  - forces from `forceCoeffs` coefficients must be back-converted with the
    same `rhoInf`, `Aref`, `lRef` you configured;
  - pressure in incompressible OpenFOAM is **kinematic** (p/ρ, m²/s²) —
    multiply by density before using values as Pa in a structural code;
  - `forces.dat` gives net force/moment on a patch — not pressure fields.
    For distributed loads you need field sampling (`probes`) or a sampled
    surface export; neither is currently automated here.

## If you need something beyond this

OpenFOAM (OpenFOAM Foundation), CalculiX, preCICE and ParaView are all free.
A competent FSI study with these tools is realistic — configured by an
engineer, not by a GUI wizard. This GUI will not become a FEM pre/post
processor; duplicating that ecosystem badly helps no one.

## Summary of responsibilities

| Task | Tool | Who drives it |
|---|---|---|
| CFD case → solve → force export | OpenFOAM Foundation v14 (+ this GUI) | you, via this GUI and the terminal |
| Structural linear solve | solid modules (v14) | you, manually (not exposed in GUI yet) |
| Partitioned FSI | OpenFOAM + preCICE + structural solver | you, per preCICE docs |
| Distributed load mapping | external pre/postprocessor or script | you, using GUI's CSV export |
