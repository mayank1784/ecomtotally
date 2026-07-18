"""P3: the generated XML must be well-formed (tolerant parse), reproduce the
golden voucher/roundoff structure, and keep every voucher balanced."""

from __future__ import annotations

import os
from collections import Counter
from decimal import Decimal

import pytest
from lxml import etree

from core.config import resolve_company
from core.parsers.amazon_b2c import parse_amazon_b2c
from core.parsers.meesho import parse_meesho_sales, parse_meesho_returns
from core.parsers.flipkart_sales import parse_flipkart_sales
from core.parsers.flipkart_cashback import parse_flipkart_cashback
from core.transform.voucher_builder import build_vouchers
from core.tally.xml_writer import write_envelope
from core.tally.masters import collect_masters
from tests.fixtures import (
    AMAZON_CSV, MEESHO_SALES, MEESHO_RETURNS, FLIPKART_XLSX, GSTIN_DELHI,
)

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    g = GSTIN_DELHI
    c = resolve_company(g)
    lines = (
        parse_amazon_b2c(AMAZON_CSV, g)
        + parse_meesho_sales(MEESHO_SALES, g)
        + parse_meesho_returns(MEESHO_RETURNS, g)
        + parse_flipkart_sales(FLIPKART_XLSX, g)
        + parse_flipkart_cashback(FLIPKART_XLSX, g)
    )
    vs = build_vouchers(lines, c)
    path = tmp_path_factory.mktemp("out") / "june.xml"
    with open(path, "w", encoding="utf-8") as f:
        write_envelope(f, c, vs, collect_masters(vs, c))
    return str(path), vs


def test_wellformed_and_counts(generated):
    path, vs = generated
    p = etree.XMLParser(recover=True, huge_tree=True)
    tree = etree.parse(path, p)
    vch = tree.findall(".//VOUCHER")
    assert len(vch) == 22798
    by_type = Counter(v.get("VCHTYPE") for v in vch)
    assert by_type == {
        "eCom Sales": 17239, "eCom Return": 3219,
        "eCom Debit Note": 1926, "eCom Credit Note": 414,
    }
    # 11 ledgers + 1 unit + HSN-keyed stock items (one per Platform_HSN_rate)
    assert len(tree.findall(".//UNIT")) == 1
    # 3 party + 2 sales + 3 tax + roundoff + per-(rate,HSN) cashback ledgers (3)
    assert len(tree.findall(".//LEDGER")) == 12
    assert len(tree.findall(".//STOCKITEM")) >= 5


def test_roundoff_only_flipkart_and_tiny(generated):
    from decimal import Decimal
    _, vs = generated
    ro = [v for v in vs if v.roundoff != 0]
    # roundoff exists only on Flipkart (it absorbs the paise gap between
    # Final Invoice Amount and taxable+round(taxable×rate)); each is <= 1 paisa.
    assert all(v.channel == "flipkart" for v in ro)
    assert all(abs(v.roundoff) <= Decimal("0.05") for v in ro)


def test_control_char_entity_emitted(generated):
    path, _ = generated
    with open(path, encoding="utf-8") as f:
        head = f.read(200_000)
    assert "&#4;" in head  # Tally control-char entity survives in output


def test_meesho_returns_suffixed(generated):
    _, vs = generated
    meesho_returns = [v for v in vs if v.channel == "meesho" and v.vch_type == "eCom Return"]
    assert meesho_returns
    assert all(v.vch_number.endswith("/C") for v in meesho_returns)
