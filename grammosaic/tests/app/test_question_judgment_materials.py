"""A material's working version and a question's adopted version can differ."""

from tests.fixtures.inquiry import answers, decide, ok, save
from tests.fixtures.judgment_impacts import (
    change_categories,
    change_interpretation,
    change_scope,
    finding,
    record,
)
from tests.fixtures.judgment_impacts import (
    lab as lab,
)
from tests.fixtures.workspace import clients as clients


def question(lab, *materials, previous=None, title="原问题"):
    return save(
        lab.client,
        lab.root,
        dict(
            kind="question",
            text=title,
            material_uses=[
                dict(adoption=material["adoption"], purpose="纳入依据", role=role)
                for material, role in materials
            ],
        ),
        previous,
    )


def apply(lab, item, *entries):
    for entry in entries:
        decide(lab.client, lab.root, "apply", question_id=item["id"], record_id=entry.id)


def test_versions_follow_only_declared_aspects_and_preserve_review_boundaries(lab):
    original = lab.material
    codes = finding(lab, aspects=["included_codes"], scope_basis="current")
    interpretation = finding(lab, aspects=["interpretations"], scope_basis="current")
    scope = finding(lab, aspects=["scope"], scope_basis="unspecified")
    fixed = finding(lab, aspects=["included_codes"], scope_basis="frozen")
    dependent = record(lab, record_type="finding", related_record_ids=[codes.id])
    q = question(lab, (original, "adopted"))
    apply(lab, q, codes, interpretation, scope, fixed, dependent)

    def pending():
        state = answers(lab.client, lab.root, q["id"])
        return {key: row for key, row in state.items() if row["status"] == "pending"}

    limited = change_categories(lab, ["a"])
    assert not pending()
    q = question(lab, (original, "alternative"), (limited, "adopted"), previous=q)
    affected = pending()
    assert set(affected) == {codes.id, dependent.id}
    (cause,) = affected[codes.id]["causes"]
    assert cause["kind"] == "material"
    assert affected[dependent.id]["causes"][0]["kind"] == "support"
    assert affected[dependent.id]["causes"][0]["id"] == cause["id"]
    decide(
        lab.client,
        lab.root,
        "retain",
        question_id=q["id"],
        record_id=codes.id,
        previous_id=affected[codes.id]["decision_id"],
        addressed=[cause["id"]],
    )
    assert not pending()

    # Changing the interpretation, then the scope, must not reopen the category review.
    change_interpretation(lab)
    interpreted = ok(lab.client.get(lab.root))["materials"][0]
    q = question(lab, (interpreted, "adopted"), previous=q, title="重命名")
    assert set(pending()) == {interpretation.id}
    first = pending()[interpretation.id]["causes"][0]
    (scoped,) = change_scope(lab)
    q = question(lab, (scoped, "adopted"), previous=q)
    assert set(pending()) == {interpretation.id, scope.id}
    assert pending()[interpretation.id]["causes"] == [first]
    q = question(lab, (original, "adopted"), previous=q)
    assert not pending()
    q = question(lab, (limited, "adopted"), previous=q)
    assert pending()[codes.id]["causes"][0]["id"] != cause["id"]
    assert set(pending()) == {codes.id, dependent.id}

    # A reason keeps the actual question revision and its original choices.
    trace = ok(lab.client.post(lab.root + "/evidence/trace", json=cause["source"]))
    assert trace["title"] == "研究问题"
    links = trace["original"]["material_uses"]
    assert [(row["role"], row["adoption"]) for row in links] == [
        ("alternative", original["adoption"]),
        ("adopted", limited["adoption"]),
    ]
    (measurement,) = [row for row in trace["inputs"] if row["target"]["kind"] == "measurement"]
    assert measurement["role"] == "declared"
    source = ok(lab.client.post(lab.root + "/evidence/trace", json=measurement["target"]))
    assert source["original"]["value"]["id"] == original["measurement"]["id"]


def test_indirect_support_uses_the_question_choice_or_falls_back_to_the_working_copy(lab):
    original = lab.material
    direct = finding(lab, aspects=["included_codes"], scope_basis="current")
    intermediate = record(lab, record_type="finding", related_record_ids=[direct.id])
    downstream = record(lab, record_type="finding", related_record_ids=[intermediate.id])
    initial = question(lab, (original, "adopted"))
    loose = question(lab, (original, "candidate"))
    apply(lab, initial, downstream)
    apply(lab, loose, downstream)

    def status(item):
        return answers(lab.client, lab.root, item["id"])[downstream.id]["status"]

    limited = change_categories(lab, ["a"])
    assert status(initial) == "current" and status(loose) == "pending"
    revised = question(lab, (limited, "adopted"), previous=initial)
    change_categories(lab, None)
    assert status(revised) == "pending" and status(loose) == "current"
    unlinked = question(lab, previous=revised)
    assert status(unlinked) == "current"
    change_categories(lab, [])
    assert status(unlinked) == status(loose) == "pending"
