# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the standalone `shrk` binary (Linux + Windows, onefile).
#
#   pyinstaller --noconfirm --clean packaging/shrk.spec
#
# Usually run through packaging/build.sh or packaging/build.ps1.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 (SPECPATH is set by PyInstaller)
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
WINDOWS = sys.platform == "win32"

# Textual loads widgets lazily (textual.widgets.__getattr__) and Rich loads
# its unicode tables by version, so PyInstaller can't see those imports.
hiddenimports = collect_submodules("shrk") + collect_submodules("textual") + collect_submodules("rich")
datas = collect_data_files("shrk", includes=["**/*.tcss"]) + collect_data_files("textual")
datas += copy_metadata("textual")  # textual.__version__ reads its dist metadata

try:  # optional: OS keychain (Windows Credential Manager) for API keys
    import keyring  # noqa: F401

    hiddenimports += collect_submodules("keyring")
    datas += copy_metadata("keyring")  # backends are found through entry points
except ImportError:
    pass

icon = None
if WINDOWS:
    from shrk.ui.logo import write_ico

    icon = str(write_ico(ROOT / "build" / "shrk.ico"))

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "shrk_launcher.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "_pytest", "IPython", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="shrk",
    console=True,  # a terminal app: needs a console on Windows
    debug=False,
    strip=False,
    upx=False,  # UPX-packed exes trip antivirus heuristics
    runtime_tmpdir=None,
    icon=icon,
)
