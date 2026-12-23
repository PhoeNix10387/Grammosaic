"""Locate direct evidence by its saved passage, apart from uses of a judgment."""

import json
from collections import defaultdict

from sqlalchemy import func, select, true

from grammosaic.app.storage import ReportRow
from grammosaic.research.objects import RecordTarget


def _get(part, field, default=None):
    return part.get(field, default) if isinstance(part, dict) else getattr(part, field, default)


def located_claims(document):
    """Use the same paths in a typed draft and the frozen narrative, without rebuilding it."""
    yield "answer", _get(document, "answer") or {}
    for section in ("introduction", "process"):
        for index, claim in enumerate(_get(document, section, ())):
            yield f"{section}[{index}]", claim
    for index, finding in enumerate(_get(document, "findings", ())):
        yield f"findings[{index}].claim", _get(finding, "claim") or {}
    for index, claim in enumerate(_get(document, "limitations", ())):
        yield f"limitations[{index}]", claim


def located_parts(document):
    yield from located_claims(document)
    for index, finding in enumerate(_get(document, "findings", ())):
        for group in ("artifacts", "visualizations"):
            for offset, figure in enumerate(_get(finding, group, ())):
                yield f"findings[{index}].{group}[{offset}]", figure


def _sources(part, references):
    if part.get("run_id") and part.get("name"):
        yield RecordTarget(kind="code", id=part["run_id"], artifact_name=part["name"])
    for key in ("evidence_refs", "source_refs", "result_refs"):
        for ref in part.get(key, ()):
            yield from references.get(ref, ())
    for ref in part.get("comparison_refs", ()):
        yield RecordTarget(
            kind="record", id=ref["record_id"],
            pointer=f"/key_comparisons/{ref['comparison_index']}",
        )


def cited_passages(session, research_id, report_id=None):
    """Read only the narrative and the locations, without the report HTML or the evidence bodies."""
    from grammosaic.app.reports import visible_report

    row = ReportRow
    where = (
        row.research_id == research_id,
        row.id == report_id if report_id else visible_report(),
    )
    evidence = func.json_each(row.payload, "$.materials.evidence").table_valued("value")
    by_report = defaultdict(dict)
    for identity, ref, raw in session.execute(
        select(
            row.id,
            func.json_extract(evidence.c.value, "$.reference"),
            func.json_extract(evidence.c.value, "$.workbench_objects"),
        ).select_from(row).join(evidence, true()).where(*where)
    ):
        by_report[identity][ref] = [
            RecordTarget.model_validate(item) for item in json.loads(raw or "[]")
        ]
    for identity, title, created_at, narrative in session.execute(
        select(
            row.id, row.payload["title"].as_string(), row.payload["created_at"].as_string(),
            row.payload["materials"]["narrative"],
        ).where(*where)
    ):
        if narrative:
            for path, part in located_parts(narrative):
                sources = list(_sources(part, by_report[identity]))
                if sources:
                    yield identity, title, created_at, path, sources


def evidence_updates(session, research_id, report_id=None):
    """Annotate later corrections. A direct reading is independent of a finding's local scope."""
    from grammosaic.research.judgment_evolution import correction_cause, correction_scopes

    scopes = correction_scopes(session, research_id)
    if not scopes:
        return {}
    updates = defaultdict(dict)
    for identity, _, date, path, sources in cited_passages(session, research_id, report_id):
        # Judgment citations have their own question, version and reassessment history.
        direct = [item for item in sources if item.kind != "record"]
        if not direct:
            continue
        for change, areas in scopes:
            if date and change.created_at <= date:
                continue
            if cause := correction_cause(change, areas, direct):
                updates[identity].setdefault(path, []).append(cause)
    return dict(updates)
