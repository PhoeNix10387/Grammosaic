"""Limit review to the question, membership, denominator and weighting actually cited."""

import json
import zlib
from functools import cache, lru_cache

from sqlalchemy import select

from grammosaic.app.storage import PairingScenarioPage
from grammosaic.research.judgment_state import PairingChoice, ReviewCause
from grammosaic.research.objects import RecordTarget
from grammosaic.research.pairing_authority import current_decisions


def _contains(reading, index, values):
    if not reading:
        return True
    if reading.member_index is not None:
        return reading.member_index == index
    if not reading.cell or reading.metric == "joint_proportion":
        return True
    x, y = (values.get(axis) for axis in reading.axes)
    row, column = reading.cell
    if reading.metric == "row_proportion":
        return row == x
    if reading.metric == "column_proportion":
        return column == y
    return (row, column) == (x, y)


def _affects(reading, changes, weights):
    for change in changes:
        for side in ("before", "after"):
            member = change[side]["member"]
            if member and _contains(reading, change["original_index"], member["values"]):
                return True
    return bool(
        reading
        and reading.weighting == "equal_language"
        and any(_contains(reading, row["original_index"], row["values"]) for row in weights)
    )


def check_pairings(session, study, events, uses, records):
    decisions = current_decisions(e for e in events if isinstance(e.decision, PairingChoice))
    if not decisions:
        return
    from grammosaic.research.evidence_trace import declared_products

    @cache
    def load(scenario, view):
        rows = PairingScenarioPage
        return [
            item
            for page in session.scalars(
                select(rows.rows)
                .where(rows.research_id == study, rows.scenario_ref == scenario, rows.view == view)
                .order_by(rows.start)
            )
            for item in json.loads(zlib.decompress(page))
        ]

    @lru_cache(maxsize=1)
    def links():
        return list(declared_products(session, study))

    for (qid, identity), use in uses.items():
        if use.position.status == "history" or use.position.scope_basis == "frozen":
            continue
        if not any(k[0] == qid for k in decisions):
            continue
        inputs = list(records[identity].evidence_objects)
        visited = set()
        for ref in inputs:
            if ref.kind == "code":
                key = ref.model_dump_json()
                if key not in visited:
                    visited.add(key)
                    inputs.extend(source for product, source in links() if ref.overlaps(product))
            if ref.kind != "common_sample" or (qid, ref.id) not in decisions:
                continue
            event = decisions[qid, ref.id]
            scenario = event.decision.scenario_ref
            if _affects(
                ref.sample_reading, load(scenario, "changes"), load(scenario, "reweighted")
            ):
                use.require(
                    ReviewCause(
                        id=event.id,
                        kind="condition",
                        source=RecordTarget(
                            kind="common_sample", id=ref.id, sample_reading=ref.sample_reading
                        ),
                        reason="此问题采用的配对方案改变了原判断所引样本中的对应或权重，请核对结论。",
                    )
                )
