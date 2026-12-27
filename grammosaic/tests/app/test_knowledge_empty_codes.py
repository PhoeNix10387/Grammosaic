"""Read one declared outcome alphabet through comparison, contrast and export."""

import csv
import io
import json
from zipfile import ZipFile

from grammosaic.research.quantity_readings import cited_quantities, quantity_text
from tests.fixtures.knowledge import coding, ok, save
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op

ZERO = dict(column="category", code="", label="零标记")
ALIGNMENT = {"basis": "两版复用同一份语言清单中的编号。"}


def draft(*values, labels=()):
    records = [
        dict(language=str(index), category=value, why="source")
        for index, value in enumerate(values)
    ]
    return coding(dict(kind="manual", records=records), labels=list(labels))


def compare(study, a, b):
    result = ok(
        study.a.post(
            study.base + "/compare",
            json=dict(left=a["id"], right=b["id"], view="all", key_alignment=ALIGNMENT),
        )
    )
    return next(item for item in result["fields"] if item["left"]["field"] == "category")


def contrast(study, a, b, event="Y"):
    return study.a.post(
        study.base + "/contrast",
        json=dict(
            question="显性或零标记所占比例",
            key_alignment=ALIGNMENT,
            event=event,
            left=dict(id=a["id"], label="初读", outcome="category"),
            right=dict(id=b["id"], label="复读", outcome="category"),
            view="members",
        ),
    )


def test_zero_marker_is_observed_for_both_denominators_and_as_an_event(study):
    [edition] = save(study, draft("Y", "", labels=[ZERO]))
    field = compare(study, edition, edition)
    assert field["both_observed"] == 2 and field["both_undetermined"] == 0
    for event in ("Y", ""):
        result = ok(contrast(study, edition, edition, event))
        assert result["left"]["included"] == result["right"]["included"] == 2
        assert result["event"] == event
        assert {row["left"]["value"] for row in result["records"]} == {"Y", ""}
        assert all(stage["estimate"] == 0.5 for stage in result["stages"])
        assert result["stages"][0]["groups"][0]["observed_units"] == 2
    assert result["left"]["outcome_label"] == ZERO["label"]
    packet = dict(tool="knowledge.contrast", result_ref="k", data={"value": result})
    summary = quantity_text(cited_quantities("k", packet, "")[0])
    assert '零标记（category=""）' in summary and "1/2" in summary
    exported = study.a.post(study.base + "/export", json=dict(id=edition["id"]))
    exported.raise_for_status()
    with ZipFile(io.BytesIO(exported.content)) as package:
        assert "空串" in package.read("README.txt").decode()
        table = json.loads(package.read("edition.json"))["table"]
        assert table["labels"] == [ZERO]
        assert table["unknown"] == {"category": ["?"]}
        rows = csv.DictReader(io.StringIO(package.read("table.csv").decode()))
        assert [row["category"] for row in rows] == ["Y", ""]


def test_blank_code_is_scoped_to_one_field_of_one_edition(study):
    values = ("Y", "", "  ", "?")
    plain, labeled = save(
        study,
        draft(*values, labels=[dict(ZERO, column="why")]),
        draft(*values, labels=[ZERO]),
    )
    field = compare(study, plain, labeled)
    assert field["raw_equal"] == 4
    assert not field["left"]["empty_string_is_category"]
    assert field["right"]["empty_string_is_category"]
    assert field["both_observed"] == field["left_undetermined"] == 1
    assert field["both_undetermined"] == 2
    result = ok(contrast(study, plain, labeled))
    assert result["left"]["included"] == 1
    assert result["right"]["included"] == 2
    assert result["stages"][0]["estimate"] == 1
    assert result["stages"][-1]["estimate"] == 0.5
    for event in ("", "  ", "?"):
        assert contrast(study, plain, labeled, event).status_code in {400, 422}


def test_conflicting_empty_code_and_null_require_a_distinct_missing_code(study):
    conflict = draft("Y", "", labels=[ZERO])
    conflict["table"]["unknown"]["category"].append("")
    for entry in (conflict, draft("Y", None, labels=[ZERO])):
        response = study.a.post(study.base, json=op(entries=[entry]))
        assert response.status_code in {400, 422}
