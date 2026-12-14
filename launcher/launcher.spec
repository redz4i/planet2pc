# PyInstaller manifest for LBP2RecompLauncher.exe.
#
#   pyinstaller --noconfirm --clean launcher/launcher.spec
#
# The destination paths are explicit on purpose. PyInstaller's --add-data
# directory handling changes how a tree is nested; listing every CMake file
# keeps the extracted layout identical to the official CMake distribution,
# where CMake finds its modules in <prefix>/share/cmake-<version> below bin/.
import os

LAUNCHER = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(LAUNCHER)
TOOLS = os.path.join(LAUNCHER, "tools")

binaries = [
    (os.path.join(TOOLS, "scetool.exe"), "tools"),
    (os.path.join(TOOLS, "make_npdata.exe"), "tools"),
    (os.path.join(TOOLS, "7zz.exe"), "tools"),
    (os.path.join(TOOLS, "cmake", "bin", "cmake.exe"), "tools/cmake/bin"),
    (os.path.join(TOOLS, "ninja", "ninja.exe"), "tools/ninja"),
]

datas = []
cmake_share = os.path.join(TOOLS, "cmake", "share")
for base, _dirs, files in os.walk(cmake_share):
    destination = os.path.join("tools/cmake/share", os.path.relpath(base, cmake_share))
    for name in files:
        datas.append((os.path.join(base, name), destination))

analysis = Analysis(
    [os.path.join(LAUNCHER, "lbp2_launcher.py")],
    pathex=[LAUNCHER],
    binaries=binaries,
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="LBP2RecompLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
