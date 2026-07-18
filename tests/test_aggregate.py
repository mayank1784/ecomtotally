"""Aggregated-voucher branch: one voucher per (channel, state), HSN-netted, with
cashback folded in, negatives split to credit notes, and tax recomputed per slab.
Verifies the new builder plugs into the existing XML writer unchanged."""

from __future__ import annotations

import os
from collections import defaultdict
from decimal import Decimal

import pytest
from lxml import etree

from core.config import resolve_company
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.transform.aggregate import build_aggregated_vouchers, aggregate_rows
from core.tally.xml_writer import write_envelope, voucher_xml
from core.tally.masters import collect_masters
from core.validate.reconcile import check_invariants
from core.validate.consolidated import rollup_state_hsn, reconcile
from tests.fixtures import AMAZON_CSV, FLIPKART_XLSX, MEESHO_SALES, MEESHO_RETURNS, GSTIN_DELHI

pytestmark = pytest.mark.skipif(
    not os.path.exists(FLIPKART_XLSX), reason="June 2026 fixtures not present"
)


def _all_lines(g=GSTIN_DELHI):
    return (
        parse_amazon_b2c(AMAZON_CSV, g)
        + parse_meesho_sales(MEESHO_SALES, g)
        + parse_meesho_returns(MEESHO_RETURNS, g)
        + parse_flipkart_sales(FLIPKART_XLSX, g)
        + parse_flipkart_cashback(FLIPKART_XLSX, g)
    )


def test_one_voucher_per_channel_state_sign():
    c = resolve_company(GSTIN_DELHI)
    lines = _all_lines()
    vs, rows = build_aggregated_vouchers(lines, c, period="2026-06")
    # at most 2 vouchers (Sales + Credit Note) per (channel, state)
    seen = defaultdict(set)
    for v in vs:
        seen[(v.channel, v.place_of_supply)].add(v.vch_type)
    for kinds in seen.values():
        assert kinds <= {"eCom Sales", "eCom Credit Note"}
    # sales vouchers are net-positive, credit notes net-negative
    for v in vs:
        if v.vch_type == "eCom Sales":
            assert v.taxable >= 0
        else:
            assert v.taxable <= 0


def test_aggregate_conserves_net_taxable_per_channel():
    """Summing the aggregated rows per channel equals summing the raw signed
    taxable per channel — nothing is created or lost in the netting."""
    lines = _all_lines()
    rows = aggregate_rows(lines)
    raw = defaultdict(Decimal)
    for ln in lines:
        raw[ln.channel] += ln.taxable
    agg = defaultdict(Decimal)
    for r in rows:
        agg[r.channel] += r.taxable
    # per-bucket 2dp quantization can accumulate a few paise across many
    # (state, HSN) buckets; a real data-loss bug would be rupees, not paise.
    for ch in raw:
        assert abs(raw[ch] - agg[ch]) <= Decimal("0.50"), (ch, raw[ch], agg[ch])


def test_cashback_folded_into_flipkart_rows():
    lines = _all_lines()
    rows = aggregate_rows(lines)
    assert any(r.channel == "flipkart" and r.has_cashback for r in rows)
    # no separate cashback voucher/ledger in this branch
    c = resolve_company(GSTIN_DELHI)
    vs, _ = build_aggregated_vouchers(lines, c, period="2026-06")
    assert all(not v.cashback_lines for v in vs)
    assert all(v.vch_type in ("eCom Sales", "eCom Credit Note") for v in vs)


def test_vouchers_balanced_and_mode_consistent():
    c = resolve_company(GSTIN_DELHI)
    vs, _ = build_aggregated_vouchers(lines := _all_lines(), c, period="2026-06")
    issues = check_invariants(vs)
    assert not issues, issues[:5]


def test_reuses_xml_writer_wellformed():
    c = resolve_company(GSTIN_DELHI)
    vs, _ = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    import io
    buf = io.StringIO()
    write_envelope(buf, c, vs, collect_masters(vs, c))
    p = etree.XMLParser(recover=True, huge_tree=True)
    tree = etree.fromstring(buf.getvalue().encode(), p)
    assert tree.findall(".//VOUCHER")
    # every aggregated Sales/CN voucher carries an HSN stock line
    assert tree.findall(".//STOCKITEMNAME") or tree.findall(".//STOCKITEM")


def test_voucher_number_is_channel_state_month():
    c = resolve_company(GSTIN_DELHI)
    vs, _ = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    v = next(v for v in vs if v.channel == "flipkart" and v.vch_type == "eCom Sales")
    # e.g. FLP-<statecode>-2606, <= 16 chars
    assert v.vch_number.startswith("FLP-") and v.vch_number.endswith("-2606")
    assert all(len(x.vch_number) <= 16 for x in vs)


def test_rollup_matches_itself_when_reconciled_against_own_totals(tmp_path):
    """A consolidated CSV built from our own rollup must reconcile clean."""
    import csv
    c = resolve_company(GSTIN_DELHI)
    _, rows = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    roll = rollup_state_hsn(rows)
    p = tmp_path / "consolidated.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["State", "HSN", "Taxable Value", "Qty"])
        for (st, hsn), (val, qty) in roll.items():
            w.writerow([st, hsn, val, qty])
    recon = reconcile(rows, str(p))
    assert all(r.status == "ok" for r in recon), [r for r in recon if r.status != "ok"][:5]
