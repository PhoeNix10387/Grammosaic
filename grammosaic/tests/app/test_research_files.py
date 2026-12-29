"""Uploaded originals remain scoped, immutable and usable beyond previews."""

import io
import zipfile
from uuid import uuid4

import openpyxl
import pymupdf

from grammosaic.research import files
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def upload(client, rid, body, filename="数据.csv", purpose="data", operation=None):
    return client.post(
        f"/api/researches/{rid}/files",
        params={"filename": filename, "purpose": purpose, "operation_id": operation or uuid4().hex},
        content=body,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_uploaded_row_citation_counts_records_not_physical_lines(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    data = b'id\tvalue\n001\t"two\nlines"\n002\tend\n'
    item = upload(client, rid, data, filename="rows.tsv").json()
    path = f"/api/researches/{rid}/files/{item['id']}"
    preview = client.get(path + "/content", params={"offset": 1}).json()
    assert preview["rows"] == [["002", "end"]]
    assert preview["source"]["row_citation"]["url"] == path + "/download#row=3"
    assert client.get(path + "/download").content == data


def test_exact_source_occurrences_keep_nonconsecutive_addresses_and_page_wide_differences(clients):
    a, b, _ = clients
    rid = create(a)["id"]
    body = b'id,note\n001,"two\nlines"\n002,x\n1,x\n001,"two\nlines"\n001,other\n002,x\n'
    item = upload(a, rid, body).json()
    path = f"/api/researches/{rid}/files/{item['id']}/content"
    query = {"match_row": 2, "match_column": 0, "limit": 2}
    first = a.get(path, params=query).json()
    assert first["row_numbers"] == first["source"]["row_citation"]["rows"] == [2, 5]
    assert first["differing_columns"] == [1]
    assert first["total_rows"] == 3
    assert a.get(path, params={**query, "offset": 2}).json()["row_numbers"] == [6]
    same = a.get(path, params={**query, "match_row": 3}).json()
    assert same["differing_columns"] == [] and same["row_numbers"] == [3, 7]
    assert a.get(path, params={**query, "match_row": 8}).status_code == 400
    assert b.get(path, params=query).status_code == 404


def test_uploaded_sample_guide_reopens_original_beyond_preview(clients):
    import json

    client, _, _ = clients
    rid = create(client)["id"]
    original = b"key,period,score\n001,1950,0\n001,1970,NA\n,1990,8\n"
    item = upload(client, rid, original).json()
    root = f"/api/researches/{rid}"
    response = client.get(root + f"/files/{item['id']}/content", params={"limit": 1})
    response.raise_for_status()
    preview = response.json()
    assert preview["rows"] == [["001", "1950", "0"]]
    assert preview["source"]["sha256"] == item["sha256"] and preview["next_offset"] == 1
    run = client.post(root + "/code-runs", json={
        "operation_id": uuid4().hex,
        "title": "Inspect uploaded source record identities",
        "language": "python",
        "files": [{"kind": "upload", "name": "observations.csv", "file_id": item["id"]}],
        "code": (
            "import csv,json\n"
            "with open('files/observations.csv', newline='') as f:\n"
            "    rows = [[i, r['key'], r['period'], r['score']]"
            " for i, r in enumerate(csv.DictReader(f))]\nprint(json.dumps(rows))"
        ),
    })
    run.raise_for_status()
    assert run.json()["status"] == "succeeded", run.json()["stderr"]
    assert json.loads(run.json()["stdout"]) == [
        [0, "001", "1950", "0"], [1, "001", "1970", "NA"], [2, "", "1990", "8"],
    ]


def test_originals_retry_scope_and_research_catalog(clients):
    a, b, config = clients
    rid, other = create(a)["id"], create(a)["id"]
    original = b'language,value\neng,"a,b"\nfra,"two\nlines"\n'
    operation = uuid4().hex
    first = upload(a, rid, original, operation=operation)
    assert first.status_code == 200, first.text
    item = first.json()
    assert item["filename"] == "数据.csv" and item["size"] == len(original)
    assert item["readable"]
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert a.get(root + "/download").content == original
    assert "attachment" in a.get(root + "/download").headers["content-disposition"]
    partial = a.get(
        root + "/download",
        headers={"Range": "bytes=0-7", "If-Range": f'"{item["sha256"]}"'},
    )
    assert partial.status_code == 206
    assert partial.headers["content-range"] == f"bytes 0-7/{len(original)}"
    assert partial.content == original[:8]
    value = a.get(root + "/content", params={"limit": 1}).json()
    assert value["rows"] == [["eng", "a,b"]] and value["next_offset"] == 1
    assert value["total_rows"] == 2
    value = a.get(root + "/content", params={"offset": 1}).json()
    assert value["rows"] == [["fra", "two\nlines"]] and value["next_offset"] is None
    assert a.get(f"/api/researches/{rid}").json()["files"] == [item]
    version = a.get(f"/api/researches/{rid}").json()["version"]
    assert upload(a, rid, original, operation=operation).json() == item
    assert a.get(f"/api/researches/{rid}").json()["version"] == version
    assert upload(a, rid, b"changed", operation=operation).status_code == 409
    assert b.get(root + "/content").status_code == 404
    assert a.get(f"/api/researches/{other}/files/{item['id']}/download").status_code == 404
    assert (
        b.post(
            f"/api/researches/{rid}/files",
            params={"filename": "x.csv", "purpose": "data", "operation_id": uuid4().hex},
            content=b"a\n1",
        ).status_code
        == 404
    )
    assert len(list((config.runtime_root / "uploads" / rid).iterdir())) == 1


def test_pdf_pages_and_document_text(clients):
    a, _, _ = clients
    rid = create(a)["id"]
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 60), "Background and source")
        pdf.new_page().insert_text((60, 60), "Evidence on page two")
        data = pdf.tobytes()
    item = upload(a, rid, data, "reference.pdf", "literature").json()
    assert item["readable"] and item["purpose"] == "literature"
    root = f"/api/researches/{rid}/files/{item['id']}"
    part = a.get(root + "/original", headers={"Range": "bytes=0-7"})
    assert part.status_code == 206
    assert "inline" in part.headers["content-disposition"]
    assert part.content == data[:8]
    value = a.get(root + "/content", params={"page": 2}).json()
    assert value["page_count"] == 2 and "Evidence on page two" in value["text"]
    assert a.get(root + "/content", params={"page": 3}).status_code == 400
    # A broken document is retained with an explicit preview failure, not a 500.
    bad = upload(a, rid, b"not a pdf", "broken.pdf", "literature")
    assert bad.status_code == 200 and not bad.json()["readable"]
    assert a.get(f"/api/researches/{rid}/files/{bad.json()['id']}/content").status_code == 400
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as doc:
        doc.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>First source</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Second source</w:t></w:r></w:p></w:body></w:document>",
        )
    item = upload(a, rid, content.getvalue(), "notes.docx", "literature").json()
    value = a.get(
        f"/api/researches/{rid}/files/{item['id']}/content", params={"offset": 1, "limit": 1}
    ).json()
    assert value["text"] == "Second source"


def test_preview_rejects_replaced_original_with_same_size(clients):
    client, _, config = clients
    rid = create(client)["id"]
    item = upload(client, rid, b"language,value\neng,1\n").json()
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert client.get(root + "/content").json()["source"]["sha256"] == item["sha256"]

    original = config.runtime_root / "uploads" / rid / item["id"] / "original"
    replacement = original.with_name("restore")
    replacement.write_bytes(b"language,value\neng,2\n")
    replacement.replace(original)

    response = client.get(root + "/content")
    assert response.status_code == 409, response.text
    assert "与登记内容不一致" in response.text
    assert client.get(root + "/download").status_code == 409


def test_csv_with_field_beyond_preview_limit_is_still_downloadable(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    original = b"transcription\n" + b"a" * 150_000 + b"\n"
    response = upload(client, rid, original)
    assert response.status_code == 200, response.text
    item = response.json()
    assert not item["readable"]
    assert "可下载" in item["read_error"]
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert client.get(root + "/content").status_code == 400
    assert client.get(root + "/download").content == original


def test_ambiguous_json_is_downloadable_but_not_previewed_as_last_value(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    original = b'[{"id":"001","score":0,"score":1}]'
    response = upload(client, rid, original, "ambiguous.json")
    response.raise_for_status()
    item = response.json()
    assert not item["readable"]
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert client.get(root + "/content").status_code == 400
    assert client.get(root + "/download").content == original


def test_formula_is_visible_as_source_text_without_a_cached_result(clients):
    client, _, _ = clients
    rid = create(client)["id"]
    book = openpyxl.Workbook()
    book.active.append(["id", "score"])
    book.active.append(["001", "=2+1"])
    content = io.BytesIO()
    book.save(content)
    book.close()
    item = upload(client, rid, content.getvalue(), "scores.xlsx").json()
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert client.get(root + "/content").json()["rows"] == [["001", "=2+1"]]


def test_excel_sheets_and_json_structure(clients):
    a, _, _ = clients
    rid = create(a)["id"]
    book = openpyxl.Workbook()
    book.active.append(["id", "value"])
    book.active.append(["eng", 3])
    extra = book.create_sheet("additional")
    extra.append(["name"])
    extra.append(["fra"])
    content = io.BytesIO()
    book.save(content)
    book.close()
    item = upload(a, rid, content.getvalue(), "values.xlsx").json()
    assert item["readable"], item
    response = a.get(
        f"/api/researches/{rid}/files/{item['id']}/content", params={"sheet": "additional"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["rows"] == [["fra"]]
    assert response.json()["sheets"] == ["Sheet", "additional"]
    item = upload(a, rid, b'{"raw": [1,2],"label":"test"}', "nested.json").json()
    value = a.get(f"/api/researches/{rid}/files/{item['id']}/content").json()
    assert value["columns"] == ["field", "value"] and value["total_rows"] == 2
    assert (
        a.get(f"/api/researches/{rid}/files/{item['id']}/download").content
        == b'{"raw": [1,2],"label":"test"}'
    )


def test_upload_limits_and_unsafe_names_leave_no_staged_bytes(clients, monkeypatch):
    a, _, config = clients
    rid = create(a)["id"]
    for filename in ("../escape.csv", "x/y.csv", "file.exe"):
        assert upload(a, rid, b"abc", filename).status_code == 400
    assert upload(a, rid, b"").status_code == 400
    monkeypatch.setattr(files, "MAX_FILE_SIZE", 16)
    assert upload(a, rid, b"x" * 17).status_code == 400
    assert a.get(f"/api/researches/{rid}/files").json() == []
    assert not list((config.runtime_root / "uploads").iterdir())


def test_code_consumes_full_frozen_upload_and_agent_reads_preview(clients):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.research import code

    a, _, config = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.research
    original = "id,value\n" + "".join(f"{i},{i * 2}\n" for i in range(40))
    item = upload(a, rid, original.encode(), "full.csv").json()
    tools = ResearchTools(service, config)
    ctx = tools.begin(owner, rid)
    result = tools.call(ctx, "research.files", {"file_id": item["id"], "limit": 2})
    assert result.status == "ok", result
    command = code.CodeCommand(
        operation_id=uuid4().hex,
        title="Read uploaded rows",
        language="python",
        code=(
            "import csv\nrows=list(csv.DictReader(open('/work/files/full.csv')))\n"
            "assert len(rows)==40\nprint(rows[-1]['value'])"
        ),
        files=[{"kind": "upload", "name": "full.csv", "file_id": item["id"]}],
    )
    run = code.execute(service, owner, rid, command)
    assert run.status == "succeeded", run.error
    assert run.stdout.strip() == "78"
    assert run.resolved_files[0].sha256 == item["sha256"]
    assert (
        config.runtime_root / "code-runs" / run.research_id / run.id / "files" / "full.csv"
    ).read_text() == original
    other = create(a)["id"]
    rejected = code.execute(
        service, owner, other, command.model_copy(update={"operation_id": uuid4().hex})
    )
    assert rejected.status == "failed" and "NotFoundError" in rejected.error
    current = a.get(f"/api/researches/{rid}").json()
    response = a.request(
        "DELETE",
        f"/api/researches/{rid}",
        json={"operation_id": uuid4().hex, "expected_version": current["version"]},
    )
    assert response.status_code == 200, response.text
    assert not (config.runtime_root / "uploads" / rid).exists()


def test_xlsx_stale_dimensions_preserve_source_rows_in_preview_script_and_measurement(
    clients, tmp_path
):
    from grammosaic.data.exploration.code_measurements import external_population
    from grammosaic.data.exploration.types import CodeMeasurementInput
    from grammosaic.research.code_inputs import read_examples

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["id", "score"])
    sheet.append(["001", "0"])
    sheet.append([None, None])  # Stored empty record, unlike the gap at row 4.
    sheet["A5"] = "002"
    sheet["A6"], sheet["B6"] = "003", "NA"
    content = io.BytesIO()
    book.save(content)
    book.close()
    path = tmp_path / "wordlist.xlsx"
    with zipfile.ZipFile(content) as original, zipfile.ZipFile(path, "w") as rewritten:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b'A1:B6' in data
                data = data.replace(b'A1:B6', b'A1:B2')
            rewritten.writestr(name, data)

    client, _, _ = clients
    rid = create(client)["id"]
    raw = path.read_bytes()
    item = upload(client, rid, raw, path.name).json()
    root = f"/api/researches/{rid}/files/{item['id']}"
    assert client.get(root + "/download").content == raw
    preview = client.get(root + "/content").json()
    assert preview["rows"] == [["001", "0"], ["", ""], ["", ""], ["002", ""], ["003", "NA"]]
    namespace = {}
    examples = read_examples(str(path), "xlsx")
    assert set(examples) == {"python"}
    exec(examples["python"], namespace)
    try:
        assert list(namespace["book"].active.values)[5] == ("003", "NA")
    finally:
        namespace["book"].close()

    frozen, _, _ = external_population(
        CodeMeasurementInput(file=path.name, fields=[{"field": "score"}], object_key="id"),
        raw,
        sha256=item["sha256"],
        kind="upload",
        file_format="xlsx",
        read_assets_id="assets",
    )
    rows = frozen.population.observations
    assert [r.raw_record["worksheet_row"] for r in rows] == [2, 3, 5, 6]
    assert [r.raw_record["record"]["id"] for r in rows] == ["001", None, "002", "003"]
    assert [r.raw_value for r in rows] == ["0", None, None, "NA"]
