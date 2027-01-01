"""A report selects products and cites individual readings in authored order."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from grammosaic.research import delivery, path
from grammosaic.research.report_content import ReportDraft, ReportEvidence, located_parts
from grammosaic.research.report_evidence import cited_passages
from grammosaic.storage.workspace import (
    CodeRunRow,
    CommonSampleRow,
    MemoryRow,
    ReportRow,
    ResearchRecord,
    VisualizationRow,
)
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create

SAMPLE = "sample:" + "a" * 64


def _part(index, **values):
    return {"id": f"p_{index:016x}", **values}


def _article():
    return ReportDraft(title="Article", blocks=[
        _part(1, kind="heading", title="Context"),
        _part(2, kind="paragraph", claims=[
            _part(3, text="BODY", basis="inference",
                  judgment_uses=[{"record_id": "one", "question_id": "x"}]),
            _part(4, text="BODY", basis="inference", judgment_uses=[
                {"record_id": "one", "question_id": "y", "use": "historical"}
            ]),
        ]),
        _part(5, kind="example", text="BODY", source_refs=["passage"], basis="source",
              language="English", locator="p. 42", translation="正文"),
        _part(6, kind="table", text="Counts", columns=["Term"], basis="program_fact",
              rows=[["BODY" * 5000]], evidence_refs=["input", "population"]),
        _part(7, kind="artifact", run_id="a", name="figure.png", caption="Early"),
        _part(8, kind="visualization", visualization_id="v", object_keys=["a"], reading="map",
              caption="Subset", result_refs=["estimate"]),
        _part(9, kind="artifact", run_id="a", name="figure.png", caption="Late"),
        _part(10, kind="quotation", text="BODY", evidence_refs=["passage"], locator="p. 42",
              basis="source"),
        _part(11, kind="visualization", visualization_id="v", object_keys=["b"], reading="map"),
    ]).model_dump(mode="json")


@pytest.fixture
def article(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    service = client.app.state.research
    owner = client.get("/api/auth/me").json()["id"]
    doc = _article()
    with service.database.session() as session:
        study = session.get(ResearchRecord, rid)
        study.payload = {**study.payload, "delegations": [{
            "id": "commission", "status": "completed", "created_at": "2026-01-01",
        }]}
        records = []
        for version, identity in enumerate(("one", "background"), 1):
            saved = dict(id=identity, kind="evidence", record_type="finding", text=identity,
                         basis="program_fact")
            records.append(saved)
            session.add(MemoryRow(id=identity, research_id=rid, revision=version, payload=saved))
        for identity, name in (("a", "figure.png"), ("b", "out.science.json"), ("c", "other.csv")):
            session.add(CodeRunRow(id=identity, research_id=rid, operation_id=identity, payload={
                "title": identity, "status": "succeeded", "artifacts": [{"name": name}],
            }))
        session.add(VisualizationRow(id="v", research_id=rid, operation_id="v", payload={
            "title": "Map", "view": "map",
        }))
        session.add(CommonSampleRow(research_id=rid, ref=SAMPLE, members=b"not needed", basis={
            "unit": "language_society_pair", "counts": {"exact_glottocode": {"count": 5}},
        }))
        session.add(ReportRow(id="paper", research_id=rid, payload={
            "publication": "published", "final_for_delegation_id": "commission",
            "title": "Article", "created_at": "2026-01-02", "html": "BODY" * 5000,
            "materials": {
                "records": records,
                "judgment_citations": [
                    {"record_id": "one", "question_id": q, "use": use, "claim_path": _part(i)["id"]}
                    for i, q, use in [(3, "x", "current"), (4, "y", "historical")]
                ],
                "narrative": doc,
                "code_artifacts": [{"run_id": "c", "name": "other.csv", "content_base64": "BODY"}],
                "evidence": [
                    {"reference": "input", "workbench_objects": [
                        {"kind": "input", "id": "a", "artifact_name": "source.csv"}
                    ]},
                    {"reference": "population", "workbench_objects": [
                        {"kind": "common_sample", "id": SAMPLE + "/exact_glottocode",
                         "sample_reading": {"weighting": "equal_language"}}
                    ]},
                    {"reference": "estimate", "workbench_objects": [
                        {"kind": "code", "id": "b", "artifact_name": "out.science.json",
                         "pointer": "/items/0"}
                    ]},
                    {"reference": "passage", "workbench_objects": [
                        {"kind": "passage", "id": "page-42"}
                    ]},
                    {"reference": "unused", "workbench_objects": [
                        {"kind": "code", "id": "c", "artifact_name": "other.csv"}
                    ]},
                ],
                "science": {"results": [
                    {"run_id": "b", "manifest": "out.science.json", "uses": [_part(8)["id"]],
                     "item": {"label": "Estimate", "position": 0, "key": "fraction"}}
                ]},
            },
        }))
        session.commit()
    return SimpleNamespace(ctx=(service, owner, rid), service=service, rid=rid, doc=doc)


def test_article_graph_and_cited_inputs_keep_the_actual_passages(article):
    from grammosaic.research.report_products import report_blocks

    with article.service.database.session() as session:
        blocks = session.scalar(select(report_blocks()).where(ReportRow.id == "paper"))
        assert "BODY" not in str(blocks)
        assert [key for key, _ in located_parts({"blocks": blocks})] == [
            _part(i)["id"] for i in range(3, 12)
        ]
        sources = {key: values for *_, key, values in cited_passages(session, article.rid)}
        assert sources[_part(3)["id"]] == sources[_part(4)["id"]]
        assert sources[_part(3)["id"]][0].kind == "record"
        assert sources[_part(5)["id"]] == sources[_part(10)["id"]]
        assert sources[_part(6)["id"]][0].artifact_name == "source.csv"
        assert sources[_part(8)["id"]][0].pointer == "/items/0"
    graph = path.read(*article.ctx)
    incoming = [e for e in graph.edges if e.target == "report:paper"]
    assert {e.source for e in incoming} == {
        "finding:one", "code:a", "code:b", "visualization:v",
        SAMPLE + "/exact_glottocode:equal_language",
    }
    assert {e.kind for e in incoming if e.source == "finding:one"} == {"basis", "discusses"}
    assert all("采用" not in edge.label for edge in incoming)
    reasons = "\n".join(edge.reason for edge in incoming)
    for i in (3, 4, 6, 7, 8, 9, 11):
        assert _part(i)["id"] in reasons
    assert "source.csv" in reasons


def test_delivery_keeps_selected_views_but_never_infers_all_attachments(article):
    result = delivery.read(*article.ctx)
    assert [item.label for item in result.artifacts if item.target.kind == "code"] == [
        "Early", "Estimate"
    ]
    assert [item.target.visualization_reading.object_keys for item in result.artifacts
            if item.target.kind == "visualization"] == [["a"], ["b"]]
    assert next(i.target for i in result.artifacts if i.label == "Estimate").pointer == "/items/0"


def test_requested_products_follow_the_article_instead_of_the_last_view_read():
    figures = [
        delivery.DeliveryArtifact(
            label="Original", artifact_category="figure",
            target=path.PathTarget(kind="code", id="a", artifact_name=name),
        )
        for name in ("other.png", "figure.png")
    ]
    figures.append(delivery.DeliveryArtifact(
        label="Another selection",
        target=path.PathTarget(kind="visualization", id="v", visualization_reading={
            "visualization_id": "v", "reading": "map", "object_keys": ["c"],
        }),
    ))
    directory = delivery.ResearchDeliveries({"old": figures}, {})
    selected = directory.requested_products(["figure"], ["new"], {}, narrative=_article())
    assert [item.target.artifact_name for item in selected] == ["figure.png", None, None]
    assert [i.target.visualization_reading.object_keys for i in selected[1:]] == [["a"], ["b"]]
    assert [i.label for i in selected[1:]] == ["Subset", "地图｜已选 1 个对象｜文中视图"]


def test_direct_mount_reference_does_not_select_a_same_named_output(article, monkeypatch):
    from grammosaic.app.report_science import collect
    from grammosaic.research import code_environment

    with article.service.database.session() as session:
        run = session.get(CodeRunRow, "a")
        run.payload = {
            **run.payload, "language": "python",
            "artifacts": [{"name": "source.csv", "sha256": "output-digest"}],
            "resolved_files": [{"name": "source.csv", "sha256": "input-digest",
                                "provenance": {"data": "BODY" * 5000}}],
        }
        session.commit()
    monkeypatch.setattr(code_environment, "describe", lambda *args: {
        "invocation": {"entry": "program.py", "entry_sha256": "program", "helpers": {},
                       "values": {}},
        "runtime": {"version": "1"},
        "environment": {"runtime_sha256": "env", "invocation_sha256": "command"},
    })
    materials = SimpleNamespace(records=[], code_artifacts=[], evidence=[ReportEvidence(
        tool="code.read", reference="input",
        workbench_objects=[{"kind": "input", "id": "a", "artifact_name": "source.csv"}],
    )])
    draft = ReportDraft(title="Mount", blocks=[article.doc["blocks"][3]])
    science = collect(*article.ctx, draft, materials)
    [execution] = science.calculations
    assert execution.inputs == [{"name": "source.csv", "sha256": "input-digest"}]
    assert execution.artifacts == {}
    assert science.results == []
