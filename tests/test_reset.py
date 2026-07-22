"""Clearing cached/learned data — per company and global reset."""

from __future__ import annotations

from decimal import Decimal

from core.store.db import connect
from core.store.companies import seed_defaults
from core.store.reset import (
    data_summary, clear_company_data, reset_all, LEARNED_TABLES, EXPORT_TABLES,
)


def _seed(conn, cid):
    conn.execute("INSERT INTO item_master (company_id,item_key,tally_stock_name,channel,"
                 "export_status) VALUES (?,?,?,?, 'pending')", (cid, "k1", "Item 1", "meesho"))
    conn.execute("INSERT INTO item_attribute (company_id,item_key,hsn,gst_rate,effective_from) "
                 "VALUES (?,?,?,?,?)", (cid, "k1", "630419", "5", "2026-06-01"))
    conn.execute("INSERT INTO hsn_remap VALUES (?,?,?)", (cid, "6304", "630419"))
    conn.execute("INSERT INTO exported_voucher (company_id,vch_number,vch_type,period,exported_at) "
                 "VALUES (?,?,?,?,?)", (cid, "MI-1", "eCom Sales", "2026-06", "now"))
    conn.commit()


def test_clear_company_data_learned_vs_exports():
    conn = connect(":memory:"); seed_defaults(conn)
    _seed(conn, "jain_delhi")
    assert data_summary(conn, "jain_delhi")["item_master"] == 1
    # clear only exports -> learned stays
    clear_company_data(conn, "jain_delhi", learned=False, exports=True)
    s = data_summary(conn, "jain_delhi")
    assert s["exported_voucher"] == 0 and s["item_master"] == 1
    # clear learned (item_attribute FK to item_master handled by order)
    clear_company_data(conn, "jain_delhi", learned=True, exports=False)
    s = data_summary(conn, "jain_delhi")
    assert all(s[t] == 0 for t in LEARNED_TABLES)


def test_reset_all_keeps_company_configs():
    conn = connect(":memory:"); seed_defaults(conn)
    _seed(conn, "jain_delhi"); _seed(conn, "jain_wb")
    n = reset_all(conn, keep_companies=True)
    assert n > 0
    for t in LEARNED_TABLES + EXPORT_TABLES:
        assert conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"] == 0
    assert conn.execute("SELECT COUNT(*) c FROM company").fetchone()["c"] == 2  # kept
