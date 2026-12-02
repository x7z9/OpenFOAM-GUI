# PyInstaller onefile spec for the portable Windows exe.
# Mirrors openfoam-gui.spec EXACTLY (same Analysis: pathex, hiddenimports,
# datas, excludes) but embeds everything into a single self-contained EXE
# instead of a one-dir COLLECT. Built with:
#   OPENFOAM_GUI_ONEFILE_NAME=OpenFOAM-GUI-<v>-windows-x64 \
#     pyinstaller packaging/openfoam-gui-onefile.spec --noconfirm \
#     --distpath dist-onefile --workpath build-onefile
#
# Why a spec (not the old `pyinstaller app_entry.py --onefile` command line):
# the command-line build had no repo-root pathex and none of the bundle's
# hiddenimports, so the Analysis could not reliably locate/bundle the app and
# its runtime. A self-contained PySide6+numpy+matplotlib exe is tens of MB;
# the v1.3.0-v1.5.0 onefile asset was ~7.9 MB and could not stand alone.
import os

from PyInstaller.building.build_main import Analysis, EXE, PYZ
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.getcwd()
HERE = os.path.join(ROOT, "packaging")
NAME = os.environ.get("OPENFOAM_GUI_ONEFILE_NAME", "OpenFOAM-GUI-windows-x64")

hidden = collect_submodules("matplotlib.backends") + ["numpy", "openfoam_gui.mcp_server"]

a = Analysis(
    [os.path.join(HERE, "app_entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[(os.path.join(ROOT, 'openfoam_gui', 'ui', 'assets'), 'openfoam_gui/ui/assets'),
           (os.path.join(HERE, 'assets', 'openfoam-gui-256.png'), '.'),
           (os.path.join(ROOT, 'openfoam_gui', 'web'), 'web')],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name=NAME,
    debug=False,
    strip=False,
    upx=False,
    console=False,          # GUI application; --self-check reports via exit code
    icon=os.path.join(HERE, "assets", "openfoam-gui.ico"),
)
