"""Effective-dated item master + divergence detection (§3.2, §4, §5).

Item-key strategy (§4):
  - Meesho  : keyed by (HSN, rate) — no SKU in source. Guarantees one HSN per
              stock item, so Tally's HSN-wise GSTR-1 is correct.
              key='MEESHO-{hsn}-{rate}', name='Meesho {hsn} {rate}%'
  - Amazon /
    Flipkart: keyed by real SKU (underscores -> spaces = Tally stock name),
              shared namespace so the same product from either channel is one
              stock item. key='SKU-{name}'.

Divergence (§5.1) compares each report line's (hsn, rate) to the master window
valid on the line's date and classifies it: ok | new_item | rate_change |
conflict. XML generation is blocked while any unresolved divergence is queued.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from core.config import Company
from core.model import NormalizedLine


def _rate_str(rate: Decimal) -> str:
    """'18' for 18.0, '2.5' for 2.5 — matches the '%g'-style names in the doc."""
    r = Decimal(rate).normalize()
    return format(r, "f")


def sku_to_stock_name(sku: str) -> str:
    return sku.replace("_", " ").strip()


_PLATFORM = {"amazon": "Amazon", "flipkart": "Flipkart", "meesho": "Meesho"}


def derive_item(line: NormalizedLine, company: Company) -> tuple[str, str, str]:
    """Return (item_key, tally_stock_name, channel_tag) for an inventory line.

    Cashback lines are ledger-based and never call this.

    Stock items are keyed by (channel, HSN, rate) across ALL platforms and named
    ``<Platform>_Product_<HSN>_<rate>`` (Mayank's choice, 2026-07-14). This keeps
    exactly one HSN per stock item (correct HSN-wise GSTR-1) and a small master
    count. The legacy SKU-Code strategy is still honoured for Amazon/Flipkart
    when explicitly selected.
    """
    rate = _rate_str(line.gst_rate)
    if company.stock_name_strategy == "sku" and line.sku_raw and line.channel != "meesho":
        name = sku_to_stock_name(line.sku_raw)
        return f"{line.channel.upper()}-SKU-{name}", name, line.channel
    platform = _PLATFORM.get(line.channel, line.channel.capitalize())
    return (f"{line.channel.upper()}-{line.hsn}-{rate}",
            f"{platform}_Product_{line.hsn}_{rate}", line.channel)


@dataclass
class Divergence:
    kind: str                 # 'new_item' | 'rate_change' | 'conflict'
    company_id: str
    item_key: str
    stock_name: str
    report_hsn: str
    report_rate: Decimal
    master_hsn: Optional[str] = None
    master_rate: Optional[Decimal] = None
    on_date: Optional[date] = None


class ItemMaster:
    """DB-backed effective-dated master, scoped per company."""

    def __init__(self, conn: sqlite3.Connection, company: Company):
        self.conn = conn
        self.company = company

    # ---- lookups -----------------------------------------------------------
    def valid_window(self, item_key: str, on: date) -> Optional[sqlite3.Row]:
        cur = self.conn.execute(
            """SELECT * FROM item_attribute
               WHERE company_id=? AND item_key=?
                 AND effective_from<=?
                 AND (effective_to IS NULL OR effective_to>=?)
               ORDER BY effective_from DESC LIMIT 1""",
            (self.company.company_id, item_key, on.isoformat(), on.isoformat()),
        )
        return cur.fetchone()

    def exists(self, item_key: str) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM item_master WHERE company_id=? AND item_key=?",
            (self.company.company_id, item_key),
        )
        return cur.fetchone() is not None

    # ---- writes ------------------------------------------------------------
    def upsert_item(self, item_key: str, stock_name: str, channel: str, description: Optional[str], seen: date):
        cid = self.company.company_id
        row = self.conn.execute(
            "SELECT first_seen FROM item_master WHERE company_id=? AND item_key=?",
            (cid, item_key),
        ).fetchone()
        if row is None:
            self.conn.execute(
                """INSERT INTO item_master
                   (company_id,item_key,tally_stock_name,channel,description,first_seen,last_seen,export_status)
                   VALUES (?,?,?,?,?,?,?, 'pending')""",
                (cid, item_key, stock_name, channel, description, seen.isoformat(), seen.isoformat()),
            )
        else:
            self.conn.execute(
                "UPDATE item_master SET last_seen=?, tally_stock_name=? WHERE company_id=? AND item_key=?",
                (seen.isoformat(), stock_name, cid, item_key),
            )

    def open_window(self, item_key: str, hsn: str, rate: Decimal, effective_from: date, source: str = "report"):
        self.conn.execute(
            """INSERT INTO item_attribute
               (company_id,item_key,hsn,gst_rate,effective_from,effective_to,source)
               VALUES (?,?,?,?,?,NULL,?)""",
            (self.company.company_id, item_key, hsn, _rate_str(rate), effective_from.isoformat(), source),
        )

    def close_window_and_open(self, item_key: str, new_hsn: str, new_rate: Decimal, change_date: date):
        """Rate/HSN change: close the current window the day before, open a new one."""
        from datetime import timedelta
        cur = self.valid_window(item_key, change_date)
        if cur is not None and cur["effective_to"] is None:
            self.conn.execute(
                "UPDATE item_attribute SET effective_to=? WHERE rowid=?",
                ((change_date - timedelta(days=1)).isoformat(), cur["rowid"]),
            )
        self.open_window(item_key, new_hsn, new_rate, change_date, source="report")

    def _audit(self, item_key: str, action: str, detail: str):
        self.conn.execute(
            "INSERT INTO audit_log (ts,company_id,item_key,action,detail) VALUES (?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), self.company.company_id, item_key, action, detail),
        )

    # ---- divergence detection (§5.1) --------------------------------------
    def detect(self, lines: list[NormalizedLine]) -> list[Divergence]:
        """Classify inventory lines against the master. Read-only (queues events)."""
        out: list[Divergence] = []
        # intra-batch: same item seen with two different (hsn,rate) => conflict
        seen_in_batch: dict[str, tuple[str, Decimal]] = {}

        for ln in lines:
            if ln.is_cashback:
                continue
            key, name, _chan = derive_item(ln, self.company)
            hsn, rate = ln.hsn, ln.gst_rate

            prev = seen_in_batch.get(key)
            if prev is not None and (prev[0] != hsn or prev[1] != rate):
                out.append(Divergence("conflict", self.company.company_id, key, name,
                                      hsn, rate, prev[0], prev[1], ln.line_date))
                continue
            seen_in_batch[key] = (hsn, rate)

            if not self.exists(key):
                out.append(Divergence("new_item", self.company.company_id, key, name,
                                      hsn, rate, on_date=ln.line_date))
                continue

            win = self.valid_window(key, ln.line_date)
            if win is None:
                out.append(Divergence("new_item", self.company.company_id, key, name,
                                      hsn, rate, on_date=ln.line_date))
            elif win["hsn"] != hsn or Decimal(win["gst_rate"]) != rate:
                out.append(Divergence("rate_change", self.company.company_id, key, name,
                                      hsn, rate, win["hsn"], Decimal(win["gst_rate"]), ln.line_date))
        # de-dup identical divergences (same key/kind)
        uniq: dict[tuple, Divergence] = {}
        for d in out:
            uniq[(d.kind, d.item_key, d.report_hsn, str(d.report_rate))] = d
        return list(uniq.values())

    def auto_seed_new_items(self, lines: list[NormalizedLine]) -> int:
        """Confirm-all shortcut: register every unseen item with ONE (hsn,rate)
        window opened at the item's earliest seen date. Returns count of items
        newly seeded. (In the UI this is Mayank clicking 'confirm'.)

        One window per key — the earliest date is used as effective_from so that
        out-of-order / backdated lines (e.g. May orders in a June file) all fall
        inside the window instead of spawning duplicate windows.
        """
        # collapse to one representative per key: earliest date, its (hsn,rate)
        by_key: dict[str, NormalizedLine] = {}
        for ln in lines:
            if ln.is_cashback:
                continue
            key, _, _ = derive_item(ln, self.company)
            cur = by_key.get(key)
            if cur is None or ln.line_date < cur.line_date:
                by_key[key] = ln

        n = 0
        for key, ln in by_key.items():
            _, name, chan = derive_item(ln, self.company)
            self.upsert_item(key, name, chan, ln.item_description, ln.line_date)
            if not self.exists_window(key):
                self.open_window(key, ln.hsn, ln.gst_rate, ln.line_date)
                self._audit(key, "seed", f"hsn={ln.hsn} rate={ln.gst_rate} from={ln.line_date}")
                n += 1
        self.conn.commit()
        return n

    def exists_window(self, item_key: str) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM item_attribute WHERE company_id=? AND item_key=? LIMIT 1",
            (self.company.company_id, item_key),
        )
        return cur.fetchone() is not None
