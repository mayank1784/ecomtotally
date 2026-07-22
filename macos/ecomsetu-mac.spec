# PyInstaller spec — builds a standalone ecomSetu.app for macOS.
# Build ON macOS with:  macos/build-app.sh  (see macos/README.md)
#
# Mirrors windows/ecomsetu.spec but emits a .app bundle (windowless) with the
# .icns icon. onedir/COLLECT + BUNDLE — the most reliable shape for Streamlit.

import os
from PyInstaller.utils.hooks import collect_all, copy_metadata

# Paths in a .spec resolve relative to the spec's own folder, so anchor
# everything to the repo root (this spec lives in macos/).
ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))

datas, binaries, hiddenimports = [], [], []
for pkg in ("streamlit", "pandas", "openpyxl", "lxml", "numpy", "pyarrow",
            "altair", "pydeck", "tornado", "watchdog"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

for pkg in ("streamlit", "pandas", "numpy", "pyarrow", "altair"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# Ship our own source + assets. `secrets/` (private signing key) is NOT bundled.
datas += [(os.path.join(ROOT, "app"), "app"),
          (os.path.join(ROOT, "core"), "core"),
          (os.path.join(ROOT, ".streamlit"), ".streamlit"),
          (os.path.join(ROOT, "samples"), "samples"),
          (os.path.join(ROOT, "assets"), "assets")]

a = Analysis(
    [os.path.join(ROOT, "run_app.py")],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="ecomSetu",
    console=False,
    icon=os.path.join(ROOT, "assets/icons/ecomsetu.icns"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="ecomSetu")
app = BUNDLE(
    coll,
    name="ecomSetu.app",
    icon=os.path.join(ROOT, "assets/icons/ecomsetu.icns"),
    bundle_identifier="com.mvnkgroup.ecomsetu",
    info_plist={
        "CFBundleName": "ecomSetu",
        "CFBundleDisplayName": "ecomSetu",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1.0.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
    },
)
