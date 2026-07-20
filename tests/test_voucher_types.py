"""Feature 2: VOUCHERTYPE master generation — correct class mapping, Manual
numbering, well-formed envelope, and 'create only missing' filtering."""

from __future__ import annotations

import io
import re

import dataclasses as dc
from lxml import etree

from core.config import Company
from core.tally.masters import vouchertype_xml, collect_voucher_types, _voucher_type_parents
from core.tally.xml_writer import write_envelope

C = Company(company_id="t", tally_name="Test Co", gstin="07AZYPK0127D1ZE")


def test_parent_class_mapping():
    parents = dict(_voucher_type_parents(C))
    assert parents["eCom Sales"] == "Sales"
    assert parents["eCom Return"] == "Credit Note"
    assert parents["eCom Credit Note"] == "Credit Note"
    assert parents["eCom Debit Note"] == "Debit Note"


def test_vouchertype_xml_is_manual_numbering():
    x = vouchertype_xml("eCom Sales", "Sales")
    assert '<VOUCHERTYPE NAME="eCom Sales" ACTION="Create">' in x
    assert "<PARENT>Sales</PARENT>" in x
    assert "<NUMBERINGMETHOD>Manual</NUMBERINGMETHOD>" in x   # honour our voucher numbers
    assert "<ISACTIVE>Yes</ISACTIVE>" in x


def test_collect_emits_all_four_and_wellformed_envelope():
    xml = collect_voucher_types(C)
    names = set(re.findall(r'<VOUCHERTYPE NAME="([^"]+)"', xml))
    assert names == {"eCom Sales", "eCom Return", "eCom Credit Note", "eCom Debit Note"}
    buf = io.StringIO()
    write_envelope(buf, C, [], xml)
    tree = etree.fromstring(buf.getvalue().encode(), etree.XMLParser(recover=True))
    assert len(tree.findall(".//VOUCHERTYPE")) == 4
    assert tree.findtext(".//SVCURRENTCOMPANY") == "Test Co"


def test_create_only_missing_skips_existing():
    # Tally already has Sales + Return -> only the two notes should be emitted.
    xml = collect_voucher_types(C, existing={"eCom Sales", "eCom Return"})
    names = set(re.findall(r'<VOUCHERTYPE NAME="([^"]+)"', xml))
    assert names == {"eCom Credit Note", "eCom Debit Note"}
    # all present -> empty string (nothing to create)
    assert collect_voucher_types(C, existing={
        "eCom Sales", "eCom Return", "eCom Credit Note", "eCom Debit Note"}) == ""


def test_renamed_types_use_custom_names():
    c = dc.replace(C, voucher_types=dc.replace(C.voucher_types, sales="Online Sales VT"))
    xml = collect_voucher_types(c)
    assert '<VOUCHERTYPE NAME="Online Sales VT" ACTION="Create">' in xml
    assert "<PARENT>Sales</PARENT>" in xml
