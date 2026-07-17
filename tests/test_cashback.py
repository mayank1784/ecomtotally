"""Flipkart cashback (eCom Debit/Credit Note) GST completeness — the fields Tally
needs so the notes don't land in GSTR-1 "uncertain transactions"."""

from __future__ import annotations

import os
import re

import pytest

from core.config import resolve_company
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.transform.voucher_builder import build_vouchers
from core.tally.masters import collect_masters, cashback_ledger_xml
from tests.fixtures import FLIPKART_XLSX, GSTIN_DELHI

pytestmark = pytest.mark.skipif(
    not os.path.exists(FLIPKART_XLSX), reason="June 2026 fixtures not present"
)


def test_cashback_hsn_resolved_from_sales_report():
    lines = parse_flipkart_cashback(FLIPKART_XLSX, GSTIN_DELHI)
    assert lines, "expected cashback rows"
    # every cashback line gets a 6-digit HSN via the Order Item ID join
    assert all(len(ln.hsn) == 6 for ln in lines), "cashback HSN not resolved"


def test_cashback_ledger_master_has_gst_rate_and_hsn():
    c = resolve_company(GSTIN_DELHI)
    lines = parse_flipkart_cashback(FLIPKART_XLSX, GSTIN_DELHI)
    vs = build_vouchers(lines, c)
    masters = collect_masters(vs, c)
    for name in ("Cashback @5%", "Cashback @18%"):
        m = re.search(rf'<LEDGER NAME="{re.escape(name)}".*?</LEDGER>', masters, re.S)
        assert m, f"{name} ledger missing"
        block = m.group(0)
        assert "<GSTDETAILS.LIST>" in block          # rate defined -> tax verifiable
        assert "<GSTRATE>" in block
        assert "<HSNCODE>" in block                   # HSN defined -> not "Not Applicable"


def test_cashback_ledger_rate_matches_name():
    assert "<GSTRATE> 18</GSTRATE>" in cashback_ledger_xml("Cashback @18%", __import__("decimal").Decimal("18"), "392410")
    assert "<HSNCODE>392410</HSNCODE>" in cashback_ledger_xml("Cashback @18%", __import__("decimal").Decimal("18"), "392410")
