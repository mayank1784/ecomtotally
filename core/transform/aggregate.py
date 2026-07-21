"""Aggregated per-(channel, state) voucher builder — the branch's alternative to
the per-order pipeline in :mod:`core.transform.voucher_builder`.

Instead of one voucher per marketplace order, this produces, for each filing
month:

  * ONE consolidated voucher per (channel, state) for the positive net, and
  * ONE credit note per (channel, state) for any negative net,

where every HSN's sales, returns AND Flipkart cashback (all plus/minus, from all
uploaded files) are summed into a single stock-item line. Signs: ``taxable`` is
already signed at the parser (sales +, returns/cashback − where applicable);
``qty`` is unsigned, so the direction supplies its sign.

The line's GST rate is looked up per HSN (one rate per HSN, by design); the unit
rate is auto-derived (value / qty) by :class:`InventoryLine`; and the voucher
tax is recomputed as ``round(net_taxable × rate)`` per slab by the existing
:class:`Voucher` engine — so :mod:`core.tally.xml_writer` emits these unchanged.
"""

from __future__ import annotations

import dataclasses as dc
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_CEILING
from typing import Optional

from core.config import Company
from core.geo import state_code
from core.master.item_master import derive_item
from core.model import NormalizedLine
from core.transform.gst import GstMode, gst_mode, q2
from core.transform.voucher_builder import InventoryLine, Voucher, _resolve_home

# Channel -> 3-letter prefix for the aggregated voucher number.
_CHAN_PREFIX = {"amazon": "AMZ", "meesho": "MEE", "flipkart": "FLP"}


@dataclass(slots=True)
class AggRow:
    """One aggregated (channel, state, HSN) net total — the reconciliation grain
    before the per-(state, HSN) cross-channel rollup."""

    channel: str
    state: str
    hsn: str
    rate: Decimal
    qty: Decimal              # net, signed (sales − returns)
    taxable: Decimal          # net, signed
    n_lines: int = 0          # source rows folded in (audit)
    has_cashback: bool = False

    @property
    def tax(self) -> Decimal:
        """round(net_taxable × rate) — magnitude of the GST on this row."""
        return q2(self.taxable * self.rate / 100)


def _period_bounds(period: str) -> tuple[date, date]:
    yr, mo = (int(x) for x in period.split("-"))
    start = date(yr, mo, 1)
    from datetime import timedelta
    end = date(yr + (mo == 12), (mo % 12) + 1, 1) - timedelta(days=1)
    return start, end


def _infer_period(lines: list[NormalizedLine]) -> Optional[str]:
    """Most common YYYY-MM among the lines — used when no period is passed."""
    if not lines:
        return None
    from collections import Counter
    c = Counter(f"{ln.line_date.year:04d}-{ln.line_date.month:02d}" for ln in lines)
    return c.most_common(1)[0][0]


def _sign(ln: NormalizedLine) -> Decimal:
    return Decimal("1") if ln.direction == "sale" else Decimal("-1")


def aggregate_rows(lines: list[NormalizedLine]) -> list[AggRow]:
    """Net every line into (channel, state, HSN, rate) buckets.

    ``taxable`` is summed as-is (already signed). ``qty`` is summed as
    ``|qty| × direction-sign`` so returns subtract quantity; cashback (qty 0)
    only moves value. Rate is part of the key so a genuine mid-month rate change
    on one HSN lands in two rows instead of being silently blended."""
    buckets: dict[tuple, AggRow] = {}
    for ln in lines:
        state = ln.place_of_supply or ""
        key = (ln.channel, state, ln.hsn, Decimal(ln.gst_rate))
        row = buckets.get(key)
        if row is None:
            row = AggRow(channel=ln.channel, state=state, hsn=ln.hsn,
                         rate=Decimal(ln.gst_rate), qty=Decimal("0"), taxable=Decimal("0"))
            buckets[key] = row
        row.taxable += ln.taxable
        row.qty += abs(ln.qty) * _sign(ln)
        row.n_lines += 1
        if ln.is_cashback:
            row.has_cashback = True
    rows = [AggRow(r.channel, r.state, r.hsn, r.rate, q2(r.qty), q2(r.taxable),
                   r.n_lines, r.has_cashback) for r in buckets.values()]
    rows.sort(key=lambda r: (r.channel, state_code(r.state), r.hsn))
    return rows


def _stock_line(row: AggRow, company: Company, mode: GstMode) -> InventoryLine:
    # derive_item is keyed off (channel, HSN, rate); build a minimal proxy line.
    proxy = NormalizedLine(
        company_id=company.company_id, gstin=company.gstin, channel=row.channel,  # type: ignore[arg-type]
        direction="sale", source_voucher_no="", line_date=date.today(),
        place_of_supply=row.state, hsn=row.hsn, gst_rate=row.rate,
        qty=abs(row.qty), taxable=row.taxable,
    )
    _, stock_name, _ = derive_item(proxy, company)
    ledger = company.sales_ledgers.local if mode == "local" else company.sales_ledgers.interstate
    return InventoryLine(
        stock_name=stock_name, hsn=row.hsn, rate=row.rate, qty=row.qty,
        taxable=row.taxable, cgst=Decimal("0"), sgst=Decimal("0"), igst=Decimal("0"),
        sales_ledger=ledger,
    )


def build_aggregated_vouchers(
    lines: list[NormalizedLine],
    company: Company,
    period: Optional[str] = None,
) -> tuple[list[Voucher], list[AggRow]]:
    """Return (vouchers, aggregated-rows). One eCom Sales + one eCom Credit Note
    per (channel, state), dated the last day of ``period`` (or the inferred
    filing month). Fully-netted (zero) HSNs are dropped."""
    rows = aggregate_rows(lines)
    period = period or _infer_period(lines)
    vdate = _period_bounds(period)[1] if period else date.today()
    yymm = f"{vdate.year % 100:02d}{vdate.month:02d}"
    try:
        threshold = Decimal(str(company.b2cl_threshold or "0"))
    except Exception:  # noqa: BLE001
        threshold = Decimal("0")

    # group rows by (channel, state); split each into positive / negative net.
    by_cs: dict[tuple, list[AggRow]] = defaultdict(list)
    for r in rows:
        by_cs[(r.channel, r.state)].append(r)

    vouchers: list[Voucher] = []
    for (channel, state), grp in by_cs.items():
        rep = next(ln for ln in lines if ln.channel == channel and ln.place_of_supply == state)
        home = _resolve_home(company, rep)
        mode = gst_mode(state, home)
        code = state_code(state)
        prefix = _CHAN_PREFIX.get(channel, channel.upper()[:3])
        base_no = f"{prefix}-{code}-{yymm}"

        # Per (channel, state): positive-net HSNs go to the eCom Sales voucher,
        # negative-net HSNs to a separate eCom Credit Note (suffixed /C). So a
        # state with only sales gets one voucher per channel (the ~3-per-state
        # base case); a state with net-refunded HSNs also gets a credit note.
        pos: list[InventoryLine] = []
        neg: list[InventoryLine] = []
        for r in grp:
            if r.taxable == 0 and r.qty == 0:
                continue                       # perfectly netted out — no line
            line = _stock_line(r, company, mode)
            (pos if r.taxable >= 0 else neg).append(line)

        _emit(vouchers, company, channel, company.voucher_types.sales, base_no,
              vdate, state, mode, home, pos, threshold)
        _emit(vouchers, company, channel, company.voucher_types.credit_note,
              f"{base_no}/C", vdate, state, mode, home, neg, threshold)

    vouchers.sort(key=lambda v: (v.vch_type, v.channel, v.vch_number))
    return vouchers, rows


def _split_lines(lines: list[InventoryLine], n: int) -> list[list[InventoryLine]]:
    """Divide each line's taxable & qty into ``n`` parts that sum back exactly
    (rounding remainder on the last part), so n sub-vouchers reproduce the total."""
    parts: list[list[InventoryLine]] = [[] for _ in range(n)]
    for ln in lines:
        tx_each, qt_each = q2(ln.taxable / n), q2(ln.qty / n)
        for i in range(n):
            if i < n - 1:
                tx, qt = tx_each, qt_each
            else:
                tx, qt = q2(ln.taxable - tx_each * (n - 1)), q2(ln.qty - qt_each * (n - 1))
            parts[i].append(dc.replace(ln, taxable=tx, qty=qt))
    return parts


def _emit(vouchers, company, channel, vch_type, number, vdate, state, mode, home,
          inv_lines, threshold: Decimal) -> None:
    """Append the voucher, splitting an inter-state voucher into sub-vouchers each
    below the B2C-Large threshold so Tally files them as B2C Small (Table 7)."""
    if not inv_lines:
        return
    v = _voucher(company, channel, vch_type, number, vdate, state, mode, home, inv_lines)
    inv_val = abs(v.invoice_total)
    if mode != "interstate" or threshold <= 0 or inv_val <= threshold:
        vouchers.append(v)
        return
    n = max(2, int((inv_val / threshold).to_integral_value(rounding=ROUND_CEILING)))
    for i, part in enumerate(_split_lines(inv_lines, n), 1):
        vouchers.append(_voucher(company, channel, vch_type, f"{number}-{i}",
                                 vdate, state, mode, home, part))


def _voucher(company, channel, vch_type, number, vdate, state, mode, home, inv_lines) -> Voucher:
    return Voucher(
        company_id=company.company_id, channel=channel, vch_type=vch_type,
        vch_number=number, date=vdate, party_ledger={
            "amazon": company.party.amazon,
            "meesho": company.party.meesho,
            "flipkart": company.party.flipkart,
        }[channel],
        place_of_supply=state, gst_mode=mode,
        cmp_gstin=company.gstin or "", cmp_state=home,
        order_ref=number, source_order_no=number,
        inventory_lines=inv_lines,
    )
