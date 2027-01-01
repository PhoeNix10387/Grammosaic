"""An archived reading stays shared when one question changes its adopted population."""

import re
from types import SimpleNamespace

import pytest

from grammosaic.app.reports import read_report
from grammosaic.assistant.tasks.discussion_scope import DiscussionScope, inquiry_readers
from grammosaic.assistant.tasks.memory import MemoryRead, current_memory, read_memory
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.research.report_evidence import published_link_labels, report_link_labels
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import answers, decide, ok, save
from tests.fixtures.workspace import op

GENERATE = "workspace.report.generate"


def writer(tools, ctx, store):
    def write(name, **args):
        result = tools.call(ctx, name, args)
        assert result.status == "ok", result.error
        if name not in ("research.record.save", GENERATE):
            assert store.write(
                ctx.task_id,
                ctx.task_generation,
                "tool_completed",
                {},
                artifact=result.model_dump(mode="json"),
            )
        return result

    return write


def test_sample_handles_leave_source_identifiers_literal():
    handles = EvidenceHandles()
    handles.locations["E1"] = "result:example"
    source = dict(column_id="a", object_key="E1", observation_id="result:example")
    args = dict(target=dict(kind="observation", id="sample:frozen", source_record=source))
    encoded = handles.encode(args)
    assert encoded["target"] == dict(kind="observation", id="sample.1", source_record=source)
    assert handles.decode_inputs(encoded) == handles.decode(encoded) == args


def test_inquiry_accepts_definition_handles_without_reconstructing_pointers():
    from grammosaic.assistant.tools.native_schema import function_parameters, model_parameters
    from grammosaic.research.inquiry import SaveInquiry

    schema = model_parameters(SaveInquiry)
    exposed = function_parameters(schema, strict=False)
    description = exposed["$defs"]["DirectOriginal"]["properties"]["id"]["description"]
    assert "definition_ref" in description and "source_ref" in description
    assert "description" not in schema["$defs"]["DirectOriginal"]["properties"]["id"]
    handles = EvidenceHandles()
    handles.register({
        "tool": "variables.read", "result_ref": "result:measurement", "status": "ok",
        "data": {"items": [{"label": "first"}, {"label": "second"}]},
    })
    content = {"evidence_uses": [
        {"target": {"kind": "measurement", "id": "E1.definition2"}, "purpose": "E1.definition2"},
        {"target": {"kind": "measurement", "id": "field", "version": "saved"}},
    ]}
    left, right = handles.decode_inputs(content)["evidence_uses"]
    assert left == {
        "target": {"kind": "measurement", "id": "result:measurement", "pointer": "/data/items/1"},
        "purpose": "E1.definition2",
    }
    assert right == content["evidence_uses"][1]


def test_only_the_unspecified_direct_measurement_needs_a_location():
    from grammosaic.errors import InvalidInputError
    from grammosaic.research.question_evidence import QuestionEvidence, validate_evidence_uses

    previous = QuestionEvidence(
        target={"kind": "passage", "id": "result:prior", "pointer": "/data/items/0"},
        purpose="Already cited.",
    )
    missing = QuestionEvidence(
        target={"kind": "measurement", "id": "source:variable"},
        purpose="Check the exact definition.",
    )
    with pytest.raises(InvalidInputError, match="第 2 项.*definition_ref.*version"):
        validate_evidence_uses(
            None, SimpleNamespace(owner_id="owner", id="research"), [previous, missing], [previous],
        )


def test_different_original_observations_of_one_sample_reopen_in_graph_and_report(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["wals:81A"])
    column = materials["wals:81A"]["id"]
    data = ok(client.post(root + "/exploration/read", json={"variables": [column], "limit": 10}))
    rows = [row for row in data["observations"] if row["status"] == "usable"][:2]
    sample = data["descriptive"]["sample_ref"]
    uses = []
    for row in rows:
        source = {k: row[k] for k in ("object_key", "observation_id", "ordinal")}
        source["column_id"] = row.get("column_id") or row["variable_id"]
        target = dict(kind="observation", id=sample, source_record=source)
        uses.append(dict(target=target, role="check", purpose="核对原始记录"))
    content = dict(kind="question", text="原始记录如何编码？", evidence_uses=uses)
    question = save(client, root, content)
    inquiry = dict(focus=question["id"], evidence_uses=question["content"]["evidence_uses"])
    scope = DiscussionScope.resolve({}, {})
    scope.include_question(inquiry)
    left, right = scope.targets
    assert not left.overlaps(right)
    handles = EvidenceHandles()
    assert [t.id for t in scope.encoded(handles).targets] == ["sample.1", "sample.1"]
    readers = handles.encode(inquiry_readers(inquiry))["evidence_uses"]
    tools, ctx, store = writing_task(client, service.config, ok(client.get(root)))
    write = writer(tools, ctx, store)
    try:
        refs = []
        for use, original in zip(readers, rows, strict=True):
            read = use["read"]
            args = handles.decode_inputs(read["arguments"])
            result = write(read["tool"], **args)
            observation, = result.data["evidence"]["original"]["value"]["observations"]
            assert observation["observation_id"] == original["observation_id"]
            refs.append(result.result_ref)
        saved = write("research.record.save", **op(
            title="原件核对", basis="source", record_type="finding",
            summary="两条记录有各自的来源。", content="这里核对了两条语序观察。",
            evidence_refs=refs,
        ))
        record = saved.data["value"]["id"]
        decide(client, root, "apply", question_id=question["id"], record_id=record)
        doc = draft(refs[0])
        doc["blocks"][0]["claims"][0].update(
            evidence_refs=refs, judgment_uses=[dict(record_id=record, question_id=question["id"])]
        )
        rid = write(GENERATE, report=doc).data["value"]["report_id"]
        write("workspace.report.read", report_id=rid, reading="body")
        write(GENERATE, report_id=rid, complete=True)
        claims = [
            dict(text=row["name"] or row["object_id"], basis="source",
                 evidence_refs=[ref], qualification="")
            for row, ref in zip(rows, refs, strict=True)
        ]
        assert store.write(
            ctx.task_id, ctx.task_generation, "result",
            {"text": "两份原件已核对。", "disposition": "answer", "claims": claims},
            status="succeeded",
        )
    finally:
        tools.close()
    graph = ok(client.get(root + "/history/work"))["inquiry"]
    node, = graph["findings"]
    assert node["readings"] == [t.model_dump(mode="json") for t in scope.targets]
    edition = read_report(service, owner, study, rid)
    assert "原资料记载" in edition.html
    with service.database.session() as session:
        labels = published_link_labels(session, study, rid)
        research = service.owned(session, owner, study)
        for index, target in enumerate(scope.targets):
            memory = read_memory(session, research, MemoryRead(targets=[target]))
            assert [r.id for r in memory.entries if r.id.startswith("task:")] == [
                f"task:{ctx.task_id}:claim:{index}"
            ]
    for target, row in zip(scope.targets, rows, strict=True):
        assert labels(target) == report_link_labels(edition.materials)(target)
        assert (row["name"] or row["object_id"]) in labels(target)
    focus = DiscussionScope([right], set(), {right.id}, False)
    selected = current_memory(service, owner, study, None, [], scope=focus)
    assert [r["id"] for r in selected["entries"] if r["id"].startswith("task:")] == [
        f"task:{ctx.task_id}:claim:1"
    ]


def test_two_questions_one_shared_estimate_and_an_unchanged_report(foundation_app):
    client, service = foundation_app
    ids = ["grambank:GB043", "dplace:EA076"]
    study, root, owner, materials = setup_study(client, service, ids)
    outcome, group = (materials[k]["id"] for k in ids)
    original = materials[ids[1]]["adoption"]
    target = dict(
        outcome_id=outcome,
        category="GB043-1",
        contrast=dict(column=group, reference="EA076-7", comparison="EA076-1"),
    )

    def form(**args):
        use = dict(label="语言等权差值", material_ids=[outcome, group], **target)
        body = dict(mode="freeze", uses=[use], **args)
        return ok(client.post(root + "/samples/form", json=body))["joint"]

    ref = form()["sample_ref"]
    analysis = ok(
        client.post(root + "/analyses", json=op(title="共同差值", common_sample_refs=[ref]))
    )

    def bind(text, adoption=original, previous=None):
        return save(
            client,
            root,
            dict(
                kind="question",
                text=text,
                uses=[dict(analysis_id=analysis["id"], purpose=text)],
                material_uses=[
                    dict(adoption=materials[ids[0]]["adoption"], purpose="结局"),
                    dict(adoption=adoption, purpose="分组"),
                ],
            ),
            previous,
        )

    left, right = bind("重复计数"), bind("精确配对")
    tools, ctx, store = writing_task(client, service.config, ok(client.get(root)))

    write = writer(tools, ctx, store)

    try:
        read = write(
            "exploration.sample",
            sample_ref=ref,
            view="members",
            limit=12,
            weighting="equal_language",
            estimate=dict(target, search="Shoshoni"),
        )
        estimate = read.data["value"]["estimate"]
        assert estimate["estimate"] == pytest.approx(0.02895302730264835)
        member = read.data["value"]["members"][3]
        location = read.result_ref + "#/data/value/"
        shared = write(
            "research.record.save",
            **op(
                title="共同回答",
                basis="inference",
                record_type="finding",
                judgment_kind="interpretation",
                scope_basis="current",
                summary="语言等权后相差约 2.90 个百分点。",
                content="该差值按完整配对内每种语言等权计算。",
                evidence_refs=[location + "estimate/estimate"],
            ),
        )
        identity = shared.data["value"]["id"]
        followup = ok(
            client.post(
                root + "/records",
                json=op(
                    title="后续判断",
                    basis="inference",
                    record_type="finding",
                    judgment_kind="interpretation",
                    scope_basis="current",
                    summary="差值方向为正。",
                    content="语言等权时差值方向为正。",
                    related_record_ids=[identity],
                ),
            )
        )["id"]
        for question in (left, right):
            for record in (identity, followup):
                decide(client, root, "apply", question_id=question["id"], record_id=record)

        def claim(question, record, text, use="current"):
            reference = shared.result_ref if record == identity else location + "estimate/estimate"
            return dict(
                draft(reference)["blocks"][0]["claims"][0],
                text=text,
                judgment_uses=[dict(record_id=record, question_id=question["id"], use=use)],
            )

        doc = draft(shared.result_ref)
        doc["blocks"][0]["claims"] = [
            claim(left, identity, "重复计数问题采用语言等权的差值。"),
            claim(right, identity, "精确配对问题采用同一差值。"),
            claim(left, followup, "重复计数问题中，差值方向为正。"),
            claim(right, followup, "精确配对问题中，原范围的差值为正。"),
            claim(left, identity, "此前重复计数问题采用该解释。", "historical"),
            dict(
                draft(location + "estimate/groups/1/weighted_numerator")["blocks"][0]["claims"][0],
                text="完整样本的事件、分母及 Shoshoni 的一条贡献。",
                evidence_refs=[
                    location + p
                    for p in (
                        "estimate/groups/1/weighted_numerator",
                        "estimate/groups/1/weight_denominator",
                        "members/3/weight",
                    )
                ],
            ),
        ]
        rid = write(GENERATE, report=doc).data["value"]["report_id"]
        write("workspace.report.read", report_id=rid, reading="body")
        write(GENERATE, report_id=rid, complete=True)
    finally:
        tools.close()
    delivered = read_report(service, owner, study, rid)

    def check(affected):
        inquiry = ok(client.get(root + "/history/work"))["inquiry"]
        assert inquiry.get("pending_questions", []) == ([left["id"]] if affected else [])
        assert len(inquiry["analyses"]) == 1
        for item in (left, right):
            state = answers(client, root, item["id"])
            status = "pending" if affected and item == left else "current"
            assert {state[r]["status"] for r in (identity, followup)} == {status}
        preview = ok(client.get(root + "/reports/" + rid))
        updates = ok(client.get(root + f"/reports/{rid}/judgments"))
        assert preview["html"] == delivered.html
        assert preview.get("affected_passages", {}) == updates
        claims = delivered.materials.narrative["blocks"][0]["claims"]
        assert set(updates) == ({claims[0]["id"], claims[2]["id"]} if affected else set())

    def working_copy(codes):
        body = op(material_id=group, included_codes=codes)
        result = ok(client.post(root + "/materials/categories", json=body))
        return next(m["adoption"] for m in result["materials"] if m["id"] == group)

    check(False)
    limited = working_copy(["EA076-1", "EA076-7"])
    check(False)
    left = bind("重复计数", limited, left)
    check(True)
    assert form(question_id=left["id"])["members"] == 329
    assert form(question_id=right["id"])["sample_ref"] == ref
    working_copy(None)
    check(True)

    reopened = read_report(service, owner, study, rid)
    assert reopened.materials == delivered.materials
    positions = {}
    for entry in reopened.materials.model_dump(mode="json")["evidence"]:
        for source in entry["workbench_objects"]:
            if source["kind"] != "common_sample":
                continue
            trace = ok(client.post(root + "/evidence/trace", json=source))["original"]
            assert trace["count"] == 530
            assert trace["estimate"]["estimate"] == estimate["estimate"]
            selection = source["sample_reading"]["estimate"]
            if selection.get("parent_index") is None:
                positions[selection["part"]] = trace["estimate"]["selected_rows"]
            else:
                assert selection["parent_index"] == member["parent_index"]
                assert (
                    trace["source_records"][group]["observation_id"]
                    == member["observation_ids"][group]
                )
                positions["contributor"] = len(trace["members"])
    assert positions == dict(compared=329, comparison_event=29, comparison=85, contributor=1)

    # Reviewing the local choice clears its support chain, but a correction to
    # the shared original still reaches both questions independently.
    current = answers(client, root, left["id"])[identity]
    decide(
        client,
        root,
        "retain",
        question_id=left["id"],
        record_id=identity,
        previous_id=current["decision_id"],
        addressed=[current["causes"][0]["id"]],
    )
    check(False)
    event = decide(client, root, "correct_fact", source=dict(kind="common_sample", id=ref))
    for item in (left, right):
        state = answers(client, root, item["id"])
        assert [cause["id"] for cause in state[identity]["causes"]] == [event["id"]]
        assert state[followup]["status"] == "pending"


@pytest.fixture
def direct_sample(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB043", "dplace:EA076"])
    outcome = materials["grambank:GB043"]["id"]
    group = materials["dplace:EA076"]["id"]
    selection = dict(
        outcome_id=outcome,
        category="GB043-1",
        contrast=dict(column=group, reference="EA076-7", comparison="EA076-1"),
    )

    def choose(column, codes):
        body = op(material_id=column, included_codes=codes)
        value = ok(client.post(root + "/materials/categories", json=body))
        return next(m["adoption"] for m in value["materials"] if m["id"] == column)

    def assign(adoption, previous=None):
        return save(
            client,
            root,
            dict(
                kind="question",
                text="哪两类社会之间可比较？",
                material_uses=[dict(adoption=adoption, purpose="分组")],
            ),
            previous,
        )

    question = assign(materials["dplace:EA076"]["adoption"])
    recipe = dict(label="两组", material_ids=[outcome, group], **selection)
    plan = ok(client.post(root + "/samples/form", json=dict(
        mode="freeze", uses=[recipe], question_id=question["id"]
    )))
    tools, ctx, store = writing_task(client, service.config, ok(client.get(root)))
    write = writer(tools, ctx, store)
    try:
        options = dict(
            sample_ref=plan["joint"]["sample_ref"], view="members", limit=1,
            weighting="equal_language", estimate=selection,
        )

        def address(**kw):
            return write("exploration.sample", **options, **kw).result_ref + "#/data/value/estimate"

        location = address()
        bound = address(design=dict(design_ref=plan["design_ref"], use="两组"))
        doc = draft(location)
        doc["blocks"][0]["claims"][0].update(
            basis="program_fact", scope_basis="current", text="两组的加权比例不同。"
        )

        def sample_report(*refs):
            claim = dict(doc["blocks"][0]["claims"][0], evidence_refs=list(refs))
            return dict(doc, blocks=[{"kind": "paragraph", "claims": [claim]}])

        def verify_rejected(*, code="EA076-7", **kw):
            failed = tools.call(ctx, GENERATE, kw)
            assert failed.status != "ok", failed.data
            assert re.search(r"p_[0-9a-f]{16}", str(failed.error)) and code in str(failed.error), (
                failed.error
            )

        yield SimpleNamespace(
            client=client,
            service=service,
            root=root,
            owner=owner,
            study=study,
            outcome=outcome,
            group=group,
            question=question,
            assign=assign,
            choose=choose,
            write=write,
            location=location,
            bound=bound,
            doc=doc,
            sample_report=sample_report,
            verify_rejected=verify_rejected,
        )
    finally:
        tools.close()


def test_explicit_current_sample_excludes_a_group_at_draft_or_delivery(direct_sample):
    f = direct_sample
    rid = f.write(GENERATE, report=f.doc).data["value"]["report_id"]
    f.write("workspace.report.read", report_id=rid, reading="body")
    restricted = f.choose(f.group, ["EA076-1"])
    f.verify_rejected(report=f.doc)
    f.verify_rejected(report=f.sample_report(f.location, f.location))
    f.verify_rejected(report_id=rid, complete=True)
    assert read_report(f.service, f.owner, f.study, rid).publication == "draft"

    # A question can still use its own explicit adoption. Its current version matters.
    scoped = f.sample_report(f.bound + "/estimate")
    f.write(GENERATE, report=scoped)
    f.assign(restricted, f.question)
    f.verify_rejected(report=scoped)

    # A single group's event and an explicit comparison across scopes are not both groups.
    retained = f.location + "/groups/1/weighted_numerator"
    f.write(GENERATE, report=f.sample_report(retained))
    f.write(GENERATE, report=f.sample_report(retained, f.location))
    f.choose(f.group, ["EA076-7", "EA076-1"])
    f.choose(f.outcome, ["GB043-0"])
    f.verify_rejected(report=f.doc, code="GB043-1")


def test_sample_scope_edit_keeps_the_original_reading(direct_sample):
    f = direct_sample
    rid = f.write(GENERATE, report=f.doc).data["value"]["report_id"]
    f.choose(f.group, ["EA076-1"])
    path = read_report(f.service, f.owner, f.study, rid).materials.narrative["blocks"][0]["claims"][
        0
    ]["id"]
    revision = f.write(
        GENERATE,
        report_id=rid,
        text_edits=[dict(claim_path=path, before="两组", after="原样本中两组")],
        citation_edits=[dict(claim_path=path, scope_basis="frozen")],
    ).data["value"]["report_id"]
    f.write("workspace.report.read", report_id=revision, reading="body")
    f.write(GENERATE, report_id=revision, complete=True)
    for report_id, scope in ((rid, "current"), (revision, "frozen")):
        report = read_report(f.service, f.owner, f.study, report_id)
        claim = report.materials.narrative["blocks"][0]["claims"][0]
        assert claim["scope_basis"] == scope and claim["evidence_refs"] == [f.location]


def test_direct_scope_change_after_delivery_reopens_only_the_current_claim(direct_sample):
    f = direct_sample
    doc = f.sample_report(f.location)
    doc["blocks"][0]["claims"].append(dict(f.doc["blocks"][0]["claims"][0], scope_basis="frozen"))
    rid = f.write(GENERATE, report=doc).data["value"]["report_id"]
    f.write("workspace.report.read", report_id=rid, reading="body")
    f.write(GENERATE, report_id=rid, complete=True)
    path = read_report(f.service, f.owner, f.study, rid).materials.narrative["blocks"][0]["claims"][
        0
    ]["id"]
    url = f.root + "/reports/" + rid
    before = ok(f.client.get(url))
    primary = dict(report_id=rid, expected=None, maintain=True)
    ok(f.client.put(f.root + "/reports/primary", json=primary))
    proposal = f.write(
        GENERATE,
        report_id=rid,
        suggestion="明确两组的比例口径。",
        text_edits=[dict(claim_path=path, before="两组", after="这两组")],
    ).data["value"]["report_id"]
    f.choose(f.group, ["EA076-1"])
    change = ok(f.client.get(url + "/judgments"))
    assert set(change) == {path} and change[path]["status"] == "review"
    assert "EA076-7" in change[path]["evidence_changes"][0]["reason"]
    preview = ok(f.client.get(url))
    assert preview["html"] == before["html"] and preview["affected_passages"] == change
    failed = f.client.post(url + "/decision", json=dict(report_id=proposal, decision="accept"))
    assert failed.status_code == 409 and "EA076-7" in failed.text
    f.choose(f.group, None)
    assert ok(f.client.get(url + "/judgments")) == {}


def test_exploration_cell_carries_the_same_adopted_categories(direct_sample):
    f = direct_sample
    result = f.write("exploration.read", query=dict(variables=[f.group, f.outcome], limit=1))
    cells = result.data["value"]["descriptive"]["pair"]["cells"]
    index = next(i for i, cell in enumerate(cells) if cell["row"] == "EA076-7" and cell["weight"])
    ref = result.result_ref + f"#/data/value/descriptive/pair/cells/{index}/row_proportion"
    doc = f.sample_report(ref)
    f.write(GENERATE, report=doc)
    f.choose(f.group, ["EA076-1"])
    f.verify_rejected(report=doc)


def test_missing_question_binding_only_affects_its_current_passage(direct_sample, monkeypatch):
    from grammosaic.errors import NotFoundError
    from grammosaic.research import comparison_binding

    f = direct_sample
    doc = f.sample_report(f.bound)
    doc["blocks"][0]["claims"].append(f.doc["blocks"][0]["claims"][0])
    rid = f.write(GENERATE, report=doc).data["value"]["report_id"]
    f.write("workspace.report.read", report_id=rid, reading="body")
    f.write(GENERATE, report_id=rid, complete=True)
    path = read_report(f.service, f.owner, f.study, rid).materials.narrative["blocks"][0]["claims"][
        0
    ]["id"]
    url = f.root + "/reports/" + rid
    before = ok(f.client.get(url))

    def unavailable(*_):
        raise NotFoundError("This question is no longer available.")

    monkeypatch.setattr(comparison_binding, "current_question", unavailable)
    preview = ok(f.client.get(url))
    assert preview["html"] == before["html"]
    changes = preview["affected_passages"]
    assert set(changes) == {path} and changes[path]["status"] == "unresolved"
    assert ok(f.client.get(url + "/judgments")) == changes
    ok(f.client.get(f.root + "/history/work"))
    f.verify_rejected(report=doc, code="暂时无法核对")
