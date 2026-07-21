# PyInstaller spec — builds a standalone JaincoTally.exe (a folder in dist\).
# Build ON WINDOWS with:  windows\build-exe.bat  (see windows\README.md)
#
# Streamlit needs its metadata + data files bundled, and our own source (app/,
# core/) shipped alongside so the running server can read the script and import
# the package. onedir (COLLECT) is used, not onefile — far more reliable/faster
# for Streamlit.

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

# Package metadata Streamlit looks up at runtime.
for pkg in ("streamlit", "pandas", "numpy", "pyarrow", "altair"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass

# Ship our own source tree so the Streamlit server can load it and import `core`,
# plus the downloadable aggregate-report sample templates the app serves.
datas += [("app", "app"), ("core", "core"), (".streamlit", ".streamlit"),
          ("samples", "samples"), ("assets", "assets")]

a = Analysis(
    ["run_app.py"],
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
    name="JaincoTally",
    console=True,          # shows the server log; also keeps the process alive
    icon=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="JaincoTally")
