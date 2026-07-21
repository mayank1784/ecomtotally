"""Entry point for the desktop/Windows launcher.

Starts the Streamlit dashboard and opens the default browser to it. Used by the
Windows .bat launcher and the PyInstaller build. Run directly with:

    python run_app.py
"""

from __future__ import annotations

import os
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
    webbrowser.open(url)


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
