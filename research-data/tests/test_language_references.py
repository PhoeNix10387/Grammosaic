"""Scientific contracts for derived references, independent of source topology."""

from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace

import pytest
from research_data.access import open_database
from research_data.linking import language_references as references
from research_data.preprocessing.edge import prepare as prepare_edge
from research_data.preprocessing.glottolog import prepare as prepare_glottolog
from snapshot_paths import DATA_ROOT as ROOT


def _source_stats(root):
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted((root / "databases").rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    root = tmp_path / "data"
    upstream = tmp_path / "glottolog"
    # a,b,c form a Glottolog scope but are nonmonophyletic in EDGE.
    paths = {
        "fami0001": "family",
        "fami0001/aaaa0001": "language",
        "fami0001/bbbb0001": "language",
        "fami0001/cccc0001": "language",
        "fami0001/miss0001": "language",
        "fami0001/miss0002": "language",
        "fami0001/aaaa0001/dial0001": "dialect",
        "pare0001": "language",
        "pare0001/dire0001": "dialect",
        "sing0001": "family",
        "sing0001/ssss0001": "language",
        "sing0001/miss0003": "language",
        "outs0001": "language",
        "void0001": "family",
        "void0001/none0001": "language",
        "void0001/none0002": "language",
        "isol0001": "language",
        "book1242": "family",
        "book1242/pseu0001": "language",
        "book1242/pseu0002": "language",
    }
    for path, level in paths.items():
        directory = upstream / "languoids/tree" / path
        directory.mkdir(parents=True)
        code = path.rsplit("/", 1)[-1]
        name = "Shared" if code in {"miss0001", "miss0003"} else code
        (directory / "md.ini").write_text(f"[core]\nname = {name}\nlevel = {level}\n")
    (upstream / "config").mkdir()
    (upstream / "config/language_types.ini").write_text(
        "[bookkeeping]\npseudo_family_id = book1242\n"
    )
    prepare_glottolog(upstream, root / "databases/glottolog/prepared")
    tree = tmp_path / "summary.tree"
    codes = ["aaaa0001", "bbbb0001", "cccc0001", "outs0001", "ssss0001", "dire0001", "pseu0001"]
    translation = ",\n".join(f"{i} {code}_Example_Family" for i, code in enumerate(codes, 1))
    tree.write_text(
        f"#NEXUS\nBegin trees;\nTranslate\n{translation}\n;\n"
        "tree STATE_0 = (((1:2,2:4)X:3,(4:8,3:6)Y:5)Z:7,"
        "(5:9,6:1)W:2,7:3)Root:0;\nEnd;\n"
    )
    prepare_edge(tree, root / "databases/edge/prepared")
    objects = [
        ("grambank", {"language_id": code, "glottocode": code, "name": code, "level": level})
        for path, level in paths.items()
        if (code := path.rsplit("/", 1)[-1]) not in {"book1242"}
    ]
    objects.extend(
        [
            ("wals", {"language_id": "same-a", "glottocode": "miss0001", "name": "A"}),
            ("wals", {"language_id": "same-b", "glottocode": "miss0001", "name": "B"}),
            ("autotyp", {"language_id": "missing", "glottocode": None, "name": "Missing"}),
            ("autotyp", {"language_id": "unknown", "glottocode": "gone0001", "name": "Unknown"}),
            (
                "dplace",
                {
                    "society_id": "S1",
                    "society_collection_id": "collection-a",
                    "glottocode": "miss0001",
                    "language_level_glottocodes": ["aaaa0001", "bbbb0001"],
                    "name": "Society",
                },
            ),
            (
                "dplace",
                {
                    "society_id": "S2",
                    "society_collection_id": "collection-a",
                    "glottocode": None,
                    "language_level_glottocodes": ["aaaa0001"],
                    "name": "No primary",
                },
            ),
        ]
    )
    monkeypatch.setattr(references, "_source_objects", lambda root: iter(objects))

    def fixture_database(source, **kwargs):
        if source in {"grambank", "wals", "autotyp", "dplace"}:
            return nullcontext(
                SimpleNamespace(
                    path=root / "databases" / source / "prepared/data.sqlite",
                    metadata={"source": {"synthetic": True}},
                )
            )
        return open_database(source, **kwargs)

    monkeypatch.setattr(references, "open_database", fixture_database)
    return root


def test_snapshot_identifies_pseudo_families_without_removing_members(synthetic):
    with open_database("glottolog", root=synthetic) as db:
        assert db.pseudo_roots() == {"book1242"}
        assert db.node("pseu0001")["root_id"] == "book1242"
        assert db.node("isol0001")["level"] == "language"


@pytest.fixture(scope="module")
def real_reference_path(tmp_path_factory):
    if not all(
        (ROOT / "databases" / source / "prepared/data.sqlite").exists()
        for source in ["grambank", "wals", "autotyp", "dplace", "glottolog", "edge"]
    ):
        pytest.skip("Prepared six-source snapshot is unavailable")
    before = _source_stats(ROOT)
    output = tmp_path_factory.mktemp("language-references") / "prepared"
    result = references.prepare(ROOT, output)
    assert _source_stats(ROOT) == before
    return result


def _objects(db, **kwargs):
    return {row["source_id"]: row for row in db.objects(**kwargs)}


def _reference(db, object_row):
    return next(iter(db.references([object_row["reference_id"]])))


def test_real_identity_eligibility_and_primary_codes(real_reference_path):
    with references.open_language_references(path=real_reference_path) as db:
        raw = list(db.objects(include_excluded=True))
        eligible = list(db.objects())
        assert len(raw) == 10782
        assert len(eligible) == 10758
        assert len({row["object_id"] for row in raw}) == len(raw)
        wals = _objects(db, source="wals")
        assert wals["abe"]["object_id"] != wals["arl"]["object_id"]
        assert wals["abe"]["reference_id"] == wals["arl"]["reference_id"]
        assert wals["abe"]["glottocode"] == "nort3139"
        autotyp = _objects(db, source="autotyp", include_excluded=True)
        assert not autotyp["544"]["eligible"]
        assert not autotyp["3229"]["eligible"]
        assert {"544", "3229"}.isdisjoint(_objects(db, source="autotyp"))
        grambank = _objects(db, source="grambank", include_excluded=True)
        for code in ["cent2060", "east2449", "ocea1241", "poly1242"]:
            assert not grambank[code]["eligible"]
            assert code not in _objects(db, source="grambank")
        assert grambank["nuuu1241"]["source_level"] == "language"
        assert grambank["nuuu1241"]["glottolog_level"] == "family"
        societies = _objects(db, source="dplace", include_excluded=True)
        assert societies["SCCS1"]["glottocode"] == "nama1265"
        assert societies["SCCS1"]["collection_id"] == "dplace-dataset-sccs"
        # Every original primary code and collection survives; supplemental codes
        # never expand an object into multiple references.
        with open_database("dplace", root=ROOT) as source:
            original = list(source.societies())
        assert len(societies) == len(original)
        for row in original:
            derived = societies[row["society_id"]]
            assert derived["glottocode"] == row["glottocode"]
            assert derived["collection_id"] == row["society_collection_id"]


def test_real_dialect_and_singleton_preserve_distinct_meanings(real_reference_path):
    with references.open_language_references(path=real_reference_path) as db:
        society = _objects(db, source="dplace")["SCCS1"]
        nama = next(row for row in db.references() if row["glottocode"] == "nama1264")
        assert society["reference_id"] == nama["reference_id"]
        assert list(db.edge_matches("nama1265")) == []
        assert [row["glottocode"] for row in db.lineage("nama1265")][-2:] == [
            "nama1264",
            "nama1265",
        ]
        aghu = _objects(db, source="grambank")["aghu1254"]
        ref = _reference(db, aghu)
        assert ref["kind"] == "grafted_leaf"
        assert aghu["reference_id"] != next(
            row["reference_id"] for row in db.references() if row["glottocode"] == "kunj1245"
        )


def test_relocated_association_protects_current_sources(synthetic, tmp_path, tmp_path_factory):
    from research_data.tools import call_tool

    source = references.prepare(synthetic)
    root = synthetic.rename(tmp_path / "relocated")
    path = root / source.relative_to(synthetic)
    with references.open_language_references(path=path) as db:
        assert db.metadata["root"] == str(synthetic)
        assert db.edge_path == root / "databases/edge/prepared/data.sqlite"
        selected = next(db.objects(source="grambank"))["object_id"]
    query = dict(
        database="language-references", form="objects", object_ids=[selected], mode="export"
    )
    alias = tmp_path / "mount"
    alias.symlink_to(root / "databases/edge/prepared", target_is_directory=True)
    for parent in (root / "databases/dplace/prepared", alias):
        target = parent / "consumer.jsonl"
        result = call_tool("data_read", {**query, "output_path": str(target)}, path=path)
        assert not result["ok"] and not target.exists()
        assert not target.with_name(target.name + ".metadata.json").exists()
    # The synthetic EDGE source is stored immediately under tmp_path.
    output = tmp_path_factory.mktemp("consumer") / "result.jsonl"
    result = call_tool("data_read", {**query, "output_path": str(output)}, path=path)
    assert result["ok"] and output.is_file(), result


def test_grafts_use_mrca_mean_paths_and_keep_original_tree(synthetic, tmp_path):
    before = _source_stats(synthetic)
    path = references.prepare(synthetic, tmp_path / "references")
    assert _source_stats(synthetic) == before
    with open_database("edge", root=synthetic) as edge:
        original = edge.tree("STATE_0")
    original_nodes = {row["node_id"]: row for row in original["nodes"]}
    names = {row["source_name"]: row for row in original["nodes"]}
    with references.open_language_references(path=path) as db:
        objects = _objects(db, source="grambank")
        first = _reference(db, objects["miss0001"])
        second = _reference(db, objects["miss0002"])
        assert {row["glottocode"] for row in db.related_tips("miss0001")} == {
            "aaaa0001",
            "bbbb0001",
            "cccc0001",
        }
        assert first["parent_id"] == second["parent_id"] == names["Z"]["node_id"]
        assert first["branch_length"] == second["branch_length"] == Decimal(23) / Decimal(3)
        assert first["method"] == "mean_candidate_path_graft"
        assert first["attachment_rule"] == "candidate_mrca"
        assert first["candidate_scope_glottocode"] == "fami0001"
        assert first["candidate_count"] == 3
        distances = [row["distance_to_attachment"] for row in db.related_tips("miss0001")]
        assert sorted(distances) == [Decimal(5), Decimal(7), Decimal(11)]
        assert sum(distances) / Decimal(len(distances)) == first["branch_length"]
        assert first["node_id"] != second["node_id"]
        # A missing language remains distinct from its sole available relative.
        singleton = _reference(db, objects["miss0003"])
        represented = _reference(db, objects["ssss0001"])
        assert singleton["parent_id"] == represented["parent_id"] == names["W"]["node_id"]
        assert singleton["branch_length"] == represented["branch_length"] == Decimal(9)
        assert singleton["attachment_rule"] == "candidate_parent"
        assert singleton["candidate_count"] == 1
        assert singleton["reference_id"] != represented["reference_id"]
        selected = db.phylogeny(
            [first["reference_id"], second["reference_id"], singleton["reference_id"]]
        )
        assert selected["tree"]["root_id"] == original["tree"]["root_id"]
        selected_ids = {row["node_id"] for row in selected["nodes"]}
        for node in selected["nodes"]:
            if not node.get("synthetic"):
                assert node == original_nodes[node["node_id"]]
            current = node["parent_id"]
            while current is not None:
                assert current in selected_ids
                current = original_nodes[current]["parent_id"]
        for edge in selected["edges"]:
            if not edge.get("synthetic"):
                assert edge in original["edges"]
        assert len(selected["leaves"]) == 3
        assert _source_stats(synthetic) == before
        again = references.prepare(synthetic, tmp_path / "again")
        with references.open_language_references(path=again) as repeated:
            assert list(db.objects(include_excluded=True)) == list(
                repeated.objects(include_excluded=True)
            )
            assert list(db.references()) == list(repeated.references())
            assert selected == repeated.phylogeny(
                [first["reference_id"], second["reference_id"], singleton["reference_id"]]
            )


def test_identity_inheritance_and_unrepresented_scopes(synthetic, tmp_path):
    path = references.prepare(synthetic, tmp_path / "references")
    with references.open_language_references(path=path) as db:
        objects = _objects(db, source="grambank")
        assert objects["dial0001"]["reference_id"] == objects["aaaa0001"]["reference_id"]
        assert objects["dial0001"]["match_kind"] == "parent_language_reference"
        assert objects["dire0001"]["reference_id"] != objects["pare0001"]["reference_id"]
        assert _reference(db, objects["dire0001"])["kind"] == "exact_leaf"
        wals = _objects(db, source="wals")
        assert wals["same-a"]["object_id"] != wals["same-b"]["object_id"]
        assert (
            wals["same-a"]["reference_id"]
            == wals["same-b"]["reference_id"]
            == objects["miss0001"]["reference_id"]
        )
        assert objects["none0001"]["reference_id"] == objects["none0002"]["reference_id"]
        assert _reference(db, objects["none0001"])["kind"] == "group"
        assert _reference(db, objects["isol0001"])["kind"] == "independent"
        # Bookkeeping's unrelated leaf cannot supply a genealogical reference.
        assert db.related_tips("pseu0002") == []
        assert _reference(db, objects["pseu0002"])["kind"] == "independent"
        societies = _objects(db, source="dplace", include_excluded=True)
        assert societies["S1"]["reference_id"] == objects["miss0001"]["reference_id"]
        assert societies["S1"]["language_level_glottocodes"] == ["aaaa0001", "bbbb0001"]
        assert not societies["S2"]["eligible"]
        assert societies["S2"]["reference_id"] is None
        assert (
            len(
                list(
                    db.objects(
                        source="dplace", collection_ids=["collection-a"], include_excluded=True
                    )
                )
            )
            == 2
        )
        assert len(list(db.objects(source="autotyp"))) == 0
        raw = _objects(db, source="autotyp", include_excluded=True)
        assert raw["missing"]["exclusion_reason"] == "missing_glottocode"
        assert raw["unknown"]["exclusion_reason"] == "unresolved_glottocode"
        summary = db.summary()
        assert summary["source_count"] - summary["eligible_count"] == 3
        assert list(db.objects(object_ids=[wals["same-a"]["object_id"]])) == [wals["same-a"]]
        with pytest.raises(KeyError):
            list(db.references(["unknown-reference"]))
        with pytest.raises(KeyError):
            db.lineage("unknown-code")
        with pytest.raises(KeyError):
            db.edge_matches("unknown-code")
        with pytest.raises(KeyError, match="typo"):
            next(db.objects(source="wals", object_ids=[wals["same-a"]["object_id"], "typo"]))
        with pytest.raises(KeyError, match="typo"):
            list(db.objects(collection_ids=["collection-a", "typo"]))
        assert list(db.objects(source="wals", collection_ids=["collection-a"])) == []
        assert list(db.objects(object_ids=[raw["missing"]["object_id"]])) == []


def test_prepare_refuses_ambiguous_leaf_codes_and_unknown_tree(synthetic, tmp_path):
    import sqlite3

    with pytest.raises(KeyError):
        references.prepare(synthetic, tmp_path / "unknown", tree_id="unknown")
    # Two different published EDGE tips cannot silently become one reference.
    with sqlite3.connect(synthetic / "databases/edge/prepared/data.sqlite") as connection:
        connection.execute("UPDATE languages SET glottocode='aaaa0001' WHERE glottocode='outs0001'")
    with pytest.raises(ValueError, match="Duplicate EDGE leaves"):
        references.prepare(synthetic, tmp_path / "ambiguous")
    assert not (tmp_path / "ambiguous/data.sqlite").exists()


def test_evidence_separates_direct_inherited_and_grafted_leaves(synthetic, tmp_path):
    path = references.prepare(synthetic, tmp_path / "refs")
    with references.open_language_references(path=path) as reader:
        direct = reader.evidence("grambank:aaaa0001")
        dialect = reader.evidence("grambank:dial0001")
        graft = reader.evidence("grambank:miss0001")
        assert [n["glottocode"] for n in dialect["lineage"]] == [
            "fami0001", "aaaa0001", "dial0001"
        ]
        assert direct["edge_matches"][0]["glottocode"] == "aaaa0001"
        assert dialect["edge_matches"] == graft["edge_matches"] == []
        assert dialect["object"]["inherited_from"] == "aaaa0001"
        assert dialect["reference"] == direct["reference"]
        assert graft["reference"]["kind"] == "grafted_leaf"
        other = reader.evidence("grambank:miss0003")
        assert graft["lineage"][-1]["name"] == other["lineage"][-1]["name"] == "Shared"
        assert graft["lineage"][-1]["parent_id"] != other["lineage"][-1]["parent_id"]
        assert graft["reference"]["reference_id"] != other["reference"]["reference_id"]
        assert reader.evidence("autotyp:unknown")["lineage"] == []
        assert reader.evidence("autotyp:missing")["reference"] is None
