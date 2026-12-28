"""Frozen mark readings preserve observation identity and each comparison's denominator."""

import json

import pytest

from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.research.code_inputs import ChartMembersInput, resolve_files
from grammosaic.research.code_views import (
    SaveChart,
    ViewSource,
    read_member_records,
    read_visual_selection,
    save_chart,
)
from grammosaic.research.objects import ChartMemberFocus, CodeReference
from grammosaic.research.quantity_readings import _plotted_quantity, quantity_text
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.saved_chart import weighted_chart
from tests.fixtures.workspace import clients as clients


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,510\nB,29.5\n"], indirect=True)
def test_intersection_keeps_each_original_measure_and_excluded_rows(saved_csv, tmp_path):
    # Synthetic positions, not a second estimate from the database.
    ctx, _ = weighted_chart(saved_csv, b"".join(f"C,{i},same,a,z,1\n".encode() for i in range(541)))
    run = ctx[-1]
    left, right = list(range(510)), list(range(452, 545))
    overlap = sorted(set(left) & set(right), reverse=True)

    def binding(indices, role=None):
        return dict(
            artifact_name="members.csv",
            row_indices=indices,
            sample_members=True,
            member_role=role,
            member_unit="配对",
            language_key_column="id",
            society_key_column="group",
            member_group="未观测" if role == "excluded" else None,
        )

    def focus(rows, role="records", **extra):
        return ChartMemberFocus(
            run_id=run, artifact_name="members.csv", role=role, row_indices=rows, **extra
        )

    refs = []
    for i, base in enumerate((left, right)):
        parts = [dict(artifact_name="data.csv", row_indices=[i]), binding(base, "denominator")]
        if i:
            parts.append(binding(right[:80], "numerator"))
        parts.append(binding([545], "excluded"))
        cmd = SaveChart(
            operation_id=str(i),
            title=str(i),
            chart=dict(
                kind="bar",
                source=dict(artifact_name="data.csv"),
                x="key",
                y="answer",
                measure=dict(unit="percentage_points", focal="同侧", reference="独立预期")
                if i
                else dict(unit="count"),
            ),
            selections=[dict(id="m", label="mark", unit="pair", sources=parts)],
        )
        art = save_chart(*ctx, cmd)
        selected = read_visual_selection(*ctx, art.name, ["m"])
        ref = CodeReference(
            run_id=run,
            artifact_name=art.name,
            selection_ids=["m"],
            member_focus=focus(overlap, reference_rows=base),
        )
        refs.append(ref)
        rows = read_member_records(*ctx[:3], ref)
        assert [row.row_index for row in rows] == overlap
        assert len(rows) == 58 and len({r.sha256 for r in rows}) == 1
        assert rows[0].member_roles == (["denominator", "numerator"] if i else ["denominator"])
        assert all(r.society_key == "a" and r.language_key == r.values[1] for r in rows)
        raw = selected.model_dump(mode="json")
        reading = chart_selection_reading(raw, member_focus=ref.member_focus.model_dump())
        assert reading["focus"]["denominator"]["records"] == len(base)
        assert reading["items"][0]["member_tables"][0]["records"] == len(base)
        assert reading["items"][0]["sources"][0]["plotted_values"] == [
            ["B", "29.5"] if i else ["A", "510"]
        ]
        exclusion = ref.model_copy(update={"member_focus": focus([545], "excluded")})
        (omitted,) = read_member_records(*ctx[:3], exclusion)
        assert omitted.member_roles == ["excluded"] and omitted.row_index == 545
        all_rows = read_member_records(*ctx[:3], ref.model_copy(update={"member_focus": None}))
        assert [r.row_index for r in all_rows] == base
        if not i:
            assert all_rows[0].language_key == all_rows[1].language_key
            assert all_rows[0].society_key != all_rows[1].society_key
        for bad in (focus([545]), focus(overlap, reference_rows=base + [545])):
            with pytest.raises(ConflictError):
                selected.verify_focus(bad)
    assert refs[0].key() != refs[1].key()
    mount = ChartMembersInput(
        kind="chart_members",
        name="members.json",
        run_id=run,
        artifact_name=art.name,
        selection_ids=["m"],
    )
    folder = tmp_path / "files"
    (receipt,) = resolve_files(*ctx[:3], [mount], folder)
    payload = json.loads((folder / mount.name).read_text())
    assert receipt.rows == 93
    assert payload["marks"][0]["plot_rows"] == [1]
    assert payload["encoding"]["measure"]["reference"] == "独立预期"
    assert payload["tables"][0]["sha256"] == rows[0].sha256
    assert payload["tables"][0]["rows"][0]["memberships"][0]["society_key_column"] == "group"
    assert payload["excluded_tables"][0]["rows"][0]["row_index"] == 545
    cmd.selections[0].sources[-1].row_indices = [right[0]]
    with pytest.raises(
        InvalidInputError, match=r"both uses and excludes.*members\.csv.*member_group"
    ):
        save_chart(*ctx, cmd)


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,75\nB,-100\nC,1\n"], indirect=True)
def test_weighted_difference_and_source_only_mark(saved_csv):
    ctx, cmd = weighted_chart(saved_csv)
    art = save_chart(*ctx, cmd)
    selected = read_visual_selection(*ctx, art.name, ["a", "row:2"])
    visual = selected.model_dump(mode="json")
    target = CodeReference(run_id=ctx[-1], artifact_name=art.name, selection_ids=["a"]).target()
    quantity = _plotted_quantity("q", visual, visual["items"][0], target, {})
    assert quantity.values["focal_numerator_weight"] == "3.0"
    assert quantity.values["focal_denominator_weight"] == "4.0"
    assert quantity.values["reference_denominator_weight"] == "1.0"
    assert "75 个百分点" in quantity_text(quantity)
    assert "以对照为参照" in quantity_text(quantity)
    summary = chart_selection_reading(visual, run_id=ctx[-1], artifact_name=art.name)
    assert summary["marks_without_declared_members"] == ["row:2"]
    assert summary["items"][1]["member_evidence"]
    assert not read_member_records(
        *ctx[:3], CodeReference(run_id=ctx[-1], artifact_name=art.name, selection_ids=["row:2"])
    )


def test_object_keys_are_never_inferred_from_headers():
    src = ViewSource(artifact_name="pairs.csv", row_indices=[0, 1], sample_members=True)
    resolved = src.resolved("run", ["language_key", "society_key"])
    assert resolved.language_key_column is resolved.society_key_column is None


def test_trial_exclusions_keep_pair_keys_and_do_not_imply_a_denominator(tmp_path):
    from grammosaic.research.code_views import CodeView
    from grammosaic.research.sample_views import write_trials

    write_trials(
        [{"l": "wals:eng", "s": "ea:1"}, {"l": "wals:eng", "s": "ea:2"}],
        [dict(group="移除", label="第二项", rows=[1], estimate=0.5)],
        title="移除试算",
        quantity="占比",
        scope="全部配对",
        member_unit="配对",
        member_role="移除的配对",
        directory=tmp_path,
        excluded=True,
        language_key_column="l",
        society_key_column="s",
        measure={"unit": "fraction", "weighting": "每种语言等权"},
    )
    view = CodeView.model_validate_json((tmp_path / "checks.view.json").read_bytes())
    assert view.chart.measure.weighting == "每种语言等权"
    (excluded,) = [src for src in view.selections[0].sources if src.sample_members]
    assert (excluded.member_role, excluded.row_indices) == ("excluded", [1])
    assert (excluded.language_key_column, excluded.society_key_column) == ("l", "s")


@pytest.mark.parametrize("saved_csv", [b"key,answer\n1,0.4\n2,0.6\n"], indirect=True)
def test_prediction_curve_and_source_table_do_not_supply_observations(saved_csv):
    ctx, _ = weighted_chart(saved_csv)
    cmd = SaveChart(
        operation_id="curve",
        title="curve",
        chart=dict(kind="line", source=dict(artifact_name="data.csv"), x="key", y="answer"),
        selections=[
            dict(
                id="curve",
                label="curve",
                unit="prediction",
                sources=[
                    dict(artifact_name="data.csv", row_indices=[0, 1]),
                    dict(artifact_name="members.csv", row_indices=[0, 1], member_unit="language"),
                ],
            )
        ],
    )
    art = save_chart(*ctx, cmd)
    chosen = read_visual_selection(*ctx, art.name, ["curve"])
    brief = chart_selection_reading(chosen.model_dump(), run_id=ctx[-1], artifact_name=art.name)
    assert "member_input" not in brief
    assert brief["items"][0]["member_evidence"]
    assert chosen.items[0].sources[-1].selection.row_indices == [0, 1]
    with pytest.raises(ConflictError):
        chosen.verify_focus(
            ChartMemberFocus(
                run_id=ctx[-1],
                artifact_name="members.csv",
                row_indices=[0],
                role="records",
            )
        )
