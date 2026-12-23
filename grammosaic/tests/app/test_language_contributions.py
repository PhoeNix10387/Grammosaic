"""Language-weighted contrasts bind to the exact saved members, not to the plot label."""

import hashlib

import pytest

from grammosaic.app.storage import CodeRunRow
from grammosaic.errors import InvalidInputError
from grammosaic.research.code import CodeArtifact, _root
from grammosaic.research.code_views import (
    SaveChart,
    read_view,
    read_visual_selection,
    save_chart,
)
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def inputs(fixture, extra=b""):
    _, service, owner, research, run, _ = fixture
    raw = (
        b"design,id,lang,group,outcome,wt\n"
        b"A,1,shared,a,z,1\nA,1,shared,b,z,1\nA,2,other,a,y,3\n"
        b"B,2,other,b,y,1\nB,1,shared,a,z,1\n" + extra
    )
    name = "members.csv"
    (_root(service, research, run.id) / "work" / "outputs" / name).write_bytes(raw)
    artifact = CodeArtifact(
        name=name,
        media_type="text/csv",
        size=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        url="/fixture",
    )
    with service.database.session() as session:
        record = session.get(CodeRunRow, run.id)
        record.payload = {
            **record.payload,
            "artifacts": [*record.payload["artifacts"], artifact.model_dump(mode="json")],
        }
        session.commit()
    command = SaveChart(
        operation_id="weighted",
        title="任意标题",
        chart=dict(
            kind="bar",
            source=dict(artifact_name="data.csv"),
            x="key",
            y="answer",
            contributions=dict(
                artifact_name=name,
                scenario="design",
                key="id",
                label="lang",
                group="group",
                groups={"b": "对照", "a": "比较"},
                focal="a",
                category="outcome",
                target="y",
                weight="wt",
                scale="percent",
            ),
        ),
        selections=[
            dict(
                id="a",
                label="A",
                unit="差值",
                sources=[dict(artifact_name="data.csv", row_indices=[0])],
            )
        ],
    )
    return (service, owner, research, run.id), command


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,75\nB,-100\nC,1\n"], indirect=True)
def test_contribution_sources_and_explicit_or_generated_marks(saved_csv):
    ctx, command = inputs(saved_csv)
    original = command.model_dump()
    art = save_chart(*ctx, command)
    assert command.model_dump() == original
    assert save_chart(*ctx, command) == art
    data = read_view(*ctx, art.name)
    assert len(data.contribution_readings) == 2
    assert data.group_rates is None
    first, second = data.contribution_readings
    assert (first.distinct, second.distinct) == (2, 2)
    assert [(s.group, s.positive, s.rate) for s in first.groups] == [("a", 1, 0.75), ("b", 0, 0)]
    for mark, rows in (("a", [[0, 2], [1]]), ("row:1", [[4], [3]]), ("row:2", [])):
        selection = read_visual_selection(*ctx, art.name, [mark])
        assert [
            s.selection.row_indices for s in selection.items[0].sources if s.sample_members
        ] == rows
    assert "contribution_readings" not in data.original_manifest()


@pytest.mark.parametrize(
    "saved_csv", [b"key,answer,side\nA,0,b\nB,0,a\nA,75,a\nB,100,b\n"], indirect=True,
)
def test_grouped_shares_bind_each_bar_to_its_own_member_rows(saved_csv):
    ctx, command = inputs(saved_csv)
    command.chart.group = "side"
    command.chart.contributions.focal = None
    command.selections = []
    art = save_chart(*ctx, command)
    view = read_view(*ctx, art.name)
    assert view.group_rates is None  # Numbers of languages are not weighted rates.
    assert [
        (r.plot_row, r.groups[0].group, r.groups[0].rate)
        for r in view.contribution_readings
    ] == [
        (0, "b", 0), (1, "a", 0), (2, "a", 0.75), (3, "b", 1),
    ]
    for i, expected in enumerate(([1], [4], [0, 2], [3])):
        selection = read_visual_selection(*ctx, art.name, [f"row:{i}"])
        sources = {s.member_role: s.selection.row_indices
                   for s in selection.items[0].sources if s.sample_members}
        assert sources["denominator"] == expected
        assert sources.get("numerator", []) == ([], [], [2], [3])[i]
        assert set(sources) <= {"numerator", "denominator"}


@pytest.mark.parametrize(
    "saved_csv", [b"key,answer,side\nA,50,a\nA,0,b\nB,0,a\nB,100,b\n"], indirect=True,
)
def test_grouped_unweighted_shares_use_each_eligible_denominator(saved_csv):
    ctx, command = inputs(saved_csv)
    command.chart.group = "side"
    command.chart.contributions.focal = command.chart.contributions.weight = None
    command.selections = []
    art = save_chart(*ctx, command)
    rates = read_view(*ctx, art.name).group_rates
    assert not rates.partition
    assert [(c.count, c.total) for c in rates.cells] == [(1, 2), (0, 1), (0, 1), (1, 1)]


@pytest.mark.parametrize(
    "saved_csv, group, reason",
    [
        (b"key,answer,side\nA,0,b\n", None, "focal"),
        (b"key,answer,side\nA,0,other\n", "side", "group code"),
        (b"key,answer,side\nA,0,b\nA,0,b\n", "side", "one plotted row"),
        (b"key,answer,side\nA,75,b\n", "side", "Member records"),
        (b"key,answer,side\nC,0,b\n", "side", "No positive weight"),
    ],
    indirect=["saved_csv"],
)
def test_grouped_shares_do_not_infer_sides_or_borrow_another_group(saved_csv, group, reason):
    ctx, command = inputs(saved_csv)
    command.chart.group = group
    command.chart.contributions.focal = None
    command.selections = []
    with pytest.raises(InvalidInputError, match=reason):
        save_chart(*ctx, command)


@pytest.mark.parametrize(
    ("saved_csv", "weight"),
    [(b"key,answer\nA,50\nB,0\n", None), (b"key,answer\nA,75\nB,0\n", "wt")],
    indirect=["saved_csv"],
)
def test_only_equal_weight_shares_display_member_counts(saved_csv, weight):
    ctx, command = inputs(saved_csv)
    spec = command.chart.contributions
    spec.groups, spec.focal, spec.weight = {"a": "one"}, None, weight
    art = save_chart(*ctx, command)
    view = read_view(*ctx, art.name)
    if weight:
        assert view.group_rates is None
    else:
        assert not view.group_rates.partition
        assert [(c.count, c.total) for c in view.group_rates.cells] == [(1, 2), (0, 1)]


@pytest.mark.parametrize("saved_csv", [b"key,answer\nA,75\nB,-100\n"], indirect=True)
@pytest.mark.parametrize(
    ("extra", "edit", "reason"),
    [
        (b"A,2,other,a,y,3\n", {}, "one record"),
        (b"", {"focal": "b"}, "direction"),
        (b"", {"weight": None}, "scope"),
        (b"", {"weight": "unknown"}, "columns"),
        (b"A,3,unknown,a,y,-1\n", {}, "weight"),
        (b"A,3,unknown,a,y,nan\n", {}, "weight"),
    ],
)
def test_unjustified_contributions_never_published(saved_csv, extra, edit, reason):
    ctx, command = inputs(saved_csv, extra)
    command.chart.contributions = command.chart.contributions.model_copy(update=edit)
    with pytest.raises(InvalidInputError, match=reason):
        save_chart(*ctx, command)
