"""Small frozen Area catalog for domain and application integration tests."""

from scripts.experiments.geographic_areas.build_frozen_catalog import build
from scripts.experiments.geographic_areas.evaluation_bundle import write_evaluation
from tests.fixtures.data.legacy_store import Store, dump
from tests.fixtures.data.preparation import entity, minimal_glottolog, observation, society


def setup_catalog(sources, tmp_path, *, grambank_ranges=False):
    root, write = sources
    languages = [
        entity("lang1", "code0001", Latitude=50, Longitude=80),
        entity("only", "only0001", Latitude=50, Longitude=80),
        entity("no-values", "zero0001", Latitude=0, Longitude=0),
        entity("no-code", None, Latitude=0, Longitude=0),
    ]
    write(
        "grambank",
        ["Y"],
        [observation("y1", "Y", "lang1", 0), observation("y2", "Y", "only", None)]
        + (
            [
                observation(code + "-y", "Y", code, 1)
                for code in ("cent2060", "east2449", "ocea1241", "poly1242")
            ]
            if grambank_ranges
            else []
        ),
        languages
        + (
            [
                entity(code, code, level="family")
                for code in ("cent2060", "east2449", "ocea1241", "poly1242")
            ]
            if grambank_ranges
            else []
        ),
    )
    write(
        "wals",
        ["Y"],
        [observation("y1", "Y", "lang1", 0), observation("y2", "Y", "same-code", "")],
        [*languages, entity("same-code", "code0001", Latitude=50, Longitude=80)],
    )
    write(
        "dplace",
        ["X"],
        [observation("x1", "X", "s1", False), observation("x2", "X", "s-missing", 3)],
        [
            society("s1", "code0001", Latitude=0, Longitude=0),
            society("s-missing", "code0001"),
            society("no-values", "unused01", Latitude=0, Longitude=0),
            society(
                "paused", "pause001", collection="dplace-dataset-binford", Latitude=0, Longitude=0
            ),
        ],
    )
    store = Store(root / "databases/prepared/autotyp/records.sqlite")
    store.table(
        "Register",
        [
            {"LID": 1, "Glottocode": "donor001", "Area": "Area A", "Latitude": 0, "Longitude": 0},
            {"LID": 2, "Glottocode": "code0001", "Area": "Area B", "Latitude": 50, "Longitude": 80},
        ],
        {},
    )
    store.table("Definitions/Areas", [{"Area": "Area A", "Definition": "Definition"}], {})
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (
            dump(
                {
                    "database": "autotyp",
                    "source": "public/autotyp/fixed",
                    "provenance": {"version": "fixed"},
                }
            ),
        ),
    )
    store.db.commit()
    store.db.close()
    minimal_glottolog(root, ["code0001", "only0001", "zero0001", "unused01", "pause001"])
    catalog = build(root)
    output = tmp_path / "catalog"
    write_evaluation(catalog, output)
    return root, output, catalog
