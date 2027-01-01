"""Answer evidence can be recognized without opening each of the cited results."""

from sqlalchemy import event

from grammosaic.research.answer_readings import reading_headers
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.knowledge import new_study, receipt, study  # noqa: F401


def _reading(f, name, value, **kwargs):
    return dict(
        tool="data.connections", result_ref="result:" + name, research_id=f.id, status="ok",
        data={"value": value},
    ) | kwargs


def _answer(f, task, locations, **rendered):
    with f.service.database.session() as session:
        row = session.get(TaskRow, task)
        row.payload = dict(
            row.payload, result={"text": "Answer", **rendered},
            citation_locations={"selected": locations},
        )
        session.commit()
    return RecordTarget(kind="task", id=task)


def test_answer_names_exact_observations_and_retains_distinct_locations(study):  # noqa: F811
    f = study
    obj = {"object_id": "grambank:kamb1299", "name": "Kambera"}
    items = [
        dict(
            measurement_id="grambank:" + name, name=name, object_id=obj["object_id"],
            observations=[
                dict(observation_id="same", source_location={"ordinal": n}, raw_value="private")
                for n in rows
            ],
        )
        for name, rows in (("GB328", (10, 11)), ("GB327", (18,)))
    ]
    features = _reading(f, "g", dict(kind="object_features", summary={"object": obj}, items=items))
    wals = _reading(f, "w", dict(
        kind="observation", source_location={"source": {"source": "wals"}},
        language={"language_id": "kam", "name": "Kambera"},
        observation=dict(observation_id="90A-kam", language_id="kam", variable_id="90A"),
    ))
    definition = _reading(f, "m", {}, tool="variables.read", data={"items": [
        {"measurement": {"id": "grambank:GB327"}, "definition": {"name": "Definition"}},
    ]})
    task = receipt(f, features, wals, definition)
    targets = [
        dict(kind="observation", id="result:g", pointer=f"/data/value/items/{i}/observations/{j}")
        for i, j in ((0, 0), (0, 1), (1, 0))
    ] + [
        dict(kind="observation", id="result:w", pointer="/data/value/observation"),
        dict(kind="measurement", id="result:m", pointer="/data/items/0"),
    ]
    text = "[本次核查](E1) 和 [同一条记录](E2)"
    inline = {key: {"location": targets[2]} for key in ("E1", "E2")}
    answer = _answer(f, task, targets, text=text, inline_links=inline)
    queries = []

    def statements(_conn, _cursor, statement, *_):
        if "workspace_task_artifacts" in statement:
            queries.append(statement)

    ctx = f.service, f.owner, f.id
    event.listen(f.service.database.engine, "before_cursor_execute", statements)
    try:
        trace = read_trace(*ctx, answer)
    finally:
        event.remove(f.service.database.engine, "before_cursor_execute", statements)
    assert len(queries) == 1
    assert trace.original["text"] == text
    assert len(trace.inputs) == len(targets)
    by_target = {(link.target.id, link.target.pointer): link.detail for link in trace.inputs}
    assert [by_target[t["id"], t["pointer"]] for t in targets] == [
        "Kambera　Grambank GB328　原表第 10 行",
        "Kambera　Grambank GB328　原表第 11 行",
        "本次核查", "Kambera　WALS 90A", "Grambank GB327　Definition",
    ]
    for n, t in enumerate(targets[:2], 10):
        opened = read_trace(*ctx, RecordTarget.model_validate(t))
        assert opened.original["value"]["source_location"]["ordinal"] == n
        assert [link.target for link in opened.uses if link.role == "cited"] == [answer]
    with f.service.database.session() as session:
        projected = reading_headers(session, f.id, {"result:g"})
        assert "private" not in str(projected)


def test_no_caption_from_another_study_wrong_row_or_incomplete_page(study):  # noqa: F811
    f, other = study, new_study(study)
    empty = dict(
        kind="objects", total=0, items=[], offset=0, next_offset=None,
        summary={"filters": {"source": "wals", "glottocode": "agut1237"}},
    )
    receipt(other, _reading(other, "other", empty))
    task = receipt(
        f, _reading(f, "page", dict(empty, offset=10, total=10)),
        _reading(f, "missing", {k: v for k, v in empty.items() if k != "items"}),
        _reading(f, "error", empty, status="error"),
        _reading(f, "mismatched", empty, research_id=other.id),
        _reading(f, "wrong", dict(
            kind="object_features", summary={"object": {"name": "A", "object_id": "a"}},
            items=[dict(object_id="b", name="Feature", measurement_id="gb", observations=[{}])],
        )),
    )
    targets = [
        dict(kind="observation", id="result:" + key, pointer="/data/value/items")
        for key in ("other", "page", "missing", "error", "mismatched")
    ] + [
        dict(kind="observation", id="result:wrong", pointer=f"/data/value/items/0/observations/{i}")
        for i in (0, 1)
    ]
    answer = _answer(f, task, targets)
    trace = read_trace(f.service, f.owner, f.id, answer)
    assert [link.detail for link in trace.inputs] == [None] * len(targets)
