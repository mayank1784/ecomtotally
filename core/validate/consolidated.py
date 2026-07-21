"""Aggregate-report reconciliation for the aggregated-voucher branch.

Each platform supplies a per-(state, GST-rate) taxable-value summary (parsed by
:mod:`core.parsers.aggregate_reports`). We roll our own aggregated rows up to the
same (channel, state, rate) grain and diff, so any gap between what we computed
from the raw invoice files and the marketplace's own aggregate is surfaced before
XML is generated.

A folded-in Flipkart cashback is part of *our* net, so a systematic Flipkart-only
gap equal to the cashback is expected and meaningful — it tells you whether the
platform's aggregate already nets cashback or not.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from core.geo import state_code
from core.parsers.aggregate_reports import AggMap, parse_aggregate
from core.transform.aggregate import AggRow

# Tight per-row tolerance: Amazon/Meesho reconcile to the paisa, so Re 1 keeps
# them clean while surfacing every real per-(state, rate) drift.
VALUE_TOL = Decimal("1.00")             # rupee tolerance per (state, rate) row
# Per-platform month total: "not too much differ" — flag a platform only if its
# whole-month net is off by more than 0.1% (with a small absolute floor), since
# paired per-state diffs usually offset to ~0 at the platform level.
PLATFORM_TOTAL_FLOOR = Decimal("20.00")
PLATFORM_TOTAL_REL = Decimal("0.001")   # 0.1%


@dataclass(slots=True)
class ReconRow:
    channel: str
    state: str
    rate: Decimal
    ours_value: Decimal
    ref_value: Optional[Decimal]

    @property
    def value_diff(self) -> Optional[Decimal]:
        return None if self.ref_value is None else (self.ours_value - self.ref_value)

    @property
    def status(self) -> str:
        ours_empty = self.ours_value == 0
        ref_empty = self.ref_value is None or self.ref_value == 0
        if ours_empty and ref_empty:
            return "ok"
        if self.ref_value is None:
            return "missing_in_ref"        # we produced it; aggregate file didn't
        if ours_empty:
            return "missing_in_ours"       # aggregate file has it; we produced nothing
        return "ok" if abs(self.value_diff or 0) <= VALUE_TOL else "mismatch"


@dataclass(slots=True)
class PlatformSummary:
    """Whole-month reconciliation total for one platform."""
    channel: str
    ours_total: Decimal
    ref_total: Decimal
    n_rows: int
    n_mismatch: int

    @property
    def total_diff(self) -> Decimal:
        return self.ours_total - self.ref_total

    @property
    def status(self) -> str:
        tol = max(PLATFORM_TOTAL_FLOOR, abs(self.ref_total) * PLATFORM_TOTAL_REL)
        return "ok" if abs(self.total_diff) <= tol else "off"


def platform_summaries(recon: list["ReconRow"]) -> list[PlatformSummary]:
    """Roll the per-row reconciliation up to one total per platform."""
    agg: dict[str, list] = {}
    for r in recon:
        b = agg.setdefault(r.channel, [Decimal("0"), Decimal("0"), 0, 0])
        b[0] += r.ours_value
        b[1] += r.ref_value or Decimal("0")
        b[2] += 1
        if r.status != "ok":
            b[3] += 1
    return [PlatformSummary(ch, b[0], b[1], b[2], b[3]) for ch, b in sorted(agg.items())]


def rollup_channel_state_rate(rows: list[AggRow]) -> dict[tuple[str, str, Decimal], Decimal]:
    """Our aggregated rows summed over HSN -> {(channel, state, rate): net value}."""
    from core.geo import canonical_state
    out: dict[tuple[str, str, Decimal], Decimal] = defaultdict(Decimal)
    for r in rows:
        out[(r.channel, canonical_state(r.state), Decimal(r.rate))] += r.taxable
    return dict(out)


def reconcile_maps(rows: list[AggRow], refs: dict[str, AggMap]) -> list[ReconRow]:
    """Diff our (channel, state, rate) net totals against pre-built reference maps
    (one per channel — from a raw GSTR report, a manual CSV, or Meesho auto).
    Returns every key on either side, most-divergent first."""
    ours = rollup_channel_state_rate(rows)
    result: list[ReconRow] = []
    for channel, ref in refs.items():
        our_ch = {(s, rt): v for (c, s, rt), v in ours.items() if c == channel}
        keys = set(our_ch) | set(ref)
        for (state, rate) in keys:
            ov = our_ch.get((state, rate), Decimal("0"))
            rv = ref.get((state, rate))
            if ov == 0 and (rv in (None, Decimal("0"))):
                continue                   # nothing on either side
            result.append(ReconRow(channel=channel, state=state, rate=rate,
                                    ours_value=ov, ref_value=rv))
    order = {"mismatch": 0, "missing_in_ref": 1, "missing_in_ours": 1, "ok": 2}
    result.sort(key=lambda r: (order.get(r.status, 3), r.channel, state_code(r.state), r.rate))
    return result


def reconcile(
    rows: list[AggRow],
    aggregate_files: dict[str, str],       # channel -> aggregate file path
    gstin: Optional[str] = None,
) -> list[ReconRow]:
    """Diff our (channel, state, rate) net totals against each platform's
    aggregate file (manual CSV or raw GSTR report, auto-detected)."""
    from core.parsers.aggregate_reports import build_reference
    refs: dict[str, AggMap] = {
        ch: build_reference(ch, path, gstin) for ch, path in aggregate_files.items()
    }
    return reconcile_maps(rows, refs)
