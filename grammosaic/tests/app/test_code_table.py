"""A table window is a reading of the exact originals, never a new set of observations."""

import csv
import io

import pytest

from grammosaic.research import code
from grammosaic.research.artifact_csv import csv_records
from tests.fixtures.knowledge import study as study
from tests.fixtures.knowledge import upload
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def urls(saved_csv):
    _, _, _, research, run, _ = saved_csv
    base = f"/api/researches/{research}/code-runs/{run.id}"
    return base + "/table/data.csv", base + "/columns/data.csv", run.artifacts[0].sha256


def exported(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert "no-store" in response.headers["cache-control"]
    return list(csv_records(io.StringIO(response.content.decode("utf-8-sig"), newline="")))


def study_table():
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(["id", "name", "area", "note", "estimate"])
    for index in range(10000):
        note = 'Étu, "début"\r\nꞌ' if index in {3, 9004} else ""
        if not index:
            note = "a" * 160000 + "末尾特殊符号 Ɂ"
        writer.writerow([f"{index:05}", f"语言{index}", index % 3, note, 5000 - index])
    return text.getvalue().encode("utf-8-sig")


@pytest.mark.parametrize("saved_csv", [study_table()], indirect=True, ids=["sealed-10000"])
def test_large_table_pages_and_projection_keep_original_positions(saved_csv):
    client, service, owner, research, run, raw = saved_csv
    path, export, sha = urls(saved_csv)

    def read(**request):
        response = client.post(path, json=dict(sha256=sha, **request))
        assert response.status_code == 200
        return response.json()

    first = read()
    assert first["count"] == first["total_rows"] == 10000
    assert first["row_indices"] == list(range(60))
    assert "matches" not in first
    assert first["sha256"] == sha
    assert first["deferred"] == [dict(row_index=0, column=3, characters=160008)]
    assert first["rows"][0][3] == "a" * 44
    assert read(search="特殊符号")["matches"] == [0]
    original = code.artifact_rows(service, owner, research, run.id, "data.csv", [9004, 0, 3])
    assert read(row_indices=[0], exact=True)["rows"] == [original.rows[1]]
    assert read(search="E\u0301TU", offset=1, limit=1)["row_indices"] == [9004]
    assert read(offset=9998)["row_indices"] == [9998, 9999]
    assert read(offset=10000)["rows"] == []
    found = read(row_indices=[9004, 0, 3], search="DÉBUT", limit=1)
    assert found["count"] == 2
    assert found["matches"] == [9004, 3]
    assert found["row_indices"] == [9004] and found["rows"] == [original.rows[0]]
    assert read(order=dict(column=4, direction="ascending"), limit=2)["row_indices"] == [9999, 9998]
    assert read(order=dict(column=1, direction="descending"), offset=99, limit=1)[
        "row_indices"
    ] == [9900]
    bundle = client.post(
        export, json=dict(sha256=sha, columns=[3, 0], row_indices=original.row_indices)
    )
    assert exported(bundle) == [["note", "id"]] + [[row[3], row[0]] for row in original.rows]
    complete = exported(client.post(export, json=dict(sha256=sha, columns=[0])))
    assert complete == [["id"]] + [[f"{i:05}"] for i in range(10000)]
    assert client.get(path.replace("/table/", "/files/")).content == raw


@pytest.mark.parametrize(
    "saved_csv",
    [b"x,pairing_status,id\n0,usable,9007199254740993\n0,usable,9007199254740992\n"
     b"1,pending,\n1,usable,020\n1,usable,20\n"],
    indirect=True,
)
def test_original_order_breaks_ties_and_plot_focus_uses_the_declared_denominator(saved_csv):
    client, *_ = saved_csv
    path, _, sha = urls(saved_csv)
    query = dict(sha256=sha, row_indices=[1, 4, 0, 3, 2], column_basis=[4, 3, 2])
    asc = dict(column=2, direction="ascending")
    desc = dict(column=2, direction="descending")
    for order, expected in [(asc, [4, 3, 1, 0, 2]), (desc, [0, 1, 4, 3, 2])]:
        result = client.post(path, json=dict(**query, order=order)).json()
        assert result["row_indices"] == expected
        assert result["varying_columns"] == [1, 2]
        assert result["nonempty_columns"] == [0, 1, 2]
    filtered = client.post(
        path, json=dict(**query, order=desc, pairing_status="usable", offset=1, limit=2)
    ).json()
    assert filtered["row_indices"] == [1, 4]
    assert filtered["matches"] == [1, 4, 0, 3]
    assert (filtered["total_rows"], filtered["count"]) == (5, 4)
    assert client.post(path, json=dict(**query, search="x")).json()["matches"] == []


def test_invalid_scope_cannot_expand_to_the_entire_artifact(saved_csv, clients):
    client, service, _, research, run, _ = saved_csv
    page, export, sha = urls(saved_csv)
    requests = [(page, {}), (export, dict(columns=[0]))]
    for path, options in requests:
        assert clients[1].post(path, json=dict(sha256=sha, **options)).status_code == 404
        for incorrect in (
            path.replace(research, "other-study"),
            path.replace(run.id, "other-run"),
            path.replace("data.csv", "same-name/data.csv"),
            path.replace("data.csv", "aux%2F..%2Fdata.csv"),
        ):
            assert client.post(incorrect, json=dict(sha256=sha, **options)).status_code == 404
        assert client.post(path, json=dict(sha256="0" * 64, **options)).status_code == 409
        for rows in ([], [0, 0], [True], [-1], ["0"]):
            request = dict(sha256=sha, row_indices=rows, **options)
            assert client.post(path, json=request).status_code == 422
        bad = dict(sha256=sha, row_indices=[0, 2], **options)
        assert client.post(path, json=bad).status_code == 409
    assert client.post(page, json=dict(sha256=sha, exact=True)).status_code == 422
    assert client.post(page, json=dict(sha256=sha, limit=251)).status_code == 422
    for columns in ([], [0, 0], [True], [-1]):
        assert client.post(export, json=dict(sha256=sha, columns=columns)).status_code == 422
    assert client.post(export, json=dict(sha256=sha, columns=[3])).status_code == 400
    assert client.post(page, json=dict(sha256=sha, column_basis=[0, 2])).status_code == 409
    # Same run and name with different bytes must invalidate paging and export equally.
    original = code._root(service, research, run.id) / "work/outputs/data.csv"
    original.write_bytes(b"x,y\nnew,2\n")
    for path, options in requests:
        assert client.post(path, json=dict(sha256=sha, **options)).status_code == 409


@pytest.mark.parametrize(
    "saved_csv", [b'label,text,text\r\n"note",one,two\r\n\r\n"",,\r\n'], indirect=True
)
def test_column_coordinates_distinguish_duplicate_labels_and_blank_records(saved_csv):
    client, *_ = saved_csv
    page, export, sha = urls(saved_csv)
    data = client.post(page, json={"sha256": sha}).json()
    assert data["rows"] == [["note", "one", "two"], [""], ["", "", ""]]
    result = client.post(export, json=dict(sha256=sha, row_indices=[0, 2], columns=[2, 1]))
    assert exported(result) == [["text", "text"], ["two", "one"], ["", ""]]
    # An absent cell is not a blank value that may be silently inserted.
    assert client.post(export, json=dict(sha256=sha, columns=[2])).status_code == 400


@pytest.mark.parametrize(("name", "separator"), [("表.csv", ","), ("表.tsv", "\t")])
def test_upload_and_calculation_readers_use_the_same_effective_records(study, name, separator):
    from grammosaic.research.files import selected_records

    before = csv.field_size_limit()
    note = "a" * 150_000 + '，引文\t含,"引号"\n原文第二行'
    text = io.StringIO(newline="")
    writer = csv.writer(text, delimiter=separator)
    wanted = [["001", "甲"], ["1", note], ["001", "乙"]]
    writer.writerows([["id", "notes"], *wanted])
    data = text.getvalue().encode("utf-16" if separator == "\t" else "utf-8-sig")
    item = upload(study, data, name)
    root = study.root + "/files/" + item["id"]
    query = {"sha256": item["sha256"], "row_indices": [2, 1, 0]}
    selected = selected_records(data, name.split(".")[1], query["row_indices"])
    assert selected.rows == wanted[::-1]
    page = study.a.post(root + "/table", json={**query, "limit": 2}).json()
    assert page["row_indices"] == [2, 1]
    assert page["rows"] == [wanted[2], ["1", note[:44]]]
    assert page["deferred"] == [dict(row_index=1, column=1, characters=len(note))]
    actual = study.a.post(
        root + "/table", json={**query, "row_indices": [1], "exact": True}
    ).json()
    assert actual["rows"] == [wanted[1]]
    hits = study.a.post(root + "/table", json={**query, "search": "第二行"}).json()
    assert hits["matches"] == [1]
    body = {**query, "columns": [1, 0]}
    result = exported(study.a.post(root + "/columns", json=body))
    assert result == [["notes", "id"]] + [row[::-1] for row in selected.rows]
    assert study.b.post(root + "/columns", json=body).status_code == 404
    assert study.a.post(root + "/columns", json={**body, "sha256": "a" * 64}).status_code == 409
    assert study.a.get(root + "/download").content == data
    assert csv.field_size_limit() == before


def test_upload_endpoint_cannot_infer_a_csv_from_plain_text_or_a_forged_name(study):
    item = upload(study, "x,y\n1,2\n", "原文.txt")
    path = study.root + "/files/" + item["id"] + "/table"
    body = {"sha256": item["sha256"]}
    assert study.a.post(path, json=body).status_code == 400
    assert study.a.post(path, json={**body, "filename": "override.csv"}).status_code == 422
