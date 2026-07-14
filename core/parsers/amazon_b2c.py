"""Amazon MTR B2C parser (§2.3).

CSV, ~770 rows, 78 columns. We keep:
  - Transaction Type: Shipment -> sale, Refund -> return.
  - Cancel / FreeReplacement -> excluded (zero-value in report).
Refund rows arrive already negated (taxable, tax, invoice all negative); we keep
those signs (§6.3 "carry signs as-is"). Rates are fractions (0.18) -> percent.
"""

from __future__ import annotations

import csv
from decimal import Decimal
from typing import Optional

from core.model import NormalizedLine, normalize_hsn, to_decimal
from core.geo import canonical_state
from core.parsers.common import clean_str, gstin_matches, parse_date

INCLUDE_TYPES = {"Shipment": "sale", "Refund": "return"}
EXCLUDE_TYPES = {"Cancel", "FreeReplacement"}


def _rate_percent(row: dict) -> Decimal:
    total = (
        to_decimal(row.get("Cgst Rate"))
        + to_decimal(row.get("Sgst Rate"))
        + to_decimal(row.get("Utgst Rate"))
        + to_decimal(row.get("Igst Rate"))
    )
    return (total * 100).quantize(Decimal("0.01")).normalize()


def parse_amazon_b2c(
    path: str,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
) -> list[NormalizedLine]:
    lines: list[NormalizedLine] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            tt = clean_str(row.get("Transaction Type"))
            if tt in EXCLUDE_TYPES or tt not in INCLUDE_TYPES:
                continue
            gstin = clean_str(row.get("Seller Gstin")) or ""
            if not gstin_matches(gstin, selected_gstin):
                continue

            direction = INCLUDE_TYPES[tt]
            cid = company_id or gstin

            # Refunds are numbered/dated by the Credit Note (verified vs golden:
            # VOUCHERNUMBER=CN-262, REFERENCE=IN-1300). Shipments use the invoice.
            if direction == "return":
                vch_no = clean_str(row.get("Credit Note No")) or clean_str(row.get("Invoice Number")) or ""
                line_date = parse_date(row.get("Credit Note Date")) or parse_date(row.get("Invoice Date"))
                orig_ref = clean_str(row.get("Invoice Number"))
            else:
                vch_no = clean_str(row.get("Invoice Number")) or ""
                line_date = parse_date(row.get("Invoice Date"))
                orig_ref = None

            lines.append(
                NormalizedLine(
                    company_id=cid,
                    gstin=gstin,
                    channel="amazon",
                    direction=direction,  # type: ignore[arg-type]
                    source_voucher_no=vch_no,
                    line_date=line_date,
                    place_of_supply=canonical_state(row.get("Ship To State")),
                    hsn=normalize_hsn(row.get("Hsn/sac")),
                    gst_rate=_rate_percent(row),
                    qty=to_decimal(row.get("Quantity")),
                    taxable=to_decimal(row.get("Tax Exclusive Gross")),
                    sku_raw=clean_str(row.get("Sku")),
                    item_description=clean_str(row.get("Item Description")),
                    asin=clean_str(row.get("Asin")),
                    reported_cgst=to_decimal(row.get("Cgst Tax")),
                    reported_sgst=to_decimal(row.get("Sgst Tax")),
                    reported_igst=to_decimal(row.get("Igst Tax")),
                    reported_tax_total=to_decimal(row.get("Total Tax Amount")),
                    reported_invoice=to_decimal(row.get("Invoice Amount")),
                    tcs_deducted=(
                        to_decimal(row.get("Tcs Cgst Amount"))
                        + to_decimal(row.get("Tcs Sgst Amount"))
                        + to_decimal(row.get("Tcs Igst Amount"))
                    ),
                    order_id=clean_str(row.get("Order Id")),
                    orig_ref=orig_ref,
                    raw_row_ref=i,
                )
            )
    return lines
