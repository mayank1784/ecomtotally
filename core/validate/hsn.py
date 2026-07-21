"""HSN validation (user rules):

  1. HSN codes are assumed 6-digit. A non-6-digit code is flagged for the user
     to convert; the conversion is remembered (``hsn_remap``) and applied to
     future months automatically.
  2. Each HSN has exactly ONE applicable GST rate. If entries show the same HSN
     with more than one rate (within the batch, or differing from the confirmed
     canonical rate), it's flagged so the user can restructure / edit the HSN
     and its rate before an invoice is built on the wrong rate.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Optional

from collections import Counter

from core.model import NormalizedLine


def is_valid_hsn(hsn: str, digits: int = 6) -> bool:
    """True when the HSN is exactly ``digits`` numeric characters (the length the
    company files at — 6 for turnover >= Rs 5cr, else 4)."""
    return bool(re.fullmatch(rf"\d{{{digits}}}", hsn or ""))


def hsn_length_stats(lines: Iterable[NormalizedLine]) -> dict[int, int]:
    """{length: number of DISTINCT HSNs at that length} across the batch — used to
    detect a 4-vs-6 digit mix that needs a user decision."""
    lens = {ln.hsn: len(ln.hsn) for ln in lines if ln.hsn}
    return dict(Counter(lens.values()))


def truncate_remaps(lines: Iterable[NormalizedLine], digits: int = 4) -> dict[str, str]:
    """Remaps that shorten every longer HSN to its first ``digits`` chars (the
    '4-digit chosen' path: drop the last 2 of a 6-digit code)."""
    return {ln.hsn: ln.hsn[:digits] for ln in lines
            if ln.hsn and len(ln.hsn) > digits and ln.hsn[:digits].isdigit()}


@dataclass
class HsnIssue:
    hsn: str
    kind: str                       # 'hsn_format' | 'multi_rate' | 'rate_vs_master'
    detail: str
    rates: list[Decimal] = field(default_factory=list)
    sample_channel: Optional[str] = None


# ---- remembered conversions -------------------------------------------------

def load_remaps(conn: sqlite3.Connection, company_id: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT from_hsn, to_hsn FROM hsn_remap WHERE company_id=?", (company_id,)
    ).fetchall()
    return {r["from_hsn"]: r["to_hsn"] for r in rows}


def save_remap(conn: sqlite3.Connection, company_id: str, from_hsn: str, to_hsn: str):
    conn.execute(
        "INSERT OR REPLACE INTO hsn_remap (company_id, from_hsn, to_hsn) VALUES (?,?,?)",
        (company_id, from_hsn, to_hsn),
    )
    conn.commit()


def apply_remaps(lines: Iterable[NormalizedLine], remaps: dict[str, str]) -> int:
    """Rewrite each line's HSN in place using remaps. Returns lines changed."""
    if not remaps:
        return 0
    n = 0
    for ln in lines:
        new = remaps.get(ln.hsn)
        if new and new != ln.hsn:
            ln.hsn = new
            n += 1
    return n


# ---- rate-specific HSN corrections (multi-rate resolution) ------------------

def load_rate_fixes(conn: sqlite3.Connection, company_id: str) -> dict[tuple[str, str], str]:
    """{(from_hsn, rate_str): to_hsn} — reassigns a wrong-rate line to its correct
    HSN so one HSN carries one rate."""
    rows = conn.execute(
        "SELECT from_hsn, gst_rate, to_hsn FROM hsn_rate_fix WHERE company_id=?", (company_id,)
    ).fetchall()
    return {(r["from_hsn"], r["gst_rate"]): r["to_hsn"] for r in rows}


def save_rate_fix(conn: sqlite3.Connection, company_id: str, from_hsn: str,
                  rate: Decimal, to_hsn: str):
    conn.execute(
        "INSERT OR REPLACE INTO hsn_rate_fix (company_id, from_hsn, gst_rate, to_hsn) "
        "VALUES (?,?,?,?)",
        (company_id, from_hsn, str(Decimal(rate).normalize()), to_hsn),
    )
    conn.commit()


def apply_rate_fixes(lines: Iterable[NormalizedLine], fixes: dict[tuple[str, str], str]) -> int:
    """Rewrite HSN in place for lines matching a (from_hsn, rate) fix."""
    if not fixes:
        return 0
    n = 0
    for ln in lines:
        to = fixes.get((ln.hsn, str(Decimal(ln.gst_rate).normalize())))
        if to and to != ln.hsn:
            ln.hsn = to
            n += 1
    return n


def load_hsn_rates(conn: sqlite3.Connection, company_id: str) -> dict[str, Decimal]:
    rows = conn.execute(
        "SELECT hsn, gst_rate FROM hsn_rate WHERE company_id=?", (company_id,)
    ).fetchall()
    return {r["hsn"]: Decimal(r["gst_rate"]) for r in rows}


def save_hsn_rate(conn: sqlite3.Connection, company_id: str, hsn: str, rate: Decimal):
    conn.execute(
        "INSERT OR REPLACE INTO hsn_rate (company_id, hsn, gst_rate) VALUES (?,?,?)",
        (company_id, hsn, str(Decimal(rate).normalize())),
    )
    conn.commit()


# ---- validation -------------------------------------------------------------

def validate_hsn(
    lines: Iterable[NormalizedLine],
    master_rates: Optional[dict[str, Decimal]] = None,
    digits: int = 6,
) -> list[HsnIssue]:
    """Flag HSN format problems and one-rate-per-HSN violations.

    ``master_rates``: confirmed HSN->rate from previous months. A batch rate that
    differs from the confirmed rate is a 'rate_vs_master' flag (rate change).
    ``digits``: the length the company files at (6 or 4) — codes of other lengths
    are flagged as 'hsn_format'.
    """
    master_rates = master_rates or {}
    rates_by_hsn: dict[str, set] = defaultdict(set)
    channel_by_hsn: dict[str, str] = {}

    for ln in lines:
        if not ln.hsn:
            continue  # missing HSN handled by item divergence / cashback join
        rates_by_hsn[ln.hsn].add(ln.gst_rate)
        channel_by_hsn.setdefault(ln.hsn, ln.channel)

    issues: list[HsnIssue] = []
    for hsn, rates in sorted(rates_by_hsn.items()):
        chan = channel_by_hsn.get(hsn)
        if not is_valid_hsn(hsn, digits):
            issues.append(HsnIssue(hsn, "hsn_format",
                                   f"{len(hsn)}-digit HSN — expected {digits} digits",
                                   sorted(rates), chan))
        if len(rates) > 1:
            issues.append(HsnIssue(hsn, "multi_rate",
                                   f"HSN carries {len(rates)} rates in one batch — pick one",
                                   sorted(rates), chan))
        elif hsn in master_rates and next(iter(rates)) != master_rates[hsn]:
            issues.append(HsnIssue(hsn, "rate_vs_master",
                                   f"rate {next(iter(rates))} differs from confirmed {master_rates[hsn]}",
                                   sorted(rates), chan))
    return issues
