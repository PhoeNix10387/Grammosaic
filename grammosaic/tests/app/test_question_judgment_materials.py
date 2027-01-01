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


def pending_check(lab, subject, objection, reason, **changes):
    return record(
        lab,
        related_record_ids=[objection.id],
        judgment_review=dict(
            reviewed_record_id=subject.id,
            trigger_record_ids=[objection.id],
            outcome="pending",
            reason=reason,
        ),
        **changes,
    )


def test_independent_check_survives_working_scope_change_for_pinned_question(lab):
    from grammosaic.research import discussion, inquiry, records
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates

    subject = finding(lab, aspects=["scope"], scope_basis="current")
    q = question(lab, (lab.material, "adopted"))
    apply(lab, q, subject)
    objection = record(lab, challenges_record_ids=[subject.id])
    check = pending_check(lab, subject, objection, "尚未核实语系内的对应。")
    citation = ReportCitation(
        claim_path="p_0000000000000001", question_id=q["id"], record_id=subject.id
    )
    before = answers(lab.client, lab.root, q["id"])[subject.id]
    assert before["status"] == "pending"
    change_scope(lab)
    assert answers(lab.client, lab.root, q["id"])[subject.id] == before
    with lab.service.database.session() as session:
        study = lab.service.owned(session, lab.owner, lab.research_id)
        entries = records.read_records(session, study, include_citations=True)
        graph = inquiry.overview(session, study, entries=entries)
        frame = discussion.discussion_frame(session, study, None, entries)
        assert graph.pending_questions == [q["id"]]
        assert graph.findings[0].positions[0].status == frame["findings"][0]["status"] == "pending"
        update = judgment_updates([citation], entries)[citation.key]
        assert update.needs_review and update.reason == check.judgment_review.reason
        assert update.causes[0].source.id == check.id


def test_local_retention_addresses_only_the_reviewed_check(lab):
    subject = finding(lab, scope_basis="frozen")
    left, right = question(lab), question(lab, title="另一问题")
    for q in (left, right):
        apply(lab, q, subject)

    def outstanding(q):
        answer = answers(lab.client, lab.root, q["id"])[subject.id]
        return {cause["id"] for cause in answer.get("causes", [])}

    first = record(lab, challenges_record_ids=[subject.id])
    initial = pending_check(lab, subject, first, "来源尚待核实。")
    use = answers(lab.client, lab.root, left["id"])[subject.id]
    decide(
        lab.client, lab.root, "retain", question_id=left["id"], record_id=subject.id,
        previous_id=use["decision_id"], addressed=[use["causes"][0]["id"]],
    )
    assert not outstanding(left)
    second = record(lab, challenges_record_ids=[subject.id])
    later = pending_check(lab, subject, second, "原文尚待核实。")
    assert outstanding(left) == {later.id}
    assert outstanding(right) == {initial.id, later.id}
    revised = pending_check(
        lab, subject, first, "来源所指语言仍待核实。", action="correct", supersedes=initial.id
    )
    assert outstanding(left) == outstanding(right) == {revised.id, later.id}


def test_each_unassigned_support_check_survives_a_previous_local_retention(lab):
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates
    from tests.fixtures.judgment_impacts import current

    parent = finding(lab, scope_basis="current")
    child = record(lab, record_type="finding", related_record_ids=[parent.id])
    q = question(lab)
    apply(lab, q, child)
    citation = ReportCitation(
        claim_path="p_0000000000000001", record_id=child.id, question_id=q["id"]
    )

    def answer():
        return answers(lab.client, lab.root, q["id"])[child.id]

    first = record(lab, challenges_record_ids=[parent.id])
    initial = pending_check(lab, parent, first, "尚未核对原始资料。")
    before = answer()
    assert [cause["id"] for cause in before["causes"]] == [initial.id]
    decide(
        lab.client, lab.root, "retain", question_id=q["id"], record_id=child.id,
        previous_id=before["decision_id"], addressed=[initial.id],
    )
    assert answer()["status"] == "current"

    second = record(lab, challenges_record_ids=[parent.id])
    later = pending_check(lab, parent, second, "尚未核实语系覆盖。")
    (cause,) = answer()["causes"]
    assert cause["id"] == cause["source"]["id"] == later.id
    assert cause["reason"] == later.judgment_review.reason
    update = judgment_updates([citation], [current(lab, child)])[citation.key]
    assert update.needs_review and update.reason == later.judgment_review.reason

    # Adding the parent to the question keeps the same review identities.
    apply(lab, q, parent)
    assert [cause["id"] for cause in answer()["causes"]] == [later.id]


def test_local_check_cannot_hide_an_unreadable_adoption(lab, monkeypatch):
    from grammosaic.research.judgment_dependencies import FrozenReads

    subject = finding(lab, scope_basis="frozen")
    q = question(lab)
    apply(lab, q, subject)
    objection = record(lab, challenges_record_ids=[subject.id])
    check = pending_check(lab, subject, objection, "核对来源。")

    def unavailable(*args):
        raise ValueError("missing original")

    monkeypatch.setattr(FrozenReads, "adoption", unavailable)
    use = answers(lab.client, lab.root, q["id"])[subject.id]
    assert {cause["id"] for cause in use["causes"]} == {subject.id, check.id}
    decide(
        lab.client, lab.root, "retain", question_id=q["id"], record_id=subject.id,
        previous_id=use["decision_id"], addressed=[check.id],
    )
    after = answers(lab.client, lab.root, q["id"])[subject.id]
    assert after["status"] == "pending"
    assert [cause["id"] for cause in after["causes"]] == [subject.id]


def test_local_review_stops_at_the_reviewed_branch_even_across_an_unassigned_link(lab):
    from grammosaic.assistant.tasks.followup import relevant_memory
    from grammosaic.assistant.tasks.memory import directory, select_entries
    from grammosaic.research import records
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates

    source = finding(lab, aspects=["scope"], scope_basis="current")
    bridge = record(lab, record_type="finding", related_record_ids=[source.id])
    child = record(lab, record_type="finding", related_record_ids=[bridge.id])
    independent = finding(lab, aspects=["scope"], scope_basis="current")
    mixed = record(lab, record_type="finding", related_record_ids=[bridge.id, independent.id])
    left, right = question(lab), question(lab, title="组内比较")
    for item in (left, right):
        apply(lab, item, source, child, mixed)

    change_scope(lab)
    objection = record(lab, challenges_record_ids=[source.id])
    check = pending_check(lab, source, objection, "还需检查语系间的差异。")
    before = answers(lab.client, lab.root, left["id"])
    material, = [c["id"] for c in before[source.id]["causes"] if c["kind"] == "material"]
    assert {c["id"] for c in before[child.id]["causes"]} == {material, check.id}
    decide(
        lab.client, lab.root, "retain", question_id=left["id"], record_id=source.id,
        previous_id=before[source.id]["decision_id"], addressed=[material, check.id],
    )
    after = answers(lab.client, lab.root, left["id"])
    assert after[source.id]["status"] == after[child.id]["status"] == "current"
    # The same scope event still reaches the mixed claim via another unreviewed finding.
    assert [c["id"] for c in after[mixed.id]["causes"]] == [material]
    citations = [
        ReportCitation(claim_path=key, record_id=child.id, question_id=item["id"])
        for key, item in (("p_0000000000000001", left), ("p_0000000000000002", right))
    ]
    with lab.service.database.session() as session:
        study = lab.service.owned(session, lab.owner, lab.research_id)
        entries = records.read_records(session, study, include_citations=True)
        changes = judgment_updates(citations, entries)
    assert list(changes) == [citations[1].key]
    assert {cause.id for cause in changes[citations[1].key].causes} == {material, check.id}

    def view(item):
        rows = directory(entries, question_id=item["id"])
        return {row["id"]: row for row in rows}

    reviewed, open_question = view(left), view(right)
    assert "pending_impacts" not in reviewed[child.id]
    assert "judgment_checks" not in reviewed[source.id]
    assert open_question[source.id]["judgment_checks"][0]["record_id"] == check.id
    unresolved = open_question[child.id]["pending_impacts"]
    assert {i["trigger_record_id"] for i in unresolved} == {material, check.id}
    (remaining,) = reviewed[mixed.id]["pending_impacts"]
    assert remaining["trigger_record_id"] == material
    assert remaining["check_record_id"] == independent.id
    for item, rows in ((left, reviewed), (right, open_question)):
        for identity in (source.id, child.id):
            selected = select_entries(entries, record_ids=[identity], question_id=item["id"])
            assert (material in {entry.id for entry in selected}) == (item == right)
        followup = relevant_memory(list(rows.values()), set(), {child.id}, set(), set(), [])
        assert (material in {entry["id"] for entry in followup}) == (item == right)
    assert material in {entry.id for entry in select_entries(entries, record_ids=[source.id])}
    change_scope(lab, "B")
    latest = answers(lab.client, lab.root, left["id"])
    (cause,) = latest[child.id]["causes"]
    assert cause["id"] not in {material, check.id}


def test_citing_whole_judgment_preserves_unassigned_support_but_not_a_numeric_fragment(lab):
    from tests.fixtures.inquiry import seed

    source = finding(lab, aspects=["scope"], scope_basis="current")
    item = question(lab)
    for identity, fields in [("whole", {}), ("fragment", {"pointer": "/key_comparisons/0"})]:
        seed(
            lab.service, lab.research_id, identity,
            [{"kind": "record", "id": source.id, **fields}], scope_basis="current",
        )
        decide(lab.client, lab.root, "apply", question_id=item["id"], record_id=identity)
    change_scope(lab)
    view = answers(lab.client, lab.root, item["id"])
    assert view["whole"]["status"] == "pending"
    assert view["fragment"]["status"] == "current"
    apply(lab, item, source)
    linked = answers(lab.client, lab.root, item["id"])
    assert {c["id"] for c in linked["whole"]["causes"]} == {
        c["id"] for c in view["whole"]["causes"]
    }


def test_local_retention_preserves_source_failure_until_recovery(lab, monkeypatch):
    from grammosaic.research.judgment_dependencies import FrozenReads

    source = finding(lab)
    child = record(lab, record_type="finding", related_record_ids=[source.id])
    item = question(lab)
    apply(lab, item, source, child)

    def unavailable(*args):
        raise ValueError("missing original")

    def view():
        return answers(lab.client, lab.root, item["id"])

    with monkeypatch.context() as blocked:
        blocked.setattr(FrozenReads, "adoption", unavailable)
        for subject in (source, child):
            position = view()[subject.id]
            assert [c["id"] for c in position["causes"]] == [source.id]
            decide(
                lab.client, lab.root, "retain", question_id=item["id"], record_id=subject.id,
                previous_id=position["decision_id"], addressed=[source.id],
            )
        assert {v["status"] for v in view().values()} == {"pending"}
    assert {v["status"] for v in view().values()} == {"current"}


def test_missing_adoption_does_not_hide_a_saved_change_or_break_other_findings(lab, monkeypatch):
    from grammosaic.data.measurements.store import MeasurementStore
    from grammosaic.research import records

    subject = finding(lab, scope_basis="current")
    unrelated = record(lab, record_type="finding", related_record_ids=[record(lab).id])
    item = question(lab)
    apply(lab, item, subject, unrelated)
    (limited,) = change_scope(lab)
    pinned = question(lab, (limited, "adopted"), title="限定样本")
    apply(lab, pinned, subject)
    before = answers(lab.client, lab.root, item["id"])
    (scope,) = before[subject.id]["causes"]
    old = lab.material["adoption"]["digest"]
    read = MeasurementStore.adoption_content
    loaded = []

    def read_once(store, study, ref):
        loaded.append(ref.digest)
        return read(store, study, ref)

    def unavailable(store, study, ref):
        if ref.digest == old:
            raise KeyError("missing original")
        return read(store, study, ref)

    with monkeypatch.context() as patch:
        patch.setattr(MeasurementStore, "adoption_content", read_once)
        with lab.service.database.session() as session:
            study = lab.service.owned(session, lab.owner, lab.research_id)
            records.read_records(session, study, include_citations=True)
        assert loaded == [old, limited["adoption"]["digest"]]
        patch.setattr(MeasurementStore, "adoption_content", unavailable)
        after = answers(lab.client, lab.root, item["id"])
        assert after[unrelated.id] == before[unrelated.id]
        assert {c["id"] for c in after[subject.id]["causes"]} == {subject.id, scope["id"]}
        local = answers(lab.client, lab.root, pinned["id"])[subject.id]
        assert {c["kind"] for c in local["causes"]} == {"support", "uncertain"}
    assert answers(lab.client, lab.root, item["id"]) == before
