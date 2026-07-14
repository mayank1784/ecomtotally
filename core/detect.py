"""Detect a report's platform + type from its columns (not its filename, §10),
and list the distinct Seller GSTINs it carries so the UI can filter (§1.1)."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd


@dataclass
class Detected:
    platform: str            # 'amazon' | 'meesho' | 'flipkart' | 'unknown'
    report_type: str         # 'amazon_b2c' | 'meesho_sales' | 'meesho_returns' | 'flipkart' | 'unknown'
    gstins: list[str] = field(default_factory=list)
    note: str = ""


def _csv_header(path: str) -> list[str]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return next(csv.reader(f))


def detect_file(path: str) -> Detected:
    lower = path.lower()
    # ---- CSV -> Amazon MTR ----
    if lower.endswith(".csv"):
        hdr = set(_csv_header(path))
        if {"Transaction Type", "Tax Exclusive Gross"} <= hdr:
            gstins = _distinct_csv(path, "Seller Gstin")
            return Detected("amazon", "amazon_b2c", gstins, "Amazon MTR B2C")
        return Detected("unknown", "unknown", note="Unrecognized CSV columns")

    # ---- XLSX ----
    try:
        xls = pd.ExcelFile(path, engine="openpyxl")
    except Exception as e:  # noqa: BLE001
        return Detected("unknown", "unknown", note=f"Cannot open: {e}")
    try:
        sheets = set(xls.sheet_names)

        if {"Sales Report", "Cash Back Report"} <= sheets:
            gstins = _distinct_df(xls.parse("Sales Report", usecols=lambda c: c == "Seller GSTIN"), "Seller GSTIN")
            return Detected("flipkart", "flipkart", gstins, "Flipkart Sales + Cash Back")

        # Meesho: single data sheet with these columns
        first = xls.sheet_names[0]
        cols = set(xls.parse(first, nrows=1).columns)
        if {"sub_order_num", "total_taxable_sale_value"} <= cols:
            gstins = _distinct_df(xls.parse(first, usecols=lambda c: c == "gstin"), "gstin")
            if "cancel_return_date" in cols:
                return Detected("meesho", "meesho_returns", gstins, "Meesho TCS returns")
            return Detected("meesho", "meesho_sales", gstins, "Meesho TCS sales")

        return Detected("unknown", "unknown", note=f"Unrecognized sheets: {sorted(sheets)}")
    finally:
        xls.close()   # release the file handle (don't leak across reruns)


def _distinct_csv(path: str, col: str) -> list[str]:
    out: set[str] = set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            v = (row.get(col) or "").strip()
            if v:
                out.add(v)
    return sorted(out)


def _distinct_df(df: pd.DataFrame, col: str) -> list[str]:
    if col not in df.columns:
        return []
    return sorted({str(v).strip() for v in df[col].dropna().unique() if str(v).strip()})
