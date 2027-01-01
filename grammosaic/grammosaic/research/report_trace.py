"""Follow a single authored passage through the evidence frozen in that edition."""

from collections import defaultdict

from sqlalchemy import JSON, case, func, select, true, type_coerce

from grammosaic.errors import InvalidInputError, NotFoundError
from grammosaic.research.cited_objects import original_reader
from grammosaic.research.code_results import ScientificReading, assistant_reading
from grammosaic.research.inquiry_graph import comparison_reading
from grammosaic.research.key_comparisons import ComparisonRef, select_key_comparison
from grammosaic.research.objects import RecordTarget
from grammosaic.research.report_bibliography import contribution
from grammosaic.research.report_content import ReportedItem, located_blocks, located_parts
from grammosaic.research.report_contracts import ReportDiscussion
from grammosaic.storage.workspace import ReportRow

_REFERENCES = ("source_refs", "evidence_refs", "result_refs", "method_references")


def _call(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def _dump(item):
    return item.model_dump(mode="json", exclude_none=True)


def _refs(part):
    return dict.fromkeys(ref for field in _REFERENCES for ref in part.get(field, ()))


def _readings(session, report, selected):
    """Keep identity for sibling references, and values only for the requested passage.

    Older editions could embed the previous tool response in value. Never load a
    nested report, source document, image or result table to identify a citation.
    """
    rows = func.json_each(ReportRow.payload, "$.materials.evidence").table_valued("value")
    value = rows.c.value
    fields = (
        "reference",
        "source_reference",
        "tool",
        "reading_scope",
        "access",
        "judgment_id",
        "judgment_question_id",
        "workbench_objects",
        "value.source",
        "value.work",
        "value.location",
        "value.text_origins",
        "value.observation_title",
        "value.view_title",
    )
    used = func.json_extract(value, "$.reference").in_(selected)
    projection = func.json_extract(value, *("$." + k for k in fields), type_=JSON)
    numbers = case((used, func.json_extract(value, "$.quantities", type_=JSON)))
    scalar = case(
        (
            used & func.json_type(value, "$.value").in_(("integer", "real", "true", "false")),
            # Multi-path extraction preserves a JSON boolean instead of an integer.
            func.json_extract(value, "$.value", "$.reference", type_=JSON),
        )
    )
    query = (
        select(projection, numbers, scalar)
        .select_from(ReportRow)
        .join(rows, true())
        .where(
            ReportRow.id == report.id,
            ReportRow.research_id == report.research_id,
            func.coalesce(func.json_extract(value, "$.research_id"), report.research_id)
            == report.research_id,
        )
    )
    readings = {}
    for metadata, quantities, number in session.execute(query):
        item = {
            k.removeprefix("value."): v
            for k, v in zip(fields, metadata, strict=True)
            if v is not None and v != []
        }
        ref = item["reference"]
        if quantities:
            item["quantities"] = quantities
        if number is not None:
            item["value"] = number[0]
        if item["tool"] != "method.reference":
            item["read"] = _call("evidence.result", result_ref=item.get("source_reference") or ref)
        readings[ref] = item
    return readings


def _science(session, report, field, path):
    """A science manifest can serve several parts. Select by its saved uses only."""
    entries = func.json_each(ReportRow.payload, "$.materials.science." + field).table_valued(
        "value"
    )
    uses = func.json_each(
        entries.c.value, "$.uses" if field == "results" else "$.passages"
    ).table_valued("value")
    return session.scalars(
        select(type_coerce(entries.c.value, JSON))
        .select_from(ReportRow)
        .join(entries, true())
        .where(
            ReportRow.id == report.id,
            ReportRow.research_id == report.research_id,
            select(1).select_from(uses).where(uses.c.value == path).exists(),
        )
    )


def _results(session, report, path, related):
    runs = defaultdict(set)
    results = []
    for saved in _science(session, report, "results", path):
        result = ReportedItem.model_validate(saved)
        runs[result.run_id].add(result.manifest)
        reading = ScientificReading(
            run_id=result.run_id,
            name=result.manifest,
            title=result.item.label,
            items=[result.item],
            unassigned=[],
            unreadable=[],
        )
        (item,) = assistant_reading(reading, detailed=True)["items"]
        item.pop("calculation")  # This field belongs to a live manifest read.
        results.append(item)
        for other in result.uses:
            if other != path:
                related[other].add("same_result")
    if not runs:
        return results, []
    # The same execution can produce independent manifests.
    entries = func.json_each(ReportRow.payload, "$.materials.science.calculations").table_valued(
        "value"
    )
    run = func.json_extract(entries.c.value, "$.run_id")
    warnings = func.json_extract(entries.c.value, "$.unassigned", type_=JSON)
    query = (
        select(run, warnings)
        .select_from(ReportRow)
        .join(entries, true())
        .where(
            ReportRow.id == report.id, ReportRow.research_id == report.research_id, run.in_(runs)
        )
    )
    return results, [
        {
            "run_id": identity,
            "diagnostics": issues,
            "read": _call("code.read", run_id=identity, environment=True),
        }
        for identity, raw in session.execute(query)
        if (issues := [i for i in raw or () if i["manifest"] in runs[identity]])
    ]


def _judgment(report, citation, record):
    item = _dump(citation)
    if change := report.judgment_updates.get(citation.key):
        item["update"] = _dump(change)
        item["update"]["read"] = _call("research.record.read", record_id=change.current_id)
    if not record:
        return {**item, "unavailable": True}
    item["read"] = _call("research.record.read", record_id=record.id)
    item["finding"] = record.model_dump(
        mode="json",
        exclude_none=True,
        include={
            "title",
            "basis",
            "judgment_kind",
            "origin",
            "scope_basis",
            "evidence_scope",
            "qualification",
            "limitations",
            "source_readings",
            "quantity_readings",
            "challenges_record_ids",
        },
    )
    item["finding"]["statement"] = record.content or record.summary or record.text
    item["finding"]["reads"] = [
        _call("evidence.result", result_ref=ref) for ref in record.evidence_refs
    ]
    if record.evidence_objects:
        item["finding"]["original_reads"] = [
            original_reader(_dump(t)) for t in record.evidence_objects
        ]
    if use := citation.application(record):
        item["application"] = _dump(use)
    if citation.question_id:
        item["question_read"] = _call(
            "workspace.read", part="judgments", question_id=citation.question_id, mode="history"
        )
    return item


def _comparison(reference, record):
    ref = ComparisonRef.model_validate(reference)
    if not record:
        return {**reference, "unavailable": True}
    saved = select_key_comparison(ref, record)
    item = _dump(comparison_reading(ref.comparison_index, saved))
    item.update(
        record_id=ref.record_id,
        kind=saved.kind,
        read=original_reader(
            {
                "kind": "record",
                "id": ref.record_id,
                "pointer": f"/key_comparisons/{ref.comparison_index}",
            }
        ),
    )
    if source := saved.member_source:
        item["member_source"] = _dump(source)
        item["member_read"] = _call(
            "code.artifact", run_id=source.run_id, name=source.artifact_name
        )
    return item


def _works(readings):
    """A raw URL is only a work address when a reader identified that chapter."""
    identities = {}
    chapters = set()
    for ref, item in readings.items():
        source, work = item.get("source") or {}, item.get("work") or {}
        if not isinstance(source, dict) or not isinstance(work, dict):
            continue
        identity, _ = contribution(source, work)
        if identity:
            identities[ref] = identity
            if identity[0] == "url" and source.get("chapter"):
                chapters.add(identity)
    return {
        ref: key for ref, key in identities.items() if key[0] != "url" or key in chapters
    }


def _keys(part, readings, citations, records, works):
    """Distinguish an identical address, a shared work and an interpretation of it."""
    for ref in _refs(part):
        item = readings.get(ref, {})
        if ref in part.get("method_references", ()):
            yield "same_method", ref
            continue
        yield "same_reading", item.get("source_reference") or ref
        if ref in works:
            yield "same_work", works[ref]
        for source in (item.get("source") or {}, item.get("work") or {}):
            if not isinstance(source, dict):
                continue
            if source.get("source_id"):
                yield "same_source", source["source_id"]
            if digest := source.get("file_sha256") or source.get("sha256"):
                yield "same_file", digest
        for target in item.get("workbench_objects", ()):
            yield "same_location", RecordTarget.model_validate(target).location_key()
    for citation in citations:
        yield "same_finding", citation.record_id
        if citation.question_id:
            yield "same_application", (citation.record_id, citation.question_id)
        if entry := records.get(citation.record_id):
            for ref in entry.evidence_refs:
                yield "same_reading", readings.get(ref, {}).get("source_reference") or ref
            for target in entry.evidence_objects:
                yield "same_location", target.location_key()
            if use := citation.application(entry):
                for role in use.evidence_roles:
                    yield "same_location", role.source.location_key()
    for ref in part.get("comparison_refs", ()):
        yield "same_comparison", (ref["record_id"], ref["comparison_index"])
    if part.get("kind") == "artifact":
        yield "same_artifact", (part["run_id"], part["name"])
    if part.get("kind") == "visualization":
        yield "same_visualization", part["visualization_id"]


def trace(session, study, report: ReportDiscussion, path: str, *, offset=0, limit=12,
          section=None) -> dict:
    """Read one piece from an already authorized discussion, including draft editions."""
    if study.id != report.research_id:
        raise NotFoundError("研究中找不到这份报告。")
    if not report.narrative:
        raise InvalidInputError("这份报告没有可逐处核对的作者稿。")
    doc = report.narrative
    parts = {key: part for key, part in located_parts(doc) if key}
    parts.update((key, block) for key, block in located_blocks(doc) if block["kind"] == "heading")
    parts["title"] = {"kind": "title", "text": doc["title"]}
    if not path or path not in parts:
        raise NotFoundError("本版没有这处陈述。请从作者稿选择原句、图表或题名的地址。")
    part = parts[path]
    output = {
        "report_id": report.id,
        "claim_path": path,
        "part": part,
        "evidence": [],
        "judgments": [],
        "results": [],
        "comparisons": [],
        "related": [],
        "reading_note": (
            "Saved addresses and acquisition scopes identify what was cited. Check the original "
            "for wording, attribution, population and reuse of observations. Shared locations "
            "do not establish support, independence or a need to change another statement."
        ),
    }
    if changes := report.evidence_updates.get(path):
        output["evidence_updates"] = [_dump(cause) for cause in changes]
    if part.get("basis") == "source" and not part.get("source_use"):
        output["part"] = {**part, "source_use": "passage"}
    if section != "related":
        if part.get("kind") == "table":
            rows = part["rows"]
            output["part"] = {**output["part"], "rows": rows[offset:offset + limit]}
            output.update(offset=offset, total=len(rows))
            if offset + limit < len(rows):
                output["next_read"] = _call(
                    "workspace.report.read", report_id=report.id, reading="trace", claim_path=path,
                    offset=offset + limit, limit=limit,
                )
        elif offset:
            raise InvalidInputError("行分页只适用于作者表。")
    if part.get("kind") in {"heading", "title"}:
        return output
    if part.get("kind") == "artifact":
        output["figure_read"] = _call("code.artifact", run_id=part["run_id"], name=part["name"])
    if part.get("kind") == "visualization":
        output["figure_read"] = _call(
            "workspace.visualization.read",
            **{k: part[k] for k in ("visualization_id", "reading", "object_keys") if part.get(k)},
        )

    citations = defaultdict(list)
    for citation in report.judgment_citations:
        citations[citation.claim_path].append(citation)
    records = {r.id: r for r in report.records}
    selected = _refs(part)
    readings = _readings(session, report, selected)
    output["evidence"] = [
        readings.get(ref, {"reference": ref, "unavailable": True}) for ref in selected
    ]
    output["judgments"] = [_judgment(report, c, records.get(c.record_id)) for c in citations[path]]
    output["comparisons"] = [
        _comparison(ref, records.get(ref["record_id"])) for ref in part.get("comparison_refs", ())
    ]
    related = defaultdict(set)
    works = _works(readings)
    keys = set(_keys(part, readings, citations[path], records, works))
    if keys:
        for other, sibling in parts.items():
            if other != path:
                overlap = keys.intersection(
                    _keys(sibling, readings, citations[other], records, works)
                )
                if overlap:
                    related[other].update(reason for reason, _ in overlap)
    output["results"], warnings = _results(session, report, path, related)
    if warnings:
        output["unassigned_run_diagnostics"] = warnings
    for edition in _science(session, report, "editions", path):
        edition["read"] = _call("knowledge.read", id=edition["id"])
        output.setdefault("editions", []).append(edition)
    links = [
        {"claim_path": key, "via": sorted(related[key])} for key in parts if key in related
    ]
    first = offset if section == "related" else 0
    if section == "related":
        output = {"report_id": report.id, "claim_path": path, "offset": first}
    output["related"] = links[first:first + limit]
    output["related_total"] = len(links)
    if first + limit < len(links):
        output["related_read"] = _call(
            "workspace.report.read", report_id=report.id, reading="trace", claim_path=path,
            section="related", offset=first + limit, limit=limit,
        )
    return output
