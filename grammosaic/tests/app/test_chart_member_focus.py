"""The submitted chart and the records actually asked about stay together."""

import pytest
from pydantic import ValidationError

from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
from grammosaic.errors import ConflictError
from grammosaic.research.code_views import CodeVisualSelection
from grammosaic.research.objects import ChartMemberFocus, CodeReference


@pytest.fixture
def selection():
    def source(role, rows):
        return dict(
            reference=dict(run_id="run", artifact_name="languages.csv", row_indices=rows),
            selection=dict(columns=["key"], rows=[[str(i)] for i in rows], row_indices=rows),
            sample_members=True,
            member_role=role,
            member_unit="language",
        )

    return CodeVisualSelection(
        title="Composition",
        items=[
            dict(
                id="m",
                label="Small",
                unit="fraction",
                sources=[
                    source("numerator", [2, 9]),
                    source("denominator", [2, 6, 8, 9, 14]),
                ],
            )
        ],
    )


def focus(rows, role, **options):
    return ChartMemberFocus(
        run_id="run",
        artifact_name="languages.csv",
        row_indices=rows,
        role=role,
        **options,
    )


@pytest.mark.parametrize(
    ("role", "rows"),
    [
        ("numerator", [9, 2]),
        ("remainder", [6, 8, 14]),
        ("denominator", [2, 6, 8, 9, 14]),
        ("records", [8]),
    ],
)
def test_assistant_reads_only_requested_members(selection, role, rows):
    chosen = focus(rows, role)
    selection.verify_focus(chosen)
    reading = chart_selection_reading(
        selection.model_dump(mode="json"),
        member_focus=chosen.model_dump(mode="json"),
    )
    assert reading["focus"]["role"] == role
    assert reading["focus"]["read"]["arguments"]["row_indices"] == rows
    assert reading["member_input"]["row_indices"] == rows
    assert reading["focus"]["mark_order"] == ["m"]


def test_same_records_can_reference_two_denominators(selection):
    for comparison in ([2, 9], [6, 8, 9]):
        chosen = focus([9], "records", reference_rows=comparison)
        selection.verify_focus(chosen)
        reading = chart_selection_reading(
            selection.model_dump(mode="json"),
            member_focus=chosen.model_dump(mode="json"),
        )
        assert reading["focus"]["denominator"]["read"]["arguments"]["row_indices"] == comparison
        denom = reading["focus"]["denominator"]["member_input"]
        assert denom["row_indices"] == comparison
        assert denom["name"] != reading["member_input"]["name"]
        assert (denom["run_id"], denom["artifact_name"]) == ("run", "languages.csv")
        assert reading["member_input"]["row_indices"] == [9]


def test_focus_cannot_borrow_members_from_another_mark_or_table(selection):
    for invalid in (
        focus([2, 6], "numerator"),
        focus([9, 2], "numerator", reference_rows=[2, 9, 14]),
        focus([6, 8, 14], "remainder", reference_rows=[6, 8, 14]),
        focus([3], "records"),
        focus([6, 6], "records"),
        focus([2], "records", reference_rows=[6, 8]),
        focus([8], "records", reference_rows=[8, 42]),
        focus([9], "records").model_copy(update={"run_id": "unrelated"}),
    ):
        with pytest.raises(ConflictError):
            selection.verify_focus(invalid)
    with pytest.raises(ValidationError):
        CodeReference(run_id="run", artifact_name="view.json", member_focus=focus([2], "records"))
