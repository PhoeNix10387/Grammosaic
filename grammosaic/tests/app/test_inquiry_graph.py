"""The graph is a scoped reader, not another authority over saved scientific facts."""

from types import SimpleNamespace

from grammosaic.research.inquiry_graph import graph_findings
from grammosaic.research.memory_contracts import MemoryEntry


def finding(**options):
    return MemoryEntry(
        id="claim",
        record_type="finding",
        kind="evidence",
        text="The tendency is not uniform.",
        **options,
    )


def test_graph_keeps_the_conclusion_distinct_from_its_subject_and_evidence():
    analyses = [
        {"id": "subject", "code_run_ids": ["data"]},
        {"id": "chart", "code_run_ids": ["other"]},
        {"id": "fit", "workspace_plan_ids": ["plan"]},
    ]
    entry = finding(
        title="研究发现",
        related_record_ids=["basis", "related"],
        targets=[{"kind": "analysis", "id": "subject"}],
        evidence_objects=[
            {"kind": "record", "id": "basis"},
            {"kind": "result", "id": "r"},
            {"kind": "code", "id": "other", "artifact_name": "same.view.json"},
            {
                "kind": "code",
                "id": "other",
                "artifact_name": "subset.view.json",
                "selection_ids": ["one"],
            },
        ],
    )
    method = SimpleNamespace(plan_id="plan", id="job", result_id="r")
    (node,) = graph_findings(analyses, [entry], grouped=False, methods=[method])
    assert node.analysis_ids == ["subject"]
    assert node.cited_analysis_ids == ["chart", "fit"]
    assert node.cited_files == [("other", "same.view.json")]
    assert node.cited_records == ["basis", "related"]
    assert not node.title and node.statement == entry.text
    assert not list(graph_findings(analyses, [entry], grouped=True))
    assert not list(graph_findings(analyses, [finding(status="superseded")], grouped=False))
    assert not list(graph_findings(analyses, [finding(status="needs_review")], grouped=False))


def test_graph_preserves_exact_weights_and_points_to_the_original_comparison():
    files = [{"id": "work", "code_run_ids": ["old"]}, {"id": "next", "code_run_ids": ["new"]}]

    def cell(column, value):
        return dict(
            run_id="old", artifact_name="rates.csv", row_index=0, column=column, value=value
        )

    rows = dict(run_id="old", artifact_name="data.csv")
    entry = finding(
        key_comparisons=[
            dict(
                kind="proportion",
                scope="all",
                outcome="contrast",
                caption="all",
                focal=dict(
                    label="A",
                    numerator=dict(**rows, where=[dict(column="code", value="1")]),
                    denominator=rows,
                    numerator_count=2,
                    denominator_count=4,
                    rate=0.5,
                ),
            ),
            dict(
                kind="proportion",
                scope="all",
                outcome="contrast",
                caption="equal families",
                weighting="equal families",
                focal=dict(
                    label="A",
                    numerator=[cell("mass", "0.20")],
                    denominator=[cell("total", "0.50")],
                    numerator_weight="0.20",
                    denominator_weight="0.50",
                    rate=0.4,
                ),
            ),
        ]
    )
    (node,) = graph_findings(files, [entry], grouped=False)
    assert node.cited_analysis_ids == ["work"]
    assert [(c.index, c.focal.numerator, c.focal.denominator) for c in node.comparisons] == [
        (0, "2", "4"),
        (1, "0.20", "0.50"),
    ]
    assert node.comparisons[1].weighting == "equal families"
    assert "row_index" not in node.model_dump_json()
    assert "where" not in node.model_dump_json()
    assert entry.key_comparisons[1].focal.numerator[0].row_index == 0
