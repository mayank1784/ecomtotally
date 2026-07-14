"""Cutover parity check (§1.7 step 2): normalized financial diff of our generated
XML vs the golden gsttool.in XML, keyed by (VCHTYPE, VOUCHERNUMBER).

Compares only what's financial: date, place of supply, party amount (= invoice
total), and CGST/SGST/IGST totals. Ignores volatile fields and boilerplate.

Usage: .venv/bin/python -m scripts.diff_golden <ours.xml> <golden.xml>
"""

from __future__ import annotations

import sys
from decimal import Decimal
from collections import defaultdict

from lxml import etree

TAX = {"CGST", "SGST", "IGST"}


def _text(el, tag):
    c = el.find(tag)
    return c.text if c is not None and c.text is not None else ""


def extract(path: str) -> dict:
    """Stream a Tally import XML into {(vchtype, number): financial-tuple}."""
    out: dict = {}
    p = etree.XMLParser(recover=True, huge_tree=True)
    ctx = etree.iterparse(path, events=("end",), tag="VOUCHER", recover=True)
    for _, v in ctx:
        vt = v.get("VCHTYPE") or ""
        num = _text(v, "VOUCHERNUMBER")
        date = _text(v, "DATE")
        pos = _text(v, "PLACEOFSUPPLY")
        party = Decimal("0")
        cgst = sgst = igst = Decimal("0")
        for le in v.findall("LEDGERENTRIES.LIST"):
            name = _text(le, "LEDGERNAME")
            amt_el = le.find("AMOUNT")
            amt = Decimal(amt_el.text) if amt_el is not None and amt_el.text else Decimal("0")
            if _text(le, "ISPARTYLEDGER") == "Yes":
                party += amt
            elif name == "CGST":
                cgst += amt
            elif name == "SGST":
                sgst += amt
            elif name == "IGST":
                igst += amt
        out[(vt, num)] = (date, pos, party.quantize(Decimal("0.01")),
                          cgst.quantize(Decimal("0.01")), sgst.quantize(Decimal("0.01")),
                          igst.quantize(Decimal("0.01")))
        v.clear()
        while v.getprevious() is not None:
            del v.getparent()[0]
    return out


def main(ours_path, golden_path):
    print("parsing ours…"); ours = extract(ours_path)
    print("parsing golden…"); gold = extract(golden_path)
    ok = set(ours) & set(gold)
    only_ours = set(ours) - set(gold)
    only_gold = set(gold) - set(ours)
    print(f"\nvouchers: ours={len(ours)} golden={len(gold)} common={len(ok)}")
    print(f"only in ours:   {len(only_ours)}")
    print(f"only in golden: {len(only_gold)}")

    field_names = ["date", "pos", "party", "cgst", "sgst", "igst"]
    mism = defaultdict(int)
    examples = defaultdict(list)
    TOL = Decimal("0.02")
    for k in ok:
        a, b = ours[k], gold[k]
        for i, fn in enumerate(field_names):
            av, bv = a[i], b[i]
            differ = (abs(av - bv) > TOL) if isinstance(av, Decimal) else (av != bv)
            if differ:
                mism[fn] += 1
                if len(examples[fn]) < 4:
                    examples[fn].append((k, av, bv))
    print("\nfield mismatches (on common vouchers):")
    for fn in field_names:
        print(f"  {fn:8s}: {mism[fn]}")
        for k, av, bv in examples[fn]:
            print(f"       {k}  ours={av}  golden={bv}")
    if only_gold:
        print("\nsample only-in-golden keys:", list(only_gold)[:5])
    if only_ours:
        print("sample only-in-ours keys:", list(only_ours)[:5])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
