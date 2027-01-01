"""Check report links against the edition's bibliography and the host's reader offers."""

import pytest

from grammosaic.app.report_narrative import literature_sources
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.research.report_content import ReportDraft, ReportEvidence
from grammosaic.research.report_contracts import ReportDiscussion
from grammosaic.research.report_trace import trace
from grammosaic.research.task_history import history_read_link
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.assistant.tools import create
from tests.fixtures.assistant.tools import tools as tools


@pytest.fixture
def trace_readings(tools):
    study_id = create(tools)["id"]

    def read(evidence):
        draft = ReportDraft(
            title="Contributions",
            blocks=[
                {
                    "kind": "paragraph",
                    "claims": [
                        {"text": e.reference, "basis": "source", "source_refs": [e.reference]}
                        for e in evidence
                    ],
                }
            ],
        )
        report = ReportDiscussion(
            id="edition",
            research_id=study_id,
            title=draft.title,
            created_at="2026",
            publication="published",
            narrative=draft.model_dump(mode="json"),
        )
        with tools.service.database.session() as session:
            study = tools.service.owned(session, "alice", study_id)
            session.add(
                ReportRow(
                    id=report.id,
                    research_id=study_id,
                    payload={
                        "materials": {"evidence": [e.model_dump(mode="json") for e in evidence]}
                    },
                )
            )
            session.flush()
            paths = {claim.id: claim.text for claim in draft.claims()}
            return {
                ref: {
                    paths[row["claim_path"]]: row["via"]
                    for row in trace(session, study, report, path)["related"]
                }
                for path, ref in paths.items()
            }

    return read


def test_trace_follows_the_contribution_across_readers_without_merging_a_volume(trace_readings):
    chapter = {"id": "39", "url": "https://example.org/chapter/39", "citation": "Li (2024)"}
    evidence = [
        ReportEvidence(
            reference="one",
            tool="literature.read",
            value={"source": {"work_id": "book", "chapter": chapter}},
        ),
        ReportEvidence(
            reference="two",
            tool="literature.read",
            value={
                "source": {
                    "work_id": "book",
                    "chapter": {
                        "id": "40",
                        "url": "https://example.org/chapter/40",
                        "citation": "Fox (2024)",
                    },
                }
            },
        ),
        ReportEvidence(
            reference="three",
            tool="variables.source",
            value={"source": {"url": chapter["url"], "citation": chapter["citation"]}},
        ),
    ]
    assert [refs for refs, _ in literature_sources(evidence)] == [["one", "three"], ["two"]]
    links = trace_readings(evidence)
    assert links["one"] == {"three": ["same_work"]}
    assert links["three"] == {"one": ["same_work"]}
    assert links["two"] == {}


def test_trace_keeps_copy_identity_separate_from_confirmed_attribution(trace_readings):
    volume = {"work_id": "volume", "doi": "10.1234/book", "file_sha256": "shared"}
    evidence = [
        ReportEvidence(
            reference=ref,
            tool="literature.read",
            value={"source": volume, "work": {"work_id": ref, "source_id": "scan"}},
        )
        for ref in ("first", "second")
    ]
    for ref in ("lead", "other"):
        evidence.append(
            ReportEvidence(
                reference=ref,
                tool="web.fetch",
                value={"source": {"title": "Contributions", "url": "https://example.org/index"}},
            )
        )
    links = trace_readings(evidence)
    assert links["first"] == {"second": ["same_file", "same_source"]}
    assert links["lead"] == {}


def test_trace_offers_only_host_readers_for_originals_editions_and_run_warnings():
    receipt = {
        "tool": "workspace.report.read",
        "input": {"reading": "trace"},
        "data": {
            "value": {
                "editions": [{"read": {"tool": "knowledge.read", "arguments": {"id": "ed"}}}],
                "unassigned_run_diagnostics": [
                    {
                        "read": {
                            "tool": "code.read",
                            "arguments": {"run_id": "run", "environment": True},
                        },
                    }
                ],
                "judgments": [
                    {
                        "finding": {
                            "original_reads": [
                                {
                                    "tool": "code.artifact",
                                    "arguments": {"run_id": "run", "name": "table.csv"},
                                }
                            ]
                        }
                    }
                ],
                "evidence": [{"source": {"read": {"tool": "research.files", "arguments": {}}}}],
            }
        },
    }
    expected = {"knowledge.read", "code.read", "code.artifact"}
    assert set(direct_readers(expected | {"research.files"}, receipt)) == expected


@pytest.mark.parametrize("slot", ["current_request", "edition_request_read", "read", "change_read"])
def test_each_audit_request_independently_offers_history(slot):
    request = history_read_link(3, "task")
    if slot == "current_request":
        value = {slot: {"read": request}}
    elif slot == "edition_request_read":
        value = {slot: request}
    else:
        value = {"commissions": [{slot: request}]}
    receipt = {
        "tool": "workspace.report.read",
        "input": {"reading": "audit"},
        "data": {"value": value},
    }
    assert direct_readers({"research.history"}, receipt) == ["research.history"]
