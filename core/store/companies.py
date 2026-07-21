"""Persist Company configs (the Tally Company + Customize Master tabs).

Stored as JSON so the whole nested config (party/voucher/ledger names, toggles,
date policies) round-trips without a migration every time a knob is added.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from datetime import date
from typing import Optional

from core.config import (
    Company, PartyLedgers, VoucherTypes, SalesLedgers, TaxLedgers,
    DEFAULT_COMPANIES,
)


def company_to_dict(c: Company) -> dict:
    return dataclasses.asdict(c)


def company_from_dict(d: dict) -> Company:
    return Company(
        company_id=d["company_id"],
        tally_name=d["tally_name"],
        gstin=d.get("gstin", ""),
        party=PartyLedgers(**d.get("party", {})),
        voucher_types=VoucherTypes(**d.get("voucher_types", {})),
        sales_ledgers=SalesLedgers(**d.get("sales_ledgers", {})),
        tax_ledgers=TaxLedgers(**d.get("tax_ledgers", {})),
        stock_name_strategy=d.get("stock_name_strategy", "hsn"),
        merge_other_with_taxable=d.get("merge_other_with_taxable", True),
        roundoff_ledger=d.get("roundoff_ledger", "roundoff"),
        cashback_ledger_prefix=d.get("cashback_ledger_prefix", "Cashback"),
        unit_name=d.get("unit_name", "Nos"),
        unit_uqc=d.get("unit_uqc", "NOS-NUMBERS"),
        voucher_date_policy=d.get("voucher_date_policy", "report_month"),
        return_date_policy=d.get("return_date_policy", "cancel_return_date"),
        b2cl_threshold=d.get("b2cl_threshold", "100000"),
        hsn_digits=d.get("hsn_digits", "6"),
    )


def save_company(conn: sqlite3.Connection, c: Company):
    conn.execute(
        """INSERT INTO company (company_id, tally_name, gstin, config, added, last_used)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT(company_id) DO UPDATE SET
             tally_name=excluded.tally_name, gstin=excluded.gstin, config=excluded.config""",
        (c.company_id, c.tally_name, c.gstin, json.dumps(company_to_dict(c)),
         date.today().isoformat(), date.today().isoformat()),
    )
    conn.commit()


def list_companies(conn: sqlite3.Connection) -> list[Company]:
    rows = conn.execute("SELECT config FROM company ORDER BY tally_name").fetchall()
    return [company_from_dict(json.loads(r["config"])) for r in rows]


def get_company(conn: sqlite3.Connection, company_id: str) -> Optional[Company]:
    r = conn.execute("SELECT config FROM company WHERE company_id=?", (company_id,)).fetchone()
    return company_from_dict(json.loads(r["config"])) if r else None


def delete_company(conn: sqlite3.Connection, company_id: str):
    conn.execute("DELETE FROM company WHERE company_id=?", (company_id,))
    conn.commit()


def touch_company(conn: sqlite3.Connection, company_id: str):
    conn.execute("UPDATE company SET last_used=? WHERE company_id=?",
                 (date.today().isoformat(), company_id))
    conn.commit()


def seed_defaults(conn: sqlite3.Connection):
    """Populate the two known Jain Enterprises companies on first run."""
    if conn.execute("SELECT COUNT(*) c FROM company").fetchone()["c"] == 0:
        for c in DEFAULT_COMPANIES.values():
            save_company(conn, c)
