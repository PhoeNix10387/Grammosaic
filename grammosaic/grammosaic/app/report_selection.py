"""Combine immutable passages and their citations, without recollecting the study."""

from grammosaic.app import report_science
from grammosaic.app.report_rendering import render_report
from grammosaic.errors import ConflictError
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_editions import ReportEdition


def _mix(before, after, selected):
    document = ReportDraft.from_saved(before.narrative, citations=before.judgment_citations)
    proposed = ReportDraft.from_saved(after.narrative, citations=after.judgment_citations)
    pieces = {p.id: p for p in proposed.pieces()}
    if "title" in selected:
        document.title = proposed.title
    for index, block in enumerate(document.blocks):
        if block.kind == "paragraph":
            block.claims = [pieces[c.id] if c.id in selected else c for c in block.claims]
        elif block.id in selected:
            document.blocks[index] = pieces[block.id]
    return document


def _readings(document, before, after, selected):
    evidence, citations, records = {}, [], {}
    uses = {}
    for source, proposed in ((before, False), (after, True)):
        parts = [p for path, p in document.located_parts() if (path in selected) == proposed]
        refs = {
            ref for part in parts
            for key in ("source_refs", "evidence_refs", "method_references", "result_refs")
            for ref in getattr(part, key, ())
        }
        cited = {
            link.record_id for part in parts
            for link in (*part.judgment_uses, *part.comparison_refs)
        }
        for reading in source.evidence:
            if reading.reference not in refs:
                continue
            if evidence.setdefault(reading.reference, reading) != reading:
                raise ConflictError("两段所用的同名读件内容不同，请分别核对引用。")
            if reading.judgment_id:
                cited.add(reading.judgment_id)
        source_records = {record.id: record for record in source.records}
        for citation in source.judgment_citations:
            if (citation.claim_path in selected) == proposed:
                cited.add(citation.record_id)
                if use := citation.application(source_records[citation.record_id]):
                    decisions = uses.setdefault(citation.record_id, {})
                    versions = decisions.setdefault((use.question_id, use.decision_id), [])
                    if use not in versions:
                        versions.append(use)
                    citation = citation.model_copy(update={"snapshot": versions.index(use)})
                citations.append(citation)
        for record in source.records:
            if record.id in cited or (
                record.concern and cited.intersection(record.challenges_record_ids)
            ) or (not proposed and record.id == before.closure_record_id):
                records.setdefault(record.id, record.model_copy(update={"question_uses": []}))
    for identity, decisions in uses.items():
        records[identity].question_uses = [u for group in decisions.values() for u in group]
    order = {path: i for i, (path, _) in enumerate(document.located_parts())}
    citations.sort(key=lambda item: order[item.claim_path])
    return list(evidence.values()), citations, list(records.values())


def selection(base, proposal, paths):
    """A path is indivisible: its wording, scope, uses and direct readings travel together."""
    before, after = base.materials, proposal.materials
    selected = set(paths)
    document = _mix(before, after, selected)
    evidence, citations, records = _readings(document, before, after, selected)
    materials = before.model_copy(update={
        "narrative": document.model_dump(mode="json"), "evidence": evidence,
        "records": records, "judgment_citations": citations,
    })
    # Local edits can change a caption or citation but cannot substitute a figure.
    materials.science = report_science.project(
        document, materials, before.science, after.science, selected
    )
    report = render_report(materials)
    report.request_id = proposal.request_id
    report.authored_for_delegation_id = proposal.authored_for_delegation_id
    report.edition = ReportEdition(
        work_id=base.edition.work_id, previous_id=base.id, number=base.edition.number + 1,
        changed_paths=paths,
        manual_fields={
            path: fields
            for edition, proposed in ((base.edition, False), (proposal.edition, True))
            for path, fields in edition.manual_fields.items()
            if (path in selected) == proposed
        },
    )
    return report
