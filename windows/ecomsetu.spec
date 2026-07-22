# PyInstaller spec — builds a standalone ecomSetu.exe (a folder in dist\).
# Build ON WINDOWS with:  windows\build-exe.bat  (see windows\README.md)
#
# Streamlit needs its metadata + data files bundled, and our own source (app/,
# core/) shipped alongside so the running server can read the script and import
# the package. onedir (COLLECT) is used, not onefile — far more reliable/faster
# for Streamlit.

import os
from PyInstaller.utils.hooks import collect_all, copy_metadata

# Paths in a .spec resolve relative to the spec's own folder, so anchor
# everything to the repo root (this spec lives in windows/).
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

# Package metadata Streamlit looks up at runtime.
for pkg in ("streamlit", "pandas", "numpy", "pyarrow", "altair"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# Ship our own source tree so the Streamlit server can load it and import `core`,
# plus the downloadable aggregate-report sample templates the app serves.
# NB: `secrets/` (the private signing key) is deliberately NOT shipped — the app
# only needs the embedded PUBLIC key to verify licenses.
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
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="ecomSetu",
    console=True,          # shows the server log; also keeps the process alive
    icon=os.path.join(ROOT, "assets/icons/ecomsetu.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="ecomSetu")
