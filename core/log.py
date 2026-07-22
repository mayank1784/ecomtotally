"""Structured, persistent logging — clean, professional, self-pruning.

Layout (next to the database):

    logs/
      2026-07-22/
        session_143005_10321.log     # one file per app run (HH MM SS _ pid)
      2026-07-21/
        ...

Every event is one line: ``<ts> | <LEVEL> | <event> k=v k=v``. On startup the
current session's file is created and old logs are pruned — date-folders older
than KEEP_DAYS are removed, and the whole logs tree is capped at MAX_BYTES
(oldest files deleted first) — so logs never grow unbounded between sessions.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from core.store.db import default_db_path

KEEP_DAYS = 7             # delete whole day-folders older than this
MAX_BYTES = 20 * 1024 * 1024   # cap the entire logs tree at 20 MB

_LOGGER: Optional[logging.Logger] = None
_SESSION_FILE: Optional[Path] = None


def logs_root() -> Path:
    d = default_db_path().parent / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session_file() -> Path:
    global _SESSION_FILE
    if _SESSION_FILE is None:
        now = datetime.now()
        day = logs_root() / now.strftime("%Y-%m-%d")
        day.mkdir(parents=True, exist_ok=True)
        _SESSION_FILE = day / f"session_{now.strftime('%H%M%S')}_{os.getpid()}.log"
    return _SESSION_FILE


def log_path() -> Path:
    """The current session's log file (used by the UI to view/download)."""
    return _session_file()


def _prune() -> None:
    """Drop old day-folders and cap total size — keeps logs bounded across runs."""
    root = logs_root()
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).date()
    for day in root.iterdir():
        if not day.is_dir():
            continue
        try:
            d = datetime.strptime(day.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        if d < cutoff:
            for f in day.glob("*"):
                f.unlink(missing_ok=True)
            try:
                day.rmdir()
            except OSError:
                pass
    # size cap: delete oldest files until under MAX_BYTES
    files = sorted((f for f in root.rglob("*.log")), key=lambda f: f.stat().st_mtime)
    total = sum(f.stat().st_size for f in files)
    cur = _session_file()
    for f in files:
        if total <= MAX_BYTES:
            break
        if f == cur:
            continue
        total -= f.stat().st_size
        f.unlink(missing_ok=True)


def get_logger() -> logging.Logger:
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER
    lg = logging.getLogger("ecomsetu")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    if not lg.handlers:
        try:
            _prune()
        except Exception:  # noqa: BLE001 — never let logging setup crash the app
            pass
        fh = logging.FileHandler(_session_file(), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s",
                                          datefmt="%Y-%m-%d %H:%M:%S"))
        lg.addHandler(fh)
        lg.info("session.start pid=%d file=%s", os.getpid(), _session_file().name)
    _LOGGER = lg
    return lg


def _fmt(event: str, fields: dict) -> str:
    if not fields:
        return event
    kv = " ".join(f"{k}={v}" for k, v in fields.items())
    return f"{event} {kv}"


def log(event: str, level: str = "info", **fields) -> None:
    """Record one event. ``level`` in info|warning|error. Extra kwargs become
    ``k=v`` pairs (keep values short/scalar)."""
    getattr(get_logger(), level, get_logger().info)(_fmt(event, fields))


def log_exception(event: str, exc: BaseException, **fields) -> None:
    get_logger().error(_fmt(event, {**fields, "error": type(exc).__name__}), exc_info=exc)


def tail(n: int = 200) -> list[str]:
    """Last ``n`` lines of the current session's log (newest last), for the UI."""
    p = log_path()
    if not p.exists():
        return []
    with open(p, encoding="utf-8", errors="replace") as f:
        return [ln.rstrip("\n") for ln in f.readlines()[-n:]]


def recent_sessions(limit: int = 20) -> list[Path]:
    """Recent session log files across all day-folders, newest first."""
    files = sorted(logs_root().rglob("session_*.log"),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    return files[:limit]
