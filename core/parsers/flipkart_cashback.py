"""Flipkart Cash Back Report parser (§2.6).

A separate credit/debit-note stream for cashback/promotional adjustments. These
book to a ``Cashback @X%`` LEDGER (not a stock item), so no SKU resolution.

Voucher-type mapping is INVERTED (§1.3, verified in the reference XML):
    source 'Credit Note'  -> Tally eCom Debit Note   (taxable arrives positive)
    source 'Debit Note'   -> Tally eCom Credit Note   (taxable arrives negative)
Signs on taxable/GST are kept as-is (uniform convention).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

import pandas as pd

from core.model import NormalizedLine, normalize_hsn, to_decimal
from core.geo import canonical_state
from core.parsers.common import clean_str, gstin_matches, parse_date

SGST_AMT_COL = "SGST Amount (Or UTGST as applicable)"

# source Document Type -> (Tally note_type after inversion, normalized direction)
INVERSION = {
    "Credit Note": "debit_note",
    "Debit Note": "credit_note",
}


def hsn_map_from_df(sr) -> dict[str, str]:
    """Order Item ID -> HSN from an already-parsed Sales Report DataFrame."""
    out: dict[str, str] = {}
    for oid, hsn in zip(sr.get("Order Item ID", []), sr.get("HSN Code", [])):
        k = clean_str(oid)
        if k:
            out[k] = normalize_hsn(hsn)
    return out


def flipkart_item_hsn_map(path: str) -> dict[str, str]:
    """Order Item ID -> HSN from a Flipkart Sales Report. Cash Back rows carry no
    HSN, so this is how we resolve it (without one Tally shows "HSN Not
    Applicable" and flags the note in GSTR-1)."""
    try:
        sr = pd.read_excel(path, sheet_name="Sales Report", engine="openpyxl",
                           usecols=lambda c: c in ("Order Item ID", "HSN Code"))
    except Exception:  # noqa: BLE001
        return {}
    return hsn_map_from_df(sr)


def parse_flipkart_cashback(
    path: str,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
    hsn_map: Optional[dict[str, str]] = None,
) -> list[NormalizedLine]:
    df = pd.read_excel(path, sheet_name="Cash Back Report", engine="openpyxl")
    # Use the supplied map (the pipeline passes one that already includes this
    # file's Sales Report); only re-read the Sales Report when called standalone.
    hsn_by_item = dict(hsn_map or {}) or flipkart_item_hsn_map(path)
    return cashback_lines_from_df(df, selected_gstin, company_id, hsn_by_item)


def cashback_lines_from_df(
    df,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
    hsn_by_item: Optional[dict[str, str]] = None,
) -> list[NormalizedLine]:
    """Build cashback lines from an already-parsed Cash Back Report DataFrame."""
    hsn_by_item = hsn_by_item or {}
    lines: list[NormalizedLine] = []

    for i, row in df.iterrows():
        gstin = clean_str(row.get("Seller GSTIN")) or ""
        if not gstin_matches(gstin, selected_gstin):
            continue

        doc_type = clean_str(row.get("Document Type"))
        note_type = INVERSION.get(doc_type)
        if note_type is None:
            continue  # unknown doc type — surfaced elsewhere, skip for now

        taxable = to_decimal(row.get("Taxable Value"))
        # a cashback debit-note (from source Credit Note) behaves like a sale;
        # a credit-note (from source Debit Note) behaves like a return.
        direction = "sale" if note_type == "debit_note" else "return"
        rate = (
            to_decimal(row.get("IGST Rate"))
            + to_decimal(row.get("CGST Rate"))
            + to_decimal(row.get("SGST Rate (or UTGST as applicable)"))
        )
        cid = company_id or gstin
        lines.append(
            NormalizedLine(
                company_id=cid,
                gstin=gstin,
                channel="flipkart",
                direction=direction,  # type: ignore[arg-type]
                source_voucher_no=clean_str(row.get("Credit Note ID/ Debit Note ID")) or "",
                line_date=parse_date(row.get("Invoice Date")),
                place_of_supply=canonical_state(row.get("Customer's Delivery State")),
                hsn=hsn_by_item.get(clean_str(row.get("Order Item ID")) or "", ""),
                gst_rate=rate,
                qty=Decimal("0"),  # cashback notes have no quantity
                taxable=taxable,
                sku_raw=None,
                reported_cgst=to_decimal(row.get("CGST Amount")),
                reported_sgst=to_decimal(row.get(SGST_AMT_COL)),
                reported_igst=to_decimal(row.get("IGST Amount")),
                reported_invoice=to_decimal(row.get("Invoice Amount")),
                tcs_deducted=to_decimal(row.get("Total TCS Deducted")),
                is_cashback=True,
                note_type=note_type,  # type: ignore[arg-type]
                order_id=clean_str(row.get("Order ID")),
                raw_row_ref=int(i),
            )
        )
    return lines
