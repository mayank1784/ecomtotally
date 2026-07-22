"""Entry point for the desktop/Windows launcher.

Starts the Streamlit dashboard and opens the default browser to it. Used by the
Windows .bat launcher and the PyInstaller build. Run directly with:

    python run_app.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

PORT = int(os.environ.get("ECOMSETU_PORT", "8501"))


def _base_dir() -> str:
    # When frozen by PyInstaller the bundled files live under sys._MEIPASS.
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _chromium_app_window(url: str) -> bool:
    """Open `url` in a Chromium browser's *app mode* — a clean, chromeless window
    with its own taskbar/Dock icon, so ecomSetu looks like a native app (a
    PWA-style window) rather than a browser tab. Returns True on success.

    Users can also disable this with ECOMSETU_NO_APP_WINDOW=1 (plain tab)."""
    if os.environ.get("ECOMSETU_NO_APP_WINDOW") == "1":
        return False
    flag = f"--app={url}"
    profile = f"--user-data-dir={os.path.join(os.path.expanduser('~'), '.ecomsetu', 'browser')}"
    try:
        if sys.platform == "darwin":
            for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
                if os.path.isdir(f"/Applications/{app}.app"):
                    subprocess.Popen(["open", "-na", app, "--args", flag, profile])
                    return True
        elif os.name == "nt":
            import winreg  # noqa: PLC0415
            paths = []
            for exe in ("chrome.exe", "msedge.exe"):
                try:
                    k = winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
                    paths.append(winreg.QueryValue(k, None))
                except OSError:
                    continue
            for p in paths:
                if p and os.path.exists(p):
                    subprocess.Popen([p, flag, profile])
                    return True
        else:  # Linux
            for exe in ("google-chrome", "chromium", "chromium-browser",
                        "microsoft-edge", "brave-browser"):
                found = shutil.which(exe)
                if found:
                    subprocess.Popen([found, flag, profile])
                    return True
    except Exception:  # noqa: BLE001 — any failure just falls back to a tab
        return False
    return False


def _open_browser_when_ready() -> None:
    url = f"http://localhost:{PORT}"
    import urllib.request
    for _ in range(120):  # up to ~60s
        time.sleep(0.5)
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            continue
    if not _chromium_app_window(url):   # native-feeling window if we can…
        webbrowser.open(url)            # …otherwise a normal browser tab.


def main() -> None:
    base = _base_dir()
    app_path = os.path.join(base, "app", "streamlit_app.py")
    os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    os.environ.setdefault("STREAMLIT_SERVER_HEADLESS", "true")
    os.environ.setdefault("STREAMLIT_SERVER_FILE_WATCHER_TYPE", "none")

    threading.Thread(target=_open_browser_when_ready, daemon=True).start()

    if getattr(sys, "frozen", False):
        # PyInstaller: run Streamlit's server in-process (no CLI subprocess).
        from streamlit.web import bootstrap
        flag_options = {
            "server.port": PORT,
            "server.headless": True,
            "global.developmentMode": False,
        }
        bootstrap.load_config_options(flag_options=flag_options)
        bootstrap.run(app_path, is_hello=False, args=[], flag_options=flag_options)
    else:
        from streamlit.web import cli as stcli
        sys.argv = [
            "streamlit", "run", app_path,
            "--server.port", str(PORT),
            "--server.headless", "true",
            "--global.developmentMode", "false",
        ]
        sys.exit(stcli.main())


if __name__ == "__main__":
    main()
