"""Raw marketplace GSTR-1 report parsers -> (state, rate) reference maps.
Uses small synthetic workbooks (no real financial data shipped)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from openpyxl import Workbook

from core.parsers.aggregate_reports import (
    parse_amazon_gstr1, parse_flipkart_gstr, meesho_agg_from_lines, is_gstr_report,
    build_reference,
)


def _write(path, sheets: dict):
    """sheets = {name: list-of-rows} -> a workbook (first sheet is the active one)."""
    wb = Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(name)
        if first:
            ws.title = name
            first = False
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


def _amazon_gstr(path):
    rows = [
        ["Summary For B2CS", None, None, None, None, None, None],
        [None, None, None, None, "Total Taxable Value", "Total Cess", None],
        [None, None, None, None, 0, 0, None],
        ["Type", "Place Of Supply", "Applicable % of Tax Rate", "Rate",
         "Taxable Value", "Cess Amount", "E-Commerce GSTIN"],
        ["E", "21-Odisha", None, 0.18, 819.49, 0, "07AAICA3918J1CV"],
        ["E", "21-Odisha", None, 0.05, 100.00, 0, "07AAICA3918J1CV"],
        ["E", "06-Haryana", None, 0.18, 500.00, 0, "07AAICA3918J1CV"],
    ]
    return _write(path, {"B2C Small": rows})


def test_amazon_gstr1_b2cs(tmp_path):
    p = _amazon_gstr(tmp_path / "amz.xlsx")
    assert is_gstr_report("amazon", str(p))
    m = parse_amazon_gstr1(str(p))
    assert m[("Odisha", Decimal("18"))] == Decimal("819.49")
    assert m[("Odisha", Decimal("5"))] == Decimal("100.00")
    assert m[("Haryana", Decimal("18"))] == Decimal("500.00")
    # build_reference auto-routes to the GSTR parser
    assert build_reference("amazon", str(p))[("Odisha", Decimal("18"))] == Decimal("819.49")


def _flipkart_gstr(path):
    a = [["GSTIN", "Gross Taxable Value Rs", "Taxable Sales Return V",
          "Aggregate Taxable Value Rs.", "CGST %", "CGST Amount Rs.",
          "SGST/UT %", "SGST /UT Amount Rs.", "Cess %"],
         ["07AAA0000A1Z5", 6000, 1000, 5000.0, 9.0, 450, 9.0, 450, 0],
         ["19BBB0000B1Z5", 5000, 500, 4500.0, 2.5, 112.5, 2.5, 112.5, 0]]
    b = [["GSTIN", "Gross Taxable Value Rs", "Taxable Sales Return V",
          "Aggregate Taxable Value Rs.", "IGST %", "IGST Amount Rs.",
          "Cess %", "CESS Amount Rs.", "Delivered State (PoS)"],
         ["07AAA0000A1Z5", 300, 0, 300.0, 5.0, 15, 0, 0, "Tripura"],
         ["07AAA0000A1Z5", 7000, 700, 6300.0, 18.0, 1134, 0, 0, "Bihar"]]
    return _write(path, {"Section 7(A)(2) in GSTR-1": a,
                         "Section 7(B)(2) in GSTR-1": b})


def test_flipkart_gstr_7a2_7b2(tmp_path):
    p = _flipkart_gstr(tmp_path / "fk.xlsx")
    assert is_gstr_report("flipkart", str(p))
    m = parse_flipkart_gstr(str(p), "07AAA0000A1Z5")
    # 7A2 -> home state of 07 = Delhi, rate 9+9=18
    assert m[("Delhi", Decimal("18"))] == Decimal("5000.0")
    # 7B2 -> PoS states, IGST rate
    assert m[("Tripura", Decimal("5"))] == Decimal("300.0")
    assert m[("Bihar", Decimal("18"))] == Decimal("6300.0")
    # the 19-GSTIN 7A2 row is filtered out
    assert not any(s == "West Bengal" for (s, _), _ in m.items())


def test_meesho_agg_from_lines_nets_returns():
    L = lambda ch, st, rate, tx: SimpleNamespace(
        channel=ch, place_of_supply=st, gst_rate=Decimal(rate), taxable=Decimal(tx))
    lines = [L("meesho", "KARNATAKA", "5", "1000"),
             L("meesho", "KARNATAKA", "5", "-200"),   # a return
             L("meesho", "KARNATAKA", "18", "3000"),
             L("amazon", "Delhi", "18", "999")]        # ignored (not meesho)
    m = meesho_agg_from_lines(lines)
    assert m[("Karnataka", Decimal("5"))] == Decimal("800")
    assert m[("Karnataka", Decimal("18"))] == Decimal("3000")
    assert all(s != "Delhi" for (s, _) in m)
