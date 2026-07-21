"""HSN data-quality: digit-length choice (4 vs 6) + one-HSN-one-rate resolution."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from core.store.db import connect
from core.validate.hsn import (
    is_valid_hsn, hsn_length_stats, truncate_remaps, validate_hsn,
    apply_remaps, save_rate_fix, load_rate_fixes, apply_rate_fixes,
)


def _ln(hsn, rate, ch="meesho"):
    return SimpleNamespace(hsn=hsn, gst_rate=Decimal(rate), channel=ch)


def test_is_valid_hsn_respects_length():
    assert is_valid_hsn("630419", 6) and not is_valid_hsn("6304", 6)
    assert is_valid_hsn("6304", 4) and not is_valid_hsn("630419", 4)
    assert not is_valid_hsn("63A4", 4)


def test_length_stats_and_truncate():
    lines = [_ln("630419", "5"), _ln("630420", "18"), _ln("6304", "5"), _ln("6304", "5")]
    assert hsn_length_stats(lines) == {6: 2, 4: 1}      # distinct HSNs per length
    tr = truncate_remaps(lines, 4)
    assert tr == {"630419": "6304", "630420": "6304"}   # 6-digit -> first 4
    apply_remaps(lines, tr)
    assert all(len(l.hsn) == 4 for l in lines)


def test_validate_hsn_length_and_multirate():
    # filing at 4-digit: a 6-digit code is a format issue
    iss6 = validate_hsn([_ln("630419", "5")], digits=4)
    assert any(i.kind == "hsn_format" for i in iss6)
    # filing at 6-digit: 4-digit flagged
    iss4 = validate_hsn([_ln("6304", "5")], digits=6)
    assert any(i.kind == "hsn_format" for i in iss4)
    # one HSN, two rates -> multi_rate
    mr = validate_hsn([_ln("392410", "5"), _ln("392410", "18")], digits=6)
    assert any(i.kind == "multi_rate" and i.rates == [Decimal("5"), Decimal("18")] for i in mr)


def test_rate_fix_reassigns_wrong_rate_lines():
    conn = connect(":memory:")
    save_rate_fix(conn, "c1", "392410", Decimal("18"), "392490")
    fixes = load_rate_fixes(conn, "c1")
    assert fixes[("392410", "18")] == "392490"
    lines = [_ln("392410", "5"), _ln("392410", "18")]
    n = apply_rate_fixes(lines, fixes)
    assert n == 1
    assert lines[0].hsn == "392410" and lines[1].hsn == "392490"   # only 18% reassigned
    # after the fix, neither HSN carries two rates
    assert not any(i.kind == "multi_rate" for i in validate_hsn(lines, digits=6))
