"""Orchestration: uploaded files -> normalized lines -> vouchers, with the
item-master divergence, HSN validation, idempotency and reconciliation checks
the dashboard surfaces. Framework-agnostic (no Streamlit import here)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from core.config import Company
from core.model import NormalizedLine
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.master.item_master import ItemMaster, Divergence
from core.validate.hsn import validate_hsn, load_remaps, apply_remaps, load_hsn_rates, HsnIssue
from core.transform.voucher_builder import build_vouchers, Voucher
from core.transform.numbering import number_vouchers
from core.validate.reconcile import check_invariants, summarize, Issue
from core.store.exported import already_exported


# report_type -> parser callable(path, gstin, company_id)
def _parse(report_type: str, path: str, company: Company) -> list[NormalizedLine]:
    g = company.gstin or None
    cid = company.company_id
    if report_type == "amazon_b2c":
        return parse_amazon_b2c(path, g, cid)
    if report_type == "meesho_sales":
        return parse_meesho_sales(path, g, cid)
    if report_type == "meesho_returns":
        return parse_meesho_returns(path, g, cid, company.return_date_policy)
    if report_type == "flipkart":
        return parse_flipkart_sales(path, g, cid) + parse_flipkart_cashback(path, g, cid)
    raise ValueError(f"Unknown report type {report_type!r}")


@dataclass
class ProcessResult:
    lines: list[NormalizedLine]
    vouchers: list[Voucher]
    new_vouchers: list[Voucher]           # excluding already-exported
    divergences: list[Divergence]
    hsn_issues: list[HsnIssue]
    invariant_issues: list[Issue]
    summary: dict
    dup_exported: int = 0

    @property
    def blocked(self) -> bool:
        """XML generation is blocked while unresolved item/HSN problems remain."""
        return bool(self.divergences) or any(i.kind != "rate_vs_master" for i in self.hsn_issues)

    def manage_invoices_table(self) -> list[dict]:
        """The reference tool's Manage-Data grid: Type | Invoice | Sales | Return
        | Debit Note | Credit Note (amounts as magnitudes)."""
        rows: dict[str, dict] = {}
        for v in self.vouchers:
            ch = v.channel.capitalize()
            r = rows.setdefault(ch, dict(Type=ch, Invoice=0, Sales=Decimal(0),
                                         Return=Decimal(0), DebitNote=Decimal(0), CreditNote=Decimal(0)))
            r["Invoice"] += 1
            if v.vch_type == "eCom Sales":
                r["Sales"] += v.taxable
            elif v.vch_type == "eCom Return":
                r["Return"] += -v.taxable
            elif v.vch_type == "eCom Debit Note":
                r["DebitNote"] += v.taxable
            elif v.vch_type == "eCom Credit Note":
                r["CreditNote"] += -v.taxable
        return list(rows.values())


def process(
    company: Company,
    files: dict[str, str],       # report_type -> path
    conn: sqlite3.Connection,
    seed_new_items: bool = False,
    period: Optional[str] = None,   # 'YYYY-MM' — for report_month date clamping
) -> ProcessResult:
    # 1. parse + filter to the company's GSTIN
    lines: list[NormalizedLine] = []
    for report_type, path in files.items():
        lines.extend(_parse(report_type, path, company))

    # 2. apply remembered HSN conversions, then validate HSN + item divergence
    apply_remaps(lines, load_remaps(conn, company.company_id))
    im = ItemMaster(conn, company)
    if seed_new_items:
        im.auto_seed_new_items(lines)
    divergences = im.detect(lines)
    hsn_issues = validate_hsn(lines, load_hsn_rates(conn, company.company_id))

    # 3. build vouchers, assign stable Tally invoice numbers + back-map, reconcile
    vouchers = build_vouchers(lines, company, period=period)
    number_vouchers(conn, company, vouchers)
    invariant_issues = check_invariants(vouchers)
    summary = summarize(vouchers)

    # 4. idempotency
    done = already_exported(conn, company.company_id)
    new_vouchers = [v for v in vouchers if (v.vch_type, v.vch_number) not in done]
    dup = len(vouchers) - len(new_vouchers)

    return ProcessResult(
        lines=lines, vouchers=vouchers, new_vouchers=new_vouchers,
        divergences=divergences, hsn_issues=hsn_issues,
        invariant_issues=invariant_issues, summary=summary, dup_exported=dup,
    )
