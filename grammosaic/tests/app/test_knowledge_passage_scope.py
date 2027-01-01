"""A quotation belongs to a selected original, independent of its receipt position."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.types import Invocation
from grammosaic.research.claims import ReplyClaim
from grammosaic.research.evidence_readings import saved_literature_context, storable_selection
from grammosaic.research.knowledge.answer import prepare
from grammosaic.research.records import task_citation_index
from tests.fixtures.knowledge import entry, new_study, ok, read, receipt, save, study, upload
from tests.fixtures.workspace import op


def _register(f, name, tool, value, *, original=None, **fields):
    ref = "result:" + name
    result = {
        "tool": tool,
        "result_ref": ref,
        "research_id": f.id,
        "status": "ok",
        "input": {},
        "data": {"value": value},
        **fields,
    }
    if original:
        result = storable_selection(result, {original["result_ref"]: original})
        if original["tool"] == "web.fetch":
            assert result["data"]["document_selection"] == result["object_ref"]
            assert "content" not in result["data"]["value"]
    receipt(f, result)
    return ref


def _fetch(f, name, sha="a"):
    return _register(
        f,
        name,
        "web.fetch",
        {
            "title": "Grammar",
            "url": "https://example.org/grammar.pdf?private=123",
            "format": "pdf",
            "sha256": sha * 64,
            "reading_scope": "returned_page_text",
            "passages": ["Adjacent paragraph", "Prefix 甲乙丙丁 suffix", "Next paragraph"],
            "locations": [{"page": 11}, {"page": 12}, {"page": 12}],
        },
    )


def _reread(f, name, origin):
    original, selection = saved_literature_context(f.service, f.owner, f.id, origin)
    return _register(
        f,
        name,
        "literature.read",
        selection.value,
        original=original,
        input={"source_ref": origin},
        object_ref=selection.object_ref,
    )


def _target(root, path=""):
    return dict(kind="passage", id=root, pointer="/data/value" + path)


def _quote(t, words):
    return entry(t, sources=[dict(target=t, quote=words)])


def _source(f, origin, words):
    (note,) = save(f, _quote(origin, words))
    return read(f, note)["sources"][0]


def _reject(f, target, words):
    reply = f.a.post(f.base, json=op(entries=[_quote(target, words)]))
    assert reply.status_code == 400, reply.text


def _answer(host, ctx, reference):
    claim = ReplyClaim(
        text="仅限所引例句。",
        basis="source",
        qualification="",
        reading_title="例句的范围",
        evidence_refs=[reference],
    )
    host.validate_claim(ctx, claim)
    return claim.model_dump()


def test_answer_cites_one_displayed_hit_at_the_explicit_note_position(study):
    f = study
    root = _fetch(f, "a" * 64)
    ref = root + "#/data/value/passages/1/@7:11"
    other = root + "#/data/value/passages/2"
    lookup = _register(
        f,
        "b" * 64,
        "evidence.find_passages",
        {
            "matched_passages": [ref, other],
            "original_text": {ref: "甲乙丙丁", other: "Next paragraph"},
            "locations": [{"page": 12}, {"page": 12}],
        },
        input={"result_ref": root},
    )
    host = EvidenceTools()
    host.service = f.service
    ctx = Invocation(f.owner, f.id, {})
    base = lookup + "#/data/value/passages/0"
    selected = base + "/text/@1:3"
    claims = [_answer(host, ctx, pos) for pos in (base, base + "/text", selected)]
    assert all(c["citation_status"] == "resolved" for c in claims)
    assert host._resolve_reference(ctx, selected) == "乙丙"
    assert ctx.loaded_evidence_refs == {lookup, root}
    output = {"claims": claims}
    with f.service.database.session() as session:
        # Across turns everything must also resolve without the invocation's cache.
        locations = task_citation_index(session, f.id, "later", output)["citation_locations"]
    assert locations[base] == locations[base + "/text"] == [_target(root, "/passages/1/@7:11")]
    explicit = _source(f, _target(lookup, "/passages/0/text/@1:3"), "乙丙")
    assert locations[selected] == [explicit["target"]] == [_target(root, "/passages/1/@8:10")]
    ready, skipped = prepare((f.service, f.owner, f.id), output, locations)
    assert not skipped and set(ready) == {0, 1, 2}
    assert ready[2][1][0][0].key == explicit["key"]
    for bad in (base + "/text/@1:5", base + "/../1", lookup + "#/data/value/passages/2"):
        assert _answer(host, ctx, bad)["citation_status"] == "unresolved"


def test_receipt_metadata_and_program_diagnostics_are_not_source_passages(study):
    f = study
    web = _fetch(f, "a" * 64)
    log = _register(f, "b" * 64, "code.read", {"stderr": "diagnostic output"})
    locations = {
        "text": [_target(web, "/passages/1")],
        "metadata": [_target(web, "/title")],
        "diagnostic": [_target(log, "/stderr")],
    }
    ctx = (f.service, f.owner, f.id)
    claim = dict(text="Example", basis="source", reading_title="Source reading")
    result, skipped = prepare(ctx, {"claims": [dict(claim, evidence_refs=["text"])]}, locations)
    assert not skipped and result[0][1][0][0].address["type"] == "web"
    for ref in ("metadata", "diagnostic"):
        output = {"claims": [dict(claim, evidence_refs=["text", ref])]}
        assert prepare(ctx, output, locations) == ({}, True)


def test_inline_lookup_requires_the_owned_exact_words_without_a_neighbor_or_index_fallback(study):
    f = study
    host = EvidenceTools()
    host.service = f.service
    root = _fetch(f, "fetch")
    source = host.saved_result(Invocation(f.owner, f.id, {}), root)
    ref = root + "#/data/value/passages/1/@7:11"
    hit = "result:inline"
    page = {"matched_passages": [ref], "locations": [{"page": 12}]}
    lookup = {
        "result_ref": hit,
        "tool": "evidence.find_passages",
        "status": "ok",
        "research_id": f.id,
        "data": {"value": page},
    }
    ctx = Invocation(f.owner, f.id, {}, results={hit: lookup, root: source})
    pos = hit + "#/data/value/passages/0/text"
    assert _answer(host, ctx, pos)["citation_status"] == "unresolved"
    page["original_text"] = {ref: "Next paragraph"}
    assert _answer(host, ctx, pos)["citation_status"] == "unresolved"
    page["original_text"] = {ref: "甲乙丙丁"}
    assert _answer(host, ctx, pos)["citation_status"] == "resolved"
    assert not ctx.loaded_evidence_refs
    other = new_study(f)
    foreign = Invocation(f.owner, other.id, {}, results={hit: dict(lookup, research_id=other.id)})
    assert _answer(host, foreign, pos)["citation_status"] == "unresolved"


def test_lookup_reread_and_relative_spans_select_the_same_web_passage(study):
    f = study
    root = _fetch(f, "fetch")
    ref = root + "#/data/value/passages/1/@7:11"
    other = root + "#/data/value/passages/2"
    lookup = _register(
        f,
        "hits",
        "evidence.find_passages",
        {
            "matched_passages": [other, ref],
            "locations": [{"page": 12}, {"page": 12}],
            "original_text": {other: "Next paragraph", ref: "甲乙丙丁"},
        },
        input={"result_ref": root},
    )
    reader = _reread(f, "reader", ref)
    full_reader = _reread(f, "full", root + "#/data/value")
    evidence = _register(
        f, "saved", "evidence.result", "甲乙丙丁", input={"result_ref": ref}, object_ref=ref
    )
    original = _target(root, "/passages/1/@7:11")
    selections = [
        original,
        _target(lookup, "/passages/1"),
        _target(lookup, "/passages/1/text"),
        _target(reader),
        _target(reader, "/content/passages/0"),
        _target(evidence),
        _target(full_reader, "/content/passages/1/@7:11"),
    ]
    sources = [_source(f, t, "甲乙丙丁") for t in selections]
    assert len({s["key"] for s in sources}) == 1
    assert all(s["target"] == original for s in sources)
    place = sources[0]["address"]
    assert (place["type"], place["passage_index"], place["page"]) == ("web", 1, 12)
    assert place["text_range"] == [7, 11]
    assert place["sha256"] == "a" * 64
    assert "private" not in str(place)

    inner = [
        _target(root, "/passages/1/@8:10"),
        _target(reader, "/content/passages/0/@1:3"),
        _target(lookup, "/passages/1/text/@1:3"),
    ]
    narrow = [_source(f, t, "乙丙") for t in inner]
    assert all(s["target"] == inner[0] for s in narrow)
    assert len({s["key"] for s in narrow}) == 1
    assert narrow[0]["key"] != sources[0]["key"]
    assert _source(f, _target(root, "/passages/1"), "乙丙")["key"] != narrow[0]["key"]
    for t in (_target(root), _target(lookup), _target(full_reader), inner[1]):
        _reject(f, t, "甲乙丙丁")
    _reject(f, _target(reader, "/source/title"), "Grammar")
    _reject(f, _target(reader), "Next paragraph")
    _reject(f, original, "Prefix")
    outside = _target(lookup, "/passages/1/text/@2:8")
    assert f.a.post(f.base, json=op(entries=[entry(outside)])).status_code == 404
    wrong = _register(
        f,
        "wrong",
        "evidence.find_passages",
        {
            "matched_passages": [other],
            "locations": [{"page": 12}],
            "original_text": {other: "甲乙丙丁"},
        },
        input={"result_ref": root},
    )
    t = _target(wrong, "/passages/0/text")
    assert f.a.post(f.base, json=op(entries=[entry(t)])).status_code == 404


def test_same_web_position_in_another_study_is_a_private_lead_not_an_access_grant(study):
    f = study
    original = _target(_fetch(f, "first"), "/passages/1/@7:11")
    file = upload(f, "language,code\nM,raw-X\nN,raw-Y\n")
    raw = dict(kind="upload", id=file["id"], version=file["sha256"], row_indices=[0], column="code")
    statement = "只对本例中的名词采用这个解释。"
    (note,) = save(
        f,
        entry(
            original,
            statement=statement,
            sources=[
                dict(target=original, quote="甲乙丙丁", citation="Grammar, p. 12, example 4"),
                dict(target=raw),
            ],
        ),
    )
    full = read(f, note)
    assert full["statement"] == statement
    assert [s["excerpt"] for s in full["sources"]] == ["甲乙丙丁", "raw-X"]
    assert "raw-Y" not in str(full)
    other = new_study(f)
    t = _target(_fetch(other, "second"), "/passages/1/@7:11")

    def personal(target):
        return ok(
            other.a.post(
                other.base + "/find",
                json={
                    "collection": "personal",
                    "source": target,
                },
            )
        )["items"]

    assert not personal(t)
    (retained,) = ok(
        f.a.post(
            f.base + "/retain",
            json=op(
                entries=[
                    {"id": note["id"], "include": "note"},
                ]
            ),
        )
    )
    assert personal(t) == [retained]
    personal_copy = read(other, retained)
    assert personal_copy["statement"] == statement
    web, cell = personal_copy["sources"]
    assert web["citation"] == "Grammar, p. 12, example 4" and web["address"]["page"] == 12
    assert cell["address"]["rows"] == [0] and cell["address"]["field"] == "code"
    assert all(not s.get("target") and not s.get("excerpt") for s in (web, cell))
    assert not any(
        s in str(personal_copy) for s in ("甲乙丙丁", "private=123", "result:first", "raw-X")
    )
    assert not personal(_target(t["id"], "/passages/1"))
    assert not personal(_target(_fetch(other, "revised", "b"), "/passages/1/@7:11"))
    assert other.a.post(other.base, json=op(entries=[entry(original)])).status_code == 404
    assert f.b.get(f.base + "/editions/" + retained["id"]).status_code == 404


def test_library_primary_hit_units_and_neighbors_retain_the_selected_unit_and_span(study):
    f = study
    source = {
        "kind": "book",
        "work_id": "grammar",
        "document_id": "grammar.pdf",
        "release": "test-v1",
        "file_sha256": "c" * 64,
        "title": "Grammar",
    }
    primary = {"id": "u1", "text": "Primary wording", "page": 5, "pages": [5]}
    adjacent = {"id": "u2", "text": "Adjacent wording", "page": 6, "pages": [6, 7]}
    book = _register(
        f,
        "book",
        "literature.read",
        {
            "source": source,
            "content": {"hit": primary, "adjacent_blocks": [adjacent]},
        },
    )
    page = _register(
        f,
        "contents",
        "literature.contents",
        {
            "source": source,
            "units": [adjacent, primary],
        },
    )
    same = [_target(book), _target(book, "/content/hit/text"), _target(page, "/units/1")]
    anchors = [_source(f, target, "Primary") for target in same]
    assert len({a["key"] for a in anchors}) == 1
    assert anchors[0]["address"]["identity"] == primary["id"]
    assert anchors[0]["address"]["page"] == 5
    # Opening page 6 for navigation does not place each word of u2 on that page.
    assert "page" not in _source(f, _target(page, "/units/0"), "Adjacent")["address"]
    neighbour = _target(book, "/content/adjacent_blocks/0/text")
    assert (
        _source(f, neighbour, "Adjacent")["key"]
        == _source(f, _target(page, "/units/0"), "Adjacent")["key"]
        != anchors[0]["key"]
    )
    _reject(f, _target(book), "Adjacent")
    _reject(f, _target(book, "/content"), "Adjacent")
    _reject(f, neighbour, "Primary")
    _reject(f, _target(page), "Primary")

    hit = _target(book, "/content/hit/text/@0:7")
    unit = _target(page, "/units/1/text/@0:7")
    reader = _reread(f, "reader", page + "#" + unit["pointer"])
    selected = [
        _source(f, t, "Primary")
        for t in (
            hit,
            unit,
            _target(reader),
            _target(reader, "/content/text"),
        )
    ]
    assert len({a["key"] for a in selected}) == 1
    assert selected[0]["key"] != anchors[0]["key"]
    assert selected[0]["address"]["text_range"] == [0, 7]
    other = _source(f, _target(book, "/content/hit/text/@8:15"), "wording")
    assert other["key"] != selected[0]["key"]
    assert other["address"]["text_range"] == [8, 15]
    _reject(f, hit, "wording")
