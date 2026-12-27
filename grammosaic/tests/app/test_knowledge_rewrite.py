"""Adoption is scoped by question, purpose and exact edition across a message rewrite."""

import pytest

from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.knowledge import baseline, coding, command, ok, question
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op


@pytest.mark.parametrize("later_choice", [False, True])
def test_rewrite_resolves_only_adoptions_of_the_withdrawn_edition(study, later_choice):
    f = study
    q, other = question(f, "是否同类？"), question(f, "是否同组？")
    old = baseline(f)

    def adopt(*args, **kwargs):
        return ok(f.a.post(f.base + "/adopt", json=command(*args, **kwargs)))

    def choices():
        return {
            (question["id"], item["decision"]["purpose"]): item["id"]
            for question in ok(f.a.get(f.base + "/choices"))["questions"]
            for item in question["uses"]
        }

    previous = adopt(q, old)
    independent = adopt(other, old)
    separate = adopt(q, old, purpose="例外核查")
    initial = choices()
    host, ctx, store = writing_task(f.a, f.config, ok(f.a.get(f.root)), "请记录改订的两条编码。")
    table = coding(
        dict(
            kind="manual", records=[dict(language=str(i), category="N", why="B") for i in range(2)]
        )
    )
    result = host.call(ctx, "knowledge.save", op(entries=[table]))
    assert result.status == "ok", result.error
    (item,) = result.data["value"]["items"]
    new = adopt(q, item, previous)
    if later_choice:
        final = adopt(q, old, new)
    message = next(
        t.editable_message for t in store.summaries(f.owner, f.id) if t.id == ctx.task_id
    )
    request = op(event_id=message.event_id, text="只复核资料。")
    endpoint = f.root + "/messages/replace"
    response = f.a.post(endpoint, json=request)
    if later_choice:
        assert response.status_code == 409 and "比较分组" in response.text
        assert choices() == {**initial, (q["id"], "比较分组"): final["id"]}
        assert f.a.get(f.base + "/editions/" + item["id"]).is_success
        return
    assert response.status_code == 202, response.text
    assert f.a.post(endpoint, json=request).json()["id"] == response.json()["id"]
    assert f.a.get(f.base + "/editions/" + item["id"]).status_code == 404
    assert (
        choices()
        == initial
        == {
            (q["id"], "比较分组"): previous["id"],
            (other["id"], "比较分组"): independent["id"],
            (q["id"], "例外核查"): separate["id"],
        }
    )
    # check_choice reads every previous edition of this purpose.
    released = adopt(q, None, previous)
    assert choices()[(q["id"], "比较分组")] == released["id"]
