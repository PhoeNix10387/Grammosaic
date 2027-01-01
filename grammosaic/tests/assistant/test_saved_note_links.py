"""A save receipt can open the exact edition, without becoming an additional reading."""

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import evidence_links
from grammosaic.assistant.workflows.runner import Decision, ResearchAgent
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.objects import RecordTarget
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.assistant.tools import call
from tests.fixtures.knowledge import entry, new_study, note, ok, save, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op


def test_annotation_opens_from_either_save_alias_after_a_later_revision(study):
    f = study
    file = upload(f, "language,tag\nA,kin\n")
    location = dict(kind="upload", id=file["id"], row_indices=[0], column="tag")
    tools, ctx, store = writing_task(f.a, f.config, ok(f.a.get(f.root)), question="Save a note.")
    try:
        draft = entry(location)
        result = call(tools, ctx, "knowledge.save", **op(entries=[draft]))
        (item,) = result.data["value"]["items"]
        agent = ResearchAgent(tools, ctx)
        alias = agent.handles.references[result.result_ref]
        exact = alias + "#/data/value/items/0"
        step = {"kind": "answer", "text": f"[笔记]({alias}) [此条]({exact})"}
        answer = agent.apply(Decision(step=step))
        assert store.write(ctx.task_id, ctx.task_generation, "result", answer, status="succeeded")
        agent.handles.locations.clear()
        save(f, entry(location, statement="Revised note", revises=item["id"]))
        for task in (
            store.get(f.owner, f.id, ctx.task_id, include_products=True),
            *store.list(f.owner, f.id),
        ):
            links = task["reply_links"]
            assert links[alias] == links[exact]
            target = links[alias]["location"]
            assert RecordTarget.model_validate(target) == RecordTarget.model_validate(
                item["target"]
            )
        trace = ok(f.a.post(f.root + "/evidence/trace", json=target))
        assert trace["original"]["text"] == draft["statement"]
        assert trace["original"]["reading"]["revision"] == 1
        assert f.b.post(f.root + "/evidence/trace", json=target).status_code == 404
        assert not cited_objects(result.model_dump(mode="json"), "/data/value/items/0")
    finally:
        tools.close()


def test_only_live_unambiguous_study_targets_are_offered(study):
    f = study
    first, second = save(
        f, *(dict(kind="criterion", statement=name, title=name) for name in ("first", "second"))
    )
    other = note(new_study(f))
    handles, receipts = EvidenceHandles(), {}

    def register(*items, status="ok", research=f.id):
        ref = "result:" + str(len(receipts) + 1)
        receipts[ref] = dict(
            tool="knowledge.save",
            research_id=research,
            result_ref=ref,
            status=status,
            data={"value": {"items": list(items)}},
        )
        handles.register(receipts[ref])

    register(first, second)
    register(other)
    register(dict(first, collection="personal"))
    register(dict(first, target=second["target"]))
    register(first, status="error")
    register(first, research="another")
    register(dict(first, id="removed", target={"kind": "knowledge", "id": "removed"}))
    register(first)
    addresses = [
        "E1",
        "E1#/data/value/items",
        "E1#/data/value/items/1",
        "E1#/data/value/items/01",
        "E1#/data/value/items/2",
        "E1#/data/value/items/0/missing",
        "E1#/input",
        "E2",
        "E3",
        "E4",
        "E5",
        "E6",
        "E7",
        "E8",
        "E9",
    ]
    text = " ".join(f"[Note]({href})" for href in addresses)
    links = evidence_links(f.id, text, handles, receipts.get, service=f.service)
    assert set(links) == {"E1#/data/value/items/1", "E8"}
    assert links["E1#/data/value/items/1"]["location"] == second["target"]
    assert links["E8"]["location"] == first["target"]
    receipts.clear()
    assert not evidence_links(f.id, text, handles, receipts.get, service=f.service)
