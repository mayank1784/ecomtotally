"""Voucher builder (§3.3, §6) — merge NormalizedLine[] into Tally-ready vouchers.

- Group lines by (channel, is_cashback, source_voucher_no) -> one voucher.
- gst_mode from POS vs company home state.
- vch_type from direction (Amazon/Meesho by file/txn; Flipkart sign-driven) or
  the inverted cashback note type.
- Tax: Amazon/Flipkart trust reported amounts; Meesho recomputes per line.
- Cashback notes book to a Cashback @X% ledger (no stock item).
- invoice_total = taxable + cgst + sgst + igst; party AMOUNT = -invoice_total, so
  every voucher balances by construction (§1.5 / §7.3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

_ONE_DAY = timedelta(days=1)

from core.config import Company
from core.model import NormalizedLine
from core.master.item_master import derive_item
from core.transform.gst import gst_mode, q2, compute_meesho_tax, split_total_tax, GstMode


@dataclass(slots=True)
class InventoryLine:
    stock_name: str
    hsn: str
    rate: Decimal            # gst rate %
    qty: Decimal
    taxable: Decimal         # signed
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    sales_ledger: str

    @property
    def unit_rate(self) -> Decimal:
        if self.qty == 0:
            return q2(abs(self.taxable))
        return q2(abs(self.taxable) / abs(self.qty))


@dataclass(slots=True)
class CashbackLine:
    ledger: str              # Cashback @5% / @18%
    hsn: str
    rate: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


@dataclass(slots=True)
class Voucher:
    company_id: str
    channel: str
    vch_type: str
    vch_number: str
    date: date
    party_ledger: str
    place_of_supply: str
    gst_mode: GstMode
    cmp_gstin: str
    cmp_state: str
    order_ref: Optional[str] = None       # BILLALLOCATIONS NAME
    orig_ref: Optional[str] = None        # original invoice (returns/CNs)
    source_order_no: str = ""             # base order no — key for number mapping/back-map
    inventory_lines: list[InventoryLine] = field(default_factory=list)
    cashback_lines: list[CashbackLine] = field(default_factory=list)
    roundoff: Decimal = Decimal("0.00")

    # ---- totals -----------------------------------------------------------
    # Tax is recomputed as round(taxable x rate) per GST-rate slab at the voucher
    # level — exactly how Tally auto-computes it — so Tally's own recomputation
    # matches our ledger amounts (no "expected vs modified tax amount" mismatch).
    @property
    def taxable(self) -> Decimal:
        return q2(sum((l.taxable for l in self._all()), Decimal("0")))

    def _taxable_by_rate(self) -> dict:
        from collections import defaultdict
        d: dict = defaultdict(Decimal)
        for l in self._all():
            d[Decimal(l.rate)] += l.taxable
        return d

    @property
    def cgst(self) -> Decimal:
        if self.gst_mode != "local":
            return Decimal("0.00")
        return q2(sum((q2(tx * r / 2 / 100) for r, tx in self._taxable_by_rate().items()),
                      Decimal("0")))

    @property
    def sgst(self) -> Decimal:
        return self.cgst

    @property
    def igst(self) -> Decimal:
        if self.gst_mode != "interstate":
            return Decimal("0.00")
        return q2(sum((q2(tx * r / 100) for r, tx in self._taxable_by_rate().items()),
                      Decimal("0")))

    @property
    def invoice_total(self) -> Decimal:
        return q2(self.taxable + self.cgst + self.sgst + self.igst + self.roundoff)

    @property
    def party_amount(self) -> Decimal:
        return q2(-self.invoice_total)

    def _all(self):
        return list(self.inventory_lines) + list(self.cashback_lines)

    @property
    def is_return_like(self) -> bool:
        return self.vch_type in ("eCom Return", "eCom Credit Note")


def _resolve_home(company: Company, line: NormalizedLine) -> str:
    """Home state for the GST split. Blank-GSTIN company derives it per-row from
    the row's own Seller GSTIN."""
    if company.home_state:
        return company.home_state
    from core.geo import home_state_from_gstin
    return home_state_from_gstin(line.gstin)


VCH_NUMBER_MAX = 16   # Tally Prime voucher-number field limit


def fit_voucher_number(num: str, limit: int = VCH_NUMBER_MAX) -> str:
    """Tally rejects voucher numbers longer than 16 chars. Meesho base order
    numbers are 18-19 digits (+ '/C' on returns), so keep the last `limit`
    characters — the low-order digits are the most variable, and the '/C' suffix
    rides along, so sale/return stay distinct and (verified on real data) unique."""
    return num if len(num) <= limit else num[-limit:]


def _clamp_to_period(d: date, period: Optional[str]) -> date:
    """report_month policy: pull any date outside the filing month onto its 1st,
    so a previous-month order in this month's file still lands in this month's
    GST return instead of a (possibly closed) prior period (§11 #1)."""
    if not period:
        return d
    yr, mo = (int(x) for x in period.split("-"))
    start = date(yr, mo, 1)
    end = date(yr + (mo == 12), (mo % 12) + 1, 1) - _ONE_DAY
    if d < start:
        return start
    if d > end:
        return end
    return d


def build_vouchers(
    lines: list[NormalizedLine],
    company: Company,
    period: Optional[str] = None,       # 'YYYY-MM' — enables report_month clamping
) -> list[Voucher]:
    # group. Direction is part of the key: a Meesho sub_order_num appears in BOTH
    # the sales and returns files (sold then returned) and must become two
    # separate vouchers (one eCom Sales, one eCom Return), not one merged voucher.
    groups: dict[tuple, list[NormalizedLine]] = {}
    for ln in lines:
        key = (ln.channel, ln.is_cashback, ln.direction, ln.source_voucher_no)
        groups.setdefault(key, []).append(ln)

    clamp = company.voucher_date_policy == "report_month"
    vouchers: list[Voucher] = []
    for (channel, is_cashback, _direction, vch_no), grp in groups.items():
        rep = grp[0]
        home = _resolve_home(company, rep)
        mode = gst_mode(rep.place_of_supply, home)

        if is_cashback:
            v = _build_cashback(grp, company, channel, vch_no, mode, home)
        else:
            v = _build_inventory(grp, company, channel, vch_no, mode, home)
        # vch_number is left at the full natural value here; number_vouchers()
        # (DB-backed) assigns the final <=16-char Tally number + back-maps refs.
        if clamp:
            v.date = _clamp_to_period(v.date, period)
        vouchers.append(v)

    vouchers.sort(key=lambda v: (v.vch_type, v.date, v.vch_number))
    return vouchers


def _party_ledger(company: Company, channel: str) -> str:
    return {
        "amazon": company.party.amazon,
        "meesho": company.party.meesho,
        "flipkart": company.party.flipkart,
    }[channel]


def _reported_total(grp) -> Optional[Decimal]:
    vals = [ln.reported_invoice for ln in grp if ln.reported_invoice is not None]
    return q2(sum(vals, Decimal("0"))) if vals else None


def _apply_roundoff(v: Voucher, reported_total: Optional[Decimal], limit: Decimal = Decimal("5.00")):
    """Match the marketplace's stated invoice total via a roundoff line, but only
    for a genuine paise/rupee rounding gap (<= limit). Larger gaps are left alone
    so real errors surface in reconciliation instead of being masked."""
    if reported_total is None:
        return
    base = v.taxable + v.cgst + v.sgst + v.igst
    diff = q2(reported_total - base)
    if diff != 0 and abs(diff) <= limit:
        v.roundoff = diff


def _build_inventory(grp, company, channel, vch_no, mode, home) -> Voucher:
    rep = grp[0]
    vt = company.voucher_types.sales if rep.direction == "sale" else company.voucher_types.ret
    sales_ledger = company.sales_ledgers.local if mode == "local" else company.sales_ledgers.interstate

    # Meesho return vouchers are suffixed '/C' in Tally so a returned order's
    # credit note doesn't collide with its sale voucher number (verified vs golden).
    number = vch_no
    if channel == "meesho" and rep.direction == "return":
        number = f"{vch_no}/C"

    inv_lines: list[InventoryLine] = []
    for ln in grp:
        _, stock_name, _ = derive_item(ln, company)
        taxable = q2(ln.taxable)
        if channel == "meesho":
            cgst, sgst, igst = compute_meesho_tax(taxable, ln.gst_rate, mode)
        elif channel == "amazon":
            # per-head columns are promo-inflated; split the reliable total
            cgst, sgst, igst = split_total_tax(ln.reported_tax_total or 0, mode)
        else:  # flipkart — reported per-head amounts are reliable
            cgst, sgst, igst = q2(ln.reported_cgst or 0), q2(ln.reported_sgst or 0), q2(ln.reported_igst or 0)
        inv_lines.append(InventoryLine(
            stock_name=stock_name, hsn=ln.hsn, rate=ln.gst_rate, qty=ln.qty,
            taxable=taxable, cgst=cgst, sgst=sgst, igst=igst, sales_ledger=sales_ledger,
        ))

    v = Voucher(
        company_id=company.company_id, channel=channel, vch_type=vt, vch_number=number,
        date=rep.line_date, party_ledger=_party_ledger(company, channel),
        place_of_supply=rep.place_of_supply, gst_mode=mode,
        cmp_gstin=company.gstin or rep.gstin, cmp_state=home,
        order_ref=rep.order_id or vch_no, orig_ref=rep.orig_ref,
        source_order_no=vch_no,
        inventory_lines=inv_lines,
    )
    # Only Flipkart carries a roundoff line (golden: ~67, all Flipkart). Amazon &
    # Meesho invoice totals equal taxable+tax by construction, so no roundoff.
    if channel == "flipkart":
        _apply_roundoff(v, _reported_total(grp))
    return v


def _build_cashback(grp, company, channel, vch_no, mode, home) -> Voucher:
    rep = grp[0]
    vt = (company.voucher_types.debit_note if rep.note_type == "debit_note"
          else company.voucher_types.credit_note)
    cb_lines: list[CashbackLine] = []
    for ln in grp:
        taxable = q2(ln.taxable)
        cgst, sgst, igst = q2(ln.reported_cgst or 0), q2(ln.reported_sgst or 0), q2(ln.reported_igst or 0)
        cb_lines.append(CashbackLine(
            ledger=company.cashback_ledger(ln.gst_rate, ln.hsn), hsn=ln.hsn, rate=ln.gst_rate,
            taxable=taxable, cgst=cgst, sgst=sgst, igst=igst,
        ))
    v = Voucher(
        company_id=company.company_id, channel=channel, vch_type=vt, vch_number=vch_no,
        date=rep.line_date, party_ledger=company.party.flipkart,
        place_of_supply=rep.place_of_supply, gst_mode=mode,
        cmp_gstin=company.gstin or rep.gstin, cmp_state=home,
        order_ref=rep.order_id or vch_no, orig_ref=rep.orig_ref,
        source_order_no=vch_no,
        cashback_lines=cb_lines,
    )
    _apply_roundoff(v, _reported_total(grp))
    return v
