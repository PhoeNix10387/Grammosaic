"""Only an owner click may retain source contents or attest a personal check."""

import pytest

from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.knowledge import make_run, new_study, note, ok, read, study  # noqa: F401
from tests.fixtures.workspace import op

WORDS = "只保留出处，不要保留原文，也不要标成我已经核对过。"


def _start(f, words=WORDS):
    return writing_task(f.a, f.config, ok(f.a.get(f.root)), words)


def _request(run, name, **args):
    tools, ctx, _ = run
    result = tools.call(ctx, "knowledge." + name, op(**args))
    assert result.status == "ok", result.error
    return result.data["value"]


def _finish(run):
    _, ctx, store = run
    assert store.write(ctx.task_id, ctx.task_generation, "result", dict(
        text="请查看操作范围。", disposition="answer", claims=[],
    ), status="succeeded")
    result = store.get(ctx.owner, ctx.research_id, ctx.task_id)
    return [
        dict(task_id=ctx.task_id, generation=ctx.task_generation, id=item["id"])
        for item in result["result"]["knowledge_confirmations"]
    ]


def _personal(f):
    return ok(f.a.post(f.base + "/find", json=dict(collection="personal")))["items"]


def _submit(f, choice):
    assert ok(f.a.post(f.base + "/confirm", json=choice)) == {"confirmed": True}


def test_a_real_quote_does_not_attest_or_release_source_contents(study):  # noqa: F811
    f = study
    item = note(f)
    run = _start(f)
    args = dict(instruction="只保留出处", entries=[dict(id=item["id"], include="excerpts")])
    for _ in range(2):
        res = _request(run, "retain", **args)
        assert res["confirmation_required"] and not res["applied"]
    res = _request(run, "review", instruction="只保留出处",
                   entries=[dict(id=item["id"], source_indices=[0])])
    assert res["confirmation_required"] and not res["applied"]
    retain, review = _finish(run)
    assert _personal(f) == []
    assert read(f, item)["review"]["checked_sources"] == []
    _, ctx, store = run
    (summary,) = store.summaries(ctx.owner, ctx.research_id)
    left, right = summary.result.knowledge_confirmations
    assert not left.confirmed and not right.confirmed
    assert left.items[0].edition_id == right.items[0].edition_id == item["id"]
    assert "1 处原文" in left.items[0].scope[-1]
    assert "第 1 处依据" in right.items[0].scope[-1]
    for preview in (left.items[0], right.items[0]):
        assert "classes.csv，第 1 条数据，tag 列" in preview.scope[-1]
        assert "unselected-cell" not in str(preview.scope)
    assert not f.b.post(f.base + "/confirm", json=retain).is_success
    other = new_study(f)
    assert not f.a.post(other.base + "/confirm", json=retain).is_success
    for changed in [dict(id="other"), dict(generation=13), dict(entries=[]), dict(action="review")]:
        assert not f.a.post(f.base + "/confirm", json=retain | changed).is_success
    assert _personal(other) == []
    _submit(f, review)
    _submit(f, review)
    assert _personal(f) == []
    assert read(f, item)["review"]["checked_sources"] == [0]
    (after,) = store.summaries(ctx.owner, ctx.research_id)
    assert [i.confirmed for i in after.result.knowledge_confirmations] == [False, True]
    assert after.version > summary.version
    _submit(f, retain)
    _submit(f, retain)
    (kept,) = _personal(other)
    assert read(other, kept)["sources"][0]["excerpt"] == "kin"
    (done,) = store.summaries(ctx.owner, ctx.research_id)
    assert all(i.confirmed for i in done.result.knowledge_confirmations)


@pytest.mark.parametrize("include", ["locations", "note"])
def test_ordinary_scope_uses_the_existing_user_instruction(study, include):  # noqa: F811
    f = study
    item = note(f)
    instruction = "请仅留下出处" if include == "locations" else "请留下这条笔记和出处"
    run = _start(f, instruction)
    result = _request(
        run, "retain", instruction=instruction, entries=[dict(id=item["id"], include=include)]
    )
    assert not result.get("confirmation_required")
    kept = read(f, _personal(f)[0])
    assert kept["retention"] == include and "excerpt" not in kept["sources"][0]
    assert (kept["statement"] == "entry-note") == (include == "note")


def test_code_output_is_a_file_even_when_the_command_says_note(study):  # noqa: F811
    f = study
    item, _ = make_run(f)
    run = _start(f)
    for program in [False, True]:
        res = _request(run, "retain", instruction="只保留出处", entries=[dict(
            id=item["id"], include="note", scripts=program,
            input_files=["links.csv"] if program else [],
        )])
        assert res["confirmation_required"]
    simple, extra = _finish(run)
    assert not _personal(f)
    _, ctx, store = run
    a, b = store.summaries(ctx.owner, f.id)[0].result.knowledge_confirmations
    assert "完整编码表" in str(a.items[0].scope) and "脚本" not in str(a.items[0].scope)
    assert "脚本" in str(b.items[0].scope) and "links.csv" in str(b.items[0].scope)
    _submit(f, simple)
    kept = read(f, _personal(f)[0])
    assert kept["table"]["rows"] == item["row_count"]
    recipe = kept["table"]["recipe"]
    assert not recipe["scripts_available"] and not any(x["available"] for x in recipe["inputs"])
    assert simple["id"] != extra["id"]


def test_cannot_copy_personal_excerpts_after_withdrawal(study):  # noqa: F811
    f = study
    item = note(f)
    (kept,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=item["id"], include="excerpts")]))
    )
    other = new_study(f)
    run = _start(other, "请将这版笔记连同原文另存到本研究。")
    result = _request(run, "copy", instruction="连同原文另存到本研究", id=kept["id"])
    assert result["confirmation_required"]
    (choice,) = _finish(run)
    ok(f.a.post(f.base + "/withdraw", json=op(id=kept["id"])))
    assert not f.a.post(other.base + "/confirm", json=choice).is_success
    assert not ok(f.a.post(other.base + "/find", json={}))["items"]


def test_applied_locations_replace_only_the_same_retention_offer(study):  # noqa: F811
    f = study
    item = note(f)
    run = _start(f)
    _request(run, "retain", instruction="只保留出处",
             entries=[dict(id=item["id"], include="excerpts")])
    _request(run, "review", instruction="只保留出处",
             entries=[dict(id=item["id"], source_indices=[0])])
    _request(run, "retain", instruction="只保留出处",
             entries=[dict(id=item["id"], include="locations")])
    (choice,) = _finish(run)
    _, ctx, store = run
    (remaining,) = store.summaries(ctx.owner, f.id)[0].result.knowledge_confirmations
    assert remaining.id == choice["id"] and remaining.action == "review"
    (kept,) = _personal(f)
    saved = read(f, kept)
    assert saved["retention"] == "locations" and "excerpt" not in saved["sources"][0]


def test_confirmation_identifies_the_personal_predecessor_and_rechecks_it(study):  # noqa: F811
    f = study
    item = note(f)
    (prev,) = ok(f.a.post(f.base + "/retain", json=op(entries=[dict(
        id=item["id"], include="note",
    )])))
    run = _start(f, "保留原文")
    for revises in [None, prev["id"]]:
        _request(run, "retain", instruction="保留原文",
                 entries=[dict(id=item["id"], include="excerpts", revises=revises)])
    _, edit = _finish(run)
    _, ctx, store = run
    new, revision = store.summaries(ctx.owner, f.id)[0].result.knowledge_confirmations
    assert "另存" in new.items[0].scope[0]
    scope = revision.items[0].scope
    assert prev["title"] in scope[0] and "修订" in scope[0] and "第 1 版" in scope[0]
    assert "classes.csv" in scope[-1]
    ok(f.a.post(f.base + "/retain", json=op(entries=[dict(
        id=item["id"], include="note", revises=prev["id"],
    )])))
    assert f.a.post(f.base + "/confirm", json=edit).status_code == 409
    assert not store.summaries(ctx.owner, f.id)[0].result.knowledge_confirmations[1].confirmed


def test_unretained_inputs_are_never_offered_for_another_copy(study):  # noqa: F811
    f = study
    item, _ = make_run(f)
    (prev,) = ok(f.a.post(f.base + "/retain", json=op(entries=[dict(
        id=item["id"], include="note",
    )])))
    other = new_study(f)
    copied = ok(f.a.post(other.base + "/copy", json=op(id=prev["id"])))
    tools, ctx, store = _start(other, "连同输入表一起存入个人库")
    result = tools.call(ctx, "knowledge.retain", op(
        instruction="连同输入表一起存入个人库",
        entries=[dict(id=copied["id"], include="note", input_files=["links.csv"])],
    ))
    assert result.status != "ok" and "没有保存" in str(result.error)
    with f.service.database.session() as session:
        assert not session.get(TaskRow, ctx.task_id).payload.get("knowledge_pending")


@pytest.mark.parametrize("change", ["withdrawn", "generation"])
def test_pending_choice_cannot_cross_a_replaced_task(study, change):  # noqa: F811
    f = study
    item = note(f)
    run = _start(f)
    _request(run, "review", instruction="只保留出处",
             entries=[dict(id=item["id"], source_indices=[0])])
    (choice,) = _finish(run)
    with f.service.database.session() as session:
        t = session.get(TaskRow, choice["task_id"])
        if change == "withdrawn":
            t.payload = {**t.payload, "withdrawn": True}
        else:
            t.generation += 1
        session.commit()
    assert not f.a.post(f.base + "/confirm", json=choice).is_success
    assert not read(f, item)["review"]["checked_sources"]
