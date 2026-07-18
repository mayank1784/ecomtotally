"""Flipkart cashback (eCom Debit/Credit Note) GST completeness — the fields Tally
needs so the notes don't land in GSTR-1 "uncertain transactions"."""

from __future__ import annotations

import os
import re

import pytest

from core.config import resolve_company
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.transform.voucher_builder import build_vouchers
from core.tally.xml_writer import voucher_xml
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


def test_cashback_ledgers_are_per_rate_and_hsn_fully_defined():
    # One ledger per (rate, HSN) — 5% spans two HSNs on Flipkart — each with its
    # rate + HSN in the master so the voucher can use "As per Masters/Company".
    c = resolve_company(GSTIN_DELHI)
    lines = parse_flipkart_cashback(FLIPKART_XLSX, GSTIN_DELHI)
    vs = build_vouchers(lines, c)
    masters = collect_masters(vs, c)
    names = set(re.findall(r'<LEDGER NAME="(Cashback[^"]+)"', masters))
    assert {"Cashback @5% 570310", "Cashback @5% 630419", "Cashback @18% 392410"} <= names
    for name in names:
        block = re.search(rf'<LEDGER NAME="{re.escape(name)}".*?</LEDGER>', masters, re.S).group(0)
        assert "<GSTRATE>" in block and "<HSNCODE>" in block


def test_cashback_line_uses_as_per_masters_no_override():
    c = resolve_company(GSTIN_DELHI)
    lines = parse_flipkart_cashback(FLIPKART_XLSX, GSTIN_DELHI)
    v = next(v for v in build_vouchers(lines, c) if v.cashback_lines)
    xml = voucher_xml(v, c)
    assert "<GSTRATEINFERAPPLICABILITY>As per Masters/Company</GSTRATEINFERAPPLICABILITY>" in xml
    assert "<GSTHSNINFERAPPLICABILITY>As per Masters/Company</GSTHSNINFERAPPLICABILITY>" in xml
    assert "Specify Details Here" not in xml           # nothing overridden on a cashback note


def test_cashback_ledger_rate_matches_name():
    from decimal import Decimal
    xml = cashback_ledger_xml("Cashback @18% 392410", Decimal("18"), "392410")
    assert "<GSTRATE> 18</GSTRATE>" in xml and "<HSNCODE>392410</HSNCODE>" in xml
