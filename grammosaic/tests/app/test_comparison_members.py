"""Compare the same question using verified original units, independent of chart names."""

from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.comparison_members import contribution_change
from grammosaic.research.key_comparisons import KeyComparison, resolve_key_comparisons
from grammosaic.research.objects import CodeTableSelection, RecordTarget
from grammosaic.research.reading_updates import ComparisonEdition, ReadingUpdate, compare

COLUMNS = ["language", "society", "event", "weight", "region"]


def edition(
    run,
    rows,
    *,
    kind="proportion",
    keys=("language",),
    weighted=True,
    outcome="有分类词",
    target="样本一中按语言计算，WALS 55A 的义务性分类词",
    weight_label="每种语言内部等分",
    unit="WALS 语言",
):
    """Compute the published group totals independently of the reading code."""
    if kind == "proportion":
        populations = [rows]
    else:
        populations = [
            [r for r in rows if r[-1] == "a"],
            rows if kind == "baseline_shift" else [r for r in rows if r[-1] == "b"],
        ]
    summary = []
    groups = {}
    for i, members in enumerate(populations):
        weights = [Decimal(r[3] if weighted else 1) for r in members]
        summary.append(
            [
                str(sum(w for r, w in zip(members, weights, strict=True) if r[2] == "yes")),
                str(sum(weights)),
            ]
        )
        cell = dict(run_id=run, artifact_name="totals.csv", row_index=i)
        label = ("focal", "reference")[i]
        groups[label] = dict(
            label=label,
            numerator=[dict(cell, column="positive")],
            denominator=[dict(cell, column="n")],
        )
    source = dict(
        run_id=run,
        artifact_name=f"support-{run}.csv",
        target=target,
        unit=unit,
        keys=list(keys),
        event=dict(column="event", value="yes"),
        weight_column="weight" if weighted else None,
        assignment_column="society" if len(keys) == 1 else None,
        focal=dict(column="region", value="a") if kind != "proportion" else None,
        reference=dict(column="region", value="b") if kind == "group_contrast" else None,
    )
    spec = KeyComparison(
        kind=kind,
        outcome=outcome,
        scope="两组研究对象",
        member_source=source,
        weighting=weight_label if weighted else None,
        **groups,
    )

    def load(identity, name, indices):
        assert identity == run
        fields, values = (["positive", "n"], summary) if name == "totals.csv" else (COLUMNS, rows)
        if name != "totals.csv":
            assert indices is None
        return CodeTableSelection(columns=fields, rows=values, row_indices=list(range(len(values))))

    return resolve_key_comparisons([spec], load)[0]


def detail(left, right, tables, *, old_targets=(), new_targets=()):
    def record(side, targets):
        return SimpleNamespace(key_comparisons=side, targets=targets, evidence_objects=[])

    def summary(label):
        return ComparisonEdition(
            record_id=label, title=label, statement=label, chart=None, scope=None, report_id=None
        )

    def read(source):
        return dict(zip(COLUMNS, range(len(COLUMNS)), strict=True)), dict(
            enumerate(tables[source.run_id])
        )

    result = ReadingUpdate(
        id="revision", question_id="q", question="问题", reason="核查",
        before=summary("a"), after=summary("b"),
    )
    compare(result, record(left, old_targets), record(right, new_targets), None, read)
    return result


def reconcile(result, expected):
    assert result.delta == pytest.approx(expected, abs=1e-13)
    parts = result.parts
    common = parts.removed + parts.added
    assert common + parts.observations_first + parts.weights_second == pytest.approx(expected)
    assert common + parts.weights_first + parts.observations_second == pytest.approx(expected)
    assert parts.interaction == pytest.approx(parts.observations_second - parts.observations_first)


def test_same_size_changed_values_assignment_and_weights_reproduce_both_orders():
    old = [["x", "p", "yes", "1", "a"], ["y", "r", "no", "1", "a"], ["z", "s", "no", "1", "a"]]
    new = [["y", "r", "no", "3", "a"], ["x", "q", "no", "1", "a"], ["w", "s", "yes", "2", "a"]]
    a = edition("a", old, weighted=False)
    b = edition("b", new, outcome="修改了标题")
    update = detail([a], [b], {"a": old, "b": new})
    (match,) = update.matched
    result = match.contributions
    assert result.shared == 2 and result.parts is not None
    changes = {m.keys[0]: m.changes for m in result.changes}
    assert changes == {
        "x": ["value", "assignment"],
        "y": ["weight"],
        "z": ["left"],
        "w": ["joined"],
    }
    assert result.parts.interaction != 0
    reconcile(result, 2 / 6 - 1 / 3)
    assert result.parts.observations_first == pytest.approx(-0.5)
    assert result.parts.weights_first == pytest.approx(-0.25)


@pytest.mark.parametrize("kind", ["group_contrast", "baseline_shift"])
def test_two_groups_and_overall_baseline_have_different_denominators(kind):
    old = [["x", "p", "yes", "1", "a"], ["y", "r", "no", "1", "b"], ["z", "s", "no", "1", "a"]]
    new = [["z", "s", "no", "2", "b"], ["x", "p", "yes", "1", "a"], ["y", "r", "yes", "3", "b"]]
    a = edition("a", old, kind=kind)
    b = edition("b", new, kind=kind)
    result = detail([a], [b], {"a": old, "b": new}).matched[0].contributions
    expected = (1 - 3 / 5) - 0.5 if kind == "group_contrast" else (1 - 4 / 6) - (0.5 - 1 / 3)
    reconcile(result, expected)
    assert next(m for m in result.changes if m.keys == ["z"]).changes == ["group", "weight"]


def test_same_language_in_two_pairs_never_collapses_and_published_weights_are_checked():
    rows = [["x", "p", "yes", ".5", "a"], ["x", "q", "no", ".5", "a"], ["y", "r", "yes", "1", "b"]]
    with pytest.raises(InvalidInputError, match="distinct"):
        edition("a", rows)
    kw = {"keys": ("language", "society"), "unit": "WALS 语言与 D-PLACE 社会配对"}
    a = edition("a", rows, **kw)
    revised = [rows[2], rows[1], ["x", "s", "yes", ".5", "a"]]
    b = edition("b", revised, **kw)
    result = detail([a], [b], {"a": rows, "b": revised}).matched[0].contributions
    assert [m.keys for m in result.changes] == [["x", "p"], ["x", "s"]]
    reconcile(result, 0)
    missing = detail([a], [b], {"a": rows, "b": revised[1:]}).matched[0]
    assert missing.contributions is None and missing.limitation
    assert missing.after.focal.denominator == "2.0"


def test_same_title_different_definition_measurement_or_duplicate_does_not_authorize_delta():
    rows = [["x", "r", "yes", "1", "a"]]
    a, b = edition("a", rows), edition("b", rows)
    changed = edition("b", rows, target="WALS 55A 使用任一类分类词")
    t = RecordTarget(kind="measurement", id="55A", version="v1")
    for result in [
        detail([a], [changed], {}),
        detail([a, a], [b], {}),
        detail([a], [b], {}, old_targets=[t], new_targets=[t.model_copy(update={"version": "v2"})]),
    ]:
        assert not result.matched and result.separate_reason
        assert result.before.separate and result.after.separate
    with pytest.raises(InvalidInputError, match="estimand"):
        contribution_change(a, changed, lambda _: None)


def test_no_shared_support_reports_members_without_a_fictitious_decomposition():
    old = [["x", "s", "yes", "1", "a"]]
    new = [["y", "r", "no", "1", "a"]]
    result = (
        detail([edition("a", old)], [edition("b", new)], {"a": old, "b": new})
        .matched[0]
        .contributions
    )
    assert result.parts is None and result.shared == 0 and result.delta == -1
    assert len(result.changes) == 2 and result.limitation


def test_only_weights_change_and_new_values_can_be_checked_with_identical_members():
    old = [["x", "p", "yes", "1", "a"], ["y", "r", "no", "1", "a"]]
    new = deepcopy(old)
    new[0][3] = "3"
    result = (
        detail([edition("a", old)], [edition("b", new)], {"a": old, "b": new})
        .matched[0]
        .contributions
    )
    reconcile(result, 0.25)
    assert result.parts.weights_first == result.parts.weights_second == 0.25
    assert result.parts.observations_first == result.parts.observations_second == 0
    assert len(result.changes) == 1 and result.changes[0].changes == ["weight"]


def test_same_members_in_one_group_cannot_identify_a_two_group_contribution():
    old = [["x", "s", "yes", "1", "a"], ["y", "r", "no", "1", "b"]]
    new = [["x", "s", "yes", "1", "a"], ["z", "t", "yes", "1", "b"]]
    a = edition("a", old, kind="group_contrast")
    b = edition("b", new, kind="group_contrast")
    change = detail([a], [b], {"a": old, "b": new}).matched[0].contributions
    assert change.shared == 1 and change.parts is None and change.delta == -1
    assert "不能分开归因" in change.limitation
    assert [(r.keys[0], r.changes) for r in change.changes] == [
        ("y", ["left"]), ("z", ["joined"]),
    ]


@pytest.mark.parametrize("weighted", [True, False])
def test_group_members_use_only_the_two_declared_subsets_of_a_wider_table(weighted):
    from grammosaic.research.comparison_members import checked_units

    rows = [
        ["n", "q", "no", "2", "c"],
        ["y", "t", "yes", ".5", "b"],
        ["n", "u", "no", "1", "a"],
        ["m", "r", "yes", "1", "c"],
    ]
    item = edition("a", rows, kind="group_contrast", weighted=weighted)
    columns = dict(zip(COLUMNS, range(len(COLUMNS)), strict=True))
    units = checked_units(item, columns, dict(enumerate(rows)))
    assert {k: (v.index, v.group) for k, v in units.items()} == {
        ("n",): (2, "focal"), ("y",): (1, "reference")
    }
    # An unrelated group can change without affecting revision attribution.
    later = [rows[2], ["p", "c", "no", "1", "c"], rows[1]]
    new = edition("b", later, kind="group_contrast", weighted=weighted)
    change = detail([item], [new], {"a": rows, "b": later}).matched[0].contributions
    assert change.shared == 2 and change.changes == [] and change.delta == 0
    with pytest.raises(InvalidInputError, match="distinct"):
        checked_units(item, columns, dict(enumerate([*rows, rows[2]])))
    with pytest.raises(InvalidInputError, match="saved total"):
        checked_units(item, columns, dict(enumerate([*rows, ["x", "p", "no", "1", "b"]])))
    item.member_source.reference = item.member_source.focal
    with pytest.raises(InvalidInputError, match="both comparison groups"):
        checked_units(item, columns, dict(enumerate(rows)))


@pytest.mark.parametrize("kind", ["proportion", "group_contrast", "baseline_shift"])
def test_shared_table_filters_apply_before_keys_and_leave_the_baseline_intact(kind):
    from grammosaic.research.comparison_members import checked_units
    from grammosaic.research.key_comparisons import ComparisonCondition

    selected = [["x", "s", "yes", "1", "a"], ["y", "s", "no", "1", "b"],
                ["z", "s", "yes", "1", "c"]]
    item = edition("run", selected, kind=kind)
    item.member_source.where = [ComparisonCondition(column="society", value="s")]
    rows = [["x", "previous", "", "", "a"], *selected, ["y", "next", "", "", "b"]]
    columns = dict(zip(COLUMNS, range(len(COLUMNS)), strict=True))
    units = checked_units(item, columns, dict(enumerate(rows)))
    assert [v.index for v in units.values()] == ([1, 2] if kind == "group_contrast" else [1, 2, 3])
    item.member_source.where = [ComparisonCondition(column="unknown", value="s")]
    with pytest.raises(InvalidInputError, match="Missing fields"):
        checked_units(item, columns, dict(enumerate(rows)))
