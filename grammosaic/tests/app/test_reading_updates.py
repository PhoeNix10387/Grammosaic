"""A reader revisits a cited result. Only explicit local applications can move it."""

from types import SimpleNamespace

import pytest

from grammosaic.research.inquiry import AnalysisReading
from grammosaic.research.member_changes import Unlinked, original_members
from grammosaic.research.objects import CodeTableSelection, RecordTarget
from grammosaic.research.reading_updates import _groups, _pairs
from grammosaic.storage.workspace import ReportRow
from tests.fixtures.inquiry import answers, decide, ok, save
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_updates_require_a_published_edition_an_owned_question_and_current_successor(clients):
    a, b, _ = clients
    study = create(a)["id"]
    root = "/api/researches/" + study
    q, other = [
        save(a, root, {"kind": "question", "text": title})["id"] for title in ("语序", "亲属称谓")
    ]
    old, new = [
        ok(
            a.post(
                root + "/records",
                json=op(
                    record_type="finding",
                    judgment_kind="hypothesis",
                    title=label,
                    content=label,
                    summary=label,
                    basis="inference",
                ),
            )
        )["id"]
        for label in ("原判断", "改用较窄的范围")
    ]
    decide(a, root, "apply", question_id=q, record_id=old)
    decide(a, root, "apply", question_id=other, record_id=old)

    def deliver(title, question, record, draft=False, *, work="paper", number=1):
        decision = answers(a, root, question)[record]["decision_id"]
        links = [
            {
                "claim_path": path,
                "record_id": record,
                "question_id": question,
                "decision_id": decision,
                "use": "current",
            }
            for path in ("p_0000000000000001", "p_0000000000000002", "p_0000000000000003")
        ]
        with a.app.state.database.session() as session:
            session.add(
                ReportRow(
                    id=title,
                    research_id=study,
                    payload={
                        "title": title,
                        "publication": "draft" if draft else "published",
                        "edition": {"work_id": work, "number": number},
                        "materials": {"judgment_citations": links},
                    },
                )
            )
            session.commit()
        return decision

    previous = deliver("first", q, old)
    deliver("unrelated", other, old, work="other")
    url = root + "/reading-changes"
    assert ok(a.get(url, params={"report_id": "first"})) == []
    decide(
        a,
        root,
        "revise",
        question_id=q,
        record_id=old,
        previous_id=previous,
        resulting_record_id=new,
    )
    deliver("hidden", q, new, draft=True, number=2)
    # Another paper adopts the same correction before this one is revised.
    deliver("separate-paper", q, new, work="independent", number=3)
    assert a.get(url, params={"report_id": "hidden"}).status_code == 404
    assert b.get(url, params={"report_id": "first"}).status_code == 404
    assert ok(a.get(url, params={"report_id": "unrelated"})) == []
    (change,) = ok(a.get(url, params={"report_id": "first"}))
    assert change["question_id"] == q
    assert change["before"]["record_id"] == old
    assert change["after"]["record_id"] == new
    assert change["after"]["report_id"] is None
    deliver("latest", q, new, number=2)
    deliver("z-even-later", q, new, work="independent", number=4)
    (published,) = ok(a.get(url, params={"report_id": "first"}))
    assert published["after"]["report_id"] == "latest"
    assert published["id"] != change["id"]
    assert a.get(url, params={"report_id": "first", "detail": change["id"]}).status_code == 409
    assert ok(a.get(url, params={"report_id": "latest"})) == []


def test_narrowing_requires_a_new_table_in_the_same_analysis_and_question():
    def record(id, decision):
        return SimpleNamespace(
            id=id,
            question_uses=[
                SimpleNamespace(
                    question_id="q",
                    decision_id=id,
                    status="current",
                    successor=None,
                    scope_limit=None,
                    evidence_roles=[],
                    decision=decision,
                )
            ],
            evidence_objects=[RecordTarget(kind="code", id=id, artifact_name="summary.csv")],
        )

    def question(run, analysis):
        return SimpleNamespace(
            kind="question",
            uses=[
                SimpleNamespace(
                    table=AnalysisReading(run_id=run, artifact_name="summary.csv"),
                    role="support",
                    analysis_id=analysis,
                )
            ],
        )

    entries = [record("a", "narrow"), record("b", "apply")]
    original = {("q", 1): question("a", "group")}
    events = [
        SimpleNamespace(id="prior", question_version=1),
        SimpleNamespace(id="a", question_version=2, decision=SimpleNamespace(previous_id="prior")),
        SimpleNamespace(id="b", question_version=2),
    ]

    def pairs(run, analysis):
        return list(
            _pairs(
                entries,
                events,
                [SimpleNamespace(id="q", content=question(run, analysis))],
                original,
            )
        )

    assert len(pairs("b", "group")) == 1
    assert not pairs("other", "group")
    assert not pairs("b", "different")
    original[("q", 1)].uses[0].table.row_indices = [7]
    entries[0].evidence_objects[0].row_indices = [6]
    assert not pairs("b", "group")
    entries[0].evidence_objects[0].row_indices = [7]
    assert len(pairs("b", "group")) == 1
    source = entries[0].evidence_objects[0]
    position = entries[0].question_uses[0]
    for role in ("challenge", "limit"):
        position.evidence_roles = [SimpleNamespace(source=source, role=role)]
        assert not pairs("b", "group")
    entries[0].evidence_objects = []
    position.evidence_roles = [SimpleNamespace(source=source, role="support")]
    assert len(pairs("b", "group")) == 1
    events[-1].question_version = 1
    assert not pairs("b", "group")


def test_matching_preserves_direction_and_separates_weights_and_duplicates():
    left, right = SimpleNamespace(label="A"), SimpleNamespace(label="B")

    def contrast(a, b, weights=None):
        return SimpleNamespace(
            kind="group_contrast", outcome="动词居末", weighting=weights, focal=a, reference=b
        )

    keys = _groups(
        SimpleNamespace(
            key_comparisons=[
                contrast(left, right),
                contrast(right, left),
                contrast(left, right),
                contrast(left, right, "逐语系"),
                contrast(left, right, "逐地区"),
            ]
        )
    )
    assert list(keys.values()) == [[0, 2], [1], [3], [4]]


def test_original_identity_never_comes_from_generated_row_number_or_partial_columns():
    table = CodeTableSelection(
        columns=["flag", "value", "name"],
        row_indices=[0, 1],
        rows=[["0", "无", "乙"], ["1", "未知", "甲"]],
    )
    columns = ["name", "value"]
    lookup = {("甲", "未知"): 2, ("乙", "无"): 8}
    assert original_members(columns, lookup, table, [0]) == {8}
    with pytest.raises(Unlinked):
        original_members([*columns, "absent"], lookup, table, [0])
    with pytest.raises(Unlinked):
        original_members(columns, {("乙", "无"): None}, table, [0])
    table.rows[1] = ["1", "无", "乙"]
    with pytest.raises(Unlinked):
        original_members(columns, lookup, table, [0])
