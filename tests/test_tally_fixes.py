"""Regression for Tally-import fixes: 16-char voucher numbers, report_month date
clamping, and the 'Nature of Original Sale' field on note/return vouchers."""

from __future__ import annotations

import dataclasses as dc
from datetime import date

from core.config import Company
from core.model import NormalizedLine
from core.transform.voucher_builder import (
    build_vouchers, fit_voucher_number, VCH_NUMBER_MAX,
)
from core.tally.xml_writer import voucher_xml

C = Company(company_id="t", tally_name="T", gstin="07AZYPK0127D1ZE")


def test_fit_voucher_number():
    assert fit_voucher_number("IN-1305") == "IN-1305"
    assert fit_voucher_number("300804878656609795") == "0804878656609795"  # 18 -> last 16
    assert len(fit_voucher_number("300804878656609795")) == VCH_NUMBER_MAX
    # '/C' suffix rides along on the truncation
    assert fit_voucher_number("300804878656609795/C").endswith("/C")
    assert len(fit_voucher_number("300804878656609795/C")) == VCH_NUMBER_MAX


def _meesho_line(**kw):
    base = dict(company_id="t", gstin="07AZYPK0127D1ZE", channel="meesho",
                direction="sale", source_voucher_no="300804878656609795",
                line_date=date(2026, 3, 20), place_of_supply="Delhi",
                hsn="392410", gst_rate=__import__("decimal").Decimal("5"),
                qty=__import__("decimal").Decimal("1"),
                taxable=__import__("decimal").Decimal("100"))
    base.update(kw)
    return NormalizedLine(**base)


def test_voucher_numbers_capped_and_mapped():
    from core.store.db import connect
    from core.transform.numbering import number_vouchers
    conn = connect(":memory:")
    vs = build_vouchers([_meesho_line(), _meesho_line(source_voucher_no="299999999999999999")], C)
    number_vouchers(conn, C, vs)
    assert all(len(v.vch_number) <= 16 for v in vs)
    assert all(v.vch_number.startswith("MI-") for v in vs)   # Meesho -> synthetic
    first = {v.source_order_no: v.vch_number for v in vs}
    # idempotent: the same order keeps its number on a second run
    vs2 = build_vouchers([_meesho_line()], C)
    number_vouchers(conn, C, vs2)
    assert vs2[0].vch_number == first[vs2[0].source_order_no]


def test_report_month_clamps_previous_month():
    # default policy is report_month -> March order in an April file lands on Apr 1
    ln = _meesho_line(line_date=date(2026, 3, 20))
    vs = build_vouchers([ln], C, period="2026-04")
    assert vs[0].date == date(2026, 4, 1)

    # explicit order_date policy leaves it in March
    comp = dc.replace(C, voucher_date_policy="order_date")
    vs2 = build_vouchers([_meesho_line(line_date=date(2026, 3, 20))], comp, period="2026-04")
    assert vs2[0].date == date(2026, 3, 20)


def test_return_backmaps_to_original_sale():
    from core.store.db import connect
    from core.transform.numbering import number_vouchers
    conn = connect(":memory:")
    dec = __import__("decimal").Decimal
    sale = _meesho_line(source_voucher_no="300804878656609795")
    ret = _meesho_line(source_voucher_no="300804878656609795",
                       direction="return", taxable=dec("-100"))
    vs = build_vouchers([sale, ret], C)
    number_vouchers(conn, C, vs)
    sale_v = next(v for v in vs if v.vch_type == "eCom Sales")
    ret_v = next(v for v in vs if v.vch_type == "eCom Return")
    assert ret_v.orig_ref == sale_v.vch_number          # return references its sale
    assert sale_v.vch_number.startswith("MI-") and ret_v.vch_number.startswith("MC-")


def test_nature_of_original_sale_on_notes():
    ret = build_vouchers([_meesho_line(direction="return",
                                       taxable=__import__("decimal").Decimal("-100"))], C)[0]
    xml = voucher_xml(ret, C)
    assert "<URDORIGINALSALEVALUE>B2C (Small)</URDORIGINALSALEVALUE>" in xml
    assert "<GSTNATUREOFRETURN>01-Sales Return</GSTNATUREOFRETURN>" in xml
    # a forward sale must NOT carry it
    sale = build_vouchers([_meesho_line()], C)[0]
    assert "URDORIGINALSALEVALUE" not in voucher_xml(sale, C)


def test_uncertain_transaction_fixes():
    """GSTR-1 'Uncertain Transactions' resolutions: consignee ship-to state/country
    on every voucher, nature-of-sale on net-negative sales, valid state names."""
    from decimal import Decimal
    from core.geo import canonical_state, STATE_CODE_TO_NAME
    valid = set(STATE_CODE_TO_NAME.values())
    # non-canonical Meesho states now map to the exact names Tally lists
    assert canonical_state("DAMAN") == "Dadra & Nagar Haveli and Daman & Diu"
    assert canonical_state("LEH LADAKH") == "Ladakh" and "Ladakh" in valid

    # positive sale: consignee fields present, no nature-of-sale
    pos = build_vouchers([_meesho_line(taxable=Decimal("100"))], C)[0]
    xml = voucher_xml(pos, C)
    for tag in ("CONSIGNEESTATENAME", "CONSIGNEECOUNTRYNAME", "BASICBUYERNAME"):
        assert f"<{tag}>" in xml
    assert "URDORIGINALSALEVALUE" not in xml

    # net-negative sale: gets the original-sale nature (else Tally flags it)
    neg = build_vouchers([_meesho_line(taxable=Decimal("-100"))], C)[0]
    assert neg.vch_type == "eCom Sales"
    assert "<URDORIGINALSALEVALUE>B2C (Small)</URDORIGINALSALEVALUE>" in voucher_xml(neg, C)
