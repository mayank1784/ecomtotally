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

from core.model import NormalizedLine

HSN6 = re.compile(r"^\d{6}$")


def is_valid_hsn(hsn: str) -> bool:
    return bool(HSN6.match(hsn or ""))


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
) -> list[HsnIssue]:
    """Flag HSN format problems and one-rate-per-HSN violations.

    ``master_rates``: confirmed HSN->rate from previous months. A batch rate that
    differs from the confirmed rate is a 'rate_vs_master' flag (rate change).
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
        if not is_valid_hsn(hsn):
            issues.append(HsnIssue(hsn, "hsn_format",
                                   f"{len(hsn)}-digit HSN — convert to 6 digits",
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
