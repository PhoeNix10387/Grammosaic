"""Source reuse, lossless partitioning and explicit discovery lifecycle."""

import hashlib
import json
import sqlite3

import pytest
from research_data.discovery import DiscoveryReader
from research_data.preprocessing.discovery import prepare, sections
from research_data.source_catalog import SOURCE_FORMATS


def synthetic_discovery(tmp_path, database="wals"):
    path = tmp_path / "data.sqlite"
    definitions = {
        "variables": ["variable_id", "name", "description", "chapter_id", "comment"],
        "codes": ["code_id", "variable_id", "name"],
        "chapters": ["chapter_id", "name"],
        "chapter_texts": ["chapter_id", "text", "source_path", "text_format"],
    }
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE metadata(key TEXT,value TEXT)")
        tables = {}
        for table, fields in definitions.items():
            conn.execute(
                f"CREATE TABLE {table} ("
                + ",".join(f"{field} TEXT" for field in fields)
                + ",_source_row INTEGER)"
            )
            tables[table] = {
                "columns": {f: {"name": f, "datatype": "string"} for f in fields}
            }
        conn.executemany(
            "INSERT INTO metadata VALUES (?,?)",
            [
                ("format", json.dumps(SOURCE_FORMATS[database])),
                ("tables", json.dumps(tables)),
                ("source", json.dumps({"version": "test-v1", "metadata": {}})),
            ],
        )
        conn.executemany(
            "INSERT INTO variables VALUES (?,?,?,?,?,?)",
            [
                (
                    "A",
                    "First",
                    "# Summary\nExact definition\n## Procedure\n- retain [link](url)\n",
                    "144",
                    "Meaningful comment",
                    1,
                ),
                ("B", "Second", None, "144", None, 2),
            ],
        )
        conn.executemany(
            "INSERT INTO codes VALUES (?,?,?,?)",
            [(f"A-{i}", "A", f"Category {i}", i) for i in range(828)],
        )
        conn.executemany(
            "INSERT INTO chapters VALUES (?,?,?)",
            [("144", "Negation", 1), ("999", "Unmapped source chapter", 2)],
        )
        conn.executemany(
            "INSERT INTO chapter_texts VALUES (?,?,?,?,?)",
            [
                (
                    "144",
                    "# Heading\nBody\n```md\n# Not heading\n```\n## Detail\n|A|B|\n|-|-|\n|1|2|\n",
                    "chapters/144.html",
                    "markdown",
                    1,
                ),
                ("999", "Unmapped chapter\n", "chapters/999.html", "markdown", 2),
            ],
        )
    return path


def test_projection_and_source_reuse(tmp_path):
    path = synthetic_discovery(tmp_path)
    original = path.read_bytes()
    target = prepare("wals", path=path)
    assert path.read_bytes() == original
    timestamp = target.stat().st_mtime_ns
    assert prepare("wals", path=path) == target
    assert target.stat().st_mtime_ns == timestamp
    with sqlite3.connect(target) as conn:
        assert "text" not in [
            r[1] for r in conn.execute("PRAGMA table_info(documents)")
        ]
    with DiscoveryReader("wals", path=path) as reader:
        assert len(reader.measurements()) == 2
        assert "codes" not in reader.measurements()[0]
        measurement = reader.measurement("A")
        assert len(measurement["codes"]) == 828
        assert measurement["description"].startswith("# Summary")
        chapters = [
            r
            for r in reader.documents()
            if r["source_locator"]["table"] == "chapter_texts"
        ]
        assert len(chapters) == 2
        assert {d["source_locator"]["value"]: d["title"] for d in chapters} == {
            "144": "Negation",
            "999": "Unmapped source chapter",
        }
        common = {r["document_id"] for r in reader.documents("A")} & {
            r["document_id"] for r in reader.documents("B")
        }
        assert len(common) == 1
        for doc in reader.documents():
            full = reader.document(doc["document_id"])
            parts = reader.sections(document_id=doc["document_id"])
            assert (
                "".join(reader.section(s["section_id"])["text"] for s in parts)
                == full["text"]
            )
            assert (
                hashlib.sha256(full["text"].encode()).hexdigest()
                == doc["content_sha256"]
            )
            assert all("text" not in s for s in parts)
        assert len(list(reader.records("codes", variable_id="A"))) == 828
        assert len(list(reader.records("documents"))) == len(reader.documents())
        for method in (
            reader.measurement,
            reader.documents,
            reader.sections,
            reader.links,
        ):
            with pytest.raises(KeyError):
                method("unknown")
        assert reader.metadata["source_version"] == "test-v1"
    assert path.read_bytes() == original


def test_stale_requires_explicit_rebuild(tmp_path):
    path = synthetic_discovery(tmp_path)
    prepare("wals", path=path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE chapter_texts SET text=text || 'Changed' WHERE chapter_id='144'"
        )
    with pytest.raises(ValueError, match="stale"):
        DiscoveryReader("wals", path=path)
    prepare("wals", path=path)
    with DiscoveryReader("wals", path=path) as reader:
        assert any(r["text"].endswith("Changed") for r in reader.records("documents"))


def test_partition_fences_and_setext():
    text = "Preamble\nTitle\n=====\nBody\n~~~md\n# literal\n~~~\n## Heading\nText\n"
    result = sections(text)
    assert "".join(text[start:end] for start, end, _ in result) == text
    assert [path for _, _, path in result] == [[], ["Title"], ["Title", "Heading"]]


def test_missing_supplement_does_not_build(tmp_path):
    path = synthetic_discovery(tmp_path)
    with pytest.raises(sqlite3.OperationalError):
        DiscoveryReader("wals", path=path)
    assert not path.with_name("discovery.sqlite").exists()


def test_open_reader_detects_changes_and_protects_output(tmp_path):
    path = synthetic_discovery(tmp_path)
    prepare("wals", path=path)
    with DiscoveryReader("wals", path=path) as reader:
        with sqlite3.connect(path) as conn:
            conn.execute("UPDATE variables SET name='Changed' WHERE variable_id='A'")
        with pytest.raises(ValueError, match="changed"):
            reader.measurements()
    existing = tmp_path / "manifest.json"
    existing.write_text('{"keep": true}')
    with pytest.raises(ValueError, match="overwrite"):
        prepare("wals", path=path, output=existing)
    assert existing.read_text() == '{"keep": true}'
    with pytest.raises(ValueError, match="overwrite"):
        prepare("wals", path=path, output=path)


@pytest.mark.parametrize("database", ["dplace", "grambank"])
def test_definition_and_comments_remain_exact(tmp_path, database):
    path = synthetic_discovery(tmp_path, database)
    prepare(database, path=path)
    with DiscoveryReader(database, path=path) as reader:
        source = reader._variable("A")
        bodies = {
            d["source_locator"]["field"]: reader.document(d["document_id"])["text"]
            for d in reader.documents("A")
        }
        assert bodies == {
            "description": source["description"],
            "comment": source["comment"],
        }
        assert len(reader.measurement("A")["codes"]) == 828
        assert reader.measurement("A")["source_locator"]["value"] == "A"
        assert reader.measurement("A")["source"] == database


def test_role_and_explicit_scope_evidence(tmp_path):
    from research_data.preprocessing.discovery import section_membership, section_role

    assert (
        section_role(["Summary"], "description", "# Summary\nDefinition")[0]
        == "definition"
    )
    assert (
        section_role(["Procedure"], "description", "# Procedure\nCriteria")[0]
        == "coding"
    )
    assert (
        section_role(["Examples"], "description", "# Examples\nExample")[0] == "example"
    )
    assert (
        section_role(["A measurement?"], "description", "# A measurement?\n")[0]
        == "metadata"
    )
    assert (
        section_role(["References"], "description", "# References\nCitation")[0]
        == "references"
    )
    assert section_membership(
        ["Map 144F: Target", "Type 1"], ["144F", "144G"], "See 144G"
    )[0] == ["144F"]
    assert (
        section_membership(["Discussion"], ["58A", "58B"], "See Map 58A")[1]
        == "chapter"
    )
    caption = "**Values of Map 58A.** A definition\n"
    assert section_membership(["Bound nouns"], ["58A", "58B"], caption)[0] == ["58A"]
    assert section_role(["Bound nouns"], "text", caption)[0] == "coding"
    path = synthetic_discovery(tmp_path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE chapter_texts SET text=? WHERE chapter_id='144'",
            ("# Map A: ignored\n## Map 144A: nonexistent\nText\n",),
        )
    target = prepare("wals", path=path)
    with sqlite3.connect(target) as conn:
        # Simulate a source adapter's narrowed relation and verify both APIs filter sections exactly.
        section_ids = [
            r[0]
            for r in conn.execute(
                "SELECT section_id FROM sections WHERE document_id LIKE '%chapter_texts:144:%'"
            )
        ]
        conn.execute(
            "DELETE FROM links WHERE variable_id=? AND section_id=?",
            ("A", section_ids[-1]),
        )
    with DiscoveryReader("wals", path=path) as reader:
        expected = {r["section_id"] for r in reader.links("A")}
        assert {r["section_id"] for r in reader.sections("A")} == expected
        assert {
            r["section_id"] for r in reader.records("sections", variable_id="A")
        } == expected


def test_numbered_headings_keep_companion_maps_out_of_measurement_scope():
    from research_data.preprocessing.discovery import section_membership

    labels = ["2. Map 98A: Alignment of case marking", "Examples"]
    assert section_membership(labels, ["98A"], "")[:2] == (["98A"], "measurement")
    assert section_membership(labels, ["99A"], "")[:2] == ([], "other")
    captions = "**Values of Map 90B.**\n**Values of Map 90C.**"
    assert section_membership([], ["90B","90C"], captions)[:2] == (["90B","90C"], "group")
    assert section_membership(["Maps 90B to 90G"], ["90B","90C"], "See Map 90B:")[:2] == (["90B","90C"],"chapter")


def test_publication_export_verifies_raw_membership_and_retains_unmapped_chapters(tmp_path):
    from research_data.publication import wals_publication

    database = tmp_path / "databases/wals"
    prepared = database / "prepared"
    prepared.mkdir(parents=True)
    cldf = database / "original/cldf"
    (cldf / "docs").mkdir(parents=True)
    path = synthetic_discovery(prepared)
    with sqlite3.connect(path) as conn:
        for identity, text in conn.execute("SELECT chapter_id, text FROM chapter_texts"):
            (cldf / f"docs/{identity}.md").write_text(text)
            conn.execute(
                "UPDATE chapter_texts SET source_path=? WHERE chapter_id=?",
                (f"../original/cldf/docs/{identity}.md", identity),
            )
    maps = cldf / "parameters.csv"
    maps.write_text("ID,Name,Chapter_ID\nA,First,144\nB,Second,144\n")
    for name in ("codes", "values", "chapters"):
        (cldf / f"{name}.csv").write_text("ID\n")
    target = prepare("wals", root=tmp_path)
    exported = wals_publication(tmp_path)
    assert exported["version"] == "test-v1"
    chapters = {ch["chapter_id"]: ch for ch in exported["chapters"]}
    assert chapters["999"]["measurements"] == []
    assert [m["variable_id"] for m in chapters["144"]["measurements"]] == ["A", "B"]
    assert chapters["144"]["sections"][0]["scope"] == "chapter"
    assert "Unmapped chapter" not in json.dumps(exported)
    maps.write_text("ID,Name,Chapter_ID\nA,First,144\nB,Second,999\n")
    with pytest.raises(ValueError, match="assignments differ"):
        wals_publication(tmp_path)
    with sqlite3.connect(target) as conn:
        conn.execute("DELETE FROM metadata WHERE key='map_assignment'")
    with pytest.raises(ValueError, match="supplement"):
        wals_publication(tmp_path)
