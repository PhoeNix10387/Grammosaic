"""Freeze whole analysis catalogs read-only, applying the adopted language scope."""

import hashlib
from pathlib import Path

from grammosaic.data.samples.alignment import GLOTTOLOG_ALIGNMENT_RULE, GlottologAlignment
from grammosaic.data.samples.analysis_scope import exclusion_reason
from grammosaic.data.samples.matching import content_id, validate_population
from grammosaic.data.samples.matching_types import MatchingObject, MatchingPopulation
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import name, object_key
from grammosaic.data.sources.database import SourceDatabase


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _table(database, role):
    matches = [
        (table, schema)
        for table, schema in database.tables().items()
        if str(schema.get("dc:conformsTo", "")).endswith("#" + role)
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one native {role}")
    return matches[0]


def _field(schema, term):
    columns = [
        c["name"]
        for c in schema["tableSchema"]["columns"]
        if str(c.get("propertyUrl", "")).endswith("#" + term)
    ]
    if len(columns) != 1:
        raise ValueError(f"Expected exactly one source column for {term}")
    return columns[0]


def read_matching_population(
    prepared_root: Path,
    *,
    language_source: str,
    society_collection_id: str,
    read_assets=None,
) -> MatchingPopulation:
    """Y, values and view filters cannot influence this fixed-directory matching universe.

    Reads existing source-local stores only. No preparation, index building or fitting.
    Scope exclusions precede candidate construction; original source catalogs stay intact.
    Reuse the returned frozen population across response/predictor and filter changes.
    """
    if language_source not in {"grambank", "wals"}:
        raise ValueError("Matching requires Grambank or WALS language objects")
    if read_assets is not None:
        read_assets.bind_root(Path(prepared_root).parents[1])
        return read_assets.matching_profile(language_source, society_collection_id)[0]
    databases = {
        source: SourceDatabase(Path(prepared_root) / source)
        for source in (language_source, "dplace", "glottolog")
    }
    hashes = {source: _sha256(db.path) for source, db in databases.items()}
    identities = {}
    for source, database in databases.items():
        report = database.description()
        if report["database"] != source:
            raise ValueError("Source store identity differs from its directory")
        provenance = report.get("provenance", {})
        identities[source] = SourceIdentity(
            snapshot=Path(report["source"]).name,
            version=provenance.get("commit") or provenance.get("version"),
            archive_sha256=provenance.get("archive_sha256"),
        )
    contributions, _ = _table(databases["dplace"], "ContributionTable")
    if society_collection_id not in {
        row["ID"] for row in databases["dplace"].records(contributions)
    }:
        raise ValueError("Unknown D-PLACE society collection")
    nodes = {}
    for node in databases["glottolog"].records("languoids"):
        if node["ID"] in nodes:
            raise ValueError("Duplicate Glottolog native object IDs")
        nodes[node["ID"]] = node
    alignment = GlottologAlignment(nodes)
    catalogs = {}
    for source in (language_source, "dplace"):
        table, schema = _table(databases[source], "LanguageTable")
        fields = {
            term: _field(schema, term) for term in ("id", "glottocode", "latitude", "longitude")
        }
        objects = []
        for row in databases[source].records(table):
            if source == "dplace" and (
                row.get("type") != "society" or row.get("Contribution_ID") != society_collection_id
            ):
                continue
            native_id = row.get(fields["id"])
            if not isinstance(native_id, str) or not native_id:
                raise ValueError("Native catalog requires a nonempty string object ID")
            if exclusion_reason(source, native_id):
                continue
            code = row.get(fields["glottocode"])
            if code not in (None, "") and not isinstance(code, str):
                raise ValueError("Original Glottocode must be a string")
            objects.append(
                MatchingObject(
                    object_key=object_key(source, identities[source], table, native_id),
                    object_id=native_id,
                    table=table,
                    name=name(row),
                    latitude=row.get(fields["latitude"]),
                    longitude=row.get(fields["longitude"]),
                    endpoint=alignment.object(source, table, {**row, "ID": native_id}, code)
                    if code
                    else None,
                )
            )
        catalogs[source] = objects
    result = MatchingPopulation(
        language_source=language_source,
        society_collection_id=society_collection_id,
        sources=identities,
        source_content_ids=hashes,
        eligibility_rule=GLOTTOLOG_ALIGNMENT_RULE,
        languages=tuple(catalogs[language_source]),
        societies=tuple(catalogs["dplace"]),
        correspondences=tuple(
            alignment.relationships(
                [o.endpoint for o in catalogs[language_source] if o.endpoint],
                [o.endpoint for o in catalogs["dplace"] if o.endpoint],
            )
        ),
    )
    if any(_sha256(db.path) != hashes[source] for source, db in databases.items()):
        raise ValueError("Source store changed while freezing the matching population")
    result.id = content_id(result)
    validate_population(result)
    return result
