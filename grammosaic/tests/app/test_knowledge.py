"""Real files, fixed local interpretations, independent scopes and exact return paths."""

from grammosaic.research.files import read_content
from tests.fixtures.knowledge import baseline, entry, ok, read, receipt, save, study, upload  # noqa: F401
from tests.fixtures.workspace import create, op


def test_record_or_filtered_cell_is_a_single_local_observation(study):  # noqa: F811
    f = study
    file = upload(
        f, 'id,lang,tag\n1,M,"kin;\nbody"\n2,X,other\n3,M,"kin;body,part"\n4,M,"kin;body,part"\n'
    )
    target = dict(
        kind="upload", id=file["id"], version=file["sha256"], row_indices=[2], column="tag"
    )
    before = ok(f.a.get(f.root))
    command = op(entries=[entry(target)])
    (row,) = ok(f.a.post(f.base, json=command))
    assert ok(f.a.post(f.base, json=command)) == [row]
    assert (
        f.a.post(f.base, json={**command, "entries": [entry(target, title="other")]}).status_code
        == 409
    )
    assert f.b.post(f.base, json=command).status_code == 404
    assert f.b.get(f.base + "/editions/" + row["id"]).status_code == 404
    result = ok(f.a.get(f.base + "/editions/" + row["id"]))
    assert result["recorded_by"] == "user"
    (link,) = result["sources"]
    assert link["excerpt"] == "kin;body,part"
    assert link["address"] == dict(type="upload", sha256=file["sha256"], rows=[2], field="tag")
    assert ok(f.a.get(f.root)) == before
    same_study = f.a.post(f.base + "/find", json={"source": dict(target, row_indices=[3])})
    assert ok(same_study)["total"] == 0
    value = read_content(f.service, f.owner, f.id, file["id"], match_row=4, match_column=1)
    assert value["row_numbers"] == [2, 4, 5]
    ref = "result:" + "a" * 64
    receipt(
        f,
        dict(
            research_id=f.id,
            tool="research.files",
            status="ok",
            result_ref=ref,
            data={"value": value},
        ),
    )
    hit = dict(kind="passage", id=ref, pointer="/data/value/rows/1/2")
    assert ok(f.a.post(f.base + "/find", json={"source": hit}))["items"] == [row]
    trace = ok(f.a.post(f.root + "/evidence/trace", json=row["target"]))
    assert trace["inputs"][0]["target"]["row_indices"] == [2]
    assert trace["original"]["text"] == result["statement"]
    assert (
        ok(f.a.post(f.root + "/evidence/excerpts", json=[row["target"]]))[0]["text"]
        == result["statement"]
    )
    duplicate = save(f, entry(hit, title="另一种解释", statement="尚不确定"))[0]
    assert duplicate["series"] != row["series"]
    new = save(f, entry(hit, revises=row["id"], title="更明确的适用条件"))[0]
    assert new["series"] == row["series"] and new["revision"] == 2
    uses = ok(f.a.post(f.root + "/evidence/trace", json=target))["uses"]
    labels = {u["target"]["id"]: u["label"] for u in uses if u["target"]["kind"] == "knowledge"}
    assert labels[row["id"]].endswith("（第 1 版）")
    assert labels[new["id"]] == "更明确的适用条件（第 2 版）"
    assert f.a.post(f.base, json=op(entries=[entry(hit, revises=row["id"])])).status_code == 409
    assert ok(f.a.post(f.base + "/find", json={"source": hit}))["total"] == 2
    assert ok(f.a.post(f.base + "/find", json={"series": row["series"]}))["items"] == [new, row]
    assert ok(f.a.get(f.base + "/editions/" + row["id"])) == result
    other = "/api/researches/" + create(f.a)["id"] + "/knowledge"
    assert ok(f.a.post(other + "/find", json={}))["total"] == 0
    assert f.a.get(other + "/editions/" + row["id"]).status_code == 404
    assert f.a.post(other, json=op(entries=[entry(hit)])).status_code == 404


def test_quote_must_be_the_actual_selected_text_and_batch_is_atomic(study):  # noqa: F811
    f = study
    file = upload(f, "id,tag\n1,kin\n2,body\n")
    t = dict(kind="upload", id=file["id"], row_indices=[0], column="tag")
    response = f.a.post(
        f.base, json=op(entries=[entry(t), entry(t, sources=[dict(target=t, quote="body")])])
    )
    assert response.status_code == 400
    assert ok(f.a.post(f.base + "/find", json={}))["total"] == 0
    assert (
        f.a.post(f.base, json=op(entries=[entry({**t, "version": "invalid"})])).status_code == 409
    )


def test_quoted_table_text_belongs_to_the_address_retained_in_a_personal_note(study):  # noqa: F811
    f = study
    edition = baseline(f)["target"]
    cell = dict(edition, row_indices=[0], column="category")
    row = dict(edition, row_indices=[0])
    description = "无依据记为 ?"

    def excerpt(target, quote):
        return entry(target, sources=[dict(target=target, quote=quote)])

    for target, quote in (
        (cell, description),  # edition statement
        (cell, "A"),  # adjacent field
        (row, "1"),  # next row
        (row, "language"),  # header
        (row, description),
        (dict(edition, column="category"), description),
    ):
        response = f.a.post(f.base, json=op(entries=[excerpt(target, quote)]))
        assert response.status_code == 400, (target, quote, response.text)

    notes = save(f, excerpt(cell, "Y"), excerpt(row, "A"), excerpt(edition, description))
    retained = ok(f.a.post(
        f.base + "/retain",
        json=op(entries=[dict(id=item["id"], include="excerpts") for item in notes]),
    ))
    sources = [read(f, note)["sources"][0] for note in retained]
    assert [
        (s["excerpt"], s["address"].get("rows"), s["address"].get("field")) for s in sources
    ] == [("Y", [0], "category"), ("A", [0], None), (description, None, None)]
    assert len({s["key"] for s in sources}) == 3


def test_installed_definition_has_its_own_version_and_is_not_a_passage(study):  # noqa: F811
    f = study
    target = dict(kind="measurement", id="wals:88A")
    original = f.service.source_measurement_reading(target["id"]).measurement_ref
    (note,) = save(f, entry(target, title="名词与指示词", statement="仅按定义分类。"))
    (source,) = ok(f.a.get(f.base + "/editions/" + note["id"]))["sources"]
    assert source["address"]["type"] == "measurement"
    assert source["target"]["version"] == original.digest
    assert ok(f.a.post(f.base + "/find", json={"source": source["target"]}))["items"] == [note]
    passage = dict(kind="passage", id=target["id"])
    assert f.a.post(f.base, json=op(entries=[entry(passage)])).status_code == 404
