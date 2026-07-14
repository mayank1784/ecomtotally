"""HSN rules: 6-digit assumption + one-rate-per-HSN + remembered conversions."""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

from core.store.db import connect
from core.validate.hsn import (
    validate_hsn, apply_remaps, save_remap, load_remaps, is_valid_hsn,
)
from core.parsers.amazon_b2c import parse_amazon_b2c
from tests.fixtures import AMAZON_CSV, GSTIN_DELHI

pytestmark = pytest.mark.skipif(
    not os.path.exists(AMAZON_CSV), reason="June 2026 fixtures not present"
)


def test_is_valid_hsn():
    assert is_valid_hsn("392410")
    assert not is_valid_hsn("3924")
    assert not is_valid_hsn("")
    assert not is_valid_hsn("39241")
    assert not is_valid_hsn("3924100")


def test_amazon_4digit_hsn_flagged():
    lines = parse_amazon_b2c(AMAZON_CSV, GSTIN_DELHI)
    issues = validate_hsn(lines)
    fmt = [i for i in issues if i.kind == "hsn_format"]
    assert fmt, "expected 4-digit Amazon HSNs to be flagged"
    assert all(len(i.hsn) != 6 for i in fmt)


def test_remap_remembered_and_applied():
    conn = connect(":memory:")
    cid = "jain_delhi"
    save_remap(conn, cid, "3924", "392490")
    assert load_remaps(conn, cid) == {"3924": "392490"}

    lines = parse_amazon_b2c(AMAZON_CSV, GSTIN_DELHI)
    remaps = load_remaps(conn, cid)
    changed = apply_remaps(lines, remaps)
    assert changed > 0
    assert all(l.hsn != "3924" for l in lines)


def test_multi_rate_flagged():
    # synthesise two lines, same HSN, different rate
    lines = parse_amazon_b2c(AMAZON_CSV, GSTIN_DELHI)[:1]
    ln = lines[0]
    ln.hsn = "392410"
    ln.gst_rate = Decimal("5")
    clone = parse_amazon_b2c(AMAZON_CSV, GSTIN_DELHI)[:1][0]
    clone.hsn = "392410"
    clone.gst_rate = Decimal("18")
    issues = validate_hsn([ln, clone])
    assert any(i.kind == "multi_rate" and i.hsn == "392410" for i in issues)
