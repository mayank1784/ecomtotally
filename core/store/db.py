"""SQLite store (§9). One portable file holds everything that must survive
between months: the item master, its effective-dated rate history, the
exported-voucher ledger (idempotency), and the masters-in-Tally flags.

All data is partitioned by ``company_id`` — never mix two registrations (§1.1).
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS company (
    company_id TEXT PRIMARY KEY,
    tally_name TEXT NOT NULL,
    gstin      TEXT NOT NULL,
    config     TEXT NOT NULL,       -- full Company config as JSON
    added      TEXT,
    last_used  TEXT
);

CREATE TABLE IF NOT EXISTS item_master (
    company_id       TEXT NOT NULL,
    item_key         TEXT NOT NULL,
    tally_stock_name TEXT NOT NULL,
    channel          TEXT NOT NULL,
    description      TEXT,
    first_seen       TEXT,
    last_seen        TEXT,
    export_status    TEXT NOT NULL DEFAULT 'pending',   -- 'pending' | 'in_tally'
    PRIMARY KEY (company_id, item_key)
);

-- One validity window per (item, date). Windows must not overlap.
CREATE TABLE IF NOT EXISTS item_attribute (
    company_id     TEXT NOT NULL,
    item_key       TEXT NOT NULL,
    hsn            TEXT NOT NULL,
    gst_rate       TEXT NOT NULL,          -- Decimal as string
    effective_from TEXT NOT NULL,          -- YYYY-MM-DD
    effective_to   TEXT,                   -- NULL = still current
    source         TEXT NOT NULL DEFAULT 'report',  -- manual|report|gst-notification
    FOREIGN KEY (company_id, item_key) REFERENCES item_master(company_id, item_key)
);
CREATE INDEX IF NOT EXISTS idx_attr ON item_attribute(company_id, item_key, effective_from);

-- Idempotency: a voucher number is unique per company (two GSTINs may reuse nums).
CREATE TABLE IF NOT EXISTS exported_voucher (
    company_id  TEXT NOT NULL,
    vch_number  TEXT NOT NULL,
    vch_type    TEXT,
    period      TEXT,                       -- e.g. '2026-06'
    exported_at TEXT,
    PRIMARY KEY (company_id, vch_number)
);

-- Non-stock masters (ledgers/units) already pushed to Tally, per company.
CREATE TABLE IF NOT EXISTS master_flag (
    company_id  TEXT NOT NULL,
    master_type TEXT NOT NULL,              -- 'ledger' | 'unit'
    name        TEXT NOT NULL,
    in_tally    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (company_id, master_type, name)
);

-- Stable order-number -> Tally invoice-number map, per company. Meesho base
-- order numbers are 18-20 chars (Tally caps at 16), so they get a short
-- sequential invoice number here (assigned once, reused every month for
-- idempotency); returns back-map to their original sale's number via order_no.
CREATE TABLE IF NOT EXISTS voucher_number_map (
    company_id TEXT NOT NULL,
    channel    TEXT NOT NULL,
    direction  TEXT NOT NULL,     -- sale | return | dnote | cnote
    order_no   TEXT NOT NULL,     -- base order number (shared by a sale & its return)
    invoice_no TEXT NOT NULL,     -- the value emitted as VOUCHERNUMBER (<=16 chars)
    PRIMARY KEY (company_id, channel, direction, order_no)
);
CREATE INDEX IF NOT EXISTS idx_vnm_inv ON voucher_number_map(company_id, channel, direction, invoice_no);

-- Remembered HSN conversions (e.g. a 4-digit code -> its 6-digit form).
-- Applied to incoming lines before validation, per company.
CREATE TABLE IF NOT EXISTS hsn_remap (
    company_id TEXT NOT NULL,
    from_hsn   TEXT NOT NULL,
    to_hsn     TEXT NOT NULL,
    PRIMARY KEY (company_id, from_hsn)
);

-- Confirmed canonical rate per HSN (one rate per HSN, effective-dated via
-- item_attribute; this is the quick lookup / conflict anchor).
CREATE TABLE IF NOT EXISTS hsn_rate (
    company_id TEXT NOT NULL,
    hsn        TEXT NOT NULL,
    gst_rate   TEXT NOT NULL,
    PRIMARY KEY (company_id, hsn)
);

-- Rate-specific HSN correction: when one HSN legitimately carried two rates, the
-- user re-assigns the wrong-rate lines to their correct HSN. Applied to incoming
-- lines matching (from_hsn, gst_rate) before validation, per company.
CREATE TABLE IF NOT EXISTS hsn_rate_fix (
    company_id TEXT NOT NULL,
    from_hsn   TEXT NOT NULL,
    gst_rate   TEXT NOT NULL,
    to_hsn     TEXT NOT NULL,
    PRIMARY KEY (company_id, from_hsn, gst_rate)
);

-- Flipkart Order Item ID -> HSN, learned from every Sales Report and kept so a
-- cashback note for an order sold in an EARLIER month can still resolve its HSN.
CREATE TABLE IF NOT EXISTS flipkart_item_hsn (
    company_id    TEXT NOT NULL,
    order_item_id TEXT NOT NULL,
    hsn           TEXT NOT NULL,
    PRIMARY KEY (company_id, order_item_id)
);

-- Audit log of item-master changes (who/when/why a rate changed).
CREATE TABLE IF NOT EXISTS audit_log (
    ts         TEXT,
    company_id TEXT,
    item_key   TEXT,
    action     TEXT,
    detail     TEXT
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    # check_same_thread=False: single-user app, but Streamlit reruns across
    # worker threads and opens a fresh connection per run, so several connections
    # can touch the file at once. WAL + a generous busy_timeout let those
    # overlapping reads/writes wait for each other instead of crashing with
    # "database is locked" (the failure seen on Windows during a long process()).
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")   # wait up to 30s for a lock
    if str(path) != ":memory:":
        # WAL is file-backed; skip for in-memory test DBs (unsupported there).
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.OperationalError:
            pass
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def default_db_path() -> Path:
    """Where the persistent store lives.

    - ``ECOMSETU_DB`` env var wins (explicit override).
    - On Windows (incl. a packaged app that may sit under Program Files) use a
      user-writable folder: %LOCALAPPDATA%\\ecomSetu.
    - In a source checkout, keep the repo-local ``data/`` dir for convenience.
    """
    override = os.environ.get("ECOMSETU_DB")
    if override:
        p = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "ecomSetu"
        p = base / "ecomsetu.db"
    else:
        repo_data = Path(__file__).resolve().parent.parent.parent / "data"
        p = (repo_data if repo_data.exists() else Path.home() / ".ecomsetu") / "ecomsetu.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
