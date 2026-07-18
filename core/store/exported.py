"""Exported-voucher ledger for idempotency (§6.7, §12).

Dedupe key is (company_id, vch_type, vch_number): a returned order legitimately
shares its number across a Sales and a Return voucher, and two GSTINs can reuse
the same number space — so both type and company are part of the key.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Iterable


def already_exported(conn: sqlite3.Connection, company_id: str) -> set[tuple[str, str]]:
    rows = conn.execute(
        "SELECT vch_type, vch_number FROM exported_voucher WHERE company_id=?",
        (company_id,),
    ).fetchall()
    return {(r["vch_type"], r["vch_number"]) for r in rows}


def record_exported(conn: sqlite3.Connection, company_id: str, vouchers: Iterable, period: str):
    ts = datetime.now().isoformat(timespec="seconds")
    conn.executemany(
        """INSERT OR IGNORE INTO exported_voucher
           (company_id, vch_number, vch_type, period, exported_at) VALUES (?,?,?,?,?)""",
        [(company_id, v.vch_number, v.vch_type, period, ts) for v in vouchers],
    )
    conn.commit()


def export_log(conn: sqlite3.Connection, company_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT period, vch_type, COUNT(*) n, MIN(exported_at) at
           FROM exported_voucher WHERE company_id=?
           GROUP BY period, vch_type ORDER BY period DESC, vch_type""",
        (company_id,),
    ).fetchall()


def exported_periods(conn: sqlite3.Connection, company_id: str) -> list[tuple[str, int]]:
    rows = conn.execute(
        """SELECT period, COUNT(*) n FROM exported_voucher WHERE company_id=?
           GROUP BY period ORDER BY period DESC""",
        (company_id,),
    ).fetchall()
    return [(r["period"], r["n"]) for r in rows]


def save_flipkart_hsns(conn: sqlite3.Connection, company_id: str, mapping: dict) -> None:
    """Remember Order Item ID -> HSN from a Sales Report (for cross-month cashback)."""
    rows = [(company_id, k, v) for k, v in mapping.items() if k and v]
    if rows:
        conn.executemany(
            "INSERT OR REPLACE INTO flipkart_item_hsn (company_id, order_item_id, hsn) "
            "VALUES (?,?,?)", rows,
        )
        conn.commit()


def load_flipkart_hsns(conn: sqlite3.Connection, company_id: str) -> dict:
    rows = conn.execute(
        "SELECT order_item_id, hsn FROM flipkart_item_hsn WHERE company_id=?", (company_id,)
    ).fetchall()
    return {r["order_item_id"]: r["hsn"] for r in rows}


def delete_month(conn: sqlite3.Connection, company_id: str, period: str) -> dict:
    """Reset a month so it can be re-processed from scratch: drop its export-log
    rows (which otherwise block re-generation as 'already exported') and its
    Meesho invoice-number map for that YYMM (so MI-/MC- numbers restart). The
    cumulative item master and other months are left untouched.
    """
    # 'YYYY-MM' -> 'YYMM' (the prefix inside synthetic Meesho numbers MI-YYMM-n)
    parts = period.split("-")
    yymm = (parts[0][-2:] + parts[1]) if len(parts) == 2 else period
    exp = conn.execute(
        "DELETE FROM exported_voucher WHERE company_id=? AND period=?",
        (company_id, period),
    ).rowcount
    num = conn.execute(
        "DELETE FROM voucher_number_map WHERE company_id=? AND channel='meesho' "
        "AND invoice_no LIKE ?",
        (company_id, f"%-{yymm}-%"),
    ).rowcount
    conn.commit()
    return {"exported_removed": exp, "numbers_removed": num, "period": period}
