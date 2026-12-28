"""A note cites its original evidence, even when the public catalogue moves."""

import hashlib
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.data.measurements.foundation import FoundationMeasurementSource
from grammosaic.data.measurements.store import content_reference
from grammosaic.research.knowledge import public_basis
from tests.fixtures.knowledge import entry, new_study, ok, read, receipt, save, study  # noqa: F401
from tests.fixtures.workspace import op


class Catalogue:
    database = "grambank"

    def __init__(self):
        self.metadata = {"source": {"snapshot_commit": "v1"}}
        self.value_schema = {"datatype": "string", "null": [""]}
        self.rows = {
            "observations": [
                dict(
                    _source_row=1, language_id="l", variable_id="GB1", observation_id="o",
                    value_raw="0", code_id="GB1-0", comment="Uncertain.",
                )
            ],
            "variables": [
                dict(_source_row=1, variable_id="GB1", name="Question", description="Criterion")
            ],
            "codes": [
                dict(_source_row=1, variable_id="GB1", code_id="GB1-0", name="No"),
                dict(_source_row=2, variable_id="GB1", code_id="GB1-1", name="Yes"),
            ],
        }

    def check(self):
        pass

    def open(self, database):
        assert database == self.database
        return nullcontext(self)

    def schema(self, table):
        assert table == "observations"
        return {"primary_key": "observation_id", "columns": {"value_raw": self.value_schema}}

    def table(self, table, filters, *, raw):
        assert raw
        return (deepcopy(r) for r in self.rows[table] if all(r[k] == v for k, v in filters.items()))


def cited(f, version="v1"):
    obs = dict(
        observation_id="o",
        source_location=dict(
            source=dict(source="grambank", version=version),
            table="observations", ordinal=1, path=["value_raw"],
        ),
        raw_record={"code_id": "GB1-0", "value_raw": "0", "comment": "Uncertain."},
        raw_code="GB1-0", raw_value="0",
    )
    ref = f"r:features-{version}"
    receipt(f, dict(
        tool="data.connections", input={}, status="ok", result_ref=ref, research_id=f.id,
        data={"value": {"kind": "object_features", "items": [
            {"measurement_id": "grambank:GB1", "observations": [obs]}
        ]}},
    ))
    target = dict(
        kind="observation", id=ref,
        pointer="/data/value/items/0/observations/0/raw_record/comment",
    )
    return save(f, entry(target))[0]


@pytest.fixture
def note(study, monkeypatch):  # noqa: F811
    db = Catalogue()
    monkeypatch.setattr(study.service, "exploration_assets", lambda: db)
    return study, db, cited(study)


def path(f, item):
    return f.base + "/editions/" + item["id"] + "/public/0?compare=true"


def test_compare_raw_observation_does_not_follow_ordinal_or_rewrite_reading(note):
    f, db, item = note
    url = path(f, item)
    original = read(f, item)
    assert "public_basis" not in original
    assert original["sources"][0]["address"]["field"] == "comment"
    assert ok(f.a.get(url))["status"] == "same_version"
    db.metadata["source"]["snapshot_commit"] = "v2"
    first = db.rows["observations"][0]
    first["_source_row"] = 45
    db.rows["observations"].append(dict(first, _source_row=1, observation_id="other"))
    unchanged = ok(f.a.get(url))
    assert unchanged["status"] == "same_content" and unchanged["current_ordinal"] == 45
    assert unchanged["selected_field_changed"] is False
    first["comment"] = "Direct negative."
    changed = ok(f.a.get(url))
    assert changed["status"] == "changed"
    assert changed["selected_field_changed"] is True
    assert changed["differences"] == {"record": {"comment": {
        "saved": "Uncertain.", "current": "Direct negative.",
    }}}
    first["value_raw"], first["code_id"] = "1", "GB1-1"
    changed = ok(f.a.get(url))
    assert changed["saved_meaning"]["category"]["name"] == "No"
    assert changed["current_meaning"]["category"]["name"] == "Yes"
    assert changed["saved_version"] == "v1" and changed["current_version"] == "v2"
    assert read(f, item) == original
    assert f.b.get(url).status_code == 404


def test_selected_value_changes_independently_of_comments_and_classification(note):
    f, db, comment = note
    target = read(f, comment)["sources"][0]["target"]
    prefix = target["pointer"].removesuffix("/comment")
    value, code, row = save(f, *(
        entry(dict(target, pointer=prefix + field))
        for field in ("/value_raw", "/code_id", "")
    ))
    db.metadata["source"]["snapshot_commit"] = "v2"
    record = db.rows["observations"][0]
    record["comment"] = "New source."
    result = ok(f.a.get(path(f, value)))
    assert result["status"] == "changed" and result["selected_field_changed"] is False
    assert set(result["differences"]["record"]) == {"comment"}
    assert "selected_field_changed" not in ok(f.a.get(path(f, row)))
    db.rows["codes"][0]["name"] = "New definition."
    check = ok(f.a.get(path(f, code)))
    assert "codes" in check["differences"] and check["selected_field_changed"] is False
    record["value_raw"] = "1"
    assert ok(f.a.get(path(f, value)))["selected_field_changed"] is True
    assert ok(f.a.get(path(f, code)))["selected_field_changed"] is False


def test_conflicting_or_absent_cell_cannot_become_the_frozen_value(note):
    f, db, original = note
    target = read(f, original)["sources"][0]["target"]
    cell = dict(target, pointer=target["pointer"].replace("/comment", "/value_raw"))
    record = db.rows["observations"][0]
    saved = []
    # The complete value "0" must never be accepted as a quotation from "10".
    for replacement in ("10", 0, None):
        record["value_raw"] = replacement
        saved.extend(save(f, entry(cell)))
    del record["value_raw"]
    saved.extend(save(f, entry(cell)))
    for item in saved:
        check = ok(f.a.get(path(f, item)))
        assert check["status"] == "not_frozen" and check["saved_excerpt"] == "0"
        assert {"saved_record", "current_record", "selected_field_changed"}.isdisjoint(check)
    # Selecting the whole original record includes value_raw. Selecting the
    # still-identical comment alone does not depend on that missing column.
    row = dict(target, pointer=target["pointer"].rsplit("/", 1)[0])
    whole, cell_only = save(f, entry(row), entry(target))
    assert ok(f.a.get(path(f, whole)))["status"] == "not_frozen"
    assert ok(f.a.get(path(f, cell_only)))["status"] == "same_version"

    # A later matching release cannot establish what the earlier release contained.
    db.metadata["source"]["snapshot_commit"] = "v2"
    record["value_raw"] = "0"
    assert ok(f.a.get(path(f, saved[0])))["status"] == "not_frozen"
    assert ok(f.a.get(path(f, original)))["status"] == "same_content"
    del record["comment"]
    invalid = ok(f.a.get(path(f, original)))
    assert invalid["status"] == "unresolved" and invalid["saved_excerpt"] == "Uncertain."
    assert "selected_field_changed" not in invalid


def test_short_quote_checks_whole_cell_preserving_identity_and_retention(note, monkeypatch):
    f, db, original = note
    target = read(f, original)["sources"][0]["target"]
    draft = entry(target, sources=[dict(target=target, quote="certain")])
    queries = []
    table = db.table

    def exact_read(name, *, filters, raw):
        if name == "observations":
            queries.append(filters)
        return table(name, filters=filters, raw=raw)

    monkeypatch.setattr(db, "table", exact_read)
    short, = save(f, draft)
    same = ok(f.a.get(path(f, short)))
    assert same["status"] == "same_version" and same["saved_excerpt"] == "certain"
    assert same["saved_record"]["comment"] == "Uncertain."
    assert queries == [{"_source_row": 1}, {"observation_id": "o"}]
    for related in (False, True):
        found = ok(f.a.post(f.base + "/find", json={"source": target, "related": related}))
        assert {item["id"] for item in found["items"]} == {original["id"], short["id"]}
    retained, = ok(f.a.post(f.base + "/retain", json=op(entries=[
        dict(id=short["id"], include="locations"),
    ])))
    other = new_study(f)
    position = read(other, retained)["sources"][0]
    assert not position.get("target") and not position.get("excerpt")
    assert "certain" not in str(position)
    assert ok(other.a.get(path(other, retained)))["status"] == "not_frozen"

    # The short quote occurs in both readings, but their complete contexts differ.
    db.rows["observations"][0]["comment"] = "Almost certain."
    conflict, = save(f, draft)
    check = ok(f.a.get(path(f, conflict)))
    assert check["status"] == "not_frozen" and check["saved_excerpt"] == "certain"
    assert "saved_record" not in check
    db.metadata["source"]["snapshot_commit"] = "v2"
    changed = ok(f.a.get(path(f, short)))
    assert changed["status"] == "changed" and changed["selected_field_changed"] is True
    assert changed["saved_record"]["comment"] == "Uncertain."


def test_definition_includes_the_effective_missing_markers_and_datatype():
    db = Catalogue()
    service = SimpleNamespace(exploration_assets=lambda: db)
    definition = FoundationMeasurementSource(db).definition("GB1")
    source = {"address": dict(
        type="measurement", measurement="grambank:GB1",
        version=content_reference(definition).digest,
    )}
    basis = public_basis.capture(service, [SimpleNamespace(**source)])["0"]
    db.metadata["source"]["snapshot_commit"] = "v2"
    assert public_basis.compare(service, source, basis)["status"] == "same_content"
    db.value_schema.update(null=["", "0"], datatype="integer")
    check = public_basis.compare(service, source, basis)
    assert check["status"] == "changed"
    assert "selected_field_changed" not in check
    assert check["differences"] == {"domain": {
        "missing_markers": {"saved": [""], "current": ["", "0"]},
        "datatype": {"saved": "string", "current": "integer"},
    }}
    del basis["definition"]["domain"]
    assert public_basis.compare(service, source, basis)["status"] == "not_frozen"
    reading = {"address": {"type": "measurement", "local": "study-local"}}
    assert public_basis.capture(service, [SimpleNamespace(**reading)]) == {}
    assert public_basis.compare(service, reading, None)["status"] == "not_frozen"


def test_section_comparison_verifies_body_and_location_without_exporting_text():
    db = Catalogue()
    service = SimpleNamespace(exploration_assets=lambda: db)
    text = "An example. Another example."
    digest = hashlib.sha256(text.encode()).hexdigest()
    current = dict(document_id="doc", section_id="part:1", content_sha256=digest, text=text)
    reader = SimpleNamespace(source=db, section=lambda _: current)
    db.open_discovery = lambda _: nullcontext(reader)
    source = {"address": dict(
        type="document", source=db.database, version="v1", document_id="doc",
        section_id="part:1", content_sha256=digest, text_range=[0, 11],
    )}
    db.metadata["source"]["snapshot_commit"] = "v2"
    assert public_basis.compare(service, source, None)["status"] == "same_content"
    current["text"] += " A new example."
    assert public_basis.compare(service, source, None)["status"] == "unresolved"
    current["content_sha256"] = hashlib.sha256(current["text"].encode()).hexdigest()
    changed = public_basis.compare(service, source, None)
    assert changed["status"] == "changed" and set(changed["differences"]) == {"text"}
    assert "selected_field_changed" not in changed and text not in str(changed)
    current["section_id"] = "part:2"
    assert public_basis.compare(service, source, None)["status"] == "unresolved"


def test_unchanged_row_and_label_do_not_prove_unchanged_classification(note):
    f, db, item = note
    db.metadata["source"]["snapshot_commit"] = "v2"
    db.rows["codes"].pop()
    check = ok(f.a.get(path(f, item)))
    assert check["status"] == "changed"
    assert check["selected_field_changed"] is False
    assert check["saved_record"] == check["current_record"]
    assert set(check["differences"]["codes"]) == {"GB1-1"}
    assert check["differences"]["codes"]["GB1-1"]["current"] is None
    db.rows["variables"][0]["description"] = "Narrower criterion"
    assert "description" in ok(f.a.get(path(f, item)))["differences"]["variable"]


def test_cannot_identify_or_reconstruct_an_old_record_from_new_snapshot(note):
    f, db, item = note
    db.metadata["source"]["snapshot_commit"] = "v2"
    rows = db.rows["observations"]
    before = rows[0]
    for replacement in ([], [before, before], [dict(before, language_id="different")]):
        db.rows["observations"] = replacement
        result = ok(f.a.get(path(f, item)))
        assert result["status"] == "unresolved"
        assert "selected_field_changed" not in result
        assert result["saved_meaning"]["category"]["name"] == "No"
        assert result["saved_record"]["language_id"] == "l"
        assert "current_record" not in result
    db.rows["observations"] = [before]
    historic = cited(f, "v0")
    result = ok(f.a.get(path(f, historic)))
    assert result["status"] == "not_frozen" and result["saved_excerpt"] == "Uncertain."
    assert "current_record" not in result


def test_location_only_does_not_export_payload_or_restore_access_to_the_source_study(note):
    f, _db, item = note
    (copy,) = ok(f.a.post(f.base + "/retain", json=op(entries=[
        dict(id=item["id"], include="locations"),
    ])))
    other = new_study(f)
    assert other.a.get(path(other, item)).status_code == 404
    result = ok(other.a.get(path(other, copy)))
    assert result["status"] == "not_frozen"
    assert "saved_excerpt" not in result and "saved_record" not in result


def test_question_specific_uses_remain_findable_by_the_original_field(note):
    from tests.fixtures.knowledge import command, question

    f, _db, first = note
    src = read(f, first)["sources"][0]["target"]
    qs = [question(f, "有无这种用法？"), question(f, "是否为中性用法？")]
    adopted = [ok(f.a.post(f.base + "/adopt", json=command(q, first))) for q in qs]
    second, = save(f, entry(
        src, revises=first["id"], title="专家复核", statement="仅对前一构式成立。",
        unresolved="中性用法还不能断定。",
    ))
    ok(f.a.post(f.base + "/adopt", json=command(qs[0], second, adopted[0])))
    other = dict(src, pointer=src["pointer"].replace("/comment", "/value_raw"))
    third, = save(f, entry(other, revises=second["id"], title="另一个字段"))

    by_field = ok(f.a.post(f.base + "/find", json={"source": src}))
    assert [x["id"] for x in by_field["items"]] == [second["id"], first["id"]]
    assert by_field["newer_revisions"] == {second["id"]: 3, first["id"]: 3}
    assert {u["question_id"]: u["edition_id"] for u in by_field["current_uses"]} == {
        qs[0]["id"]: second["id"], qs[1]["id"]: first["id"],
    }
    draft = ok(f.a.post(f.base + "/find", json={"source": other}))
    assert [x["id"] for x in draft["items"]] == [third["id"]]
    assert not draft["current_uses"]
    assert not read(f, second)["review"]["checked_sources"]
    last = ok(f.a.post(f.base + "/find", json={"source": src, "offset": 1, "limit": 1}))
    assert len(last["current_uses"]) == 1
    assert last["current_uses"][0]["edition_id"] == first["id"]


def test_location_is_a_lead_not_an_expert_decision(note):
    from tests.fixtures.knowledge import command, question

    f, _db, item = note
    retained, = ok(f.a.post(f.base + "/retain", json=op(
        entries=[dict(id=item["id"], include="locations")],
    )))
    other = new_study(f)
    q = question(other, "能直接用于分组吗？")
    lead = ok(f.a.post(other.base + "/copy", json=op(id=retained["id"])))
    assert f.a.post(other.base + "/adopt", json=command(q, lead)).status_code == 400
    revised = ok(f.a.post(other.base + "/edit", json=op(
        id=lead["id"], title="新研究的局部读法", statement="只计入问句中的用法。",
    )))
    ok(f.a.post(other.base + "/adopt", json=command(q, revised)))
    assert not ok(f.a.post(f.base + "/find", json={}))["current_uses"]
    retained = ok(f.a.post(other.base + "/find", json={"collection": "personal"}))
    assert retained["items"][0]["retention"] == "locations"


def test_find_originals_separates_a_new_reading_from_a_related_candidate(note):
    f, db, old = note
    old_reading = read(f, old)
    original = old_reading["sources"][0]
    db.metadata["source"]["snapshot_commit"] = "v2"
    new = cited(f, "v2")
    revised = read(f, new)["sources"][0]["target"]
    # Even a pasted key elsewhere in the title cannot establish a source relationship.
    save(f, entry(revised, title=original["key"]))
    query = {"source": original["target"]}
    exact = ok(f.a.post(f.base + "/find", json=query))
    assert [r["id"] for r in exact["items"]] == [old["id"]]
    body = dict(source={**revised, "pointer": "/data/value/items/0/observations/0/raw_value"})
    assert ok(f.a.post(f.base + "/find", json=body))["total"] == 0
    candidates = ok(f.a.post(f.base + "/find", json=dict(body, related=True)))
    assert candidates["total"] == 3
    assert f.a.post(f.base + "/find", json={"related": True}).status_code == 422
    assert not f.b.post(f.base + "/find", json=query).is_success
    assert read(f, old) == old_reading


def test_object_page_is_not_an_alias_for_its_only_observation(note):
    f, _, item = note
    target = read(f, item)["sources"][0]["target"]
    page = dict(target, pointer="/data/value/items")
    (browsed,) = save(f, entry(page))
    assert "local" in read(f, browsed)["sources"][0]["address"]
    assert ok(f.a.post(f.base + "/find", json=dict(source=target, related=True)))["total"] == 1
