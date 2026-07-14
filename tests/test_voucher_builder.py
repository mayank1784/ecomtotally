"""P2 regression gate: the June build must reproduce the golden voucher structure
exactly (§1.6) with zero invariant violations."""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

from core.config import resolve_company
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.transform.voucher_builder import build_vouchers
from core.validate.reconcile import check_invariants, summarize
from tests.fixtures import (
    AMAZON_CSV, MEESHO_SALES, MEESHO_RETURNS, FLIPKART_XLSX, GSTIN_DELHI,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)

GOLDEN_BY_TYPE = {
    "eCom Sales": 17239,
    "eCom Return": 3219,
    "eCom Debit Note": 1926,
    "eCom Credit Note": 414,
}
GOLDEN_TOTAL = 22798


@pytest.fixture(scope="module")
def june_vouchers():
    g = GSTIN_DELHI
    c = resolve_company(g)
    lines = (
        parse_amazon_b2c(AMAZON_CSV, g)
        + parse_meesho_sales(MEESHO_SALES, g)
        + parse_meesho_returns(MEESHO_RETURNS, g)
        + parse_flipkart_sales(FLIPKART_XLSX, g)
        + parse_flipkart_cashback(FLIPKART_XLSX, g)
    )
    return build_vouchers(lines, c)


def test_voucher_counts_match_golden(june_vouchers):
    s = summarize(june_vouchers)
    assert s["count"] == GOLDEN_TOTAL
    assert s["by_type"] == GOLDEN_BY_TYPE


def test_no_invariant_violations(june_vouchers):
    issues = check_invariants(june_vouchers)
    assert issues == [], f"{len(issues)} issues, e.g. {issues[:3]}"


def test_every_voucher_balances(june_vouchers):
    for v in june_vouchers:
        bal = v.taxable + v.cgst + v.sgst + v.igst + v.roundoff - v.invoice_total
        assert abs(bal) <= Decimal("0.02")
        # party debit/credit equals the full invoice, opposite sign
        assert v.party_amount == -v.invoice_total


def test_gst_mode_splits_correctly(june_vouchers):
    for v in june_vouchers:
        if v.gst_mode == "local":
            assert abs(v.igst) <= Decimal("0.02")
        else:
            assert abs(v.cgst) <= Decimal("0.02") and abs(v.sgst) <= Decimal("0.02")
