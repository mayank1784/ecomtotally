"""Meesho TCS parser (§2.1 / §2.2).

Two files, same columns (returns adds ``cancel_return_date``):
  - tcs_sales.xlsx        -> every row is a forward sale
  - tcs_sales_return.xlsx -> every row is a return

Gotchas encoded here:
  - No SKU/ASIN/product name. Item identity = (hsn_code, gst_rate) only (§4).
  - ``tax_amount`` is GARBAGE (§2.1) -> reported tax left None; recompute later.
  - ``total_taxable_sale_value`` is trustworthy and already includes shipping.
  - Voucher no = sub_order_num; date = order_date (default policy, §6.4).

Sign convention: sales taxable > 0, return taxable < 0 (uniform across channels).
"""

from __future__ import annotations

import re
from datetime import date as _date
from decimal import Decimal
from typing import Optional

import pandas as pd

from core.model import NormalizedLine, normalize_hsn, to_decimal
from core.geo import canonical_state
from core.parsers.common import clean_str, gstin_matches, parse_date

# Meesho sub_order_num carries a '_N' split-index suffix
# (e.g. '299908068886853057_1'). The voucher is the customer's *base* order —
# sub-order splits merge into one voucher with multiple inventory lines. The
# golden XML uses the base number as VOUCHERNUMBER (verified: 300804878656609795).
_SPLIT_SUFFIX = re.compile(r"_\d+$")


def base_order_number(sub_order_num: str) -> str:
    return _SPLIT_SUFFIX.sub("", sub_order_num)


def _parse(
    path: str,
    direction: str,
    selected_gstin: Optional[str],
    company_id: Optional[str],
    date_fields: tuple[str, ...],
) -> list[NormalizedLine]:
    df = pd.read_excel(path, sheet_name=0, engine="openpyxl")
    lines: list[NormalizedLine] = []
    sign = Decimal("1") if direction == "sale" else Decimal("-1")

    for i, row in df.iterrows():
        gstin = clean_str(row.get("gstin")) or ""
        if not gstin_matches(gstin, selected_gstin):
            continue

        taxable = to_decimal(row.get("total_taxable_sale_value")) * sign
        # first non-null of the preferred date fields (manifest for sales;
        # cancel_return for returns) — falls back to order_date if blank.
        date_val = None
        for fld in date_fields:
            date_val = parse_date(row.get(fld))
            if date_val is not None:
                break
        cid = company_id or gstin
        lines.append(
            NormalizedLine(
                company_id=cid,
                gstin=gstin,
                channel="meesho",
                direction=direction,  # type: ignore[arg-type]
                source_voucher_no=base_order_number(clean_str(row.get("sub_order_num")) or ""),
                line_date=date_val,
                place_of_supply=canonical_state(row.get("end_customer_state_new")),
                hsn=normalize_hsn(row.get("hsn_code")),
                gst_rate=to_decimal(row.get("gst_rate")),
                qty=to_decimal(row.get("quantity")),
                taxable=taxable,
                sku_raw=None,
                item_description=None,
                asin=None,
                # tax_amount is unreliable -> recompute downstream (leave None)
                reported_cgst=None,
                reported_sgst=None,
                reported_igst=None,
                reported_invoice=to_decimal(row.get("total_invoice_value")) * sign,
                tcs_deducted=Decimal("0"),
                order_id=clean_str(row.get("sub_order_num")),
                raw_row_ref=int(i),
            )
        )
    return lines


def parse_meesho_sales(
    path: str,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
) -> list[NormalizedLine]:
    # manifest_date (dispatch = actual supply) is more GST-accurate than
    # order_date; fall back to order_date when manifest is blank.
    return _parse(path, "sale", selected_gstin, company_id, ("manifest_date", "order_date"))


def parse_meesho_returns(
    path: str,
    selected_gstin: Optional[str] = None,
    company_id: Optional[str] = None,
    return_date_policy: str = "cancel_return_date",
) -> list[NormalizedLine]:
    """return_date_policy: 'cancel_return_date' (default) or 'order_date' (§11 #4)."""
    fields = (("cancel_return_date", "order_date") if return_date_policy == "cancel_return_date"
              else ("order_date",))
    return _parse(path, "return", selected_gstin, company_id, fields)
