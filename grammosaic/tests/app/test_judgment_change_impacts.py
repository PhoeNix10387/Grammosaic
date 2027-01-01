# ruff: noqa: F811
"""HTTP material/guidance changes locate only explicitly dependent judgments."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage, StartTask
from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import NotFoundError
from grammosaic.research.material_versions import store_for
from grammosaic.research.records import read, read_records
from grammosaic.storage.workspace import (
    MemoryRow,
    ReceiptRecord,
    ReportRow,
    ResearchRecord,
    TaskRow,
)
from tests.fixtures.judgment_impacts import (  # noqa: F401
    change_categories,
    change_interpretation,
    change_scope,
    current,
    finding,
    lab,
    record,
    retain,
    triggers,
)
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create, op


def test_record_can_address_only_registered_materials(lab):
    target = {"kind": "material", "id": lab.material["id"]}
    assert record(lab, targets=[target]).targets[0].id == lab.material["id"]
    with pytest.raises(NotFoundError):
        record(lab, targets=[{**target, "id": "other"}])


def test_deletion_retires_child_operation_receipts_only_in_that_study(lab):
    client = lab.client
    other = create(client)
    endpoint = lab.root + "/materials/categories"
    change = op(material_id=lab.material["id"], included_codes=["a"])
    saved = client.post(endpoint, json=change)
    saved.raise_for_status()
    assert client.post(endpoint, json=change).json() == saved.json()
    delete = op(expected_version=client.get(lab.root).json()["version"])
    removed = client.request("DELETE", lab.root, json=delete)
    removed.raise_for_status()
    assert client.request("DELETE", lab.root, json=delete).json() == removed.json()
    assert client.post(endpoint, json=change).status_code == 404
    with lab.service.database.session() as session:
        assert session.get(ReceiptRecord, (lab.owner, change["operation_id"])) is None
        deletion = session.get(ReceiptRecord, (lab.owner, delete["operation_id"]))
        assert deletion.result == removed.json()
        receipts = select(ReceiptRecord).where(ReceiptRecord.owner_id == lab.owner)
        assert any(r.result.get("id") == other["id"] for r in session.scalars(receipts))


@pytest.mark.parametrize("save_as_new", [False, True])
def test_editing_question_restores_executable_adoption_and_keeps_frozen_content(lab, save_as_new):
    from grammosaic.research.objects import SelectMaterialCategories

    store = lab.client.app.state.assistant.store
    rid, owner = lab.research_id, lab.owner
    version = lab.service.get(owner, rid)["version"]
    task = store.command(
        owner, rid, "start", StartTask(**op(expected_version=version, question="收窄类别"))
    )
    with store.database.session() as session:
        session.get(TaskRow, task["id"]).status = "running"
        session.commit()
    updated = lab.service.select_material_categories(
        owner, rid,
        SelectMaterialCategories(**op(
            material_id=lab.material["id"], included_codes=["a"], save_as_new=save_as_new,
        )),
        task_context={"task_id": task["id"], "generation": task["generation"]},
    )["materials"][0]
    latest = store.summaries(owner, rid)[0].editable_message
    command = ReplaceUserMessage(**op(event_id=latest.event_id, text="只查看"))
    replace_message(store, owner, rid, command)
    with store.database.session() as session:
        research = session.get(ResearchRecord, rid)
        assert research.payload["materials"] == [lab.material]
        readings = store_for(session)
        active = research.payload["materials"][0]
        assert (
            readings.adoption_content(
                rid, ContentReference.model_validate(active["adoption"])
            ).included_codes
            is None
        )
        frozen = ContentReference.model_validate(updated["adoption"])
        assert readings.adoption_content(rid, frozen).included_codes == ["a"]
        if save_as_new:
            assert updated["id"] not in research.payload["bag"]
            assert updated["id"] not in {m["id"] for m in research.payload["materials"]}


def test_category_change_reaches_dependent_judgments_and_can_be_checked(lab):
    dependent = finding(lab, aspects=["included_codes"])
    downstream = record(lab, record_type="finding", related_record_ids=[dependent.id])
    meaning_only = finding(lab, aspects=["interpretations"])
    default_dependency = record(
        lab,
        record_type="finding",
        related_record_ids=[record(lab).id],
        material_dependencies=[dict(adoption=lab.material["adoption"], reason="Whole reading")],
    )
    change_categories(lab, ["a"], save_as_new=True)
    assert not triggers(lab, dependent)
    change_categories(lab, ["a"])
    (first,) = triggers(lab, dependent)
    assert triggers(lab, downstream) == {first}
    assert triggers(lab, default_dependency) == {first}
    assert not triggers(lab, meaning_only)
    assert current(lab, dependent).pending_impacts[0].changed_aspects == ["included_codes"]
    retain(lab, dependent, first)
    assert not triggers(lab, downstream)
    change_categories(lab, [])
    (second,) = triggers(lab, dependent)
    assert second != first
    assert triggers(lab, downstream) == {second}
    change_categories(lab, None)
    assert not triggers(lab, dependent)
    assert not triggers(lab, downstream)


def test_category_change_from_frozen_adoption_preserves_original_input(lab):
    with lab.service.database.session() as session:
        ref = ContentReference.model_validate(lab.material["adoption"])
        snapshot = store_for(session).adoption_content(lab.research_id, ref).model_dump(mode="json")
    from grammosaic.research.judgment_dependencies import ASPECTS

    judgment = finding(lab, aspects=list(ASPECTS))
    change_categories(lab, ["a"])
    assert current(lab, judgment).pending_impacts[0].changed_aspects == ["included_codes"]
    with lab.service.database.session() as session:
        assert (
            store_for(session).adoption_content(lab.research_id, ref).model_dump(mode="json")
            == snapshot
        )


def test_category_order_is_not_a_scientific_change_and_later_changes_are_visible(lab):
    material = change_categories(lab, ["a", "b"])
    judgment = finding(lab, material=material, aspects=["included_codes"])
    change_categories(lab, ["b", "a"])
    assert not triggers(lab, judgment)
    change_categories(lab, ["a"])
    assert triggers(lab, judgment)
    change_categories(lab, ["b", "a"])
    assert not triggers(lab, judgment)


@pytest.mark.parametrize("left,right", [([True], [1]), ([1], ["1"]), (None, [])])
def test_category_scientific_comparison_retains_code_types_and_empty_selection(left, right):
    from grammosaic.research.adoption_changes import scientific_aspects

    def selection(codes):
        adoption = SimpleNamespace(
            measurement="source",
            interpretations=[],
            scope={},
            included_codes=codes,
            representation={},
        )
        return scientific_aspects(None, adoption)["included_codes"]

    assert selection(left) != selection(right)


def test_http_missing_rule_matches_exact_dependency_not_material_target(lab):
    dependent = finding(lab, aspects=["interpretations"])
    scope_only = finding(lab, aspects=["scope"])
    target_only = record(
        lab,
        record_type="finding",
        judgment_kind="hypothesis",
        targets=[{"kind": "material", "id": lab.material["id"]}],
    )
    change_interpretation(lab)
    affected = current(lab, dependent)
    assert affected.status == "needs_review"
    assert len(affected.pending_impacts) == 1
    impact = affected.pending_impacts[0]
    assert impact.changed_aspects == ["interpretations"]
    assert impact.adoption.model_dump() == lab.material["adoption"]
    assert current(lab, scope_only).pending_impacts == []
    assert current(lab, target_only).pending_impacts == []
    with lab.service.database.session() as session:
        row = session.get(MemoryRow, impact.trigger_record_id)
        assert row.payload["operation"]["name"] == "material_adoption_changed"
        assert row.payload["origin"]["actor"] == "user"
        assert row.payload["operation"]["before"]["adoption"] == lab.material["adoption"]
        # Projection must not permanently overwrite the saved scientific judgment.
        assert session.get(MemoryRow, dependent.id).payload.get("pending_impacts", []) == []


def test_rename_reason_and_alternative_range_do_not_change_source_judgment(lab):
    judgment = finding(lab)
    response = lab.client.patch(
        lab.root + "/materials/" + lab.material["id"], json=op(name="Readable new name")
    )
    assert response.status_code == 200, response.text
    with lab.service.database.session() as session:
        store = store_for(session)
        adoption = store.adoption_content(
            lab.research_id, ContentReference.model_validate(lab.material["adoption"])
        )
        store.adopt(adoption.model_copy(update={"reason": "Clarify provenance only"}))
        session.commit()
    alternative = next(
        m for m in change_scope(lab, save_as_new=True) if m["id"] != lab.material["id"]
    )
    assert alternative["adoption"] != lab.material["adoption"]
    assert triggers(lab, judgment) == set()
    assert current(lab, judgment).status == "active"
    with lab.service.database.session() as session:
        operations = [
            (row.payload.get("operation") or {}).get("name")
            for row in session.scalars(
                select(MemoryRow).where(MemoryRow.research_id == lab.research_id)
            )
        ]
        assert "material_adoption_changed" not in operations


def test_adoption_chain_retains_exact_change_then_next_scope_edit_reopens(lab):
    judgment = finding(lab)
    downstream = record(lab, record_type="finding", related_record_ids=[judgment.id])
    change_interpretation(lab)
    (first,) = triggers(lab, judgment)
    assert triggers(lab, downstream) == {first}
    retain(lab, judgment, first)
    # Projection remains correct when a consumer visits the dependent before its support.
    from grammosaic.research.judgment_impacts import project_impacts

    with lab.service.database.session() as session:
        entries = read_records(session, session.get(ResearchRecord, lab.research_id))
    ordered = [
        next(item for item in entries if item.id == downstream.id),
        *[item for item in entries if item.id != downstream.id],
    ]
    project_impacts(ordered, {judgment.id: {first: "retain"}})
    assert ordered[0].pending_impacts == []
    assert ordered[0].status == "active"
    assert triggers(lab, judgment) == set()
    assert triggers(lab, downstream) == set()
    assert current(lab, downstream).status == "active"
    change_scope(lab)
    (second,) = triggers(lab, judgment)
    assert second != first
    assert triggers(lab, downstream) == {second}
    retain(lab, judgment, second)
    assert triggers(lab, downstream) == set()
    change_scope(lab, "B")
    (third,) = triggers(lab, judgment)
    assert third not in {first, second}
    assert triggers(lab, downstream) == {third}


def test_current_edits_leave_stored_reference_and_old_report_unchanged(lab):
    with lab.service.database.session() as session:
        ref = ContentReference.model_validate(lab.material["adoption"])
        snapshot = store_for(session).adoption_content(lab.research_id, ref).model_dump(mode="json")
    judgment = finding(lab)
    report = {
        "id": "original-report",
        "materials": {"adoptions": [snapshot], "records": [judgment.model_dump(mode="json")]},
        "content": "Original report: category b is used as substantive.",
    }
    with lab.service.database.session() as session:
        session.add(ReportRow(id=report["id"], research_id=lab.research_id, payload=report))
        session.commit()
    change_interpretation(lab)
    change_scope(lab)
    assert len(triggers(lab, judgment)) == 2
    with lab.service.database.session() as session:
        store = store_for(session)
        assert store.adoption_content(lab.research_id, ref).model_dump(mode="json") == snapshot
        assert session.get(ReportRow, report["id"]).payload == report


def test_guidance_revisions_withdrawal_and_new_revision_have_distinct_triggers(lab):
    response = lab.client.post(
        lab.root + "/requirements", json=op(text="Keep overall interpretation.")
    )
    assert response.status_code == 200, response.text
    guidance = response.json()["requirements"][0]
    gid = f"requirement:{guidance['id']}:1"
    judgment = record(lab, record_type="finding", related_record_ids=[gid])
    downstream = record(lab, record_type="finding", related_record_ids=[judgment.id])
    response = lab.client.post(
        lab.root + "/requirements",
        json=op(
            requirement_id=guidance["id"],
            expected_version=1,
            text="Within-family inference needs checking.",
        ),
    )
    assert response.status_code == 200, response.text
    revised = f"requirement:{guidance['id']}:2"
    assert triggers(lab, judgment) == {revised}
    assert triggers(lab, downstream) == {revised}
    retain(lab, judgment, revised)
    assert triggers(lab, downstream) == set()
    response = lab.client.post(
        lab.root + "/requirements/" + guidance["id"] + "/remove", json=op(expected_version=2)
    )
    assert response.status_code == 200, response.text
    withdrawn = f"requirement:{guidance['id']}:3"
    assert triggers(lab, judgment) == {withdrawn}
    assert triggers(lab, downstream) == {withdrawn}
    retain(lab, judgment, withdrawn)
    assert triggers(lab, judgment) == set()
    assert triggers(lab, downstream) == set()

    response = lab.client.post(
        lab.root + "/requirements",
        json=op(
            requirement_id=guidance["id"],
            expected_version=3,
            text="New independent objection about scientific generalization.",
        ),
    )
    assert response.status_code == 200, response.text
    newest = f"requirement:{guidance['id']}:4"
    assert triggers(lab, judgment) == {newest}
    assert triggers(lab, downstream) == {newest}


@pytest.mark.parametrize("pending", [False, True])
def test_return_to_exact_adoption_closes_cycle_but_preserves_explicit_pending(lab, pending):
    judgment = finding(lab, aspects=["scope"])
    original = lab.material["adoption"]
    change_scope(lab, "A")
    (first,) = triggers(lab, judgment)
    if pending:
        support = record(lab)
        record(
            lab,
            related_record_ids=[support.id],
            judgment_review=dict(
                reviewed_record_id=judgment.id,
                trigger_record_ids=[first],
                outcome="pending",
                reason="Original scientific applicability remains undecided.",
            ),
        )
    returned = change_scope(lab, None)[0]
    assert returned["adoption"] == original
    assert triggers(lab, judgment) == set()
    checked = current(lab, judgment)
    assert checked.status == ("needs_review" if pending else "active")
    assert not checked.review_reasons
    if pending:
        (check,) = checked.judgment_checks
        assert check.judgment_review.trigger_record_ids == [first]
        assert check.judgment_review.outcome == "pending"
        assert checked.review_summary == [check.judgment_review.reason]


def test_repeated_departure_has_new_trigger_and_current_adoption_ignores_old_cycle(lab):
    judgment = finding(lab, aspects=["scope"])
    initial = lab.material["adoption"]
    first_b = change_scope(lab, "A")[0]
    (first,) = triggers(lab, judgment)
    retain(lab, judgment, first)
    assert triggers(lab, judgment) == set()
    assert change_scope(lab, None)[0]["adoption"] == initial
    latest_b = change_scope(lab, "A")[0]
    assert latest_b["adoption"] == first_b["adoption"]
    (last,) = triggers(lab, judgment)
    assert last != first
    now_b = finding(lab, material=latest_b, aspects=["scope"])
    assert triggers(lab, now_b) == set()
    assert current(lab, now_b).status == "active"


def test_metadata_only_digest_transition_keeps_later_semantic_change_reachable(lab):
    from grammosaic.research.adoption_changes import record_change

    judgment = finding(lab, aspects=["interpretations"])
    with lab.service.database.session() as session:
        research = session.get(ResearchRecord, lab.research_id)
        store = store_for(session)
        old = store.adoption_content(
            lab.research_id, ContentReference.model_validate(lab.material["adoption"])
        )
        changed = old.model_copy(
            update={"reason": "Metadata clarification without scientific change"}
        )
        reference = store.adopt(changed)
        assert reference.model_dump(mode="json") != lab.material["adoption"]
        material = {
            **research.payload["materials"][0],
            "adoption": reference.model_dump(mode="json"),
        }
        record_change(research, material, research.payload["materials"][0]["adoption"])
        research.payload = {**research.payload, "materials": [material]}
        session.commit()
    assert triggers(lab, judgment) == set()
    with lab.service.database.session() as session:
        metadata = [
            row
            for row in session.scalars(
                select(MemoryRow).where(MemoryRow.research_id == lab.research_id)
            )
            if (row.payload.get("operation") or {}).get("name") == "material_adoption_changed"
        ]
        assert len(metadata) == 1
        assert metadata[0].payload["operation"]["changed_aspects"] == []
        metadata_id = metadata[0].id
    change_interpretation(lab)
    (semantic,) = triggers(lab, judgment)
    assert semantic != metadata_id
    assert current(lab, judgment).pending_impacts[0].changed_aspects == ["interpretations"]


def test_restored_scope_does_not_inherit_unrelated_interpretation_difference(lab):
    judgment = finding(lab, aspects=["scope"])
    change_scope(lab, "A")
    assert triggers(lab, judgment)
    change_interpretation(lab)
    restored = change_scope(lab, None)[0]
    assert restored["adoption"] != lab.material["adoption"]
    assert triggers(lab, judgment) == set()
    assert current(lab, judgment).status == "active"


def test_change_detail_reads_exact_meanings_without_enlarging_memory_or_rewriting(lab):
    judgment = finding(lab, aspects=["interpretations"])
    change_interpretation(lab)
    (trigger,) = triggers(lab, judgment)
    with lab.service.database.session() as session:
        before = session.get(MemoryRow, trigger).payload
        research = session.get(ResearchRecord, lab.research_id)
        summary = next(entry for entry in read_records(session, research) if entry.id == trigger)
        assert "readings" not in summary.operation
    detail = read(lab.service, lab.owner, lab.research_id, trigger)
    original = detail.operation["readings"]["before"]
    changed = detail.operation["readings"]["after"]
    assert original["adoption"]["interpretations"] != changed["adoption"]["interpretations"]
    assert changed["interpretations"][-1]["category_rules"][0]["semantic"] == "source_missing"
    change_interpretation(lab, "mixed")
    assert read(lab.service, lab.owner, lab.research_id, trigger).operation == detail.operation
    with lab.service.database.session() as session:
        assert session.get(MemoryRow, trigger).payload == before


@pytest.mark.parametrize("reason", [
    "原件已无法读取。",
    "Explicit supporting record has no accessible original.",
])
def test_retaining_child_cannot_clear_unreadable_support(reason):
    from grammosaic.research.judgment_impacts import project_impacts
    from grammosaic.research.memory_contracts import MemoryEntry

    parent = MemoryEntry(
        id="source",
        kind="evidence",
        text="Unknown input",
        record_type="finding",
        status="needs_review",
        review_reasons=[reason],
        related_record_ids=["separate-change"],
    )
    child = MemoryEntry(
        id="child",
        kind="evidence",
        text="Dependent",
        record_type="finding",
        related_record_ids=["source"],
    )
    project_impacts([child, parent], {"child": {"source": "retain"}})
    assert child.status == "needs_review"
    assert {impact.trigger_record_id for impact in child.pending_impacts} == {
        "source", "separate-change"
    }
    assert parent.status == "needs_review"
    assert parent.review_reasons == [reason]
    # Recovering a second source cannot acknowledge an independent lost original.
    recovered = MemoryEntry(id="separate-change", kind="evidence", text="Available")
    project_impacts([child, parent, recovered], {"child": {"source": "retain"}})
    assert [impact.trigger_record_id for impact in child.pending_impacts] == ["source"]
    assert parent.review_reasons == [reason]


def test_user_prose_correction_keeps_actual_adoption_dependency(lab):
    original = finding(lab, aspects=["interpretations"])
    memory = lab.client.get(lab.root + "/memory").json()
    response = lab.client.post(
        lab.root + "/memory",
        json=op(
            expected_version=memory["version"],
            snapshot_token=memory["snapshot_token"],
            entry_id=original.id,
            action="correct",
            text="Expert-qualified interpretation",
        ),
    )
    assert response.status_code == 200, response.text
    replacement = next(
        entry for entry in response.json()["entries"] if entry["supersedes"] == original.id
    )
    assert replacement["material_dependencies"] == [
        d.model_dump(mode="json") for d in original.material_dependencies
    ]
    change_interpretation(lab)
    assert read(lab.service, lab.owner, lab.research_id, replacement["id"]).pending_impacts


def test_replacement_does_not_need_a_check_against_itself():
    from grammosaic.research.judgment_impacts import project_impacts
    from grammosaic.research.memory_contracts import MemoryEntry

    def record(identity, **kwargs):
        return MemoryEntry(id=identity, kind="evidence", text=identity, **kwargs)

    old = record("original", status="superseded", superseded_by="revision")
    subgroup = record("subgroup", related_record_ids=[old.id])
    revised = record("revision", related_record_ids=[subgroup.id], supersedes=old.id)
    downstream = record("summary", related_record_ids=[subgroup.id])
    entries = [old, subgroup, revised, downstream]
    project_impacts(entries, {})
    assert revised.status == "needs_review"
    assert revised.pending_impacts[0].check_record_id == subgroup.id
    assert not revised.review_reasons
    assert revised.review_summary == ["支撑这项结论的判断仍需复核。"]
    assert [item.trigger_record_id for item in subgroup.pending_impacts] == [revised.id]
    assert [item.trigger_record_id for item in downstream.pending_impacts] == [revised.id]
    project_impacts(entries, {subgroup.id: {revised.id: "retain"}})
    assert all(item.status == "active" for item in [subgroup, revised, downstream])


def test_explicit_null_reuses_dependency_without_transcribing_content_hash(lab):
    previous = finding(lab)
    correction = dict(
        action="correct",
        record_type="finding",
        related_record_ids=previous.related_record_ids,
    )
    updated = record(lab, **correction, supersedes=previous.id, material_dependencies=None)
    assert updated.material_dependencies == previous.material_dependencies
    cleared = record(lab, **correction, supersedes=updated.id, material_dependencies=[])
    assert cleared.material_dependencies == []


@pytest.mark.parametrize(("outcome", "action"), [("revise", "correct"), ("withdraw", "retire")])
def test_recorded_review_reason_follows_its_exact_judgment_change(lab, outcome, action):
    from grammosaic.research.path import read as read_path

    prior = finding(lab, aspects=["scope"])
    group = lab.client.post(lab.root + "/activities", json=op(title="分区核查")).json()
    lab.client.post(lab.root + "/activities/sources", json=op(
        activity_id=group["id"], sources=[{"kind": "record", "id": prior.id}], primary=True,
    )).raise_for_status()
    change_scope(lab)
    (trigger,) = triggers(lab, prior)
    reason = "范围调整后只剩一个地区，无法再比较地区差异。"
    reviewed = record(
        lab, record_type="finding", action=action, supersedes=prior.id,
        related_record_ids=[record(lab).id], summary="收窄原判断" if action == "correct" else "撤回原判断",
        judgment_review=dict(
            reviewed_record_id=prior.id, trigger_record_ids=[trigger], outcome=outcome, reason=reason,
        ),
    )
    path = read_path(lab.service, lab.owner, lab.research_id)
    (edge,) = [item for item in path.edges if item.kind == "revises" and item.target == "finding:" + reviewed.id]
    assert edge.source == "finding:" + prior.id
    assert edge.reason == reason
    catalog = lab.client.get(lab.root + "/history/work").json()
    change = catalog["activities"][0]["reviewed_change"]
    if action == "correct":
        assert change["record_id"] == reviewed.id and change["reason"] == reason
    else:
        assert change is None
        assert all(item["id"] not in {prior.id, reviewed.id} for item in catalog["research_path"]["findings"])


def test_sample_change_projects_expert_correction_to_every_reader(lab):
    from grammosaic.assistant.tasks.memory import snapshot
    from grammosaic.research.memory_contracts import record_reading
    from grammosaic.research.report_judgments import ReportCitation, judgment_updates

    prior = finding(lab, aspects=["scope"])
    group = lab.client.post(lab.root + "/activities", json=op(title="专家核对")).json()
    response = lab.client.post(lab.root + "/activities/sources", json=op(
        activity_id=group["id"], sources=[{"kind": "record", "id": prior.id}], primary=True,
    ))
    assert response.status_code == 200, response.text
    memory = lab.client.get(lab.root + "/memory").json()
    response = lab.client.post(lab.root + "/memory", json=op(
        expected_version=memory["version"], snapshot_token=memory["snapshot_token"],
        entry_id=prior.id, action="correct", text="该判断仅适用于已核对的共同样本。",
    ))
    assert response.status_code == 200, response.text
    correction = next(item["id"] for item in response.json()["entries"] if item["supersedes"] == prior.id)
    citations = [
        ReportCitation(claim_path="p_0000000000000001", record_id=k) for k in (prior.id, correction)
    ]

    def check(pending):
        response = lab.client.get(lab.root + "/history/work")
        assert response.status_code == 200, response.text
        catalog = response.json()
        path = catalog["research_path"]
        findings = {entry["id"] for entry in path["findings"]}
        assert prior.id not in findings and (correction in findings) == (not pending)
        if not pending:
            current = next(entry for entry in path["findings"] if entry["id"] == correction)
            assert current["activity_ids"] == [group["id"]]
        assert (correction in (path["pending_judgments"] or {})) == pending
        change = catalog["activities"][0]["reviewed_change"]
        assert change["record_id"] == correction and change["needs_review"] == pending
        with lab.service.database.session() as session:
            study = session.get(ResearchRecord, lab.research_id)
            entries = snapshot(session, study).entries
            memory = {item.id: record_reading(item) for item in entries}
            assert memory[prior.id] == "history"
            assert memory[correction] == ("pending" if pending else "current")
            notes = {n.record_id: n.model_dump() for n in judgment_updates(citations, entries).values()}
            assert notes[prior.id]["current_id"] == correction
            assert notes[prior.id].get("needs_review", False) == pending
            assert (correction in notes) == pending

    check(False)
    change_scope(lab)
    check(True)
    revised = read(lab.service, lab.owner, lab.research_id, correction)
    (trigger,) = triggers(lab, revised)
    retain(lab, revised, trigger)
    check(False)
