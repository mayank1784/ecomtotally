"""Voucher-number assignment + back-mapping (user design).

Persistent order->invoice map in the DB, so numbers are stable/idempotent across
months:
  - Amazon / Flipkart keep their short natural numbers (IN-*, CN-*, Buyer Invoice
    ID) — already <=16 chars.
  - Meesho base order numbers are 18-20 chars (Tally caps VOUCHERNUMBER at 16),
    so each gets a sequential invoice number carrying a **YYMM month prefix**
    (MI-2604-1 sales, MC-2604-1 returns) so months are separable across lakhs of
    invoices. Sequence resets per month; assigned once and reused (idempotent).

Back-map: a return / credit note references its ORIGINAL sale's invoice number
in Tally's REFERENCE field. We resolve the original across ALL channels:
  - Meesho: sale & return share ``source_order_no`` (base order) — found even for
    a sale booked in a previous month (persistent map).
  - Flipkart/Amazon: sale & return share the Order id (``order_ref``).
If the original sale isn't in the books at all (e.g. returned an item sold before
this tool was used), we still make the note worthy by referencing the order
number itself rather than leaving it blank.
"""

from __future__ import annotations

import sqlite3
from typing import Iterable

from core.config import Company
from core.transform.voucher_builder import Voucher

VCH_NUMBER_MAX = 16

_DIR = {
    "eCom Sales": "sale",
    "eCom Return": "return",
    "eCom Debit Note": "dnote",
    "eCom Credit Note": "cnote",
}
_SYNTH_BASE = {  # per (channel, direction) — only used when the natural number won't fit
    ("meesho", "sale"): "MI",
    ("meesho", "return"): "MC",
    ("meesho", "dnote"): "MD",
    ("meesho", "cnote"): "MK",
}


def _direction(v: Voucher) -> str:
    return _DIR.get(v.vch_type, "sale")


def _fit(s: str) -> str:
    return s if len(s) <= VCH_NUMBER_MAX else s[-VCH_NUMBER_MAX:]


def _load_map(conn, company_id: str) -> dict[tuple, str]:
    rows = conn.execute(
        "SELECT channel, direction, order_no, invoice_no FROM voucher_number_map WHERE company_id=?",
        (company_id,),
    ).fetchall()
    return {(r["channel"], r["direction"], r["order_no"]): r["invoice_no"] for r in rows}


def _max_seq(conn, company_id: str, channel: str, direction: str, prefix: str) -> int:
    rows = conn.execute(
        "SELECT invoice_no FROM voucher_number_map "
        "WHERE company_id=? AND channel=? AND direction=? AND invoice_no LIKE ?",
        (company_id, channel, direction, prefix + "%"),
    ).fetchall()
    hi = 0
    for r in rows:
        tail = r["invoice_no"][len(prefix):]
        if tail.isdigit():
            hi = max(hi, int(tail))
    return hi


def number_vouchers(conn: sqlite3.Connection, company: Company, vouchers: Iterable[Voucher]) -> None:
    """Assign each voucher's final ``vch_number`` (persisting new mappings) and
    back-fill ``orig_ref`` on notes from their original sale. In place."""
    vouchers = list(vouchers)
    cid = company.company_id
    existing = _load_map(conn, cid)
    seq_counters: dict[str, int] = {}
    new_rows: list[tuple] = []

    def assign(v: Voucher) -> str:
        ch, d = v.channel, _direction(v)
        key = (ch, d, v.source_order_no)
        if key in existing:
            return existing[key]
        natural = v.vch_number
        if len(natural) <= VCH_NUMBER_MAX:
            inv = natural                       # Amazon / Flipkart natural numbers
        else:
            base = _SYNTH_BASE.get((ch, d), ch[:1].upper() + d[:1].upper())
            prefix = f"{base}-{v.date:%y%m}-"    # e.g. MI-2604-
            if prefix not in seq_counters:
                seq_counters[prefix] = _max_seq(conn, cid, ch, d, prefix)
            seq_counters[prefix] += 1
            inv = f"{prefix}{seq_counters[prefix]}"
        existing[key] = inv
        new_rows.append((cid, ch, d, v.source_order_no, inv))
        return inv

    # pass 1: sales first so returns can back-map to an already-numbered sale
    for v in sorted(vouchers, key=lambda v: (v.channel, _direction(v) != "sale",
                                             v.date, v.source_order_no)):
        v.vch_number = assign(v)

    if new_rows:
        conn.executemany(
            "INSERT OR IGNORE INTO voucher_number_map "
            "(company_id, channel, direction, order_no, invoice_no) VALUES (?,?,?,?,?)",
            new_rows,
        )
        conn.commit()

    # pass 2: back-map notes/returns -> original sale invoice number.
    # By base order (Meesho, incl. prior-month sales via the persistent map)...
    sale_by_order = {(ch, ono): inv for (ch, d, ono), inv in existing.items() if d == "sale"}
    # ...and by Order id within this batch (Flipkart/Amazon).
    sale_by_ref = {(v.channel, v.order_ref): v.vch_number
                   for v in vouchers if _direction(v) == "sale" and v.order_ref}
    for v in vouchers:
        if _direction(v) == "sale" or v.orig_ref:
            continue
        orig = (sale_by_order.get((v.channel, v.source_order_no))
                or sale_by_ref.get((v.channel, v.order_ref)))
        # original not in the books -> still worthy: reference the order itself
        v.orig_ref = orig or _fit(v.order_ref or v.source_order_no)
