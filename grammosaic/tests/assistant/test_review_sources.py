"""Check the actual boundary between the parent task and an independent review."""

import csv
import io
import json
from uuid import uuid4

import pymupdf
import pytest
from pydantic import ValidationError

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.review_sources import ReviewSource, load_sources
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research import files, page_images, projects
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools
from tests.fixtures.knowledge import study as study
from tests.fixtures.research_archives import packed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def upload(host, ctx, name, raw, purpose="data"):
    return files.save_upload(
        host.service, ctx.owner, ctx.research_id, io.BytesIO(raw), name, purpose,
        uuid4().hex, archive=name.endswith(".zip"),
    )


def select(result, pointer="", *, whole=False):
    return ReviewSource(result_ref=result.result_ref + pointer, whole_file=whole)


def reject(host, ctx, *requests):
    for request in requests:
        with pytest.raises(ToolFailure) as error:
            load_sources(host.service, ctx, [request])
        assert error.value.code == "invalid_reference"


def test_preview_exact_lookup_and_full_upload_have_distinct_visible_scope(tools):
    ctx = begin(tools)
    raw = b'key,value\nA,hidden\nB,"two\nlines"\nC,also hidden\nB,004\n'
    item = upload(tools, ctx, "my-opinion.csv", raw)
    kwargs = {"file_id": item["id"]}
    preview = call(tools, ctx, "research.files", **kwargs, offset=1, limit=1)
    lookup = call(
        tools, ctx, "research.files", **kwargs, lookup_column="key", lookup_values=["B"],
    )
    packet = load_sources(
        tools.service, ctx, [select(preview), select(lookup, "#/data/value/rows/1")]
    )
    assert list(packet.files) == ["S1.csv", "S2.csv"]
    assert packet.readings[1]["same_original_bytes_as"] == "S1"
    for n, (record, index) in enumerate([("two\nlines", 1), ("004", 3)]):
        reading, origin = packet.readings[n], packet.origins[n]
        assert reading["id"] == origin["id"] == f"S{n + 1}"
        assert reading["text"].encode() == packet.files[reading["path"]]
        assert list(csv.reader(io.StringIO(reading["text"]))) == [["key", "value"], ["B", record]]
        assert origin["scope"]["row_indices"] == [index]
        assert origin["sha256"] == item["sha256"]
        assert origin["file_id"] == item["id"]
    visible = json.dumps(packet.readings)
    for marker in ("result:", "my-opinion", item["id"], item["sha256"], "hidden", ctx.research_id):
        assert marker not in visible
    assert load_sources(tools.service, ctx, [select(preview, whole=True)]).files == {"S1.csv": raw}
    reject(
        tools, ctx, select(lookup, whole=True), select(preview, "#/data/value/rows", whole=True),
        select(preview, "#/data/value/rows/0/1"), select(preview, "#/input"),
        select(call(tools, ctx, "research.files"), whole=True),
    )
    for invalid in ({"note": "my verdict"}, {"whole_file": "false"}):
        with pytest.raises(ValidationError):
            ReviewSource(result_ref=preview.result_ref, **invalid)


def test_unissued_parent_and_changed_bytes_cannot_expand_a_reread(tools):
    ctx = begin(tools)
    item = upload(tools, ctx, "original.csv", b"x,y\n1,a\n2,b\n")
    result = call(tools, ctx, "research.files", file_id=item["id"])
    later = tools.begin(ctx.owner, ctx.research_id)
    later.results[result.result_ref] = result.model_dump()
    later.trace.append({"result": result.model_dump(), "arguments": result.input})
    ref = result.result_ref + "#/data/value/rows/1"
    reread = call(tools, later, "evidence.result", result_ref=ref)
    request = select(reread)
    packet = load_sources(tools.service, later, [request])
    assert packet.files == {"S1.csv": b"x,y\r\n2,b\r\n"}
    assert packet.origins[0]["original_ref"] == ref
    reject(
        tools, later, select(result), select(result, "#/data/value/rows/0"),
        select(reread, whole=True), select(reread, "#/data/value/0"),
    )
    del later.results[result.result_ref]
    reject(tools, later, request)
    other = begin(tools)
    other.results.update(ctx.results)
    reject(tools, other, select(result))
    _, path = files.original_file(tools.service, ctx.owner, ctx.research_id, item["id"])
    path.chmod(0o600)
    path.write_bytes(b"x,y\n3,c\n4,d\n")
    reject(tools, ctx, select(result), select(result, whole=True))


def test_only_requested_passage_and_pdf_page_text_are_visible(tools):
    ctx = begin(tools)
    text = upload(tools, ctx, "citation.txt", b"hidden\nReported in Smith.\nsecret", "literature")
    original = call(tools, ctx, "research.files", file_id=text["id"])
    found = call(
        tools, ctx, "evidence.find_passages", result_ref=original.result_ref,
        text="Smith", include_text=True,
    )
    page = select(found, "#/data/value/passages/0/text/@0:8")
    with pymupdf.open() as pdf:
        for label in ("unrelated", "Original words"):
            pdf.new_page().insert_text((50, 70), label)
        document = upload(tools, ctx, "book.pdf", pdf.tobytes(), "literature")
    reader = call(tools, ctx, "research.files", file_id=document["id"], page=2)
    packet = load_sources(tools.service, ctx, [page, select(reader)])
    assert packet.files == {"S1.txt": b"Reported", "S2.txt": b"Original words\n"}
    assert packet.origins[0]["original_ref"] == original.result_ref + "#/data/value/text/@7:15"
    assert packet.readings[1]["scope"]["page"] == 2
    reject(tools, ctx, select(found, whole=True), select(reader, whole=True))


def test_fixed_project_member_only_and_bounded_display_after_edit(tools):
    ctx = begin(tools)
    raw = b"# original\n" + b"x" * 9000
    archive = packed(("src/main.R", raw), ("src/secret.R", b"hidden"), ("binary", b"\xff\0"))
    project = upload(tools, ctx, "received.zip", archive, "auto")["project"]
    args = {"project_id": project["id"], "revision": project["revision"]}
    detail = call(tools, ctx, "research.files", **args, path="src/main.R", limit=10)
    projects.change(
        tools.service, ctx.owner, ctx.research_id, project["id"],
        projects.ProjectChange(
            operation_id=uuid4().hex, base_revision=project["revision"],
            action="edit", path="src/main.R", text="changed",
        ),
    )
    packet = load_sources(tools.service, ctx, [select(detail), select(detail, whole=True)])
    assert packet.files == {"S1.txt": raw[:10], "S2.r": raw}
    assert packet.readings[1]["truncated"]
    assert packet.readings[1]["shown_characters"] == 8000
    assert packet.origins[1]["revision"] == project["revision"]
    assert "src/" not in json.dumps(packet.readings)
    reject(
        tools, ctx, select(call(tools, ctx, "research.files", **args), whole=True),
        select(call(tools, ctx, "research.files", **args, path="binary"), whole=True),
    )


def test_review_of_a_program_supplies_only_verified_requested_lines(saved_csv):
    _, service, owner, study, run, _ = saved_csv
    host = ResearchTools(service, service.config)
    ctx = host.begin(owner, study)

    def program(text):
        with service.database.session() as session:
            row = session.get(CodeRunRow, run.id)
            row.payload = {**row.payload, "code": text}
            session.commit()

    program("# undisclosed\nx=7\nprint(x)\n")
    page = call(host, ctx, "code.read", run_id=run.id,
                text={"field": "code", "start_line": 2, "line_count": 1})
    packet = load_sources(service, ctx, [select(page)])
    assert packet.files == {"S1.py": b"x=7\n"}
    assert packet.readings[0]["scope"] == {
        "kind": "script_lines", "line_start": 2, "line_end": 2,
    }
    assert "undisclosed" not in str(packet.readings)
    reject(host, ctx, select(page, whole=True), select(page, "#/data/value/run_id"),
           select(call(host, ctx, "code.read", run_id=run.id)),
           select(call(host, ctx, "code.read", run_id=run.id, text={"field": "stdout"})))
    program("# undisclosed\nx=9\nprint(x)\n")
    reject(host, ctx, select(page))
    host.close()


def test_artifact_rows_and_complete_bytes_recheck_current_image_dependencies(saved_csv):
    _, service, owner, study, run, raw = saved_csv
    host = ResearchTools(service, service.config)
    ctx = host.begin(owner, study)
    args = {"name": "data.csv", "run_id": run.id}
    full = call(host, ctx, "code.artifact", **args)
    selected = call(host, ctx, "code.artifact", **args, row_indices=[1])
    packet = load_sources(service, ctx, [select(selected), select(full, whole=True)])
    assert packet.files == {"S1.csv": b"category,value,group\r\nA,3,g2\r\n", "S2.csv": raw}
    reject(host, ctx, select(selected, whole=True), select(full))
    indirect = call(host, ctx, "evidence.result", result_ref=selected.result_ref)
    with pymupdf.open() as pdf:
        pdf.new_page()
        item = upload(host, ctx, "original.pdf", pdf.tobytes(), "literature")
    change = page_images.SetPagePermission(
        source={"kind": "upload", "id": item["id"]}, version=item["sha256"],
        revision=0, scope="document",
    )
    grant = page_images.permit(service, owner, study, change)
    dependency = {"file_id": item["id"], "version": item["sha256"], "revision": grant.revision}
    with service.database.session() as session:
        row = session.get(CodeRunRow, run.id)
        row.payload = {**row.payload, "source_refs": [{"image_dependencies": [dependency]}]}
        session.commit()
    restricted = call(host, ctx, "code.artifact", **args, row_indices=[1])
    assert restricted.data["value"]["image_dependencies"] == [dependency]
    reject(host, ctx, select(restricted), select(indirect), select(full, whole=True))
    host.close()


def test_borrowed_knowledge_and_its_reread_are_not_transferable(study):
    from tests.fixtures.knowledge import SECRET, lend, new_study

    personal, _ = lend(study)
    target = new_study(study)
    host = ResearchTools(target.service, target.config)
    ctx = host.begin(target.owner, target.id)
    rows = call(host, ctx, "knowledge.rows", id=personal["id"], rows=[1])
    assert SECRET in json.dumps(rows.data)
    indirect = call(
        host, ctx, "evidence.result", result_ref=rows.result_ref + "#/data/value/records/0",
    )
    reject(host, ctx, select(rows), select(indirect))
    host.close()


@pytest.mark.parametrize("borrowed", [True, False])
def test_unavailable_or_borrowed_upstream_run_blocks_an_ordinary_csv(saved_csv, borrowed):
    from tests.fixtures.saved_chart import add_csv

    _, service, owner, study_id, run, raw = saved_csv
    host = ResearchTools(service, service.config)
    ctx = host.begin(owner, study_id)
    if borrowed:
        with service.database.session() as session:
            row = session.get(CodeRunRow, run.id)
            row.payload = {
                **row.payload,
                "source_refs": [{"name": "private", "borrowed": {"edition_id": "temporary"}}],
            }
            session.commit()
    downstream = run.model_copy(update={"id": "copy", "operation_id": "copy", "artifacts": []})
    add_csv(service, downstream, "results.csv", raw)
    with service.database.session() as session:
        row = session.get(CodeRunRow, downstream.id)
        row.payload = {
            **row.payload, "resolved_files": [{
                "kind": "artifact", "provenance": {"run_id": run.id if borrowed else "missing"},
            }],
        }
        session.commit()
    output = call(host, ctx, "code.artifact", run_id=downstream.id, name="results.csv")
    reject(host, ctx, select(output, whole=True))
    host.close()


def test_reopened_abstract_keeps_its_scope_and_no_sibling_or_search_metadata(tools):
    from grammosaic.assistant.tasks.store import TaskStore
    from tests.fixtures.assistant.source_receipts import source, task

    author = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task(tools, author, store)
    root = source(
        author, store, "web.fetch", {
            "title": "Title", "format": "html", "url": "https://example.org/paper",
            "sha256": "a" * 64, "reading_scope": "page_read",
            "passages": ["Only an abstract.", "Hidden methods."],
            "locations": [{"part": "abstract"}, {"part": "body"}],
        },
    )
    later = tools.begin(author.owner, author.research_id)
    reference = root + "#/data/value/passages/0"
    reopened = call(tools, later, "literature.read", source_ref=reference)
    reject(tools, later, ReviewSource(result_ref=root + "#/data/value/passages/1"))
    packet = load_sources(tools.service, later, [select(reopened)])
    assert packet.files == {"S1.txt": b"Only an abstract."}
    assert packet.origins[0]["original_ref"] == reference
    assert packet.readings[0]["scope"]["kind"] == "abstract_only"
    assert "example.org" not in json.dumps(packet.readings)
    title = call(tools, later, "evidence.result", result_ref=root + "#/data/value/title")
    reject(tools, later, select(title))
