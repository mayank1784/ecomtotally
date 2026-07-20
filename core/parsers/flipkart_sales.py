"""Flipkart Sales Report parser (§2.5).

Sign-driven, not label-driven: direction = sign(Taxable Value). The four Event
Sub Types {Sale +, Return -, Cancellation -, Return Cancellation +} already carry
correct signs on both taxable and GST amounts, so we keep them as-is (uniform
convention: sale > 0, return < 0). Do NOT drop Cancellations — they carry real
negative GST that must reverse.

Item identity = real SKU. Flipkart SKUs are heavily quoted
('\"\"\"SKU:CLEAR_SILVER_005478\"\"\"'); we strip to 'CLEAR_SILVER_005478' so the
stock-name strategy (underscores -> spaces) yields 'CLEAR SILVER 005478',
matching the reference XML.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

import pandas as pd

from core.model import NormalizedLine, normalize_hsn, to_decimal
from core.geo import canonical_state
from core.parsers.common import clean_str, gstin_matches, parse_date

TAXABLE_COL = "Taxable Value (Final Invoice Amount -Taxes)"
SGST_AMT_COL = "SGST Amount (Or UTGST as applicable)"
FINAL_INVOICE_COL = "Final Invoice Amount (Price after discount+Shipping Charges)"


def clean_flipkart_sku(raw) -> Optional[str]:
    """'\"\"\"SKU:CLEAR_SILVER_005478\"\"\"' -> 'CLEAR_SILVER_005478'."""
    s = clean_str(raw)
    if s is None:
        return None
    s = s.strip().strip('"').strip()
    if s.upper().startswith("SKU:"):
        s = s[4:]
    return s.strip().strip('"').strip() or None


def parse_flipkart_sales(
    path: str,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
) -> list[NormalizedLine]:
    df = pd.read_excel(path, sheet_name="Sales Report", engine="openpyxl")
    return sales_lines_from_df(df, selected_gstin, company_id)


def sales_lines_from_df(
    df,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
) -> list[NormalizedLine]:
    """Build sales lines from an already-parsed Sales Report DataFrame (lets the
    pipeline parse the sheet once and reuse it for the HSN map too)."""
    lines: list[NormalizedLine] = []

    for i, row in df.iterrows():
        gstin = clean_str(row.get("Seller GSTIN")) or ""
        if not gstin_matches(gstin, selected_gstin):
            continue

        tv = to_decimal(row.get(TAXABLE_COL))          # report's Taxable Value
        cgst = to_decimal(row.get("CGST Amount"))
        sgst = to_decimal(row.get(SGST_AMT_COL))
        igst = to_decimal(row.get("IGST Amount"))
        # skip pure-noise zero rows (no taxable, no tax)
        if tv == 0 and cgst == 0 and sgst == 0 and igst == 0:
            continue

        direction = "sale" if tv > 0 else "return"
        rate = (
            to_decimal(row.get("IGST Rate"))
            + to_decimal(row.get("CGST Rate"))
            + to_decimal(row.get("SGST Rate (or UTGST as applicable)"))
        )
        # "Merge with Taxable Value" ON: the customer paid Final Invoice Amount
        # (shipping-inclusive). Back out a GST-consistent taxable so that
        # taxable + round(taxable x rate) == Final exactly — otherwise Tally's
        # recomputed tax won't match. taxable = Final / (1 + rate/100).
        # Final is an unsigned magnitude; carry tv's sign.
        final_signed = -abs(to_decimal(row.get(FINAL_INVOICE_COL))) if tv < 0 else abs(to_decimal(row.get(FINAL_INVOICE_COL)))
        taxable = final_signed / (Decimal(1) + rate / 100) if rate else final_signed
        reported_invoice = final_signed
        cid = company_id or gstin
        lines.append(
            NormalizedLine(
                company_id=cid,
                gstin=gstin,
                channel="flipkart",
                direction=direction,  # type: ignore[arg-type]
                source_voucher_no=clean_str(row.get("Buyer Invoice ID")) or "",
                line_date=parse_date(row.get("Buyer Invoice Date")),
                place_of_supply=canonical_state(row.get("Customer's Delivery State")),
                hsn=normalize_hsn(row.get("HSN Code")),
                gst_rate=rate,
                qty=to_decimal(row.get("Item Quantity")),
                taxable=taxable,
                sku_raw=clean_flipkart_sku(row.get("SKU")),
                item_description=clean_str(row.get("Product Title/Description")),
                asin=clean_str(row.get("FSN")),
                reported_cgst=cgst,
                reported_sgst=sgst,
                reported_igst=igst,
                reported_invoice=reported_invoice,
                tcs_deducted=to_decimal(row.get("Total TCS Deducted")),
                order_id=clean_str(row.get("Order ID")),
                raw_row_ref=int(i),
            )
        )
    return lines
