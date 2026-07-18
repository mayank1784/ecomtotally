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

VALUE_TOL = Decimal("2.00")     # rupee tolerance on taxable value per (state, rate)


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


def rollup_channel_state_rate(rows: list[AggRow]) -> dict[tuple[str, str, Decimal], Decimal]:
    """Our aggregated rows summed over HSN -> {(channel, state, rate): net value}."""
    from core.geo import canonical_state
    out: dict[tuple[str, str, Decimal], Decimal] = defaultdict(Decimal)
    for r in rows:
        out[(r.channel, canonical_state(r.state), Decimal(r.rate))] += r.taxable
    return dict(out)


def reconcile(
    rows: list[AggRow],
    aggregate_files: dict[str, str],       # channel -> aggregate file path
    gstin: Optional[str] = None,
) -> list[ReconRow]:
    """Diff our (channel, state, rate) net totals against each platform's
    aggregate file. Only channels with a supplied file are reconciled. Returns
    every key on either side, most-divergent first."""
    ours = rollup_channel_state_rate(rows)
    refs: dict[str, AggMap] = {
        ch: parse_aggregate(ch, path, gstin) for ch, path in aggregate_files.items()
    }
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
