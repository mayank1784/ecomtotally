"""Orchestration: uploaded files -> normalized lines -> vouchers, with the
item-master divergence, HSN validation, idempotency and reconciliation checks
the dashboard surfaces. Framework-agnostic (no Streamlit import here)."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from core.config import Company
from core.log import log, log_exception
from core.model import NormalizedLine
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback, flipkart_item_hsn_map
from core.master.item_master import ItemMaster, Divergence
from core.validate.hsn import (
    validate_hsn, load_remaps, apply_remaps, load_hsn_rates, HsnIssue,
    load_rate_fixes, apply_rate_fixes, truncate_remaps,
)
from core.transform.voucher_builder import build_vouchers, Voucher
from core.transform.numbering import number_vouchers
from core.validate.reconcile import check_invariants, summarize, Issue
from core.store.exported import already_exported, save_flipkart_hsns, load_flipkart_hsns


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
    raise ValueError(f"Unknown report type {report_type!r}")


def _parse_flipkart(path: str, company: Company, conn: sqlite3.Connection) -> list[NormalizedLine]:
    """Flipkart sales + cashback. The Sales Report's Order Item ID -> HSN map is
    persisted so a cashback note for an order sold in an EARLIER month still
    resolves its HSN; a rate-based fallback covers anything never seen.

    The workbook is opened once and each sheet parsed once (Sales Report feeds
    both the sales lines and the HSN map) — openpyxl re-parsing the same sheet
    was the main upload-time cost."""
    import pandas as pd
    from core.parsers.flipkart_sales import sales_lines_from_df
    from core.parsers.flipkart_cashback import hsn_map_from_df, cashback_lines_from_df

    g, cid = company.gstin or None, company.company_id
    book = pd.ExcelFile(path, engine="openpyxl")
    sales_df = book.parse("Sales Report")
    sales = sales_lines_from_df(sales_df, g, cid)
    file_map = hsn_map_from_df(sales_df)
    save_flipkart_hsns(conn, cid, file_map)                        # learn this file
    persistent = load_flipkart_hsns(conn, cid)                     # incl. prior months
    try:
        cashback_df = book.parse("Cash Back Report")
    except Exception:  # noqa: BLE001 — sheet may be absent (cashback-free month)
        cashback_df = None
    cashback = (cashback_lines_from_df(cashback_df, g, cid, {**persistent, **file_map})
                if cashback_df is not None else [])

    # rate-based fallback: for a cashback line whose order was never in any Sales
    # Report, borrow the most common HSN seen for that rate so the note still has
    # a valid HSN (an exact per-item HSN is impossible without the original sale).
    from collections import Counter
    by_rate: dict = {}
    for ln in sales + cashback:
        if ln.hsn:
            by_rate.setdefault(ln.gst_rate, Counter())[ln.hsn] += 1
    for ln in cashback:
        if not ln.hsn and ln.gst_rate in by_rate:
            ln.hsn = by_rate[ln.gst_rate].most_common(1)[0][0]
    return sales + cashback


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
    cashback_hsn_unresolved: int = 0   # cashback notes with no HSN (never-seen order)
    parse_errors: list = field(default_factory=list)   # (report_type, message) per failed file

    @property
    def blocked(self) -> bool:
        """XML generation is blocked while unresolved item/HSN problems remain."""
        # Only a wrong HSN *length* (hsn_format) truly blocks a GST filing; a
        # multi-rate HSN is a warning (per-(HSN,rate) stock items are valid) the
        # user resolves in Manage Data, and a rate-vs-master change is informational.
        return bool(self.divergences) or any(i.kind == "hsn_format" for i in self.hsn_issues)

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


def _noop(_msg: str) -> None:
    pass


def _apply_hsn(company: Company, lines, conn, overrides: Optional[dict]) -> int:
    """Apply HSN corrections to the parsed lines in place and return the filing
    digit length. ``overrides`` (session-scoped, from the UI — NOT persisted):
    {"remaps": {from:to}, "rate_fixes": {(hsn, rate_str): to}}. A 4-digit filing
    length truncates any longer code. Returns ``digits`` for validation."""
    ov = overrides or {}
    digits = int(company.hsn_digits or "6")
    apply_remaps(lines, {**load_remaps(conn, company.company_id), **(ov.get("remaps") or {})})
    if digits == 4:
        apply_remaps(lines, truncate_remaps(lines, 4))
    apply_rate_fixes(lines, {**load_rate_fixes(conn, company.company_id),
                             **(ov.get("rate_fixes") or {})})
    return digits


# Friendly labels for the progress callback.
_REPORT_LABEL = {
    "amazon_b2c": "Amazon MTR B2C",
    "meesho_sales": "Meesho sales",
    "meesho_returns": "Meesho returns",
    "flipkart": "Flipkart (sales + cashback)",
}


def _parse_all(company: Company, files: dict[str, str], conn: sqlite3.Connection,
               progress=_noop, errors: Optional[list] = None) -> list[NormalizedLine]:
    """Parse every uploaded report into normalized, GSTIN-filtered lines.

    Each file is parsed independently: a wrong/corrupt report (e.g. an Amazon CSV
    dropped into the Meesho slot) is logged and skipped with an error recorded in
    ``errors`` — one bad upload never aborts the whole run."""
    lines: list[NormalizedLine] = []
    for report_type, path in files.items():
        label = _REPORT_LABEL.get(report_type, report_type)
        progress(f"Parsing {label}…")
        try:
            got = (_parse_flipkart(path, company, conn) if report_type == "flipkart"
                   else _parse(report_type, path, company))
            lines.extend(got)
            log("parse.ok", report=report_type, rows=len(got))
        except Exception as e:  # noqa: BLE001 — surface which file failed, keep going
            log_exception("parse.failed", e, report=report_type,
                          file=os.path.basename(str(path)))
            if errors is not None:
                errors.append((report_type, f"{type(e).__name__}: {e}"))
            progress(f"⚠ {label} could not be parsed — skipped (see Logs)")
    _backfill_meesho_hsn(lines)
    return lines


def _backfill_meesho_hsn(lines) -> int:
    """Meesho returns sometimes omit the HSN; fill it from the original sale of the
    same sub-order (they're the same product), so a blank HSN doesn't create a
    junk 'Meesho_Product__<rate>' item. Returns rows filled."""
    by_full: dict = {}
    by_base: dict = {}
    for ln in lines:
        if ln.channel == "meesho" and ln.hsn:
            if ln.order_id:
                by_full.setdefault(ln.order_id, ln.hsn)
            if ln.source_voucher_no:
                by_base.setdefault(ln.source_voucher_no, ln.hsn)
    n = 0
    for ln in lines:
        if ln.channel == "meesho" and not ln.hsn:
            h = by_full.get(ln.order_id) or by_base.get(ln.source_voucher_no)
            if h:
                ln.hsn = h
                n += 1
    # safety net: any still-blank Meesho line (orphan return) borrows the most
    # common HSN for its rate, so it never becomes a junk blank-HSN item.
    from collections import Counter
    by_rate: dict = {}
    for ln in lines:
        if ln.channel == "meesho" and ln.hsn:
            by_rate.setdefault(ln.gst_rate, Counter())[ln.hsn] += 1
    for ln in lines:
        if ln.channel == "meesho" and not ln.hsn and ln.gst_rate in by_rate:
            ln.hsn = by_rate[ln.gst_rate].most_common(1)[0][0]
            n += 1
    if n:
        log("meesho.hsn_backfill", filled=n)
    return n


def process(
    company: Company,
    files: dict[str, str],       # report_type -> path
    conn: sqlite3.Connection,
    seed_new_items: bool = False,
    period: Optional[str] = None,   # 'YYYY-MM' — for report_month date clamping
    progress=_noop,                 # optional callback(str) for UI progress
    hsn_overrides: Optional[dict] = None,   # session HSN corrections (not persisted)
) -> ProcessResult:
    log("process.start", company=company.company_id, files=len(files), period=period)
    # 1. parse + filter to the company's GSTIN
    parse_errors: list = []
    lines = _parse_all(company, files, conn, progress, parse_errors)
    cashback_hsn_unresolved = sum(1 for ln in lines if ln.is_cashback and not ln.hsn)

    # 2. apply HSN corrections (session), then validate HSN + item divergence
    progress("Checking item master & HSN…")
    digits = _apply_hsn(company, lines, conn, hsn_overrides)
    im = ItemMaster(conn, company)
    if seed_new_items:
        im.auto_seed_new_items(lines)
    divergences = im.detect(lines)
    hsn_issues = validate_hsn(lines, load_hsn_rates(conn, company.company_id), digits=digits)

    # 3. build vouchers, assign stable Tally invoice numbers + back-map, reconcile
    progress(f"Building {len(lines):,} lines into vouchers…")
    vouchers = build_vouchers(lines, company, period=period)
    number_vouchers(conn, company, vouchers)
    invariant_issues = check_invariants(vouchers)
    summary = summarize(vouchers)
    progress(f"Done — {len(vouchers):,} vouchers.")

    # 4. idempotency
    done = already_exported(conn, company.company_id)
    new_vouchers = [v for v in vouchers if (v.vch_type, v.vch_number) not in done]
    dup = len(vouchers) - len(new_vouchers)

    log("process.done", vouchers=len(vouchers), new=len(new_vouchers), dup=dup,
        divergences=len(divergences), hsn_issues=len(hsn_issues),
        parse_errors=len(parse_errors))
    return ProcessResult(
        lines=lines, vouchers=vouchers, new_vouchers=new_vouchers,
        divergences=divergences, hsn_issues=hsn_issues,
        invariant_issues=invariant_issues, summary=summary, dup_exported=dup,
        cashback_hsn_unresolved=cashback_hsn_unresolved, parse_errors=parse_errors,
    )


# --------------------------------------------------------------------------
# Aggregated-voucher pipeline (this branch's alternative): one voucher per
# (channel, state) with every HSN netted across all files, reconciled against a
# consolidated CSV. Shares parsing / item-master / HSN validation with process().
# --------------------------------------------------------------------------

@dataclass
class AggregateResult:
    lines: list[NormalizedLine]
    vouchers: list[Voucher]
    rows: list                       # list[AggRow]
    divergences: list[Divergence]
    hsn_issues: list[HsnIssue]
    invariant_issues: list[Issue]
    recon: list = field(default_factory=list)     # list[ReconRow]; empty if no consolidated file
    period: Optional[str] = None
    cashback_hsn_unresolved: int = 0
    parse_errors: list = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        # Only a wrong HSN *length* (hsn_format) truly blocks a GST filing; a
        # multi-rate HSN is a warning (per-(HSN,rate) stock items are valid) the
        # user resolves in Manage Data, and a rate-vs-master change is informational.
        return bool(self.divergences) or any(i.kind == "hsn_format" for i in self.hsn_issues)

    @property
    def recon_mismatches(self) -> list:
        return [r for r in self.recon if r.status != "ok"]

    @property
    def platform_summaries(self) -> list:
        from core.validate.consolidated import platform_summaries
        return platform_summaries(self.recon)


def process_aggregated(
    company: Company,
    files: dict[str, str],
    conn: sqlite3.Connection,
    period: Optional[str] = None,
    seed_new_items: bool = False,
    aggregate_files: Optional[dict[str, str]] = None,   # channel -> aggregate report path
    progress=_noop,                                     # optional callback(str) for UI progress
    hsn_overrides: Optional[dict] = None,               # session HSN corrections (not persisted)
) -> AggregateResult:
    from core.transform.aggregate import build_aggregated_vouchers
    from core.validate.consolidated import reconcile_maps
    from core.parsers.aggregate_reports import build_reference, meesho_agg_from_lines

    log("aggregate.start", company=company.company_id, files=len(files), period=period)
    parse_errors: list = []
    lines = _parse_all(company, files, conn, progress, parse_errors)
    cashback_hsn_unresolved = sum(1 for ln in lines if ln.is_cashback and not ln.hsn)

    progress("Checking item master & HSN…")
    digits = _apply_hsn(company, lines, conn, hsn_overrides)
    im = ItemMaster(conn, company)
    if seed_new_items:
        im.auto_seed_new_items(lines)
    divergences = im.detect(lines)
    hsn_issues = validate_hsn(lines, load_hsn_rates(conn, company.company_id), digits=digits)

    progress(f"Aggregating {len(lines):,} lines by state & HSN…")
    vouchers, rows = build_aggregated_vouchers(lines, company, period=period)
    invariant_issues = check_invariants(vouchers)
    # Build a (state, rate) reference per channel: from an uploaded aggregate
    # source (raw marketplace GSTR report or a manual CSV, auto-detected), and —
    # for Meesho — auto-built from the invoice lines when no file is given.
    refs: dict = {}
    for ch, path in (aggregate_files or {}).items():
        try:
            refs[ch] = build_reference(ch, path, company.gstin or None)
        except Exception as e:  # noqa: BLE001
            log_exception("aggregate.reference_failed", e, channel=ch)
    if "meesho" not in refs and any(ln.channel == "meesho" for ln in lines):
        m = meesho_agg_from_lines(lines)
        if m:
            refs["meesho"] = m
    if refs:
        progress("Reconciling against marketplace GSTR figures…")
        recon = reconcile_maps(rows, refs)
    else:
        recon = []
    progress(f"Done — {len(vouchers):,} vouchers.")
    log("aggregate.done", vouchers=len(vouchers), rows=len(rows),
        recon_mismatch=sum(1 for r in recon if r.status != "ok"),
        parse_errors=len(parse_errors))

    return AggregateResult(
        lines=lines, vouchers=vouchers, rows=rows, divergences=divergences,
        hsn_issues=hsn_issues, invariant_issues=invariant_issues, recon=recon,
        period=period, cashback_hsn_unresolved=cashback_hsn_unresolved,
        parse_errors=parse_errors,
    )
