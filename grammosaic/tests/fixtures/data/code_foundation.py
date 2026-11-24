"""Tiny invented native source release for code measurement integration journeys."""

import csv
import json
import sqlite3

import pytest


def cldf(directory, tables):
    directory.mkdir(parents=True)
    (directory / "provenance.json").write_text(json.dumps({"commit": "synthetic-fixed"}))
    definitions = []
    for filename, (columns, rows) in tables.items():
        with (directory / filename).open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
        definitions.append(
            dict(
                url=filename,
                tableSchema=dict(
                    columns=[
                        dict(
                            name=c,
                            datatype="decimal" if c in {"Latitude", "Longitude"} else "string",
                            null=[""],
                        )
                        for c in columns
                    ]
                ),
            )
        )
    path = directory / "StructureDataset-metadata.json"
    path.write_text(json.dumps(dict(tables=definitions)))
    return path


@pytest.fixture
def code_foundation(derived_preparation, tmp_path):
    from research_data.linking.geographic_areas import prepare as areas
    from research_data.linking.language_references import prepare as references
    from research_data.linking.language_society import prepare as matching
    from research_data.preprocessing.autotyp import prepare as autotyp
    from research_data.preprocessing.dplace import prepare as dplace
    from research_data.preprocessing.edge import prepare as edge
    from research_data.preprocessing.glottolog import prepare as glottolog
    from research_data.preprocessing.grambank import prepare as grambank

    from grammosaic.data.sources.foundation import FoundationData

    _, variables, _ = derived_preparation
    root = tmp_path / "native-synthetic-data"
    (tmp_path / "provenance.json").write_text(
        json.dumps({"commit": "synthetic-fixed", "version": "synthetic-fixed"})
    )

    def output(database):
        return root / "databases" / database / "prepared"

    grambank(
        cldf(
            tmp_path / "native-grambank",
            {
                "languages.csv": (
                    ["ID", "Name", "Glottocode", "level", "Latitude", "Longitude"],
                    [
                        [f"l{i}", f"Language {i}", f"lang{i:04d}", "language", i, i]
                        for i in range(1, 5)
                    ],
                ),
                "parameters.csv": (
                    ["ID", "Name", "Description"],
                    [["Y1", "Y1", "Synthetic response"]],
                ),
                "codes.csv": (
                    ["ID", "Parameter_ID", "Name", "Description"],
                    [["Y1-0", "Y1", "Absent", "Absent"], ["Y1-1", "Y1", "Present", "Present"]],
                ),
                "values.csv": (
                    ["ID", "Language_ID", "Parameter_ID", "Value", "Code_ID"],
                    [[f"y{i}", f"l{i}", "Y1", str(i % 2), f"Y1-{i % 2}"] for i in range(1, 5)],
                ),
                "contributors.csv": (["ID", "Name"], []),
                "families.csv": (["ID", "Name"], []),
            },
        ),
        output("grambank"),
    )
    dplace(
        cldf(
            tmp_path / "native-dplace",
            {
                "contributions.csv": (
                    ["ID", "Name", "type"],
                    [["sample", "Sample", "dataset"], ["other", "Other", "dataset"]],
                ),
                "societies.csv": (
                    [
                        "ID",
                        "Name",
                        "type",
                        "Contribution_ID",
                        "Glottocode",
                        "Latitude",
                        "Longitude",
                        "xd_id",
                        "ISO639P3code",
                    ],
                    [
                        [
                            f"s{i}",
                            f"Society {i}",
                            "society",
                            "sample",
                            f"lang{max(1, i - 1):04d}",
                            i,
                            i,
                            f"xd{i}",
                            "",
                        ]
                        for i in range(1, 6)
                    ]
                    + [["s6", "Other society", "society", "other", "lang0001", 1, 1, "xd6", ""]],
                ),
                "variables.csv": (
                    ["ID", "Name", "Description", "Contribution_ID", "type", "ColumnSpec"],
                    [
                        [v, v, "Synthetic predictor", "sample", kind, ""]
                        for v, kind in [
                            ("X1", "continuous"),
                            ("X2", "continuous"),
                            ("Xcat", "nominal"),
                        ]
                    ],
                ),
                "codes.csv": (
                    ["ID", "Var_ID", "Name", "ord"],
                    [[f"cat-{i}", "Xcat", f"category {i}", str(i)] for i in range(3)],
                ),
                "data.csv": (
                    ["ID", "Soc_ID", "Var_ID", "Value", "Code_ID"],
                    [["x1", "s1", "X1", "12.5", ""], ["x2", "s2", "X2", "0", ""]]
                    + [[f"x{i}", f"s{i}", "X1", str(i), ""] for i in range(3, 6)]
                    + [[f"c{i}", f"s{i}", "Xcat", str(i % 3), f"cat-{i % 3}"] for i in range(1, 6)]
                    + [["c6", "s6", "Xcat", "2", "cat-2"]],
                ),
                "trees.csv": (["ID", "Media_ID", "Contribution_ID"], []),
                "media.csv": (["ID", "Download_URL"], []),
            },
        ),
        output("dplace"),
    )
    # An empty WALS release supplies the unused source's release identity.
    output("wals").mkdir(parents=True)
    with sqlite3.connect(output("wals") / "data.sqlite") as db:
        db.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT)")
        db.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("source", json.dumps({"snapshot_commit": "synthetic-empty"})),
                (
                    "tables",
                    json.dumps(
                        {
                            "languages": {
                                "columns": {
                                    "language_id": {"name": "ID"},
                                    "record_kind": {"name": "kind"},
                                    "glottocode": {"name": "Glottocode"},
                                    "iso639p3code": {"name": "ISO639P3code"},
                                },
                                "source_table": "languages.csv",
                            }
                        }
                    ),
                ),
            ],
        )
        db.execute(
            "CREATE TABLE languages(language_id TEXT, record_kind TEXT, glottocode TEXT, "
            "iso639p3code TEXT, _source_row INTEGER)"
        )
    upstream = tmp_path / "native-glottolog"
    for path, level in [
        ("fami0001", "family"),
        *[(f"fami0001/lang{i:04d}", "language") for i in range(1, 5)],
    ]:
        directory = upstream / "languoids/tree" / path
        directory.mkdir(parents=True)
        (directory / "md.ini").write_text(
            f"[core]\nname = {path.rsplit('/', 1)[-1]}\nlevel = {level}\n"
        )
    (upstream / "config").mkdir()
    (upstream / "config/language_types.ini").write_text("[spoken_l1]\npseudo_family_id =\n")
    glottolog(upstream, output("glottolog"))
    tree = tmp_path / "native-edge/upstream/summary.tree"
    tree.parent.mkdir(parents=True)
    (tree.parent.parent / "provenance.json").write_text(json.dumps({"version": "synthetic-fixed"}))
    tree.write_text(
        "#NEXUS\nBegin trees;\nTranslate\n"
        + ",\n".join(f"{i} lang{i:04d}_Synthetic_Family" for i in range(1, 5))
        + ";\ntree STATE_0 = (1:1,2:1,3:1,4:1)Root:0;\nEnd;\n"
    )
    edge(tree, output("edge"))
    upstream = tmp_path / "native-autotyp"
    for stem, columns, rows in [
        (
            "Register",
            [
                "LID",
                "Language",
                "Glottocode",
                "ISO639_3",
                "Latitude",
                "Longitude",
                "Area",
                "Stock",
                "Continent",
                "Macrocontinent",
            ],
            [["a", "Reference", "lang0001", "", "1", "1", "A", "", "", ""]],
        ),
        ("Definitions/Areas", ["Area", "Description"], [["A", "Synthetic area"]]),
    ]:
        path = upstream / "data/csv" / (stem + ".csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns)
            writer.writerows(rows)
        path = upstream / "metadata" / (stem + ".yaml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("description: Synthetic source\n")
    autotyp(upstream, output("autotyp"))
    # Only these invented sources participate in the miniature association builds.
    matching(root, seed=42, language_sources=["grambank"])
    references(root)
    areas(root, seed=42)
    from research_data.preprocessing.discovery import prepare as discovery

    for database in ("grambank", "dplace"):
        discovery(database, root=root)
    foundation = FoundationData(root)
    variables.foundation = foundation
    return foundation, variables
