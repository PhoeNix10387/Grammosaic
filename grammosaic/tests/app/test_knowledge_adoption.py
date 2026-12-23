"""Selection is local to a question and purpose. Ordinary trials have no effect."""
# ruff: noqa: F401,F811

from grammosaic.research.cited_objects import cited_objects
from tests.fixtures.inquiry import answers, decide, seed
from tests.fixtures.knowledge import (
    amend,
    baseline,
    coding,
    command,
    new_study,
    ok,
    question,
    read,
    run,
    save,
    study,
)
from tests.fixtures.workspace import op


def test_local_meaning_changes_do_not_imply_a_different_recorded_value(study):
    f = study
    q = question(f, "按标签分组的比例")
    records = [
        dict(language=str(i), category=code, why="A") for i, code in enumerate(("Y", "N", "?"))
    ]

    def coded(label):
        return coding(
            dict(kind="manual", records=records),
            labels=[dict(column="category", code="Y", label=label)],
        )

    original, revised = save(f, coded("意义同类"), coded("词形相同"))
    url = f.base + "/adopt"
    first = ok(f.a.post(url, json=command(q, original)))
    for i, name in enumerate(("reinterpreted", "unchanged", "unknown")):
        seed(
            f.service,
            f.id,
            name,
            [{**original["target"], "row_indices": [i], "column": "category"}],
            scope_basis="current",
        )
        decide(f.a, f.root, "apply", question_id=q["id"], record_id=name)
    edit = ok(f.a.post(url, json=command(q, revised, first)))
    from grammosaic.research.judgment_evolution import changes

    with f.service.database.session() as session:
        ledger = next(e for e in changes(session, f.id) if e.id == edit["id"])
    assert [(e.target.column, e.target.row_indices, e.extent) for e in ledger.affected] == [
        ("category", [0], "uncertain")
    ]
    states = answers(f.a, f.root, q["id"])
    assert {k for k, v in states.items() if v["status"] == "pending"} == {"reinterpreted"}
    revised2 = amend(f, revised, [dict(key=["1"], values={"why": "B"}, reason="新补一处出处")])
    row = ok(f.a.get(f.base + "/editions/" + revised2["id"]))
    assert row["table"]["labels"] == [dict(column="category", code="Y", label="词形相同")]


def test_local_alternatives_and_independent_decisions(study):
    f = study
    first, second = question(f, "题一"), question(f, "题二")
    url = f.base + "/adopt"
    a = baseline(f)
    chosen = [ok(f.a.post(url, json=command(q, a))) for q in (first, second)]
    aux = ok(f.a.post(url, json=command(first, a, purpose="引文依据")))
    b = amend(
        f,
        a,
        [
            dict(key=["1"], values={"category": "N"}, reason="单列"),
            dict(key=["2"], values={"why": "B"}, reason="另一原文"),
        ],
    )
    c = amend(f, a, [dict(key=["1"], exclude=True, reason="不确定")])
    before = read(f, a)
    item = ok(f.a.post(f.base + "/rows", json={"id": c["id"], "rows": [1]}))["records"][0]
    assert item["values"]["language"] == "2"
    trace = ok(f.a.post(f.root + "/evidence/trace", json={**item["target"], "column": "why"}))
    assert any(
        i["target"].get("row_indices") == [2] and i["target"]["id"] == a["id"]
        for i in trace["inputs"]
    )
    assert trace["original"]["reading"]["table"]["adjustments"][0]["reason"] == "不确定"
    for label, row, field, extent in [
        ("group", 1, "category", "current"),
        ("stable", 1, "why", "current"),
        ("other", 2, "category", "current"),
        ("dropped", 2, "why", "current"),
        ("frozen", 1, "category", "frozen"),
        ("all", None, None, "current"),
    ]:
        loc = {**a["target"]}
        if row is not None:
            loc.update(row_indices=[row], column=field)
        seed(f.service, f.id, label, [loc], scope_basis=extent)
        for q in (first, second):
            decide(f.a, f.root, "apply", question_id=q["id"], record_id=label)

    def pending(q):
        return {k for k, v in answers(f.a, f.root, q["id"]).items() if v["status"] == "pending"}

    assert not pending(first)
    select = command(first, b, chosen[0])
    replacement = ok(f.a.post(url, json=select))
    assert ok(f.a.post(url, json=select)) == replacement
    assert f.a.post(url, json=command(first, c, chosen[0])).status_code == 409
    assert f.a.post(url, json=command(first, c, chosen[1])).status_code == 409
    assert pending(first) == {"group", "dropped", "all"} and not pending(second)
    choices = ok(f.a.get(f.base + "/choices"))["questions"]
    got = {(q["id"], e["decision"]["purpose"]): e["id"] for q in choices for e in q["uses"]}
    assert got == {
        (first["id"], "引文依据"): aux["id"],
        (first["id"], "比较分组"): replacement["id"],
        (second["id"], "比较分组"): chosen[1]["id"],
    }
    assert read(f, a) == before
    change = ok(f.a.get(f.root + f"/inquiry/{first['id']}/judgments?mode=changes"))
    assert any(
        t["change_id"] == replacement["id"]
        and t["before"]["id"] == a["id"]
        and t["after"]["id"] == b["id"]
        for t in change["transitions"]
    )
    switch = ok(f.a.post(url, json=command(first, c, replacement)))
    assert pending(first) == {"group", "stable", "all"}
    switch = ok(f.a.post(url, json=command(first, a, switch)))
    assert not pending(first)
    bad = command(second, c, chosen[1])
    bad["decision"]["expected_question_version"] += 1
    assert f.a.post(url, json=bad).status_code == 409
    assert f.a.post(url, json=command(second, baseline(new_study(f)), chosen[1])).status_code == 404
    ok(f.a.post(url, json=command(first, None, switch)))
    assert "group" in pending(first) and not pending(second)


def test_cited_rows_are_exact_and_tied_to_study(study):
    f = study
    item = baseline(f)
    page = ok(f.a.post(f.base + "/rows", json={"id": item["id"], "rows": [2, 1]}))
    result = dict(tool="knowledge.rows", status="ok", data=dict(value=page))
    assert cited_objects(result)[0].row_indices == [2, 1]
    (loc,) = cited_objects(result, "/data/value/records/1/values/category")
    assert loc.row_indices == [1] and loc.id == item["id"] and loc.column == "category"
    page["collection"] = "personal"
    assert not cited_objects(result)


def test_adoption_checks_frozen_calculation_not_merely_available_files(study):
    f = study
    q = question(f, "按语言计算")
    a = baseline(f)
    b = amend(f, a, [dict(key=["1"], values={"category": "N"}, reason="只改一条")])
    prev = ok(f.a.post(f.base + "/adopt", json=command(q, a)))
    mount = read(f, a)["table"]["complete_file"]
    script = """import csv
from pathlib import Path

rows = list(csv.DictReader(open("files/data.csv")))
for dest in ("bound.csv", "mounted.csv"):
    Path("outputs/" + dest).write_text(
        "category,row\\n" + "".join(f"{r['category']},{i}\\n" for i, r in enumerate(rows))
    )
"""
    result = run(
        f,
        script,
        [dict(mount, name="data.csv")],
        science_choices=dict(
            estimand="原分组",
            sample_selection="语言",
            weighting="相同",
            method="保留原始序号",
            calculation_inputs=[
                dict(name="data.csv", output="bound.csv", source_rows_column="row")
            ],
        ),
    )
    assert result.status == "succeeded", (result.error, result.stderr)
    for name, artifact, row in (
        ("affected", "bound.csv", 1),
        ("unchanged", "bound.csv", 0),
        ("available", "mounted.csv", 1),
    ):
        seed(
            f.service,
            f.id,
            name,
            [dict(kind="code", id=result.id, artifact_name=artifact, row_indices=[row])],
            scope_basis="current",
        )
        decide(f.a, f.root, "apply", question_id=q["id"], record_id=name)
    ok(f.a.post(f.base + "/adopt", json=command(q, b, prev)))
    assert {k for k, v in answers(f.a, f.root, q["id"]).items() if v["status"] == "pending"} == {
        "affected"
    }
