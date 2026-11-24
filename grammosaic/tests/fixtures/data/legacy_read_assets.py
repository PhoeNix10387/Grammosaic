"""Build small retained-format assets only for isolated legacy-reader regression tests."""

import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from grammosaic.data.samples.analysis_scope import RULE as LANGUAGE_SCOPE_RULE
from grammosaic.data.samples.analysis_scope import exclusion_reason
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.frozen import (
    digest,
    encoded,
    identity,
    signature,
    staging,
)

VERSION = "public-data-read-assets-v2"
PRIMARY = ("grambank", "wals", "dplace")
PUBLIC_SOURCES = (*PRIMARY, "glottolog", "edge", "autotyp")


def source_inventory(data_root, *, required_sources=()):
    """Check installation capabilities before building or reusing frozen locators."""
    installed = {
        name
        for name in PUBLIC_SOURCES
        if (Path(data_root) / "databases/prepared" / name / "records.sqlite").is_file()
    }
    missing = set(required_sources) - installed
    if missing:
        raise ValueError("Required prepared sources are missing: " + ", ".join(sorted(missing)))
    if not installed:
        raise ValueError("No prepared public sources are installed")
    return installed


def build_read_assets(data_root, output, *, area_catalog=None, required_sources=()):
    """Build from retained frames/documents and adopted rules; no source mutation."""
    from grammosaic.data.samples.alignment import GLOTTOLOG_ALIGNMENT_RULE, GlottologAlignment
    from grammosaic.data.samples.area_catalog import read_area_catalog
    from grammosaic.data.samples.preparation import _identity, _key, _object_facts
    from grammosaic.data.samples.preparation_decisions import RULE
    from grammosaic.data.samples.readable_utils import object_key
    from grammosaic.data.variables.source_cards import SourceVariableBuilder
    from grammosaic.data.variables.structured import _column, describe_variable
    from grammosaic.data.variables.value_semantics import RULE as SEMANTICS_RULE

    data_root = Path(data_root).resolve()
    installed = source_inventory(data_root, required_sources=required_sources)
    sources, reports, dependencies, initial = {}, {}, {}, {}

    def bind(path):
        path = Path(path).resolve()
        if path not in dependencies:
            initial[path] = signature(path)
            dependencies[path] = digest(path)

    for name in PUBLIC_SOURCES:
        source = SourceDatabase(data_root / "databases/prepared" / name)
        if name in installed:
            bind(source.path)
            reports[name] = source.description()
            if reports[name]["database"] != name:
                raise ValueError("Source disagrees with its preparation report")
            sources[name] = _identity(reports[name])
    catalog = read_area_catalog(Path(area_catalog)) if area_catalog else None
    if area_catalog:
        path = Path(area_catalog).resolve()
        if path.is_file():
            bind(path)
            pointer = json.loads(path.read_text())
            path = path.parent / pointer["directory"]
        bind(path / "manifest.json")
        for name in json.loads((path / "manifest.json").read_text())["files"]:
            bind(path / name)
    nodes = (
        {
            r["ID"]: r
            for r in SourceDatabase(data_root / "databases/prepared/glottolog").records("languoids")
        }
        if "glottolog" in sources
        else {}
    )
    alignment = GlottologAlignment(nodes)
    objects = {}
    with staging(output) as stage:
        with sqlite3.connect(stage / "reads.sqlite") as db:
            db.executescript("""
                CREATE TABLE metadata (key TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE variables (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE locators (source TEXT, table_name TEXT, variable_id TEXT,
                    ordinal INTEGER, source_rowid INTEGER,
                    PRIMARY KEY(source, table_name, ordinal));
                CREATE INDEX locator_variable
                    ON locators(source,table_name,variable_id,ordinal,source_rowid);
                CREATE TABLE matching_profiles (source TEXT, collection_id TEXT,
                    population TEXT NOT NULL, matching TEXT NOT NULL,
                    PRIMARY KEY(source,collection_id));
            """)
            for name in PRIMARY:
                if name not in reports:
                    continue
                report = reports[name]
                upstream = data_root / "public" / name / sources[name].snapshot / "upstream"
                with SourceDatabase(data_root / "databases/prepared" / name).connect() as original:
                    builder = SourceVariableBuilder(name, upstream, original)
                    db.execute(
                        "INSERT INTO metadata VALUES (?,?)",
                        ("schemas:" + name, encoded(builder.tables)),
                    )
                    readings = {}
                    for identifier in builder.identifiers():
                        card = describe_variable(
                            builder.card_input(identifier), builder.tables, report
                        )
                        db.execute(
                            "INSERT INTO variables VALUES (?,?)",
                            (card.id, encoded(card.model_dump(mode="json"))),
                        )
                        readings[card.reading.table] = card.reading
                        for item in card.source_metadata.get("documentation", {}).get(
                            "source_files", []
                        ):
                            if item["exists"]:
                                bind(upstream / item["path"])
                    object_tables = set()
                    for table, reading in readings.items():
                        field = _column(builder.tables[table], "parameterReference")["name"]
                        db.executemany(
                            "INSERT INTO locators VALUES (?,?,?,?,?)",
                            (
                                (name, table, f"{name}:{parameter}", ordinal, rowid)
                                for ordinal, parameter, rowid in original.execute(
                                    "SELECT ordinal,json_extract(payload,?),rowid FROM records "
                                    "WHERE table_name=? ORDER BY ordinal",
                                    ("$." + json.dumps(field), table),
                                )
                            ),
                        )
                        object_table = reading.object_table
                        if object_table in object_tables:
                            continue
                        object_tables.add(object_table)
                        for native in builder.rows(object_table):
                            role = "society" if name == "dplace" else "language"
                            oid = _key(native.get(reading.object_key))
                            if oid is None:
                                continue
                            obj_key = object_key(name, sources[name], object_table, oid)
                            if obj_key in objects:
                                raise ValueError(f"Repeated source object key: {name}:{oid}")
                            code = _key(native.get(reading.glottocode_field))
                            geography, genealogy = _object_facts(
                                builder.tables[object_table], native
                            )
                            classification = (
                                alignment.object(name, object_table, native, str(code))
                                if code
                                else None
                            )
                            objects[obj_key] = {
                                "object_key": obj_key,
                                "role": role,
                                "source": name,
                                "source_version": sources[name].version or sources[name].snapshot,
                                "table": object_table,
                                "object_id": oid,
                                "record": native,
                                "glottocode": str(code) if code else None,
                                "geography": geography,
                                "genealogy": genealogy,
                                "classification": classification,
                            }
            _build_matching_profiles(db, objects, alignment, sources, dependencies, data_root)
            db.execute("INSERT INTO metadata VALUES (?,?)", ("reports", encoded(reports)))
        if any(signature(path) != initial[path] for path in dependencies):
            raise ValueError("Source files changed while building read assets")
        manifest = {
            "version": VERSION,
            "data_root": str(data_root),
            "files": {"reads.sqlite": digest(stage / "reads.sqlite")},
            "dependencies": {str(path): sha for path, sha in dependencies.items()},
            "rules": {
                "alignment": GLOTTOLOG_ALIGNMENT_RULE,
                "decisions": RULE,
                "semantics": SEMANTICS_RULE,
                "language_scope": LANGUAGE_SCOPE_RULE,
            },
            "area_catalog_id": catalog["id"] if catalog else None,
        }
        manifest["id"] = identity(manifest)
        (stage / "manifest.json").write_text(encoded(manifest) + "\n")
    return manifest


def _build_matching_profiles(db, objects, alignment, sources, dependencies, data_root):
    from grammosaic.data.samples.matching import content_id
    from grammosaic.data.samples.matching_types import MatchingObject, MatchingPopulation
    from grammosaic.data.samples.readable_utils import name
    from tests.fixtures.data.legacy_matching import match_languages

    catalogs = defaultdict(list)
    for obj in objects.values():
        if exclusion_reason(obj["source"], obj["object_id"]):
            continue
        catalogs[obj["source"]].append(
            (
                obj,
                MatchingObject(
                    object_key=obj["object_key"],
                    object_id=obj["object_id"],
                    table=obj["table"],
                    name=name(obj["record"]),
                    latitude=obj["geography"].get("latitude"),
                    longitude=obj["geography"].get("longitude"),
                    endpoint=obj["classification"],
                ),
            )
        )
    collections = sorted(
        {
            obj["record"]["Contribution_ID"]
            for obj in objects.values()
            if obj["source"] == "dplace"
            and obj["record"].get("type") == "society"
            and obj["record"].get("Contribution_ID") not in (None, "")
        }
    )
    for source in ("grambank", "wals"):
        if source not in sources or "glottolog" not in sources or "dplace" not in sources:
            continue
        languages = tuple(endpoint for _, endpoint in catalogs[source])
        identities = {key: sources[key] for key in (source, "dplace", "glottolog")}
        hashes = {
            key: dependencies[(data_root / "databases/prepared" / key / "records.sqlite").resolve()]
            for key in identities
        }
        all_links = alignment.relationships(
            [language.endpoint for language in languages if language.endpoint],
            [
                endpoint.endpoint
                for obj, endpoint in catalogs["dplace"]
                if obj["record"].get("type") == "society" and endpoint.endpoint
            ],
        )
        for collection in collections:
            societies = tuple(
                endpoint
                for obj, endpoint in catalogs["dplace"]
                if obj["record"].get("type") == "society"
                and obj["record"].get("Contribution_ID") == collection
            )
            keys = {society.object_id for society in societies}
            population = MatchingPopulation(
                language_source=source,
                society_collection_id=collection,
                sources=identities,
                source_content_ids=hashes,
                eligibility_rule=alignment.rule,
                languages=languages,
                societies=societies,
                correspondences=tuple(link for link in all_links if link.society.object_id in keys),
            )
            population.id = content_id(population)
            matching = match_languages(population)
            db.execute(
                "INSERT INTO matching_profiles VALUES (?,?,?,?)",
                (
                    source,
                    collection,
                    population.model_dump_json(),
                    matching.model_dump_json(),
                ),
            )
