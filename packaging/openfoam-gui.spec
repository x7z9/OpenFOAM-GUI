# PyInstaller spec for OpenFOAM GUI (Linux + Windows).
# Build:  pyinstaller packaging/openfoam-gui.spec
# One-dir on purpose: reliable Qt bundling and exactly what the installers ship.
import os

from PyInstaller.building.build_main import Analysis, COLLECT, EXE, PYZ
from PyInstaller.utils.hooks import collect_submodules

# Build from the repository root: pyinstaller packaging/openfoam-gui.spec
ROOT = os.getcwd()
HERE = os.path.join(ROOT, "packaging")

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
    [],
    exclude_binaries=True,
    name="openfoam-gui",
    debug=False,
    strip=False,
    upx=False,
    console=False,          # GUI application; --self-check reports via exit code
    icon=os.path.join(HERE, "assets", "openfoam-gui.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name="openfoam-gui",
)
