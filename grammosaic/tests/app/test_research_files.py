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
    assert not list((config.runtime_root / "uploads" / ".incoming").iterdir())


def test_code_consumes_full_frozen_upload_and_agent_reads_preview(clients):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.research import code

    a, _, config = clients
    rid = create(a)["id"]
    owner = a.get("/api/auth/me").json()["id"]
    service = a.app.state.relationships.research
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
        config.runtime_root / "code-runs" / run.id / "files" / "full.csv"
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
