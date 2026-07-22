# PyInstaller spec — builds a standalone ecomSetu.app for macOS.
# Build ON macOS with:  macos/build-app.sh  (see macos/README.md)
#
# Mirrors windows/ecomsetu.spec but emits a .app bundle (windowless) with the
# .icns icon. onedir/COLLECT + BUNDLE — the most reliable shape for Streamlit.

from PyInstaller.utils.hooks import collect_all, copy_metadata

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
datas += [("app", "app"), ("core", "core"), (".streamlit", ".streamlit"),
          ("samples", "samples"), ("assets", "assets")]

a = Analysis(
    ["run_app.py"],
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
    icon="assets/icons/ecomsetu.icns",
)
coll = COLLECT(exe, a.binaries, a.datas, name="ecomSetu")
app = BUNDLE(
    coll,
    name="ecomSetu.app",
    icon="assets/icons/ecomsetu.icns",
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
