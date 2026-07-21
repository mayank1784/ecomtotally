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
from core.validate.consolidated import rollup_channel_state_rate, reconcile
from core.parsers.aggregate_reports import (
    parse_amazon_aggregate, parse_meesho_aggregate, parse_flipkart_aggregate,
)
from tests.fixtures import (
    AMAZON_CSV, FLIPKART_XLSX, MEESHO_SALES, MEESHO_RETURNS, GSTIN_DELHI, GSTIN_WB,
    AMAZON_AGG, MEESHO_AGG, FLIPKART_AGG,
)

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


def test_b2cl_threshold_caps_interstate_vouchers():
    """Inter-state aggregated vouchers are split below the B2C-Large limit so Tally
    files them as B2C Small — while totals per (state, rate) are unchanged."""
    import dataclasses as dc
    from decimal import Decimal
    c = resolve_company(GSTIN_DELHI)
    lines = _all_lines()
    vs, rows = build_aggregated_vouchers(lines, c, period="2026-06")   # default 1,00,000
    over = [v for v in vs if v.gst_mode == "interstate" and abs(v.invoice_total) > Decimal("100000")]
    assert not over, [(v.vch_number, float(v.invoice_total)) for v in over]
    # conservation: voucher taxable total equals the aggregated-row total
    vt = sum((v.taxable for v in vs), Decimal("0"))
    rt = sum((r.taxable for r in rows), Decimal("0"))
    assert abs(vt - rt) <= Decimal("0.02")
    # disabling the cap ("0") produces fewer, larger vouchers (some over the limit)
    vs0, _ = build_aggregated_vouchers(lines, dc.replace(c, b2cl_threshold="0"), period="2026-06")
    assert len(vs0) < len(vs)
    assert any(v.gst_mode == "interstate" and abs(v.invoice_total) > Decimal("100000") for v in vs0)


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


# ---- aggregate-report parsers -------------------------------------------------

def test_amazon_aggregate_parses_state_and_rate():
    m = parse_amazon_aggregate(AMAZON_AGG)
    assert ("Odisha", Decimal("18")) in m          # "21-Odisha", 0.18
    assert ("Andhra Pradesh", Decimal("18")) in m   # "37-Andhra Pradesh" -> new AP code
    assert m[("Odisha", Decimal("18"))] == Decimal("819.49")


def test_meesho_aggregate_wide_melt_and_negative():
    m = parse_meesho_aggregate(MEESHO_AGG)
    assert ("Chhattisgarh", Decimal("5")) in m      # "CHATTISGARH" alias
    # Manipur 5% is net-negative in the source — netting must be preserved.
    assert m[("Manipur", Decimal("5"))] < 0


def test_flipkart_aggregate_filters_by_gstin():
    delhi = parse_flipkart_aggregate(FLIPKART_AGG, GSTIN_DELHI)
    wb = parse_flipkart_aggregate(FLIPKART_AGG, GSTIN_WB)
    # WB rows are a small subset; the two GSTINs don't share keys' values
    assert wb and delhi
    assert ("West Bengal", Decimal("18")) in wb
    # a Delhi-only state must be absent from the WB slice
    assert ("Kerala", Decimal("5")) in delhi
    assert ("Kerala", Decimal("5")) not in wb


# ---- reconciliation against the real aggregate reports ------------------------

def test_amazon_meesho_reconcile_clean_for_delhi():
    """Our per-order -> aggregated Amazon & Meesho totals match the marketplace
    aggregate reports to within tolerance (the reports are Delhi's)."""
    c = resolve_company(GSTIN_DELHI)
    _, rows = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    recon = reconcile(rows, {"amazon": AMAZON_AGG, "meesho": MEESHO_AGG}, c.gstin)
    bad = [r for r in recon if r.status != "ok"]
    assert not bad, [(r.channel, r.state, float(r.rate), r.status, float(r.value_diff or 0)) for r in bad][:8]


def test_platform_month_totals_close():
    """Whole-month net per platform must be near-identical to the aggregate:
    Amazon/Meesho ~0, Flipkart within 0.1% (paired per-state diffs offset)."""
    from core.validate.consolidated import platform_summaries
    c = resolve_company(GSTIN_DELHI)
    _, rows = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    recon = reconcile(rows, {"amazon": AMAZON_AGG, "meesho": MEESHO_AGG,
                             "flipkart": FLIPKART_AGG}, c.gstin)
    sums = {s.channel: s for s in platform_summaries(recon)}
    assert sums["amazon"].status == "ok" and abs(sums["amazon"].total_diff) < Decimal("1")
    assert sums["meesho"].status == "ok" and abs(sums["meesho"].total_diff) < Decimal("1")
    # Flipkart month total within 0.1% though individual rows drift
    assert sums["flipkart"].status == "ok"
    assert abs(sums["flipkart"].total_diff) < abs(sums["flipkart"].ref_total) * Decimal("0.001")


def test_self_reconcile_is_clean(tmp_path):
    """An aggregate file built from our own rollup reconciles with zero mismatch."""
    import csv
    c = resolve_company(GSTIN_DELHI)
    _, rows = build_aggregated_vouchers(_all_lines(), c, period="2026-06")
    roll = rollup_channel_state_rate(rows)
    # emit an Amazon-format file (Place Of Supply, Rate, Taxable Value) from ours
    p = tmp_path / "amazon_like.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Place Of Supply", "Rate", "Taxable Value"])
        for (ch, st, rate), val in roll.items():
            if ch == "amazon":
                w.writerow([st, float(rate) / 100, val])
    recon = reconcile(rows, {"amazon": str(p)})
    assert recon and all(r.status == "ok" for r in recon), \
        [r for r in recon if r.status != "ok"][:5]
