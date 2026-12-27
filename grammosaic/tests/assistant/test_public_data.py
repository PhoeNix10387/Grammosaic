"""Public downloads keep the exact bytes, effective permissions and a normal study reader."""

import hashlib
import io
import json
import zipfile
from uuid import uuid4

import pytest

from grammosaic.app.research.contracts.research import EditResearch
from grammosaic.assistant.tasks.context import _upload_directory
from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers import public_text
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research import files
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import start, tools
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import edit_payload, op

SITE = "https://public.example/catalog/"
CSV = b'ID,Family,Note\r\n1,A,"a,b"\r\n2,B,other\r\n'


def archive(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for name, body in entries:
            out.writestr(name, body)
    return buf.getvalue()


@pytest.fixture
def imports(action_lab, monkeypatch):
    lab = action_lab
    row = start(lab)
    assert lab.runtime.store.write(row["id"], row["generation"], "started", {}, status="running")
    lab.row = row
    lab.tool, lab.ctx = tools(lab, row)
    lab.transfers = []
    lab.body = CSV
    lab.mime = "text/plain; charset=utf-8"

    def download(url, *, cancelled, require_https):
        assert require_https
        lab.transfers.append(url)
        return "https://storage.example/resource?signature=secret", lab.mime, lab.body

    lab.download = download
    monkeypatch.setattr(public_text, "download", download)
    yield lab
    lab.tool.close()


def retrieve(lab, path="export.csv", **args):
    return lab.tool.call(
        lab.ctx,
        "web.import_data",
        {
            "url": SITE + path,
            "operation_id": uuid4().hex,
            **args,
        },
    )


def test_read_index_without_importing_data(monkeypatch):
    payload = json.dumps(
        {
            "data": [
                {
                    "attributes": {"name": "cldf"},
                    "relationships": {
                        "files": {"links": {"related": {"href": "/listing"}}},
                    },
                },
                {"attributes": {"name": "data.csv"}, "links": {"download": "read/1"}},
                {"attributes": {"name": "ignored"}, "links": {"delete": "delete/1"}},
            ],
            "links": {"next": "?page=2"},
        }
    ).encode()
    monkeypatch.setattr(
        public_text, "download", lambda u, **k: (u, "application/vnd.api+json", payload)
    )
    data = public_text.acquire(SITE)
    view = compact({"tool": "web.fetch", "data": data, "status": "ok", "result_ref": "result:s"})[
        "data"
    ]["value"]
    assert view["reading_scope"] == "repository_metadata"
    assert view["data_links"] == [
        {"name": "cldf", "listing": "https://public.example/listing"},
        {"name": "data.csv", "download": SITE + "read/1"},
    ]
    assert view["next_page"] == SITE + "?page=2" and "passages" not in view
    assert view["metadata_ref"] == "result:s#/data/value/metadata"
    assert not data["value"]["passages"] and "returned_text_ref" not in view
    assert data["value"]["metadata"] == payload.decode()
    from grammosaic.research.evidence_readings import public_document_reading

    source = public_document_reading({"status": "ok", "tool": "web.fetch", "data": data}, "")
    assert source["reading"]["scope"] == "citation_only"


def test_project_metadata_links_to_file_index_without_becoming_source_text():
    data = {
        "attributes": {"title": "Collection"},
        "relationships": {"files": {"links": {"related": {"href": "files/"}}}},
    }
    single = public_text._file_index(json.dumps({"data": data}).encode(), SITE)
    assert single["data_links"] == [{"name": "Collection", "listing": SITE + "files/"}]
    assert single["passages"] == []
    assert public_text._file_index(b'{"data":{"title":"No file links"}}', SITE) is None


def test_file_index_keeps_all_downloads_and_directory_links_beyond_the_overview():
    entries = [{"type": "dir", "name": "cldf", "url": "child/"}]
    entries.extend({"name": str(i), "download_url": f"{i}.csv"} for i in range(20))
    entries.extend(
        [
            {"name": "credential", "download_url": "https://a:b@other.example/data.csv"},
            {"name": "custom port", "download_url": "https://other.example:8000/other.csv"},
        ]
    )
    page = public_text._file_index(json.dumps(entries).encode(), SITE)
    page["url"] = SITE
    page["reading_scope"] = "repository_metadata"
    receipt = {
        "tool": "web.fetch",
        "status": "ok",
        "result_ref": "result:directory",
        "data": {"value": page},
    }
    info = compact(receipt)["data"]["value"]
    assert info["data_links"][0] == {"name": "cldf", "listing": SITE + "child/"}
    assert len(info["data_links"]) == 12 and info["data_links_total"] == 21
    assert info["data_links_ref"] == "result:directory#/data/value/data_links"
    assert page["data_links"][-1] == {"name": "19", "download": SITE + "19.csv"}


def test_html_dataset_links_resolve_against_final_url_without_following(monkeypatch):
    body = (
        b'<a href="data.zip">Archive</a><a href="javascript:read()" download>ignore</a>'
        b'<a href="example.tab?q=foo">Values</a>'
    )
    monkeypatch.setattr(public_text, "download", lambda u, **k: (SITE, "text/html", body))
    data = public_text.acquire("https://other.example/")["value"]
    assert data["data_links"] == [
        {"name": "Archive", "download": SITE + "data.zip"},
        {"name": "Values", "download": SITE + "example.tab?q=foo"},
    ]


@pytest.mark.parametrize("mime", ["text/plain", "text/tab-separated-values"])
def test_tab_is_a_tsv_when_header_is_first(imports, mime):
    lab = imports
    lab.mime, lab.body = mime, b'name\tvalue\r\n"a\nb"\t1\r\n'
    receipt = retrieve(lab, "data.TAB").data["value"]
    assert receipt["filename"] == "data.TAB" and "reading" not in receipt
    view = lab.tool.call(lab.ctx, "research.files", receipt["read"]["arguments"]).data["value"]
    assert view["format"] == "tsv" and view["rows"] == [["a\nb", "1"]]
    assert view["source"]["row_citation"]["last_row"] == 2
    assert view["file"]["media_type"] == "text/tab-separated-values"
    assert lab.a.get(receipt["download_url"]).content == lab.body


@pytest.mark.parametrize("ext,sep", [("tab", "\t"), ("tsv", "\t"), ("csv", ",")])
def test_citation_preface_remains_readable_as_original_lines(imports, ext, sep):
    from grammosaic.research.code_inputs import path_format

    lab = imports
    lab.body = (
        f"Bibliography\r\n研究资料\r\n\r\ncode{sep}value\r\none{sep}1\r\ntwo{sep}2\r\n"
    ).encode("utf-8-sig")
    receipt = retrieve(lab, "archive." + ext).data["value"]
    assert "Leading text" in receipt["reading"]
    assert lab.a.get(receipt["download_url"]).content == lab.body
    args = receipt["read"]["arguments"]
    view = lab.tool.call(lab.ctx, "research.files", {**args, "limit": 3}).data["value"]
    assert view["format"] == "text" and "columns" not in view
    assert view["text"] == "Bibliography\n研究资料\n"
    assert view["source"]["line_end"] == view["next_offset"] == 3
    assert "row_citation" not in view["source"] and "original" not in view
    assert view["complete_file"] == receipt["complete_file"]
    assert path_format(view["file"]["filename"], view["file"]["media_type"]) == "text"
    tail = lab.tool.call(lab.ctx, "research.files", {**args, "offset": 3}).data["value"]
    assert tail["source"]["line_start"] == 4 and tail["source"]["line_end"] == 6
    assert tail["text"].startswith(f"code{sep}value\n")


def test_public_csv_import_download_remount_and_refresh(imports):
    lab = imports
    result = retrieve(lab)
    assert result.status == "ok", result.error
    receipt = result.data["value"]
    assert "secret" not in str(result)
    assert receipt["final_url"] == "https://storage.example/resource"
    assert receipt["sha256"] == hashlib.sha256(CSV).hexdigest()
    assert lab.a.get(receipt["download_url"]).content == CSV
    assert lab.b.get(receipt["download_url"]).status_code == 404
    assert receipt["complete_file"]["kind"] == "upload"
    view = lab.tool.call(lab.ctx, "research.files", receipt["read"]["arguments"]).data["value"]
    assert view["complete_file"] == receipt["complete_file"]
    assert view["source"]["source_type"] == "public_download"
    assert view["source"]["download_url"] == receipt["download_url"]
    assert view["source"]["public_source"]["url"] == SITE + "export.csv"
    assert view["rows"][0] == ["1", "A", "a,b"]
    assert lab.ctx.research["files"][0]["id"] == receipt["complete_file"]["file_id"]
    lab.body = b"ID,Family\n3,C"
    again = retrieve(lab).data["value"]
    assert again["reused"] and again["download_url"] == receipt["download_url"]
    assert lab.transfers == [SITE + "export.csv"]
    fresh = retrieve(lab, refresh=True).data["value"]
    assert not fresh["reused"] and len(lab.transfers) == 2
    assert lab.a.get(fresh["download_url"]).content == lab.body
    assert lab.a.get(receipt["download_url"]).content == CSV


def test_public_zip_source_validation_and_members(imports):
    lab = imports
    lab.mime = "application/zip"
    lab.body = archive(
        [
            ("cldf/classes.csv", CSV),
            ("cldf/sources.bib", b"@book{A}"),
            (
                "cldf/metadata.json",
                b'{"tables":[{"url":"classes.csv","tableSchema":{"columns":[{"name":"ID"}]}}]}',
            ),
            ("script.R", b"stop()"),
            ("figure.pdf", b"%PDF"),
        ]
    )
    result = retrieve(lab, "all/?zip=", filename="dataset.zip")
    assert result.status == "ok", result.error
    receipt = result.data["value"]
    assert receipt["imported_count"] == 3 and receipt["skipped_count"] == 2
    assert receipt["manifests"][0]["path"] == "cldf/metadata.json"
    assert receipt["sha256"] == hashlib.sha256(lab.body).hexdigest()
    link = receipt["download_url"]
    response = lab.a.get(link)
    assert response.content == lab.body and response.headers["content-type"] == "application/zip"
    assert lab.b.get(link).status_code == 404
    page = lab.tool.call(lab.ctx, "research.files", receipt["read"]["arguments"]).data["value"]
    assert page["table_schemas"]
    assert page["download_url"] == link
    directory = _upload_directory(lab.ctx.research["files"], lab.research["id"])
    assert len(directory) == 1 and directory[0]["download_url"] == link
    assert directory[0]["source_url"] == SITE + "all/?zip="
    first = page["files"][0]
    assert first["archive"]["path"] == "cldf/classes.csv"
    assert first["public_source"]["url"] == SITE + "all/?zip="
    assert lab.a.get(lab.root + "/files/" + first["id"] + "/download").content == CSV
    assert retrieve(lab, "all/?zip=").data["value"]["reused"] and len(lab.transfers) == 1
    archive_id = first["public_source"]["archive_file_id"]
    assert lab.a.get(lab.root + "/files/" + archive_id).status_code == 404
    path = files.original_file(
        lab.service, lab.owner, lab.research["id"], archive_id, include_archive=True
    )[1]
    path.chmod(0o600)
    path.write_bytes(b"altered")
    assert lab.a.get(link).status_code == 409
    assert retrieve(lab, "all/?zip=").error.code == "conflict"


def test_rewriting_the_request_retires_its_downloads_but_not_manual_files(imports):
    lab = imports
    rid = lab.research["id"]
    lab.mime = "application/zip"
    lab.body = archive([("observations.csv", CSV)])
    receipt = retrieve(lab, "public.zip").data["value"]
    original = lab.ctx.research["files"][0]
    link = lab.root + "/files/" + original["id"] + "/download"
    assert lab.a.get(link).content == CSV
    local = files.save_upload(
        lab.service, lab.owner, rid, io.BytesIO(CSV), "manual.csv", "data", uuid4().hex
    )
    store = lab.runtime.store
    editable = store.summaries(lab.owner, rid)[0].editable_message
    new, retired = replace_message(
        store,
        lab.owner,
        rid,
        ReplaceUserMessage(**op(event_id=editable.event_id, text="Use only my local file")),
    )
    assert lab.row["id"] in retired
    assert [x["id"] for x in new["input"]["files"]] == [local["id"]]
    assert lab.a.get(receipt["download_url"]).status_code == 404
    assert lab.a.get(link).status_code == 404
    assert lab.a.get(files.download_link(rid, local["id"])).content == CSV


@pytest.mark.parametrize(
    "mime,path,body",
    [
        ("text/html", "misleading.csv", b"<html>Verify</html>"),
        ("text/plain", "broken.csv", b"<html>error,unavailable</html>"),
        ("text/plain", "not.csv", b"Warning"),
        ("text/plain", "not.tab", b"\r\n<html>error\nx\ty\n1\t2\n</html>"),
        ("text/plain", "not.tab", b"Warning\nx\ty\n1\t\x00\n"),
        ("text/plain", "not.tab", b"Warning\nx\ty\ntry again"),
        ("application/json", "file.json", b"<html>"),
        ("application/zip", "bad.zip", archive([("../escape.csv", CSV)])),
        ("application/zip", "bad.zip", archive([("run.R", CSV)])),
        ("text/csv", "../x.csv", b""),
        ("text/csv", "file.zip", CSV),
    ],
)
def test_non_data_and_unsafe_archives_never_register(imports, mime, path, body):
    lab = imports
    lab.mime, lab.body = mime, body
    result = retrieve(lab, path)
    assert result.status == "error", result
    assert lab.a.get(lab.root + "/files").json() == []


def disable(lab):
    current = lab.service.get(lab.owner, lab.research["id"])
    lab.service.command(
        lab.owner,
        "edit",
        EditResearch(**edit_payload(current), web_search_enabled=False),
        current["id"],
    )


def test_web_permission_is_checked_before_download_and_at_commit(imports, monkeypatch):
    lab = imports
    offline = ResearchTools(lab.service, lab.config, allow_web=False)
    assert "web.import_data" not in offline.tools
    offline.close()

    def change(*args, **kwargs):
        reply = lab.download(*args, **kwargs)
        disable(lab)
        return reply

    monkeypatch.setattr(public_text, "download", change)
    assert retrieve(lab).error.code == "invalid_authorization"
    assert lab.a.get(lab.root + "/files").json() == []
    assert retrieve(lab).error.code == "invalid_authorization" and len(lab.transfers) == 1
    assert not list((lab.config.runtime_root / "uploads" / lab.research["id"]).glob("*/original"))


@pytest.mark.parametrize("mime,body", [
    ("text/html", b'<nav>Home</nav><a href="a.csv">Data</a>'
                  b'<a href="notes.xlsx" download>Notes</a><a href="study.pdf">Study</a>'),
    ("application/json", json.dumps({"files": [
        {"key": "a.csv", "links": {"self": "a.csv"}},
        {"key": "notes.xlsx", "links": {"self": "notes.xlsx"}},
        {"key": "study.pdf", "links": {"self": "study.pdf"}},
    ]}).encode()),
])
def test_file_hints_distinguish_data_readings_and_unread_attachments(mime, body, monkeypatch):
    from grammosaic.assistant.tasks.writing_sources import located_writing_source
    from grammosaic.assistant.tools.handlers.public_data import _filename

    monkeypatch.setattr(public_text, "download", lambda u, **kw: (SITE, mime, body))
    result = {"status": "ok", "result_ref": "E1", "tool": "web.fetch",
              "data": public_text.acquire(SITE)}
    view = compact(result)["data"]["value"]
    assert "returned_text_ref" not in view and not result["data"]["value"]["passages"]
    for key, filename in (("data_links", "a.csv"), ("reading_links", "study.pdf"),
                          ("external_links", "notes.xlsx")):
        assert view[key + "_total"] == 1 and view[key][0]["download"] == SITE + filename
        assert view[key + "_ref"] == "E1#/data/value/" + key
    address = view["data_links"][0]["download"]
    assert _filename(address, address, "application/octet-stream", CSV, None) == "a.csv"
    assert not located_writing_source("E1", lambda _: result)


def test_dataset_fragment_retained_but_not_sent_to_the_download_host(imports):
    lab = imports
    receipt = retrieve(lab, "data.csv#row=7").data["value"]
    assert receipt["url"] == SITE + "data.csv#row=7"
    assert lab.transfers == [SITE + "data.csv"]
    assert retrieve(lab, "data.csv").data["value"]["reused"]
    assert len(lab.transfers) == 1
