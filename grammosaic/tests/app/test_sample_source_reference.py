"""A question about one frozen source keeps that row and the selected population distinct."""

from collections import Counter
from contextlib import closing

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.actions import read_discussion
from grammosaic.assistant.tasks.context import turn_context
from grammosaic.assistant.tasks.followup import conversation_index
from grammosaic.assistant.tasks.memory import discussion_targets
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.tools.types import Invocation
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.object_facts import common_sample_locator
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.discussion_contracts import CommonSampleReference
from grammosaic.research.evidence_trace import read_original
from grammosaic.research.sample_diagnosis import diagnose_sample
from grammosaic.research.sample_filters import AuditQuery
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample, setup_study
from tests.fixtures.inquiry import ok
from tests.fixtures.workspace import op


def _address(row, column):
    (record,) = row["original"]["materials"][column]["records"]
    return {
        "column_id": column,
        "object_key": record["object_key"],
        "observation_id": record["observation_id"],
        "ordinal": record["location"]["ordinal"],
    }


def test_ask_about_one_record_keeps_notes_and_exact_denominator(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB328"])
    ctx = service, owner, study
    result = ok(
        client.post(
            root + "/exploration/read",
            json={
                "variables": [materials["grambank:GB328"]["id"]],
                "limit": 2,
            },
        )
    )
    ref = result["descriptive"]["sample_ref"]
    rows = diagnose_sample(*ctx, AuditQuery(sample_ref=ref), mount=True)["rows"]
    row = next(r for r in rows if r["language_key"] == "grambank:toho1245")
    (column,) = row["original"]["materials"]
    source = _address(row, column)
    audit = {"by": ["family_root"], "group": [row["family"]]}

    def capture(address, **selection):
        return freeze_reference(
            *ctx,
            CommonSampleReference(
                sample_ref=ref,
                source_record=address,
                **selection,
            ),
        )

    question = "如果只把这条读作未定，会差多少？先试算，不改原判断。"
    state = ok(client.get(root))
    store = TaskStore(service, service.config)
    task = store.command(
        owner,
        study,
        "start",
        StartTask(
            **op(
                expected_version=state["version"],
                question=question,
                references=[
                    dict(
                        kind="common_sample",
                        sample_ref=ref,
                        source_record=source,
                        sample_reading={"audit": audit},
                    )
                ],
            )
        ),
    )
    started = store.get(owner, study, task["id"])
    (snapshot,) = started["references"]
    frozen = snapshot["value"]
    assert "rows" not in frozen["diagnosis"]
    assert ok(client.get(root))["materials"] == state["materials"]
    invocation = Invocation(
        owner, study, started["input"], references=[snapshot], task_id=task["id"]
    )
    (receipt,) = read_discussion(None, invocation)
    frame = turn_context(invocation, started, question, None, {}, [receipt])
    (projected,) = frame["requested_reads"]
    view = projected["data"]["value"]
    observation = view["selected_source"]
    assert observation["raw_code"] == row["original"]["materials"][column]["records"][0]["raw_code"]
    assert "always ordered after the noun" in observation["source_notes"]["comment"]
    assert (observation["selected_candidates"], observation["selected_joint"]) == (1, 1)
    assert view["diagnosis"]["base"]["units"] == len(rows)
    assert view["diagnosis"]["selected"]["units"] == sum(r["family"] == row["family"] for r in rows)
    assert view["count"] == sum(r["usable"] for r in rows)
    assert view["source_record"] == source
    (target,) = cited_objects(receipt, projected["selected_ref"].partition("#")[2])
    assert target.kind == "observation" and target.id == ref
    assert [target] == cited_objects(receipt)
    assert view["source_read"]["arguments"]["target"] == target.model_dump(exclude_none=True)
    assert (
        read_original(*ctx, target).original["value"]["observations"]
        == (frozen["observation_evidence"]["observations"])
    )
    (selected,) = cited_objects(receipt, projected["diagnosis_ref"].partition("#")[2])
    assert (
        selected.kind == "common_sample" and selected.sample_reading.audit.group == audit["group"]
    )
    assert discussion_targets([snapshot])[0] == [target, selected]
    older = common_sample_locator("exploration.sample", frozen)
    assert older["source_read"] == view["source_read"] and "selected_source" not in older
    handles = EvidenceHandles()
    handles.register(receipt)
    encoded = handles.encode_receipt(projected)
    shown = encoded["data"]["value"]
    assert shown["selected_source"] == observation
    assert handles.decode(shown["source_read"]) == view["source_read"]
    with closing(ResearchTools(service, service.config)) as tools:
        assert "workspace.read" in direct_readers(tools.tools, encoded)
        reader = shown["source_read"]
        opened = tools.call(
            tools.begin(owner, study), reader["tool"], handles.decode_inputs(reader["arguments"])
        )
        assert opened.status == "ok", opened.error
        assert (
            opened.data["evidence"]["original"]["value"]["observations"]
            == frozen["observation_evidence"]["observations"]
        )
    free = capture(source)
    assert free["value"]["observation_evidence"]["target"] == target.model_dump(exclude_none=True)
    assert "selected_candidates" not in free["value"]["observation_evidence"]
    with pytest.raises(ConflictError):
        capture(source, sample_reading={"audit": dict(audit, complement=True)})
    with pytest.raises(NotFoundError):
        capture({**source, "ordinal": source["ordinal"] + 1})
    with pytest.raises(ValidationError):
        capture(source, sample_reading={"member_index": 0})


def test_exact_pair_source_keeps_filtered_membership_but_cites_parent(foundation_app):
    society = "dplace:EA015"
    service, owner, study, ref = saved_sample(foundation_app, ["grambank:GB028", society])
    ctx = service, owner, study
    joint = diagnose_sample(*ctx, AuditQuery(sample_ref=ref, audit={"base": "joint"}), mount=True)
    selected = ref + "/exact_glottocode"
    exact = [
        r
        for r in joint["rows"]
        if r["original"]["fixed_match"]["qualification"] == "exact_glottocode"
    ]
    addresses = [_address(r, society) for r in exact]
    outside = next(
        _address(r, society) for r in joint["rows"] if _address(r, society) not in addresses
    )

    def capture(address):
        return freeze_reference(
            *ctx,
            CommonSampleReference(
                sample_ref=selected,
                source_record=address,
            ),
        )

    snapshot = capture(addresses[-1])
    stored = snapshot["value"]
    assert stored["diagnosis"]["base"]["units"] == len(exact) == stored["count"]
    assert stored["observation_evidence"]["target"]["id"] == ref
    assert snapshot["request"]["sample_ref"] == selected
    (selection,) = cited_objects(
        {"tool": "workspace.reference", "data": {"value": snapshot}},
        "/data/value/value/diagnosis/base/units",
    )
    assert selection.id == selected and selection.sample_reading.audit.base == "joint"
    with pytest.raises(ConflictError):
        capture(outside)

    # An observation on the other side of the same table may support several pairs.
    # A row question must preserve their number without turning them into new observations.
    language = "grambank:GB028"
    keys = [_address(r, language) for r in joint["rows"]]
    ((key, count),) = Counter(r["object_key"] for r in keys).most_common(1)
    assert count > 1
    repeated = freeze_reference(
        *ctx,
        CommonSampleReference(
            sample_ref=ref,
            source_record=next(r for r in keys if r["object_key"] == key),
            sample_reading={"audit": {"base": "joint"}},
        ),
    )
    evidence = repeated["value"]["observation_evidence"]
    assert len(evidence["observations"]) == 1
    assert evidence["selected_candidates"] == evidence["selected_joint"] == count


def test_independent_attachments_in_one_selection_do_not_merge_in_history():
    sample = {"sample_ref": "same", "sample_reading": {"audit": {"base": "joint"}}}
    source = {"column_id": "Y", "object_key": "L"}
    readings = [dict(sample, source_record=dict(source, observation_id=i)) for i in ("a", "b")]
    history = [
        dict(
            task_id="study",
            event_id=1,
            kind="message",
            source="user_request",
            text="两次观察有什么不同？",
            common_samples=readings,
        )
    ]
    _, turns, _ = conversation_index(history)
    assert turns[0]["common_samples"] == readings
    focus = dict(
        sample, kind="common_sample", source_record=dict(source, observation_id="a", ordinal=None)
    )
    _, focused, _ = conversation_index(history, references=[focus])
    assert focused[0]["common_samples"] == [readings[0]]
