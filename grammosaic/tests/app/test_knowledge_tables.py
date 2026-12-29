"""From hand coding and source joins to selective replay, with no original service tree."""

from sqlalchemy import select

from grammosaic.storage.workspace import PersonalKnowledgeFile
from tests.fixtures.knowledge import (  # noqa: F401
    LEFT,
    SCRIPT,
    coding,
    make_run,
    new_study,
    ok,
    read,
    run,
    save,
    study,
    upload,
)
from tests.fixtures.workspace import create, op


def test_searchable_glossary_is_not_a_search_over_observations(study):  # noqa: F811
    f = study
    table = coding(
        dict(kind="manual", records=[dict(language="row-id-19", category="Y", why="hidden-form")]),
        labels=[dict(column="category", code="Y", label="示指词独立成词")],
    )
    table["table"]["fields"]["category"] = "WALS 88A"
    (original,) = save(f, table)
    other = new_study(f)

    def lookup(query):
        return ok(other.a.post(other.base + "/find", json=dict(query=query, collection="personal")))

    assert lookup("WALS 88A")["total"] == 0
    (saved,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=original["id"], include="note")]))
    )
    for query in ("wals 88a", "独立成词"):
        assert [item["id"] for item in lookup(query)["items"]] == [saved["id"]]
    for query in ("hidden-form", "row-id-19"):
        assert lookup(query)["total"] == 0


def test_projected_columns_versions_and_checks(study):  # noqa: F811
    f = study
    f1 = upload(
        f, "language,category,why,not_selected\n001,Y,A,SECRET\n002,?,B,PRIVATE\n003,N,C,x\n"
    )
    raw = dict(kind="upload", file_id=f1["id"])
    (rule,) = save(f, dict(kind="criterion", title="同类", statement="两个域都记录。"))
    draft = coding(raw, criterion_id=rule["id"])
    (item,) = save(f, draft)
    r = read(f, item)
    t = r["table"]
    assert item["row_count"] == 3 and t["criterion"]["statement"] == "两个域都记录。"
    assert "SECRET" not in str(r)
    check = ok(
        f.a.post(
            f.base + "/review",
            json=op(entries=[dict(id=item["id"], row_indices=[0, 2], accept_rule=True)]),
        )
    )
    assert (
        check["items"][0]["checked_rows"] == [0, 2] and not read(f, rule)["review"]["rule_accepted"]
    )
    page = ok(
        f.a.post(
            f.base + "/rows",
            json={"id": item["id"], "match": {"language": "002"}, "fields": ["category"]},
        )
    )
    (row,) = page["records"]
    assert row["values"] == {"language": "002", "category": "?"} and row["index"] == 1
    trace = ok(f.a.post(f.root + "/evidence/trace", json={**row["target"], "column": "category"}))
    assert trace["original"]["table"]["rows"] == [["002", "?", "B"]]
    assert any(
        src["target"].get("row_indices") == [1] and src["target"]["kind"] == "upload"
        for src in trace["inputs"]
    )
    raw2 = upload(f, "why,category,language\nA,Y,001\nB,?,002\nC,N,003\n", "other.csv")
    (changed,) = save(f, coding({"kind": "upload", "file_id": raw2["id"]}))
    t2 = read(f, changed)["table"]
    assert t2["sha256"] == t["sha256"] and t2["original_sha256"] != t["original_sha256"]
    assert read(f, changed)["review"]["checked_rows"] == []
    manual = [
        {"language": "001", "category": "Y", "why": "a"},
        {"language": "004", "category": "?", "why": "b"},
    ]
    candidate = coding({"kind": "manual", "records": manual})
    (example,) = save(f, candidate)
    assert example["row_count"] == 2
    manual.append(manual[0])
    assert f.a.post(f.base, json=op(entries=[candidate])).status_code == 400
    (personal,) = ok(
        f.a.post(f.base + "/retain", json=op(entries=[dict(id=item["id"], include="note")]))
    )
    borrowed = read(f, personal)["table"]["complete_file"]
    assert borrowed["edition_id"] == personal["id"]
    with f.service.database.session() as session:
        blob = session.get(PersonalKnowledgeFile, (personal["id"], "table.csv"))
        assert b"SECRET" not in blob.data and b"PRIVATE" not in blob.data
    b = "/api/researches/" + create(f.b)["id"] + "/knowledge"
    for action in ("rows", "recipe"):
        assert f.b.post(b + "/" + action, json={"id": personal["id"]}).status_code == 404
    downstream = run(
        f, "print(open('files/codes.csv').read())", [{**t["complete_file"], "name": "codes.csv"}]
    )
    assert (
        downstream.status == "succeeded"
        and "002,?,B" in downstream.stdout
        and "SECRET" not in downstream.stdout
    )
    assert run(new_study(f), "print(1)", [t["complete_file"]]).status == "failed"
    assert run(f, "print(1)", [{**borrowed, "input_name": "raw.csv"}]).status == "failed"


def test_join_reexecution_after_deletion_and_changed_names(study):  # noqa: F811
    f = study
    item, original = make_run(f)

    def call(names, **kw):
        return dict(id=item["id"], include="note", input_files=names, **kw)

    just, partial, full = ok(
        f.a.post(
            f.base + "/retain",
            json=op(
                entries=[
                    call([]),
                    call(["labels.csv"], scripts=True),
                    call(["labels.csv", "links.csv"], scripts=True),
                ]
            ),
        )
    )
    next_study = new_study(f)
    ok(f.a.request("DELETE", f.root, json=op(expected_version=ok(f.a.get(f.root))["version"])))
    assert not (f.config.runtime_root / "code-runs" / f.id).exists()
    f = next_study

    def use(item):
        return ok(f.a.post(f.base + "/copy", json=op(id=item["id"])))

    def program(item):
        return ok(f.a.post(f.base + "/recipe", json=dict(id=item["id"], program=True)))

    js = program(just)
    assert not js["ready"] and "program" not in js and "scripts" in js["missing"]
    assert SCRIPT not in str(js) and original.id not in str(js)
    assert sorted(program(full)["requires_study_copy"]) == ["labels.csv", "links.csv"]
    mr, fr = use(partial), use(full)
    assert program(mr)["missing"] == ["file/links.csv"]
    assert program(fr)["ready"]
    f2 = upload(f, "language,id\nM,1\nX,3\n", "links.csv")
    assert program(mr)["missing"] == ["file/links.csv"]
    renamed = upload(f, LEFT, "new-name.csv")
    plan = program(mr)
    assert plan["ready"] and plan["program"]["main.py"] == SCRIPT and f2["id"] not in str(plan)
    assert dict(name="links.csv", kind="upload", file_id=renamed["id"]) in plan["files"]
    for choice in (fr, mr):
        rows = ok(f.a.post(f.base + "/rows", json={"id": choice["id"]}))["records"]
        assert rows[0]["original_rows"] == {
            "links.csv": {"link": [0]},
            "labels.csv": {"labels": [0, 1]},
        }
        assert rows[1]["values"]["category"] == "?"
        plan = program(choice)
        result = run(f, plan["program"][plan["entry"]], plan["files"])
        assert result.status == "succeeded", result.error
        assert result.artifacts[0].sha256 == original.artifacts[0].sha256
    ok(f.a.post(f.base + "/withdraw", json=op(id=full["id"])))
    assert (
        program(fr)["ready"]
        and f.a.post(f.base + "/recipe", json={"id": full["id"]}).status_code == 404
    )
    with f.service.database.session() as session:
        assert not session.scalars(
            select(PersonalKnowledgeFile).filter_by(edition_id=full["id"])
        ).all()
