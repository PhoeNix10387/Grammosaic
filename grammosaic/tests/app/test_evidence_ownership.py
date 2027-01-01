"""The fact reader and report visibility are usable without the assistant or report service."""

import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from grammosaic.research.objects import RecordTarget
from grammosaic.research.report_evidence import (
    cited_passages,
    published_link_labels,
    report_link_labels,
    report_origin,
    visible_report,
)
from grammosaic.storage.workspace import ReportRow, TaskRow


def test_saved_passage_and_its_citation_are_readable_offline_without_an_assistant():
    # A fresh interpreter prevents the test client's imports from masking reverse dependencies.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys

for name in ("grammosaic.assistant", "grammosaic.app", "grammosaic.research.objects",
             "research_literature.search.knowledge_base"):
    sys.modules[name] = None

from grammosaic.research.evidence_readings import citation_location, public_document_reading
from grammosaic.research.source_locations import web_source

page = {
    "tool": "web.fetch", "status": "ok", "result_ref": "result:page",
    "data": {"value": {
        "title": "Word order", "url": "https://example.org/paper#methods",
        "passages": ["First paragraph", "Second paragraph"],
    }},
}
reader = {
    "tool": "evidence.result", "status": "ok", "result_ref": "result:read",
    "object_ref": "result:page#/data/value/passages",
}
source, ref = citation_location(reader, {"result:page": page}.get, "result:read#/data/value/1")
assert source is page and ref == "result:page#/data/value/passages/1"
passage = public_document_reading(page, ref.partition("#")[2])
assert passage["content"]["passages"] == ["Second paragraph"]
assert passage["source"]["source_id"] == web_source("https://example.org/paper", None)["source_id"]
""",
        ],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
    )


def test_report_visibility_and_delivery_origin_are_distinct_without_rendering(monkeypatch):
    monkeypatch.setitem(sys.modules, "grammosaic.app.reports", None)
    engine = create_engine("sqlite://")
    TaskRow.__table__.create(engine)
    ReportRow.__table__.create(engine)
    with Session(engine) as session:
        session.add(
            TaskRow(
                id="task",
                generation=2,
                research_id="study",
                kind="ask",
                status="succeeded",
                version=1,
                payload={},
            )
        )
        for key, publication, generation in [
            ("draft", "draft", 2),
            ("older", "published", 1),
            ("latest", "published", 2),
        ]:
            session.add(
                ReportRow(
                    id=key,
                    research_id="study",
                    payload={
                        "publication": publication,
                        "source_task_id": "task",
                        "source_task_generation": generation,
                        "materials": {
                            "narrative": {
                                "title": "Comparison",
                                "blocks": [
                                    {
                                        "kind": "paragraph",
                                        "id": "p_0000000000000001",
                                        "claims": [
                                            {
                                                "id": "p_0000000000000002",
                                                "basis": "inference",
                                                "text": "The comparison remains open.",
                                                "comparison_refs": [
                                                    {"record_id": "answer", "comparison_index": 0}
                                                ],
                                            }
                                        ],
                                    }
                                ],
                            }
                        },
                    },
                )
            )
        session.flush()
        assert {row[0] for row in cited_passages(session, "study")} == {"older", "latest"}
        current = select(ReportRow.id).join(TaskRow, report_origin()).where(visible_report())
        assert session.scalars(current).all() == ["latest"]
        session.get(TaskRow, "task").payload = {"withdrawn": True}
        assert not session.scalars(current).all()
        assert {row[0] for row in cited_passages(session, "study")} == {"older", "latest"}


def test_original_labels_use_the_cited_edition_and_the_exact_comparison():
    from grammosaic.app.report_narrative import report_evidence

    engine = create_engine("sqlite://")
    ReportRow.__table__.create(engine)
    measures = [
        RecordTarget(kind="measurement", id="same-receipt", pointer=f"/items/{i}") for i in (0, 1)
    ]
    chart = RecordTarget(kind="code", id="run", artifact_name="chart-f39e.view.json")
    cited = chart.model_copy(update={"id": "other"})
    view = {"run_id": cited.id, "name": cited.artifact_name, "view_title": "原来两组的占比"}
    receipt = {"tool": "code.artifact", "data": {"value": {**view, "content": "large view"}}}
    reference = report_evidence("result:figure", receipt, receipt)
    assert reference.value == view
    comparison = RecordTarget(kind="record", id="insight", pointer="/key_comparisons/1")
    sample = RecordTarget(
        kind="common_sample",
        id="sample:original/exact_glottocode",
        sample_reading={
            "weighting": "equal_language",
            "estimate": {
                "outcome_id": "GB043",
                "category": "present",
                "part": "reference_event",
                "contrast": {"column": "EA076", "reference": "7", "comparison": "1"},
                "parent_index": 0,
                "retain_parent_weights": True,
            },
        },
    )
    materials = {
        "evidence": [
            {
                "tool": "variables.read",
                "value": {"source": {"title": name}},
                "workbench_objects": [target.model_dump(mode="json")],
            }
            for target, name in zip(measures, ("动产继承规则", "名词双数"), strict=True)
        ],
        "records": [
            {
                "id": "insight",
                "title": "双数比较",
                "key_comparisons": [
                    {"scope": "每对等权"},
                    {"scope": "每种语言等权"},
                ],
            }
        ],
        "code_artifacts": [
            {
                "run_id": "run",
                "name": chart.artifact_name,
                "execution": {"title": "分配语言权重"},
                "view_manifest": {"title": "两组的双数比例"},
            }
        ],
    }
    materials["evidence"].append(reference.model_dump(mode="json"))
    with Session(engine) as session:
        session.add(
            ReportRow(
                id="r",
                research_id="study",
                payload={
                    "publication": "published",
                    "materials": materials,
                },
            )
        )
        session.flush()
        assert published_link_labels(session, "another-study", "r") is None
        for label in (report_link_labels(materials), published_link_labels(session, "study", "r")):
            assert "动产继承规则" in label(measures[0])
            assert "名词双数" in label(measures[1])
            assert "两组的双数比例" in label(chart)
            assert label(cited) == "查看图表《原来两组的占比》"
            assert "分配语言权重" in label(RecordTarget(kind="code", id="run"))
            assert "每种语言等权" in label(comparison)
            assert all(
                term in label(sample)
                for term in (
                    "仅精确匹配",
                    "参照组分子",
                    "原表第 1 条",
                    "沿用原权重",
                )
            )
