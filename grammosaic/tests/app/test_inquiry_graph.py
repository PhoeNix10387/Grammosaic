"""The graph is a scoped reader, not another authority over saved scientific facts."""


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
        {"id": "fit", "code_run_ids": ["r"]},
    ]
    entry = finding(
        title="研究发现",
        related_record_ids=["basis", "related"],
        targets=[{"kind": "analysis", "id": "subject"}],
        evidence_objects=[
            {"kind": "record", "id": "basis"},
            {"kind": "code", "id": "r"},
            {"kind": "code", "id": "other", "artifact_name": "same.view.json"},
            {
                "kind": "code",
                "id": "other",
                "artifact_name": "subset.view.json",
                "selection_ids": ["one"],
            },
        ],
    )
    (node,) = graph_findings(analyses, [entry], grouped=False)
    assert node.analysis_ids == ["subject"]
    assert node.cited_analysis_ids == ["chart", "fit"]
    assert node.readings == entry.evidence_objects[1:]
    assert node.readings[-1].selection_ids == ["one"]
    assert node.cited_records == ["basis", "related"]
    assert not node.title and node.statement == entry.text
    assert not list(graph_findings(analyses, [entry], grouped=True))
    assert not list(graph_findings(analyses, [finding(status="superseded")], grouped=False))
    assert not list(graph_findings(analyses, [finding(status="needs_review")], grouped=False))


def test_graph_keeps_full_sample_and_passage_pointers_but_does_not_expand_a_cited_cell():
    axes = {"axes": ["a", "b"], "weighting": "equal_language"}
    entry = finding(
        basis="inference",
        evidence_objects=[
            {"kind": "passage", "id": "p", "pointer": "/text/3"},
            {"kind": "common_sample", "id": "s", "sample_reading": axes},
            {"kind": "common_sample", "id": "s", "sample_reading": {**axes, "cell": ["x", "y"]}},
            {"kind": "common_sample", "id": "s", "sample_reading": {"member_index": 0}},
            {"kind": "common_sample", "id": "s"},
        ],
    )
    (node,) = graph_findings([], [entry], grouped=False)
    assert node.basis == "inference"
    assert node.readings == entry.evidence_objects[:2]
    assert node.readings[0].pointer == "/text/3"
    assert node.readings[1].sample_reading.weighting == "equal_language"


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
