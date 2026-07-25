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


def _run_manage_hsn_loop(accumulate: bool, max_rounds: int = 10):
    """Replay the Manage-step HSN loop: fix wrong lengths, accept multi-rate. Returns
    the per-round wrong-length count so regressions are visible. `accumulate=False`
    reproduces the old bug (corrections overwritten → 4-digit codes come back)."""
    from core.pipeline import _apply_hsn
    from core.store.companies import seed_defaults, get_company
    conn = connect(":memory:"); seed_defaults(conn)
    c = get_company(conn, "jain_delhi")   # files HSN at 6 digits

    def fresh_lines():
        # 4016 & 6304 are 4-digit (wrong length) AND carry two rates; 392410 is a
        # legitimately multi-rate 6-digit code — mirrors the user's June data.
        return [_ln("4016", "5"), _ln("4016", "18"), _ln("6304", "5"),
                _ln("6304", "18"), _ln("392410", "5"), _ln("392410", "18")]

    accepted: set = set()
    corr = {"remaps": {}, "rate_fixes": {}}
    fmt_per_round: list[int] = []
    for _ in range(max_rounds):
        lines = fresh_lines()
        digits = _apply_hsn(c, lines, conn, corr)
        issues = validate_hsn(lines, digits=digits)
        fmt = [i for i in issues if i.kind == "hsn_format"]
        mr_open = [i for i in issues if i.kind == "multi_rate" and i.hsn not in accepted]
        fmt_per_round.append(len(fmt))
        if not fmt and not mr_open:
            return True, fmt_per_round
        nxt = corr if accumulate else {"remaps": {}, "rate_fixes": {}}
        nxt.setdefault("remaps", {}); nxt.setdefault("rate_fixes", {})
        for i in fmt:
            nxt["remaps"][i.hsn] = (i.hsn + "0000")[:6]   # map short code up to 6 digits
        for i in mr_open:
            accepted.add(i.hsn)                            # "leave both to keep"
        corr = nxt
    return False, fmt_per_round


def test_hsn_correction_accumulates_and_lengths_dont_regress():
    """The Manage HSN loop must converge and never re-ask a length already fixed."""
    ok, per_round = _run_manage_hsn_loop(accumulate=True)
    assert ok, f"should converge; wrong-length per round = {per_round}"
    # once the first round drives wrong-length to 0, it must stay 0 (no regression).
    first_zero = per_round.index(0)
    assert all(n == 0 for n in per_round[first_zero:]), per_round


def test_old_overwrite_logic_would_regress():
    """Guards the fix: the overwrite approach re-introduces fixed 4-digit codes."""
    _ok, per_round = _run_manage_hsn_loop(accumulate=False)
    # a wrong-length count returns to non-zero AFTER having reached zero → the loop.
    first_zero = per_round.index(0)
    assert any(n > 0 for n in per_round[first_zero:]), per_round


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


def test_pipeline_hsn_overrides_are_session_only():
    """process()'s _apply_hsn applies session corrections WITHOUT touching the DB."""
    from core.pipeline import _apply_hsn
    from core.store.companies import seed_defaults, get_company
    from core.validate.hsn import load_remaps, load_rate_fixes
    conn = connect(":memory:"); seed_defaults(conn)
    c = get_company(conn, "jain_delhi")
    lines = [_ln("4016", "5"), _ln("6304", "5"), _ln("6304", "18")]
    corr = {"remaps": {"4016": "401699"},
            "rate_fixes": {("6304", str(Decimal("18").normalize())): "630499"}}
    digits = _apply_hsn(c, lines, conn, corr)
    assert digits == 6
    assert lines[0].hsn == "401699"                 # 4-digit mapped up
    assert lines[1].hsn == "6304" and lines[2].hsn == "630499"   # only 18% reassigned
    assert load_remaps(conn, "jain_delhi") == {} and load_rate_fixes(conn, "jain_delhi") == {}


def test_apply_hsn_4digit_truncates():
    from core.pipeline import _apply_hsn
    import dataclasses as dcx
    from core.store.companies import seed_defaults, get_company
    conn = connect(":memory:"); seed_defaults(conn)
    c = dcx.replace(get_company(conn, "jain_delhi"), hsn_digits="4")
    lines = [_ln("630419", "5"), _ln("6304", "5")]
    assert _apply_hsn(c, lines, conn, None) == 4
    assert all(len(l.hsn) == 4 for l in lines)      # 630419 -> 6304


def test_meesho_hsn_backfill_fills_blank_returns():
    """Blank-HSN Meesho returns get the HSN from their sale (same sub-order); an
    orphan falls back to the most common HSN for its rate — never a blank item."""
    from core.pipeline import _backfill_meesho_hsn

    def L(hsn, oid, base, rate):
        return SimpleNamespace(channel="meesho", hsn=hsn, order_id=oid,
                               source_voucher_no=base, gst_rate=Decimal(rate))
    lines = [
        L("630419", "111_1", "111", "18"),   # sale with HSN
        L("", "111_1", "111", "18"),         # its return, blank -> filled from the sale
        L("", "999_1", "999", "18"),         # orphan return -> rate fallback (630419)
    ]
    n = _backfill_meesho_hsn(lines)
    assert lines[1].hsn == "630419" and lines[2].hsn == "630419"
    assert n == 2 and not any(l.channel == "meesho" and not l.hsn for l in lines)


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
