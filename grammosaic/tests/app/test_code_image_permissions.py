"""Real study files and local code runs. No live model or user records."""

import json
import threading
from io import BytesIO
from uuid import uuid4

import openpyxl
import pymupdf
import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_images, code_inputs, page_images
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.knowledge import coding, ok, read, run, save, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import op


def original(fmt):
    with pymupdf.open() as doc:
        page = doc.new_page(width=160, height=100)
        page.insert_text((10, 25), "gloss DEM")
        return doc.tobytes() if fmt == "pdf" else page.get_pixmap().tobytes(fmt)


def permit(f, item, scope, revision):
    return page_images.permit(
        f.service,
        f.owner,
        f.id,
        page_images.SetPagePermission(
            source={"kind": "upload", "id": item["id"]},
            version=item["sha256"],
            revision=revision,
            scope=scope,
            regions=[{"page": 1, "region": [0.0, 0.0, 1.0, 1.0]}] if scope == "regions" else [],
        ),
    )


def mount(item, name="raw"):
    return {"name": name, "kind": "upload", "file_id": item["id"]}


def resolve(f, directory, item):
    return code_inputs.resolve_files(
        f.service, f.owner, f.id, [code_inputs.UploadInput(**mount(item))], directory
    )[0]


@pytest.mark.parametrize("fmt", ["pdf", "png", "jpeg"])
def test_raw_upload_needs_document_permission_even_for_full_page_region(study, tmp_path, fmt):
    f = study
    data = original(fmt)
    item = upload(f, data, "source." + fmt)
    with pytest.raises(InvalidInputError):
        resolve(f, tmp_path / "none", item)
    assert not (tmp_path / "none" / "raw").exists()
    region = permit(f, item, "regions", 0)
    with pytest.raises(InvalidInputError):
        resolve(f, tmp_path / "region", item)
    allowed = permit(f, item, "document", region.revision)
    doc = resolve(f, tmp_path / "approved", item)
    assert (tmp_path / "approved" / "raw").read_bytes() == data
    assert doc.provenance["image_dependencies"] == [
        {"file_id": item["id"], "version": item["sha256"], "revision": allowed.revision}
    ]
    assert doc.preview is None
    duplicate = upload(f, data, "other." + fmt)
    with pytest.raises(InvalidInputError):
        resolve(f, tmp_path / "duplicate", duplicate)


def test_pdf_text_stays_readable_and_zip_members_need_separate_grants(study, tmp_path):
    f = study
    pdf = original("pdf")
    batch = packed(("paper.pdf", pdf), ("second.pdf", pdf))
    first, second = ok(send(f.a, f.id, batch, uuid4().hex))["files"]
    tools = ResearchTools(f.service, f.config)
    text = tools.call(tools.begin(f.owner, f.id), "research.files", {"file_id": first["id"]})
    assert text.status == "ok" and "gloss DEM" in text.data["value"]["text"]
    permit(f, first, "document", 0)
    first_input = resolve(f, tmp_path / "yes", first)
    assert first_input.provenance["upload"]["archive"]["path"] == "paper.pdf"
    with pytest.raises(InvalidInputError):
        resolve(f, tmp_path / "no", second)


@pytest.mark.parametrize(
    "name,data",
    [
        ("notes.txt", original("pdf")),
        ("corpus.csv", original("jpeg")),
        ("metadata.json", original("png")),
        ("draft.docx", original("pdf")),
        ("scan.pdf", original("png")),
        ("book.txt", packed(("fig.png", original("png")))),
        ("rows.tsv", b"prefix\tdata:image/png;base64,abc"),
    ],
    ids=[
        "pdf-in-text", "jpeg-in-csv", "png-in-json", "pdf-in-docx",
        "png-in-pdf", "archive-in-text", "embedded-image-in-tsv",
    ],
)
def test_binary_or_mislabelled_uploads_do_not_take_the_text_route(name, data):
    for for_script in (False, True):
        with pytest.raises(InvalidInputError):
            code_images.classify_upload(data, name, for_script=for_script)


def test_office_member_uses_content_and_path_without_excluding_printer_settings():
    ordinary = packed(("xl/printerSettings/first.bin", b"driver record"))
    assert not code_images.classify_upload(ordinary, "data.xlsx")
    hidden = packed(("word/extra.dat", original("png")))
    assert not code_images.classify_upload(hidden, "paper.docx", for_script=False)
    with pytest.raises(InvalidInputError):
        code_images.classify_upload(hidden, "paper.docx")


def test_embedded_image_exposes_cells_but_never_raw_sheet(study, tmp_path):
    f = study
    book = openpyxl.Workbook()
    book.active.append(["form", "pos"])
    book.active.append(["te", "DET"])
    output = BytesIO()
    book.save(output)
    sheet = upload(f, output.getvalue(), "clean.xlsx")
    assert resolve(f, tmp_path / "sheet", sheet).format == "xlsx"
    book.active.add_image(openpyxl.drawing.image.Image(BytesIO(original("png"))), "A3")
    output = BytesIO()
    book.save(output)
    illustrated = upload(f, output.getvalue(), "example.xlsx")
    with pytest.raises(InvalidInputError, match=r"research.files.*input_refs"):
        resolve(f, tmp_path / "images", illustrated)
    tools = ResearchTools(f.service, f.config)
    ctx = tools.begin(f.owner, f.id)
    read = tools.call(ctx, "research.files", {"file_id": illustrated["id"]})
    assert read.status == "ok" and read.data["value"]["rows"][0] == ["te", "DET"]
    work = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Read supplied cells",
            "language": "python",
            "input_refs": [{"name": "table", "reference": read.result_ref + "#/data/value/rows"}],
            "code": "import json\nprint(json.load(open('input.json'))['table'][0][1])",
        },
    )
    assert work.status == "ok" and work.data["value"]["stdout"].strip() == "DET", work
    assert not code_images.evidence_dependencies(f.service, f.owner, f.id, work.model_dump())


SCRIPT = """from pathlib import Path
assert Path("files/raw").read_bytes().startswith(b"%PDF-")
Path("outputs/labels.csv").write_text("language,category,why\\nabc,Y,gloss DEM\\n")
print("gloss DEM")
"""


def test_revocation_reaches_text_products_aliases_receipts_and_inline_inputs(study):
    f = study
    scope = f.service, f.owner, f.id
    doc = upload(f, original("pdf"), "study.pdf")
    table = upload(f, "language,pos\nabc,DET\n")
    permit(f, doc, "document", 0)
    tools = ResearchTools(f.service, f.config)
    ctx = tools.begin(f.owner, f.id)
    execution = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Read page",
            "language": "python",
            "code": SCRIPT,
            "files": [mount(doc), mount(table, "table")],
        },
    )
    assert execution.status == "ok" and execution.data["value"]["status"] == "succeeded", execution
    rid = execution.data["value"]["id"]
    approved = code_images.evidence_dependencies(*scope, execution.model_dump())
    assert approved and approved[0]["file_id"] == doc["id"]
    artifact = {"run_id": rid, "name": "labels.csv"}
    read = tools.call(ctx, "code.artifact", artifact)
    assert read.status == "ok" and "gloss DEM" in read.data["value"]["content"], read
    inline = tools.call(
        ctx,
        "code.execute",
        {
            "title": "Recode",
            "language": "python",
            "input_refs": [
                {"name": "table", "reference": read.result_ref + "#/data/value/content"}
            ],
            "code": "import json\nprint(json.load(open('input.json'))['table'])",
        },
    )
    assert inline.status == "ok" and "gloss DEM" in inline.data["value"]["stdout"], inline
    assert code_images.evidence_dependencies(*scope, inline.model_dump()) == approved
    selected = dict(
        kind="artifact", run_id=rid, artifact_name="labels.csv", row_indices=[0], name="x"
    )
    second = run(f, "print(open('files/x').read())", [selected])
    assert second.status == "succeeded" and "gloss DEM" in second.stdout
    assert second.resolved_files[0].provenance["image_dependencies"] == approved
    alias = dict(kind="run_input", run_id=second.id, input_name="x", name="renamed.txt")
    raw = dict(kind="run_input", run_id=rid, input_name="raw", name="also.txt")
    permit(f, doc, "none", 1)
    for old in (read, execution, inline):
        with pytest.raises(InvalidInputError):
            code_images.evidence_dependencies(*scope, old.model_dump())
    for ref in (raw, alias, selected):
        denied = run(f, "print('must not start')", [ref])
        assert denied.status == "failed" and not denied.stdout and not denied.started_at, denied
    repeated = code.execute(*scope, op(title="Repeat", language="python", repeat_run_id=rid))
    assert repeated.status == "failed" and not repeated.started_at
    with pytest.raises(InvalidInputError):
        run(f, "pass", [], inherit_inputs_from_run_id=inline.data["value"]["id"])
    with pytest.raises(InvalidInputError):
        code_inputs.check_image_dependencies(*scope, inline.data["value"]["id"])
    for tool, args in (
        ("code.read", {"run_id": rid}),
        ("code.read", {"run_id": rid, "input_file": "raw"}),
        ("code.read", {"run_id": second.id}),
        ("code.artifact", artifact),
    ):
        result = tools.call(ctx, tool, args)
        assert result.status == "error" and "gloss DEM" not in str(result), result
    neutral = dict(kind="run_input", run_id=rid, input_name="table", name="sheet.csv")
    ordinary = run(f, "print(open('files/sheet.csv').read())", [neutral])
    assert ordinary.status == "succeeded" and "DET" in ordinary.stdout
    assert tools.call(ctx, "code.read", {"run_id": rid, "input_file": "table"}).status == "ok"
    listed = tools.call(ctx, "code.list", {})
    visible = {item["id"] for item in listed.data["items"]}
    assert rid not in visible and second.id not in visible and ordinary.id in visible
    # The researcher can still review their own saved scientific work.
    assert b"gloss DEM" in code.calculation_input(*scope, rid, "labels.csv")[0]
    permit(f, doc, "document", 2)
    with pytest.raises(InvalidInputError):
        code_inputs.check_image_dependencies(*scope, second.id)
    assert run(f, SCRIPT, [mount(doc)]).status == "succeeded"


def test_queued_withdrawal_prevents_start_and_preserves_unrelated_work(study, monkeypatch):
    f = study
    doc = upload(f, original("pdf"), "study.pdf")
    permit(f, doc, "document", 0)
    wait = threading.Event()
    start = code._run_calculation

    def delay(*args, **kwargs):
        assert wait.wait(10)
        return start(*args, **kwargs)

    monkeypatch.setattr(code, "_run_calculation", delay)
    try:
        protected = run(f, SCRIPT, [mount(doc)], background=True)
        other = run(f, "print('ordinary table')", [], background=True)
        permit(f, doc, "none", 1)
        wait.set()
        scope = f.service, f.owner, f.id
        blocked = wait_for_code(scope, protected)
        assert blocked.status == "stopped" and not blocked.started_at, blocked
        permitted = wait_for_code(scope, other)
        assert permitted.status == "succeeded" and "ordinary table" in permitted.stdout
    finally:
        wait.set()
        f.service.numerical_executor.shutdown()


def test_partial_file_after_failed_computation_keeps_page_origin(study):
    f = study
    doc = upload(f, original("png"), "sheet.png")
    permit(f, doc, "document", 0)
    failed = run(
        f,
        "open('outputs/first.txt','w').write('partial gloss')\nraise ValueError('incomplete')",
        [mount(doc)],
    )
    assert failed.status == "failed" and failed.recovery_files[0].name == "first.txt"
    recovery = dict(kind="recovery_file", filename="first.txt", name="attempt", run_id=failed.id)
    accepted = run(f, "print(open('files/attempt').read())", [recovery])
    assert "partial gloss" in accepted.stdout
    permit(f, doc, "none", 1)
    with pytest.raises(InvalidInputError):
        code_inputs.check_image_dependencies(f.service, f.owner, f.id, accepted.id)
    assert run(f, "pass", [recovery]).status == "failed"


def test_external_chart_and_manifest_cannot_reintroduce_a_protected_table(study):
    f = study
    doc = upload(f, original("png"), "sheet.png")
    permit(f, doc, "document", 0)
    source = run(f, "open('outputs/counts.csv','w').write('form,n\\nka,6\\n')", [mount(doc)])
    position = {"run_id": source.id, "artifact_name": "counts.csv"}
    manifest = {
        "title": "Nouns",
        "description": "Pair count",
        "chart": {"kind": "bar", "source": position, "x": "form", "y": "n"},
        "selections": [
            {
                "id": "m",
                "label": "count",
                "unit": "token",
                "sources": [{**position, "row_indices": [0], "sample_members": True}],
            }
        ],
    }
    source_spec = {"run_id": source.id, "file": "counts.csv", "rows": [0]}
    science = {"title": "Count", "items": [{"source": source_spec}]}
    second = run(
        f,
        f"open('outputs/count.view.json','w').write({json.dumps(manifest)!r})\n"
        f"open('outputs/count.science.json','w').write({json.dumps(science)!r})",
        [],
    )
    tools = ResearchTools(f.service, f.config)
    ctx = tools.begin(f.owner, f.id)
    chart = {"run_id": second.id, "name": "count.view.json"}
    pointer = {
        "run_id": second.id,
        "name": "count.science.json",
        "source_pointer": "/items/0/source",
    }
    requests = [{**chart, "mark_query": ""}, {**chart, "selection_ids": ["m"]}, pointer]
    members = dict(
        kind="chart_members",
        run_id=second.id,
        artifact_name=chart["name"],
        name="members",
        selection_ids=["m"],
    )
    for args in requests:
        readback = tools.call(ctx, "code.artifact", args)
        assert readback.status == "ok", (readback, second)
        assert readback.data["value"]["image_dependencies"][0]["file_id"] == doc["id"]
    extracted = run(f, "print(open('files/members').read())", [members])
    assert extracted.status == "succeeded", extracted
    permit(f, doc, "none", 1)
    for args in requests:
        assert tools.call(ctx, "code.artifact", args).status == "error"
    assert run(f, "pass", [members]).status == "failed"
    with pytest.raises(InvalidInputError):
        code_inputs.check_image_dependencies(f.service, f.owner, f.id, extracted.id)


def test_revoked_during_publication_cannot_post_results(study, monkeypatch):
    f = study
    doc = upload(f, original("pdf"), "study.pdf")
    permit(f, doc, "document", 0)
    publish = code._publish

    def withdraw(*args, **kwargs):
        permit(f, doc, "none", 1)
        return publish(*args, **kwargs)

    monkeypatch.setattr(code, "_publish", withdraw)
    result = run(f, SCRIPT, [mount(doc)])
    assert result.status == "stopped" and not result.artifacts and not result.stdout, result
    assert not result.recovery_files and "授权" in result.error


def test_formula_can_be_saved_but_replay_cannot_export_raw_document(study):
    f = study
    doc = upload(f, original("pdf"), "study.pdf")
    permit(f, doc, "document", 0)
    result = run(f, SCRIPT, [mount(doc)])
    assert result.status == "succeeded", result
    (table,) = save(f, coding(dict(kind="artifact", run_id=result.id, artifact_name="labels.csv")))
    entry = {"id": table["id"], "include": "note", "scripts": True}
    assert not f.a.post(
        f.base + "/retain", json=op(entries=[{**entry, "input_files": ["raw"]}])
    ).is_success
    (personal,) = ok(f.a.post(f.base + "/retain", json=op(entries=[entry])))
    assert read(f, personal)["statement"] == read(f, table)["statement"]
    permit(f, doc, "none", 1)
    replay = ok(f.a.post(f.base + "/recipe", json={"id": table["id"], "program": True}))
    assert not replay["ready"] and "file/raw" in replay["missing"]
    blocked = run(f, "pass", [dict(kind="knowledge", edition_id=table["id"], name="table")])
    assert blocked.status == "failed" and not blocked.started_at, blocked
