"""Structured, persistent logging so any step (parse, build, import) leaves a
trail that can be inspected after the fact.

Logs go to a rotating file next to the database (``<db dir>/logs/ecomsetu.log``),
survive restarts, and are readable from the UI. Every event is one line:
``<ts> <LEVEL> <event> k=v k=v``.
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path
from typing import Optional

from core.store.db import default_db_path

_LOGGER: Optional[logging.Logger] = None


def log_dir() -> Path:
    d = default_db_path().parent / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_path() -> Path:
    return log_dir() / "ecomsetu.log"


def get_logger() -> logging.Logger:
    global _LOGGER
    if _LOGGER is not None:
        return _LOGGER
    lg = logging.getLogger("ecomsetu")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    if not lg.handlers:
        fh = logging.handlers.RotatingFileHandler(
            log_path(), maxBytes=2_000_000, backupCount=5, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        lg.addHandler(fh)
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
    """Last ``n`` log lines (newest last) for display in the UI."""
    p = log_path()
    if not p.exists():
        return []
    with open(p, encoding="utf-8", errors="replace") as f:
        return [ln.rstrip("\n") for ln in f.readlines()[-n:]]
