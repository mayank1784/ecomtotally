"""Persistent logging: events land in the rotating file and are tailable."""

from __future__ import annotations

import importlib


def test_log_writes_and_tails(tmp_path, monkeypatch):
    # point the DB (and thus the log dir) at a temp location
    import logging
    monkeypatch.setenv("ECOMSETU_DB", str(tmp_path / "ecomsetu.db"))
    import core.store.db as db
    importlib.reload(db)
    import core.log as clog
    importlib.reload(clog)
    # the 'ecomsetu' logger persists in Python's registry with a handler at the old
    # path — clear it so get_logger() re-attaches to this test's temp dir.
    logging.getLogger("ecomsetu").handlers.clear()
    clog._LOGGER = None

    clog.log("unit.event", foo="bar", n=3)
    clog.log("unit.warn", level="warning", who="x")
    try:
        raise ValueError("boom")
    except ValueError as e:
        clog.log_exception("unit.failed", e, where="test")

    lines = clog.tail(50)
    joined = "\n".join(lines)
    assert "unit.event foo=bar n=3" in joined
    assert "WARNING" in joined and "unit.warn" in joined
    assert "ERROR" in joined and "unit.failed" in joined and "error=ValueError" in joined
    assert clog.log_path().exists()
