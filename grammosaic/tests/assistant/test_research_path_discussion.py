"""Discussion attachments preserve the saved meaning of selected research connections."""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools
from grammosaic.research.discussion_contracts import ResearchPathReference
from grammosaic.research.path import PathEdge, PathNode, PathSelection
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import op


def selection():
    nodes = [
        PathNode(
            id="work",
            kind="work",
            role="analysis",
            title="比较类别",
            summary="原分析",
            status="ready",
        ),
        PathNode(
            id="finding",
            kind="finding",
            role="finding",
            title="稀疏类别",
            summary="需核对支持",
            status="saved",
        ),
    ]
    edge = PathEdge(
        id="reason",
        source="work",
        target="finding",
        kind="basis",
        label="支持判断",
        reason="原表中的样本支持",
    )
    return PathSelection(research_id="study", nodes=nodes, edges=[edge])


@pytest.mark.parametrize("field,identity", [("node_id", "work"), ("edge_id", "reason")])
def test_freeze_captures_semantics_and_never_tracks_later_changes(monkeypatch, field, identity):
    original = selection()
    original.node = original.nodes[0] if field == "node_id" else None
    original.edge = original.edges[0] if field == "edge_id" else None
    calls = []

    def read(service, owner, research_id, **kwargs):
        calls.append((service, owner, research_id, kwargs))
        return original

    monkeypatch.setattr("grammosaic.research.path.read_selection", read)
    reference = ResearchPathReference(**{field: identity})
    saved = freeze_reference("service", "owner", "study", reference)
    assert calls == [
        ("service", "owner", "study", {"node_id": reference.node_id, "edge_id": reference.edge_id})
    ]
    assert saved["value"]["node" if field == "node_id" else "edge"]["id"] == identity
    original.nodes[0].title = "后来的标题"
    original.edges[0].reason = "后来的理由"
    assert saved["value"]["nodes"][0]["title"] == "比较类别"
    assert saved["value"]["edges"][0]["reason"] == "原表中的样本支持"
    assert set(saved) == {"kind", "request", "value"}


def test_path_reference_rejects_ambiguous_selection():
    with pytest.raises(ValidationError):
        ResearchPathReference(node_id="work", edge_id="reason")


def test_path_tool_uses_shared_reader_without_scientific_execution(monkeypatch):
    original = selection()
    calls = []

    def read(service, owner, research_id, **kwargs):
        calls.append((service, owner, research_id, kwargs))
        return original

    monkeypatch.setattr("grammosaic.research.path.read_selection", read)
    tool = SimpleNamespace(service="service")
    ctx = SimpleNamespace(owner="owner", research_id="study")
    actual = WorkspaceTools.workspace_path_read(tool, ctx, ResearchPathReference(edge_id="reason"))
    assert actual == {"value": original.model_dump(mode="json")}
    assert calls == [("service", "owner", "study", {"node_id": None, "edge_id": "reason"})]


def test_owned_path_selection_matches_http_and_rejects_foreign_or_missing_identity(clients):
    from grammosaic.assistant.tasks.actions import read_discussion
    from grammosaic.assistant.tasks.context import turn_context
    from grammosaic.assistant.tasks.store import StartTask, TaskStore
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.types import Invocation
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.errors import NotFoundError
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.report_content import ReportClaim, ReportDraft, ReportParagraph
    from grammosaic.research.report_judgments import bind_citations
    from grammosaic.storage.workspace import MemoryRow, ReportRow, ResearchRecord

    a, b, config = clients
    research = a.post("/api/researches", json=op(title="Study")).json()
    root = f"/api/researches/{research['id']}"
    service = a.app.state.research
    finding = MemoryEntry(
        id="saved-finding",
        kind="researcher_note",
        record_type="finding",
        text="原判断",
        content="原判断",
        action="note",
        basis="researcher_decision",
    )
    claim = ReportClaim(
        text=finding.text, basis=finding.basis, judgment_uses=[{"record_id": finding.id}]
    )
    draft = ReportDraft(title="原报告", blocks=[ReportParagraph(claims=[claim])])
    citations = bind_citations(draft, SimpleNamespace(records=[finding], evidence=[]))
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
        session.add(
            MemoryRow(
                id=finding.id,
                research_id=research["id"],
                revision=1,
                payload=finding.model_dump(mode="json"),
            )
        )
        session.add(
            ReportRow(
                id="saved-report",
                research_id=research["id"],
                payload={
                    "title": draft.title,
                    "publication": "published",
                    "created_at": "2026-10-24",
                    "materials": {
                        "records": [finding.model_dump(mode="json")],
                        "narrative": draft.model_dump(mode="json"),
                        "judgment_citations": [c.model_dump(mode="json") for c in citations],
                    },
                },
            )
        )
        session.commit()
    response = a.get(root + "/path")
    assert response.status_code == 200, response.text
    graph = response.json()
    [edge] = graph["edges"]
    assert edge["source"] == "finding:saved-finding"
    assert edge["target"] == "report:saved-report"
    assert edge["kind"] == "basis" and edge["reason"] == claim.id
    request = ResearchPathReference(edge_id=edge["id"])
    frozen = freeze_reference(service, owner, research["id"], request)
    result = WorkspaceTools.workspace_path_read(
        SimpleNamespace(service=service),
        SimpleNamespace(owner=owner, research_id=research["id"]),
        request,
    )
    assert result["value"] == frozen["value"]
    assert frozen["value"]["edge"] == edge
    assert frozen["value"]["nodes"] == graph["nodes"]
    node_reference = ResearchPathReference(node_id=edge["source"])
    node_snapshot = freeze_reference(service, owner, research["id"], node_reference)
    assert node_snapshot["value"]["node"]["id"] == edge["source"]
    assert node_snapshot["value"]["edges"] == [edge]
    assert [node["id"] for node in node_snapshot["value"]["nodes"]] == [edge["target"]]
    store = TaskStore(service, config)
    task = store.command(
        owner,
        research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research["version"],
                question="解释这条关系",
                references=[request],
            )
        ),
    )
    row = store.get(owner, research["id"], task["id"])
    ctx = Invocation(
        owner, research["id"], row["input"], references=row["references"], task_id=task["id"]
    )
    reads = read_discussion(None, ctx)
    assert compact(reads[0])["data"]["value"] == frozen
    frame = turn_context(ctx, row, "解释这条关系", None, {}, reads)
    assert frame["references"][0]["kind"] == "research_path"
    assert frame["references"][0]["request"] == request.model_dump(mode="json")
    assert frame["references"][0]["read"] == {
        "tool": "evidence.result",
        "arguments": {"result_ref": reads[0]["result_ref"] + "#/data/value"},
    }
    assert frame["requested_reads"][0]["data"]["value"] == frozen
    registered = ResearchTools(service, config)
    try:
        receipt = registered.call(ctx, "workspace.path.read", {"edge_id": edge["id"]})
        assert receipt.status == "ok", receipt.error
        assert receipt.data["value"] == frozen["value"]
        overview = registered.call(ctx, "workspace.path.read", {})
        assert overview.status == "ok", overview.error
        assert overview.data["value"]["nodes"] == graph["nodes"]
        assert overview.data["value"]["edges"] == graph["edges"]
    finally:
        registered.close()
    with service.database.session() as session:
        session.add(
            MemoryRow(
                id="corrected-finding",
                research_id=research["id"],
                revision=2,
                payload=MemoryEntry(
                    id="corrected-finding",
                    kind="researcher_note",
                    record_type="finding",
                    text="后来更正的判断",
                    content="后来更正的判断",
                    action="correct",
                    supersedes="saved-finding",
                    basis="researcher_decision",
                ).model_dump(mode="json"),
            )
        )
        session.commit()
    current = a.get(root + "/path").json()
    current_nodes = {node["id"]: node for node in current["nodes"]}
    assert current_nodes["finding:saved-finding"]["status"] == "superseded"
    assert current_nodes["finding:corrected-finding"]["status"] == "active"
    assert current_nodes["finding:corrected-finding"]["summary"] == "后来更正的判断"
    assert (
        next(node for node in frozen["value"]["nodes"] if node["id"] == "finding:saved-finding")[
            "status"
        ]
        == "active"
    )
    assert store.get(owner, research["id"], task["id"])["references"] == [frozen]
    with pytest.raises(NotFoundError):
        freeze_reference(service, owner, research["id"], ResearchPathReference(node_id="missing"))
    assert b.get(root + "/path").status_code == 404
    with pytest.raises(NotFoundError):
        freeze_reference(service, "user_b", research["id"], request)
