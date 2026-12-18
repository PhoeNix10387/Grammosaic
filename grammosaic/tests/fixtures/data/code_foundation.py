"""Tiny invented native source release for code measurement integration journeys."""

import csv
import json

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
def code_foundation(tmp_path, request):
    return make_sources(tmp_path, ecology=getattr(request, "param", None) == "environmental")


def make_sources(tmp_path, *, ambiguous=False, ecology=False):
    from research_data.linking.geographic_areas import prepare as areas
    from research_data.linking.language_references import prepare as references
    from research_data.linking.language_society import prepare as matching
    from research_data.preprocessing.autotyp import prepare as autotyp
    from research_data.preprocessing.dplace import prepare as dplace
    from research_data.preprocessing.edge import prepare as edge
    from research_data.preprocessing.glottolog import prepare as glottolog
    from research_data.preprocessing.grambank import prepare as grambank
    from research_data.preprocessing.wals import prepare as wals

    from grammosaic.data.variables.catalog import FoundationCatalog

    root = tmp_path / "native-synthetic-data"
    (tmp_path / "provenance.json").write_text(
        json.dumps({"commit": "synthetic-fixed", "version": "synthetic-fixed"})
    )

    def output(database):
        return root / "databases" / database / "prepared"

    languages = {
        "languages.csv": (
            ["ID", "Name", "Glottocode", "level", "Latitude", "Longitude"],
            [[f"l{i}", f"Language {i}", f"lang{i:04d}", "language", i, i] for i in range(1, 5)],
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
    }
    societies = {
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
    }
    comparative = {
        "languages.csv": (
            ["ID", "Name", "Glottocode", "ISO639P3code", "Latitude", "Longitude"],
            [["w1", "Language one", "lang0002", "", 1, 2]],
        ),
        "parameters.csv": (
            ["ID", "Name", "Description", "Chapter_ID"],
            [["Y3", "Y3", "Published definition", ""]],
        ),
        "values.csv": (
            ["ID", "Language_ID", "Parameter_ID", "Value", "Code_ID"],
            [["w1", "w1", "Y3", "1", "Y3-1"]],
        ),
        "codes.csv": (
            ["ID", "Parameter_ID", "Number", "Name", "Description"],
            [["Y3-1", "Y3", "1", "Present", "Present"]],
        ),
        "media.csv": (["ID", "Chapter_ID", "Download_URL"], []),
        **{
            name + ".csv": (["ID", "Name"], [])
            for name in (
                "chapters",
                "examples",
                "language_names",
                "countries",
                "genealogy",
                "areas",
                "contributors",
            )
        },
    }
    if ambiguous or ecology:
        societies["contributions.csv"][1].extend([[k, k, "dataset"] for k in ("jenkins", "kreft")])
    if ambiguous:
        languages.update(
            {
                "languages.csv": (
                    languages["languages.csv"][0],
                    [
                        ["l1", "Language one", "lang0001", "language", 10, 20],
                        ["l2", "l2", "lang0002", "language", "", ""],
                        ["l3", "l3", "lang0003", "language", "", ""],
                        ["l4", "l4", "lang0001", "language", "", ""],
                        ["l5", "l5", "", "language", "", ""],
                    ],
                ),
                "parameters.csv": (
                    languages["parameters.csv"][0],
                    [[k, k, "Published definition"] for k in ["Y1", "Y2"]],
                ),
                "codes.csv": (
                    languages["codes.csv"][0],
                    [
                        *languages["codes.csv"][1],
                        ["Y1-9", "Y1", "Missing data", "Missing data"],
                        ["Y2-9", "Y2", "Unknown", "Unknown"],
                    ],
                ),
                "values.csv": (
                    [*languages["values.csv"][0], "Comment"],
                    [
                        ["zero", "l1", "Y1", "0", "Y1-0", "original"],
                        ["null", "l2", "Y1", "", "", ""],
                        ["repeated-a", "l4", "Y1", "0", "Y1-0", ""],
                        ["repeated-b", "l4", "Y1", "1", "Y1-1", ""],
                        ["missing", "l5", "Y1", "9", "Y1-9", ""],
                        ["unknown", "l1", "Y2", "9", "Y2-9", ""],
                        ["empty", "l2", "Y2", "", "", ""],
                    ],
                ),
            }
        )
        societies.update(
            {
                "societies.csv": (
                    societies["societies.csv"][0],
                    [
                        ["s1", "Society one", "society", "sample", "lang0001", 11, 21, "xd1", ""],
                        ["s2", "s2", "society", "sample", "lang0001", "", "", "xd2", ""],
                        ["s3", "s3", "society", "sample", "lang0002", "", "", "xd3", ""],
                        ["s4", "s4", "society", "other", "lang0003", "", "", "xd4", ""],
                    ],
                ),
                "variables.csv": (
                    societies["variables.csv"][0],
                    [
                        [v, v, "Published definition", source, "continuous", ""]
                        for v, source in [
                            ("X1", "sample"),
                            ("X2", "sample"),
                            ("X3", "other"),
                            ("E1", "jenkins"),
                            ("E2", "kreft"),
                        ]
                    ],
                ),
                "codes.csv": (societies["codes.csv"][0], []),
                "data.csv": (
                    [*societies["data.csv"][0], "Year"],
                    [
                        ["x1", "s1", "X1", "12.5", "", "1900"],
                        ["x2", "s2", "X2", "0", "", ""],
                        ["x3", "s4", "X3", "3", "", ""],
                        ["e1a", "s1", "E1", "10", "", ""],
                        ["e1b", "s4", "E1", "20", "", ""],
                        ["e2a", "s1", "E2", "100", "", ""],
                        ["e2b", "s4", "E2", "200", "", ""],
                    ],
                ),
            }
        )
    if ecology:
        for name, dataset, values in [
            ("Eco1", "jenkins", [1, 2, 4, 8]),
            ("Eco2", "kreft", [7, 3, 5, 2]),
        ]:
            societies["variables.csv"][1].append([name, name, name, dataset, "continuous", ""])
            for i, v in zip([1, 3, 4, 6], values, strict=True):
                societies["data.csv"][1].append([f"{name}:{i}", f"s{i}", name, str(v), ""])
    grambank(cldf(tmp_path / "native-grambank", languages), output("grambank"))
    dplace(cldf(tmp_path / "native-dplace", societies), output("dplace"))
    wals(cldf(tmp_path / "native-wals", comparative), output("wals"))
    upstream = tmp_path / "native-glottolog"
    paths = [
        ("fami0001", "family"),
        *[(f"fami0001/lang{i:04d}", "language") for i in range(1, 5)],
    ]
    if ambiguous:
        paths = [
            ("fami0001", "family"),
            ("fami0001/lang0001", "language"),
            ("fami0001/bran0001", "family"),
            ("fami0001/bran0001/lang0002", "language"),
            ("unused01", "language"),
            ("lang0003", "language"),
            ("lang0004", "language"),
        ]
    names = {
        "fami0001": "Family one",
        "bran0001": "Original branch",
        "lang0003": "Isolate",
        "unused01": "Outside population",
    }
    for path, level in paths:
        code = path.split("/")[-1]
        directory = upstream / "languoids/tree" / path
        directory.mkdir(parents=True)
        (directory / "md.ini").write_text(
            f"[core]\nname = {names.get(code, code)}\nlevel = {level}\n"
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
    matching(root, seed=42, language_sources=["grambank", "wals"])
    references(root)
    areas(root, seed=42)
    from research_data.preprocessing.discovery import prepare as discovery

    for database in ("grambank", "dplace", "wals"):
        discovery(database, root=root)
    catalog = FoundationCatalog(root)
    return catalog.data, catalog
