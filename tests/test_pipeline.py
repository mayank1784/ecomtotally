"""P4-P6: pipeline orchestration, idempotency, detection, company persistence."""

from __future__ import annotations

import os

import pytest

from core.store.db import connect
from core.store.companies import seed_defaults, get_company, list_companies, save_company
from core.config import Company
from core.detect import detect_file
from core.pipeline import process
from core.tally.xml_writer import write_envelope
from core.tally.masters import collect_masters
from core.store.exported import record_exported, export_log
from tests.fixtures import (
    AMAZON_CSV, MEESHO_SALES, MEESHO_RETURNS, FLIPKART_XLSX, GSTIN_DELHI, GSTIN_WB,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)

FILES = {
    "amazon_b2c": AMAZON_CSV, "meesho_sales": MEESHO_SALES,
    "meesho_returns": MEESHO_RETURNS, "flipkart": FLIPKART_XLSX,
}


def _conn():
    c = connect(":memory:")
    seed_defaults(c)
    return c


def test_detection():
    assert detect_file(AMAZON_CSV).report_type == "amazon_b2c"
    assert detect_file(MEESHO_SALES).report_type == "meesho_sales"
    assert detect_file(MEESHO_RETURNS).report_type == "meesho_returns"
    fk = detect_file(FLIPKART_XLSX)
    assert fk.report_type == "flipkart"
    assert GSTIN_DELHI in fk.gstins and GSTIN_WB in fk.gstins  # multi-GSTIN


def test_company_persistence_roundtrip():
    conn = _conn()
    assert len(list_companies(conn)) == 2
    save_company(conn, Company(company_id="mvnk", tally_name="MVNK Group", gstin="07AAAAA0000A1Z5"))
    got = get_company(conn, "mvnk")
    assert got.tally_name == "MVNK Group" and got.home_state == "Delhi"


def test_process_reconciles_and_manage_table():
    conn = _conn()
    c = get_company(conn, "jain_delhi")
    r = process(c, FILES, conn, seed_new_items=True)
    assert r.summary["count"] == 22798
    table = {row["Type"]: row for row in r.manage_invoices_table()}
    assert table["Amazon"]["Invoice"] == 561
    assert abs(float(table["Amazon"]["Sales"]) - 130938.73) < 0.02
    assert table["Flipkart"]["Invoice"] == 6583


def test_idempotent_reupload():
    conn = _conn()
    c = get_company(conn, "jain_delhi")
    r1 = process(c, FILES, conn, seed_new_items=True)
    assert len(r1.new_vouchers) == 22798
    record_exported(conn, c.company_id, r1.new_vouchers, "2026-06")
    r2 = process(c, FILES, conn)
    assert len(r2.new_vouchers) == 0          # nothing re-imported
    assert r2.dup_exported == 22798
    assert not r2.divergences                 # items remembered
    assert sum(x["n"] for x in export_log(conn, c.company_id)) == 22798


def test_wb_gstin_isolation():
    conn = _conn()
    c = get_company(conn, "jain_wb")
    r = process(c, {"flipkart": FLIPKART_XLSX}, conn, seed_new_items=True)
    # WB has only Flipkart rows in this data; all vouchers scoped to WB
    assert all(v.cmp_gstin == GSTIN_WB for v in r.vouchers)
    assert r.summary["count"] > 0


def test_delete_month_resets_for_recompute():
    from types import SimpleNamespace
    from core.store.exported import (
        record_exported, exported_periods, delete_month, already_exported,
    )
    conn = _conn()
    cid = "jain_delhi"
    def vch(t, n): return SimpleNamespace(vch_type=t, vch_number=n)
    record_exported(conn, cid, [vch("eCom Sales", "MI-2604-1"), vch("eCom Sales", "IN-1")], "2026-04")
    record_exported(conn, cid, [vch("eCom Sales", "MI-2606-1")], "2026-06")
    conn.executemany("INSERT INTO voucher_number_map VALUES (?,?,?,?,?)", [
        (cid, "meesho", "sale", "o1", "MI-2604-1"),
        (cid, "meesho", "sale", "o2", "MI-2606-1"),
    ])
    conn.commit()

    res = delete_month(conn, cid, "2026-04")
    assert res["exported_removed"] == 2 and res["numbers_removed"] == 1
    # April gone, June intact
    assert [p for p, _ in exported_periods(conn, cid)] == ["2026-06"]
    assert ("eCom Sales", "MI-2604-1") not in already_exported(conn, cid)
    assert ("eCom Sales", "MI-2606-1") in already_exported(conn, cid)
    left = [r[0] for r in conn.execute("SELECT invoice_no FROM voucher_number_map").fetchall()]
    assert left == ["MI-2606-1"]
