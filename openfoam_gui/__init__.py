"""OpenFOAM Foundation v14 desktop GUI.

A production desktop application for creating, validating, running, monitoring
and post-processing OpenFOAM cases, specifically targeting the OpenFOAM
Foundation *version 14* release.

Native execution is supported on Linux. On Windows, OpenFOAM Foundation does
not ship a native solver: the officially supported route is WSL2 + Ubuntu,
with the application driving the distro through ``wsl.exe``.
"""

__version__ = "1.7.2"
__openfoam_target__ = "OpenFOAM Foundation v14"
