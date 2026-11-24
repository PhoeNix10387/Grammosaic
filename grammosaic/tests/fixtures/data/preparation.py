"""Source-local preparation fixtures shared without importing test modules."""

import pytest

from tests.fixtures.data.legacy_store import Store, dump


def column(name, term, **extra):
    return {"name": name, "propertyUrl": "cldf#" + term, **extra}


def schema(role, columns, references=()):
    return {
        "dc:conformsTo": "cldf#" + role,
        "tableSchema": {
            "columns": columns,
            "foreignKeys": [
                {
                    "columnReference": [name],
                    "reference": {
                        "resource": table,
                        "columnReference": ["ID"],
                    },
                }
                for name, table in references
            ],
        },
    }


@pytest.fixture
def sources(tmp_path):
    root = tmp_path / "data"

    def write(
        source,
        variables,
        observations,
        objects,
        *,
        contributions=(),
        parameter_extra=None,
        codes=(),
    ):
        snapshot = root / "public" / source / "snapshot-fixed"
        (snapshot / "upstream").mkdir(parents=True)
        store = Store(root / "databases/prepared" / source / "records.sqlite")
        store.table(
            "parameters.csv",
            [
                {
                    "ID": identifier,
                    "Name": identifier,
                    "Description": "Published definition",
                    **(parameter_extra or {}).get(identifier, {}),
                }
                for identifier in variables
            ],
            schema(
                "ParameterTable",
                [column("ID", "id"), column("Name", "name"), column("Description", "description")],
            ),
        )
        store.table(
            "codes.csv",
            codes,
            schema(
                "CodeTable",
                [
                    column("ID", "id"),
                    column("measure", "parameterReference"),
                    column("Name", "name"),
                    column("Description", "description"),
                ],
                [("measure", "parameters.csv")],
            ),
        )
        store.table(
            "objects.csv",
            objects,
            schema(
                "LanguageTable",
                [
                    column("ID", "id"),
                    column("Glottocode", "glottocode"),
                    column("Latitude", "latitude"),
                    column("Longitude", "longitude"),
                    column("Macroarea", "macroarea"),
                ],
            ),
        )
        store.table(
            "observations.csv",
            observations,
            schema(
                "ValueTable",
                [
                    column("ID", "id"),
                    column("measure", "parameterReference"),
                    column("object", "languageReference"),
                    column("answer", "value", datatype="string"),
                    column("code", "codeReference"),
                ],
                [("measure", "parameters.csv"), ("object", "objects.csv"), ("code", "codes.csv")],
            ),
        )
        if source == "dplace":
            store.table(
                "contributions.csv",
                contributions or [{"ID": "sample", "Name": "Society sample"}],
                schema("ContributionTable", [column("ID", "id")]),
            )
        if source == "wals":
            store.table("chapters.csv", [], {})
            store.table("areas.csv", [], {})
        store.db.execute(
            "INSERT INTO metadata VALUES ('preparation',?)",
            (
                dump(
                    {
                        "database": source,
                        "source": str(snapshot),
                        "provenance": {"commit": source + "-fixed"},
                    }
                ),
            ),
        )
        store.db.commit()
        store.db.close()

    return root, write


def observation(identifier, variable, entity, value, **extra):
    return {"ID": identifier, "measure": variable, "object": entity, "answer": value, **extra}


def entity(identifier, code=None, **extra):
    return {"ID": identifier, "Glottocode": code, **extra}


def society(identifier, code=None, *, collection="sample", **extra):
    return entity(identifier, code, type="society", Contribution_ID=collection, **extra)


def node(code, level, ancestors=(), **core):
    return {
        "ID": code,
        "ancestors": list(ancestors),
        "sections": {"core": {"name": code, "level": level, **core}},
    }


def auxiliary(root, nodes, tips=(), leaves=None):
    for source, table, records in (("glottolog", "languoids", nodes), ("edge", "taxa", tips)):
        store = Store(root / "databases/prepared" / source / "records.sqlite")
        store.table(table, records, {})
        store.db.execute(
            "INSERT INTO metadata VALUES ('preparation',?)",
            (
                dump(
                    {
                        "database": source,
                        "source": f"public/{source}/fixed",
                        "provenance": {"version": "fixed"},
                    }
                ),
            ),
        )
        store.db.commit()
        store.db.close()
    config = root / "public/glottolog/fixed/upstream/config"
    config.mkdir(parents=True)
    (config / "language_types.ini").write_text(
        "[spoken_l1]\npseudo_family_id =\n[sign_language]\npseudo_family_id = sign0001\n"
    )
    if leaves is not None:
        tree = root / "public/edge/fixed/upstream"
        tree.mkdir(parents=True)
        translations = ",\n".join(f"{tip['ID']} {tip['label']}" for tip in tips)
        topology = ",".join(str(tip) + ":1" for tip in leaves)
        (tree / "summary.tree").write_text(
            f"#NEXUS\nbegin trees;\nTranslate\n{translations};\ntree t = ({topology});\nend;"
        )


def minimal_glottolog(root, codes=()):
    """Explicit fixed catalog for tests that only exercise exact identity, not ancestry."""
    store = Store(root / "databases/prepared/glottolog/records.sqlite")
    store.table(
        "languoids",
        [
            {"ID": code, "ancestors": [], "sections": {"core": {"name": code, "level": "language"}}}
            for code in codes
        ],
        {},
    )
    store.db.execute(
        "INSERT INTO metadata VALUES ('preparation',?)",
        (
            dump(
                {
                    "database": "glottolog",
                    "source": "fixed",
                    "provenance": {"version": "fixed"},
                }
            ),
        ),
    )
    store.db.commit()
    store.db.close()
