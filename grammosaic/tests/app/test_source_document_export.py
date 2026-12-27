"""A saved source body and its catalogue entry have different citation scopes."""
# ruff: noqa: F401,F811

import hashlib
import json

from grammosaic.research import code_export
from grammosaic.research.knowledge.scope import document_address, native_identity
from tests.fixtures.knowledge import receipt, study


def section():
    text = "## Summary\r\n甲乙丙丁"
    return dict(
        source=dict(database="grambank", version="edition-2"),
        section=dict(
            text=text,
            content_sha256=hashlib.sha256(text.encode()).hexdigest(),
            document_id="grambank:document:variables:GB028:description",
            section_id="grambank:section:variables:GB028:description:1",
        ),
        bibliography=dict(url="https://grambank.clld.org/parameters/GB028"),
    )


def test_source_selection_is_native_and_ranges_distinguish_excerpts():
    details = section()
    item = dict(source_details=details)
    data = dict(items=[item, item])
    path = "/data/items/0/source_details/section/text"
    whole = document_address(data, "/data/items/1")
    assert whole == document_address(data, path) == document_address(data, path + "/@0:16")
    first = document_address(data, path + "/@12:14")
    alias = document_address(data, path.replace("/0/", "/1/") + "/@12:14")
    second = document_address(data, path + "/@14:16")
    assert first["text_range"] == [12, 14]
    assert native_identity(first) == native_identity(alias)
    assert native_identity(first) != native_identity(second)
    assert native_identity(first) != native_identity(whole)
    for pointer in (
        "/data",
        "/data/items",
        "/data/items/00",
        "/data/items/2",
        "/data/items/0/source_details/bibliography",
        "/data/items/0/source_details/document/text",
        "/data/items/0/source_details/section/content_sha256",
        "/data/items/0/source_details/section/@0:1",
        path + "/@2:2",
        path + "/@0:17",
    ):
        assert document_address(data, pointer) is None


def test_direct_document_needs_the_selected_text_and_version():
    details = section()
    part = details.pop("section")
    part.pop("section_id")
    details["document"] = part
    data = dict(items=[dict(source_details=details)])
    path = "/data/items/0/source_details/document/text"
    details["bibliography"]["url"] = "file:///tmp/private"
    address = document_address(data, path)
    assert address["record"] == part["document_id"]
    assert "url" not in address and "section_id" not in address
    for key in ("text", "content_sha256", "document_id"):
        old = part.pop(key)
        assert document_address(data, path) is None
        part[key] = old
    for change in (
        dict(section=section()["section"]),
        dict(source={"database": "grambank"}),
        dict(document={**part, "text": "changed"}),
        dict(document={**part, "document_id": "result:local"}),
        dict(document=None, documents=[part]),
        dict(publication={"work_id": "separate-publication"}),
    ):
        changed = dict(items=[dict(source_details={**details, **change})])
        assert document_address(changed, "/data/items/0") is None


def test_export_selected_source_bodies_without_receipt_or_library_internals(study):
    ref = "result:" + "f" * 64
    chapter = dict(
        id="31",
        title="Gender",
        authors="G. Corbett",
        url="https://wals.info/chapter/31",
        source_path="/tmp/private",
        reading_id="private",
    )
    publication = dict(
        release="private",
        work_id="private",
        document_id="private",
        unit_id="private",
        file_sha256="c" * 64,
        title="Atlas",
        year=2013,
        chapter=chapter,
    )
    native = section()
    linked = dict(
        section={**native["section"], "heading_path": ["Definition"]}, publication=publication
    )
    items = [dict(source_details=x) for x in (native, linked, {"sections": [native["section"]]})]
    receipt(
        study,
        dict(
            research_id=study.id,
            tool="variables.source",
            status="ok",
            result_ref=ref,
            data=dict(items=items),
        ),
    )
    names = ("body", "chapter", "catalogue")
    refs = [
        dict(
            name=name,
            locations=[dict(kind="measurement", id=ref, pointer=f"/data/items/{i}" + suffix)],
        )
        for i, (name, suffix) in enumerate(
            zip(
                names,
                ("/source_details/section/text/@12:14", "/source_details/section", ""),
                strict=True,
            )
        )
    ]
    run = dict(input_manifest=[dict(name=n) for n in names], source_refs=refs)
    body, published, listing = code_export._value_rows((study.service, study.owner, study.id), run)
    assert body["kind"] == "document" and body["record_id"] == native["section"]["section_id"]
    assert body["source"] == "grambank" and body["version"] == "edition-2"
    assert json.loads(body["locator"])["text_range"] == [12, 14]
    assert published["kind"] == "publication"
    locator = json.loads(published["locator"])
    assert locator["title"] == "Atlas" and locator["year"] == 2013
    assert locator["section"] == "Definition" and locator["file_sha256"] == "c" * 64
    assert locator["chapter"] == {k: chapter[k] for k in ("id", "title", "authors", "url")}
    assert listing == dict(input_name="catalogue", relation="unresolved", kind="value")
    assert all(word not in json.dumps([body, published, listing]) for word in (ref, "private"))


def test_publication_export_rejects_private_locations_even_in_chapter_metadata():
    address = dict(
        type="publication",
        source="/tmp/private",
        title="Title",
        version="d" * 64,
        document_id="private",
        identity="unit:private",
        section="file:///tmp/private",
        page=7,
        doi="10.1234/example",
        member="private",
        chapter=dict(
            id="unit:private",
            url="https://wals.info/chapter/31?key=private",
            authors={"path": "private"},
            title=r"C:\private",
        ),
    )
    (row,) = code_export._available_rows("book", address, "/data/value")
    assert row["source"] == "Title"
    assert json.loads(row["locator"]) == {
        "title": "Title",
        "page": 7,
        "doi": "10.1234/example",
        "pointer": "/data/value",
    }
    assert "private" not in json.dumps(row)
