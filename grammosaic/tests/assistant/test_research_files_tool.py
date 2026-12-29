"""Uploads have a discoverable scoped reader and compact shared directory."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.assistant.tasks.context import (
    _upload_directory,
    model_research_state,
    research_content,
)
from grammosaic.assistant.tasks.followup import scoped_state, study_counts
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.handlers.files import ResearchFilesRead, research_files
from grammosaic.assistant.tools.native_bindings import opening_tools
from grammosaic.assistant.tools.registry import register_tools
from grammosaic.assistant.tools.worker_scope import (
    allowed_worker_tools,
    review_saved_source_allowed,
    stage_tools,
)
from grammosaic.assistant.workflows.segment_supply import (
    segment_feedback,
)
from grammosaic.assistant.workflows.tool_feedback import (
    compact,
    evidence_reading,
)
from grammosaic.research.code_inputs import upload_mount
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create


def test_upload_reader_passes_exact_scope_and_pagination(monkeypatch):
    from grammosaic.research import files

    calls = []

    def read_content(*args, **kwargs):
        calls.append(("read", args, kwargs))
        return {"text": "selected page", "page": 3}

    monkeypatch.setattr(files, "list_files", lambda *args: calls.append(("list", args)) or [])
    monkeypatch.setattr(files, "read_content", read_content)
    host = SimpleNamespace(service=object())
    ctx = SimpleNamespace(owner="alice", research_id="research-a")
    assert research_files(host, ctx, ResearchFilesRead()) == {"value": {"files": []}}
    result = research_files(
        host, ctx, ResearchFilesRead(file_id="file-a", offset=60, limit=20, page=3)
    )
    assert result["value"]["page"] == 3
    assert calls == [
        ("list", (host.service, "alice", "research-a")),
        (
            "read",
            (host.service, "alice", "research-a", "file-a"),
            {"offset": 60, "limit": 20, "page": 3, "sheet": None},
        ),
    ]


def test_dispatcher_lists_uploaded_files_then_reads_exact_preview_with_owned_scope(clients):
    client, other_client, config = clients
    research_id = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    host = ResearchTools(client.app.state.research, config)
    ctx = host.begin(owner, research_id)
    selectors = {"file_id": None, "offset": 0, "limit": 30, "page": 1, "sheet": None}
    empty = host.call(ctx, "research.files", selectors)
    assert empty.status == "ok", empty
    assert empty.data["value"] == {"files": []}

    uploaded = client.post(
        f"/api/researches/{research_id}/files",
        params={"filename": "original.csv", "purpose": "data", "operation_id": uuid4().hex},
        content=b"id,value\n001,first\n002,second\n",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    original = uploaded.json()
    listed = host.call(ctx, "research.files", selectors)
    assert listed.status == "ok", listed
    listed_item = {**original, "complete_file": upload_mount(original)}
    assert listed.data["value"] == {"files": [listed_item]}
    preview = host.call(
        ctx, "research.files", {**selectors, "file_id": original["id"], "offset": 1, "limit": 1}
    )
    assert preview.status == "ok", preview
    assert preview.data["value"]["file"] == original
    assert preview.data["value"]["columns"] == ["id", "value"]
    assert preview.data["value"]["rows"] == [["002", "second"]]
    for source, pointer in ((listed, "files/0/complete_file"), (preview, "complete_file")):
        received = host.call(ctx, "evidence.result", {
            "result_ref": source.result_ref + "#/data/value/" + pointer
        })
        assert received.status == "ok"
        assert received.data["value"] == upload_mount(original)
    binding = compact(preview.model_dump(mode="json"))["data"]["value"]
    assert binding["complete_file"] == preview.data["value"]["complete_file"]
    assert binding["original"] == preview.data["value"]["original"]
    url = f"/api/researches/{research_id}/files/{original['id']}/download"
    assert preview.data["value"]["source"]["row_citation"] == {
        "header_row": 1, "first_row": 3, "last_row": 3, "url": url + "#row=3",
    }
    full = host.call(ctx, "research.files", {**selectors, "file_id": original["id"]})
    assert full.data["value"]["source"]["row_citation"] == {
        "header_row": 1, "first_row": 2, "last_row": 3, "url_template": url + "#row=N",
    }
    end = host.call(ctx, "research.files", {**selectors, "file_id": original["id"], "offset": 2})
    assert "row_citation" not in end.data["value"]["source"]
    assert preview.data["value"]["total_rows"] == 2
    assert "files" not in preview.data["value"]

    invalid = host.call(ctx, "research.files", {**selectors, "limit": 201})
    assert invalid.status == "error" and invalid.error.code == "invalid_input", invalid
    other_owner = other_client.get("/api/auth/me").json()["id"]
    other_research_id = create(other_client)["id"]
    denied = host.call(
        host.begin(other_owner, other_research_id),
        "research.files",
        {**selectors, "file_id": original["id"]},
    )
    assert denied.status == "error" and denied.error.code == "not_found", denied


@pytest.mark.parametrize("values", [{"limit": 201}, {"offset": -1}, {"page": 0}, {"file_id": ""}])
def test_invalid_preview_selectors(values):
    with pytest.raises(ValidationError):
        ResearchFilesRead(**values)


def test_private_pdf_search_passage_and_inline_original_share_scope(clients):
    from contextlib import chdir

    import pymupdf

    from grammosaic.research import upload_jobs

    client, other_client, config = clients
    research_id = create(client)["id"]
    other_research = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    service = client.app.state.research
    service.upload_preparation = None
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Terminology")
        pdf.new_page().insert_text((50, 50), "The verified distinction.")
        pdf.set_toc([[1, "Evidence", 2]])
        original = pdf.tobytes()
    base = f"/api/researches/{research_id}/files"
    upload = client.post(
        base,
        params={"filename": "paper.pdf", "purpose": "literature", "operation_id": uuid4().hex},
        content=original,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert upload.status_code == 200, upload.text
    file_id = upload.json()["id"]
    path = base + "/" + file_id
    assert client.get(path + "/prepared").json()["status"] == "queued"

    directory = config.runtime_root / "uploads" / research_id / file_id
    with chdir(directory):
        upload_jobs.prepare("text")
    upload_jobs.save(directory, "metadata", {"status": "local", "fields": {"title": "Paper"}})
    contents = client.get(path + "/prepared", params={"view": "contents"}).json()
    assert contents["bookmarks"] == [{"level": 1, "title": "Evidence", "page": 2}]
    assert contents["source"]["title"] == "Paper"

    host = ResearchTools(service, config)
    ctx = host.begin(owner, research_id)
    result = host.call(
        ctx,
        "research.files",
        {
            "file_id": file_id,
            "view": "search",
            "query": "verified distinction",
        },
    )
    assert result.status == "ok", result
    (item,) = result.data["value"]["items"]
    assert item["page"] == 2
    passage = host.call(
        ctx,
        "research.files",
        {
            "file_id": file_id,
            "view": "passage",
            "passage_id": item["passage_id"],
        },
    )
    assert passage.status == "ok", passage
    value = passage.data["value"]
    assert value["source"]["url"] == path + "/original#page=2"
    assert value["text"] == "The verified distinction."
    assert value["source"]["sha256"] == upload.json()["sha256"]
    downloaded = client.get(path + "/original")
    assert downloaded.content == original
    assert downloaded.headers["content-disposition"].startswith("inline")
    assert other_client.get(path + "/prepared").status_code == 404
    assert other_client.get(path + "/original").status_code == 404
    other_path = f"/api/researches/{other_research}/files/{file_id}/original"
    assert client.get(other_path).status_code == 404


def test_upload_catalog_is_shared_metadata():
    catalog = [{"id": "file-a", "name": "observations.csv", "size_bytes": 900}]
    assert research_content({"files": catalog})["files"] == catalog


def test_workspace_upload_catalog_matches_context_and_is_not_repeated(monkeypatch):
    catalog = [{"id": "file-a", "name": "observations.csv", "size_bytes": 900}]
    monkeypatch.setattr(
        "grammosaic.research.reading.research_overview", lambda *args: {"plans": []}
    )
    monkeypatch.setattr("grammosaic.research.report_editions.selected_reading", lambda *args: None)
    state = model_research_state(None, "alice", "research-a", {"files": catalog})
    assert state["files"] == catalog
    receipt = compact(
        {
            "tool": "workspace.read",
            "status": "ok",
            "result_ref": "saved-read",
            "data": {"value": {"files": catalog}, "reading": state},
        }
    )
    feedback = segment_feedback(receipt, context={"research_state": state}, supplied={})
    assert "files" in feedback["supplied_context_fields"]
    assert "files" not in feedback["data"]["value"]


def test_reader_discovery_and_worker_review_boundaries():
    # Resolve actual registration without invoking a backend or model.
    class Host:
        tools = None

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    host = Host()
    host.tools = {}
    register_tools(host)
    tool = host.tools["research.files"]
    assert tool.effect == "read"
    assert "research.files" in opening_tools(host.tools, [{"kind": "upload"}])
    allowed = allowed_worker_tools(host.tools)
    assert "research.files" in allowed
    # Reviewers can inspect an explicitly supplied saved receipt, but cannot browse
    # arbitrary uploads across their independently bounded evidence selection.
    assert "research.files" not in stage_tools({"review": {"facts": {"nodes": {}}}}, allowed)
    assert review_saved_source_allowed({}, "research.files")
    assert "complete_file" in tool.description and "code.execute" in tool.instructions()
    assert "code.execute" not in tool.instructions({"research.files"})


def test_saved_upload_passage_preserves_original_file_and_page_identity():
    original = {
        "tool": "research.files",
        "status": "ok",
        "result_ref": "upload-read",
        "data": {
            "value": {
                "file": {
                    "id": "file-a",
                    "filename": "paper.pdf",
                    "purpose": "literature",
                    "sha256": "immutable-hash",
                },
                "format": "pdf",
                "page": 3,
                "page_count": 12,
                "text": "Original passage",
            }
        },
    }
    selected = "upload-read#/data/value/text"
    reading = evidence_reading(
        {
            "tool": "evidence.result",
            "status": "ok",
            "result_ref": "passage-read",
            "input": {"result_ref": selected},
        },
        {"upload-read": original},
    )
    assert reading["source"] == {
        "kind": "upload",
        "provenance": "user_provided",
        "id": "file-a",
        "filename": "paper.pdf",
        "purpose": "literature",
        "sha256": "immutable-hash",
    }
    assert reading["reading"]["location"]["page"] == 3
    assert reading["read"]["arguments"]["result_ref"] == selected
    assert "Original passage" not in str(reading)


def test_reviewer_reads_exact_saved_upload_passage_with_provenance(monkeypatch):
    from grammosaic.assistant.tasks.reviewers import source_evidence_directory

    original = {
        "tool": "research.files",
        "status": "ok",
        "result_ref": "upload-read",
        "input": {"file_id": "file-a", "page": 3},
        "data": {
            "value": {
                "file": {
                    "id": "file-a",
                    "filename": "paper.pdf",
                    "purpose": "literature",
                    "sha256": "immutable-hash",
                },
                "source": {
                    "title": "paper.pdf",
                    "page_start": 3,
                    "page_end": 3,
                    "url": "/api/researches/study-a/files/file-a/download",
                },
                "format": "pdf",
                "page": 3,
                "text": "Original passage",
            }
        },
    }
    monkeypatch.setattr(
        "grammosaic.research.evidence_readings.read_saved_evidence", lambda *args: original
    )
    selected = "upload-read#/data/value/text"
    directory = source_evidence_directory(
        None, SimpleNamespace(owner="alice", research_id="study-a"), [selected]
    )
    assert directory[0]["read"]["arguments"]["result_ref"] == selected
    assert directory[0]["source"]["sha256"] == "immutable-hash"
    assert directory[0]["reading"]["location"]["page_start"] == 3
    assert directory[0]["availability"] == "ok"
    assert "Original passage" not in str(directory)


def test_report_citation_recovers_upload_through_saved_evidence_wrapper():
    from grammosaic.assistant.tools.handlers.workspace import WorkspaceTools

    original = {
        "tool": "research.files",
        "status": "ok",
        "result_ref": "upload-read",
        "data": {
            "value": {
                "file": {
                    "id": "file-a",
                    "filename": "paper.pdf",
                    "purpose": "literature",
                    "sha256": "immutable-hash",
                },
                "source": {"page_start": 3, "page_end": 3},
                "text": "Original passage",
            }
        },
    }
    wrapper = {
        "tool": "evidence.result",
        "status": "ok",
        "result_ref": "passage-read",
        "input": {"result_ref": "upload-read#/data/value/text"},
        "data": {"value": "Original passage"},
    }
    host = SimpleNamespace(saved_result=lambda *args: original)
    ctx = SimpleNamespace(results={"passage-read": wrapper})
    item = WorkspaceTools._report_evidence(host, ctx, "passage-read#/data/value")
    assert item.reference == "passage-read#/data/value"
    assert item.tool == "research.files"
    assert item.value["source"]["sha256"] == "immutable-hash"
    assert item.value["location"] == {"page_start": 3, "page_end": 3}
    assert "Original passage" not in str(item.value)


def test_public_zip_and_standalone_file_counts_survive_focused_followup():
    source = {"url": "https://example.org/data.zip", "archive_file_id": "download"}
    archive = {"id": "batch", "filename": "data.zip", "skipped_count": 2}
    files = [{"id": "single"}] + [
        {"id": name, "archive": {**archive, "path": name}, "public_source": source}
        for name in ("a.csv", "b.csv")
    ]
    directory = _upload_directory(files, "study")
    assert len(directory) == 2
    focused = scoped_state({"files": files}, {"a.csv"})
    assert focused["files"] == [files[1]]
    assert study_counts({"files": directory}) == focused["study_counts"] == {"files": 3}


def test_zip_directory_is_one_reader_and_exact_member_is_a_script_input(clients):
    client, _, config = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    host = ResearchTools(client.app.state.research, config)
    ctx = host.begin(owner, rid)
    batch = packed(("one/table.csv", b"id\nFirst\n"), ("two/table.csv", b"id\nSecond\n"))
    files = send(client, rid, batch).json()["files"]
    origin = files[0]["archive"]
    send(client, rid, packed(("three/table.csv", b"id\nThird\n")))
    study = client.get(f"/api/researches/{rid}").json()
    state = model_research_state(host.service, owner, rid, study)
    assert len(state["files"]) == 2
    assert study_counts(state)["files"] == len(study["files"]) == 3
    first = state["files"][0]
    assert first["count"] == 2 and first["kind"] == "zip_import"
    assert first["read"] == {"tool": "research.files", "archive_id": origin["id"]}
    query = {"archive_id": origin["id"], "limit": 1}
    page = host.call(ctx, "research.files", query).data["value"]
    assert page["files"] == [{**files[0], "complete_file": upload_mount(files[0])}]
    assert page["total"] == 2
    query["offset"] = page["next_offset"]
    page = host.call(ctx, "research.files", query).data["value"]
    assert page["next_offset"] is None
    (file,) = page["files"]
    assert file["archive"]["path"] == "two/table.csv"
    original = host.call(ctx, "research.files", {"file_id": file["id"]}).data["value"]
    assert original["rows"] == [["Second"]]
    assert original["source"]["archive"]["path"] == "two/table.csv"
    run = client.post(
        f"/api/researches/{rid}/code-runs",
        json={
            "operation_id": uuid4().hex,
            "title": "Read nested member",
            "language": "python",
            "files": [{"kind": "upload", "name": "nested.csv", "file_id": file["id"]}],
            "code": "print(open('files/nested.csv').read().splitlines()[1])",
        },
    )
    run.raise_for_status()
    assert run.json()["stdout"].strip() == "Second"


def test_attachment_reads_only_the_selected_owned_version_of_a_named_file(clients):
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.assistant.tasks.object_readings import object_readings
    from grammosaic.research.code_inputs import UploadInput
    from grammosaic.research.discussion_contracts import UploadReference

    client, other, config = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    service = client.app.state.research
    host = ResearchTools(service, config)

    def upload(value):
        return client.post(
            f"/api/researches/{rid}/files",
            params={"filename": "例子.csv", "purpose": "data", "operation_id": uuid4().hex},
            content=f"语言,有无\n甲,无\n乙,{value}\n".encode(),
            headers={"Content-Type": "application/octet-stream"},
        ).json()

    first, second = upload(""), upload("无")
    ref = UploadReference(file_id=first["id"], sha256=first["sha256"])
    path = f"/api/researches/{rid}/references/read"
    assert other.post(path, json=ref.model_dump()).status_code == 404
    assert (
        client.post(path, json={**ref.model_dump(), "sha256": second["sha256"]}).status_code == 409
    )
    snapshot = freeze_reference(service, owner, rid, ref)
    assert snapshot["value"]["filename"] == "例子.csv" and "rows" not in snapshot["value"]
    assert snapshot["header"] == {
        "format": "csv",
        "columns": ["语言", "有无"],
        "encoding": "utf-8-sig",
    }
    ctx = host.begin(owner, rid)
    ctx.references = [snapshot]
    reading, = object_readings(service, ctx, None)
    assert UploadInput.model_validate(reading["complete_file"]).file_id == first["id"]
    from grammosaic.assistant.tasks.actions import read_discussion
    from grammosaic.assistant.workflows.tool_feedback import compact

    attachment, = read_discussion(host, ctx)
    opening = compact(attachment, candidate_read=True)["data"]["value"]
    assert opening["complete_file"] == reading["complete_file"]
    assert opening["header"] == snapshot["header"]
    assert opening["read"] == reading["read"]
    tool = reading["read"]
    rows = host.call(ctx, tool["tool"], tool["arguments"]).data["value"]
    assert rows["rows"] == [["甲", "无"], ["乙", ""]]
    assert rows["source"]["sha256"] == first["sha256"]
    assert rows["complete_file"] == opening["complete_file"]
    assert host.call(ctx, "research.files", {
        "file_id": second["id"],
    }).data["value"]["complete_file"]["name"] != opening["complete_file"]["name"]

    # A suggestion can retain just the disputed cell with its row context.
    cell = {**ref.model_dump(), "row_indices": [1], "column": "有无"}
    assert other.post(path, json=cell).status_code == 404
    assert client.post(path, json={**cell, "row_indices": [2]}).status_code == 409
    assert client.post(path, json={**cell, "sha256": second["sha256"]}).status_code == 409
    snapshot = client.post(path, json=cell).json()
    assert snapshot["request"] == cell and "rows" not in snapshot["value"]
    ctx.references = [snapshot]
    reading, = object_readings(service, ctx, None)
    tool = reading["read"]
    assert tool["arguments"]["target"] == {
        "kind": "upload", "id": first["id"], "version": first["sha256"],
        "row_indices": [1], "column": "有无",
    }
    assert reading["complete_file"]["file_id"] == first["id"]
    result = host.call(ctx, tool["tool"], tool["arguments"])
    assert result.data["evidence"]["original"]["table"]["rows"] == [["乙", ""]]
