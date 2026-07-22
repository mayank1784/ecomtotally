"""Clear persisted data / cache.

The item master (stock items + their HSN & rate history), remembered HSN
conversions, the Flipkart order→HSN map, master-in-Tally flags, and the export
log all live in the SQLite DB and persist between months by design. This module
wipes them on demand — per company or globally — when the learned data has gone
stale and the user wants a clean slate. Company configs are kept unless asked.
"""

from __future__ import annotations

import sqlite3

# "Learned" per-company knowledge (masters, HSN mappings, audit). Child tables
# first — item_attribute has a FK to item_master, so it must be deleted before it.
LEARNED_TABLES = [
    "item_attribute", "item_master", "hsn_remap", "hsn_rate", "hsn_rate_fix",
    "flipkart_item_hsn", "master_flag", "audit_log",
]
# Export idempotency ledger + assigned voucher numbers.
EXPORT_TABLES = ["exported_voucher", "voucher_number_map"]


def _counts(conn: sqlite3.Connection, tables, company_id=None) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in tables:
        if company_id is None:
            n = conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
        else:
            n = conn.execute(f"SELECT COUNT(*) c FROM {t} WHERE company_id=?",
                             (company_id,)).fetchone()["c"]
        out[t] = n
    return out


def data_summary(conn: sqlite3.Connection, company_id: str) -> dict[str, int]:
    """Row counts of the learned + export data for one company (for the UI)."""
    return _counts(conn, LEARNED_TABLES + EXPORT_TABLES, company_id)


def clear_company_data(conn: sqlite3.Connection, company_id: str,
                       learned: bool = True, exports: bool = True) -> int:
    """Delete a company's learned masters/mappings and/or export log. Returns rows
    removed. The company's config record is untouched."""
    tables = (LEARNED_TABLES if learned else []) + (EXPORT_TABLES if exports else [])
    removed = 0
    for t in tables:
        removed += conn.execute(f"DELETE FROM {t} WHERE company_id=?", (company_id,)).rowcount
    conn.commit()
    return removed


def reset_all(conn: sqlite3.Connection, keep_companies: bool = True) -> int:
    """Wipe ALL learned + export data (every company). Company configs are kept
    unless ``keep_companies`` is False. Returns rows removed."""
    removed = 0
    for t in LEARNED_TABLES + EXPORT_TABLES:
        removed += conn.execute(f"DELETE FROM {t}").rowcount
    if not keep_companies:
        removed += conn.execute("DELETE FROM company").rowcount
    conn.commit()
    return removed
