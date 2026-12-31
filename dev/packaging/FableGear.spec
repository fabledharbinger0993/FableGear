# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the self-contained FableGear.app (Python and every package inside the
# bundle; no installer, venv or pip on the user's Mac). Build it with dev/packaging/build_app.sh.
#
# main.py, helpers.py and cli.py already handle a frozen bundle: resources resolve through
# sys._MEIPASS, and the server's `[sys.executable, CLI_PATH, ...]` tool runs are routed back
# into cli.main() by main.py.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

REPO = Path(SPECPATH).resolve().parents[1]
APP = REPO / "fablegear"
VERSION = os.environ.get("FABLEGEAR_BUILD_VERSION", "0.0.0")
VERSION_FILE = os.environ["FABLEGEAR_VERSION_FILE"]
# Output of dev/packaging/build_tools.sh: bin/{ffmpeg,ffprobe,fpcalc} and licenses/.
TOOLS = Path(os.environ["FABLEGEAR_TOOLS_DIR"])

a = Analysis(
    [str(APP / "main.py")],
    # chop_shop modules are imported by bare name (helpers.py puts the folder on sys.path).
    pathex=[str(APP), str(APP / "chop_shop")],
    # main.py puts <bundle>/bin first on PATH, so the app runs these and nothing from Homebrew.
    binaries=[(str(TOOLS / "bin" / tool), "bin") for tool in ("ffmpeg", "ffprobe", "fpcalc")],
    datas=[
        (str(APP / "templates"), "templates"),
        (str(APP / "static"), "static"),
        # update_checker.py reads VERSION from beside the code.
        (VERSION_FILE, "."),
        # LGPL requires the licence texts and the source details to travel with the tools.
        (str(TOOLS / "licenses"), "licenses/third-party"),
    ] + collect_data_files("pyrekordbox"),
    hiddenimports=[
        # Probed with importlib.util.find_spec() before the real import, which static
        # analysis does not follow.
        "acoustid",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FableGear",
    debug=False,
    strip=False,
    # UPX rewrites Mach-O files and breaks code signing.
    upx=False,
    console=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="FableGear")
app = BUNDLE(
    coll,
    name="FableGear.app",
    icon=str(APP / "static" / "FableGear.icns"),
    bundle_identifier="com.fabledharbinger.fablegear",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "FableGear",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "12.0",
        "LSApplicationCategoryType": "public.app-category.music",
        "NSHighResolutionCapable": True,
    },
)
