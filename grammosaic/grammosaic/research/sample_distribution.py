"""Project members of one saved artifact onto language geography and classification."""

import json
from math import isfinite

from pydantic import Field

from grammosaic.data.exploration.types import ExplorationClassificationTopology
from grammosaic.data.samples.classification_topology import classification_closure
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model


class DistributionPoint(Model):
    key: str
    language_id: str
    name: str
    longitude: float
    latitude: float
    society: bool
    row_indices: list[int] = Field(default_factory=list)


class SampleDistribution(Model):
    records: int
    unidentified_records: int
    table_coordinate_rows: list[int] = Field(default_factory=list)
    source_rows_by_language: dict[str, list[int]] | None = None
    macroarea_by_row: dict[int, str] = Field(default_factory=dict)
    language_sources: dict[str, str] = Field(default_factory=dict)
    catalog_coordinate_rows: list[int] = Field(default_factory=list)
    points: list[DistributionPoint]
    topology: ExplorationClassificationTopology


def project_members(data_root, members):
    from research_data.access import open_database

    fields = ["glottocode", "name", "level", "ancestors", "latitude", "longitude"]
    with open_database("glottolog", root=data_root) as reader:
        nodes = {item["glottocode"]: item for item in reader.nodes(columns=fields)}
        release = reader.metadata["source"]["snapshot_commit"]
        pseudo_roots = reader.pseudo_roots()
    languages, points = {}, {}
    records = unidentified = 0
    for index, language, code, name, site, site_name, lat, lon in members:
        records += 1
        if not language:
            unidentified += 1
            continue
        node = nodes.get(code, {})
        label = name or node.get("name") or language
        languages[language] = dict(object_key=language, glottocode=code, name=label)
        if not site and (lat is None or lon is None):
            lat, lon = node.get("latitude"), node.get("longitude")
        if lat is not None and lon is not None:
            key = json.dumps([language, site, float(lat), float(lon)])
            if key not in points:
                points[key] = DistributionPoint(
                    key=key,
                    language_id=language,
                    name=site_name or label,
                    latitude=lat,
                    longitude=lon,
                    society=bool(site),
                )
            points[key].row_indices.append(index)
    return SampleDistribution(
        records=records,
        unidentified_records=unidentified,
        points=list(points.values()),
        topology=ExplorationClassificationTopology(
            read_assets_id=release,
            glottolog_source=dict(snapshot=release, version=None),
            glottolog_table_content_id=None,
            **classification_closure(nodes, languages, pseudo_roots=pseudo_roots),
        ),
    )


def table_distribution(
    service,
    owner,
    research_id,
    run_id,
    name,
    row_indices=None,
    *,
    glottocode_column="glottocode",
    glottolog_only=False,
    language_key_column=None,
):
    from research_data.access import open_database

    from grammosaic.research.code import calculation_input, open_table_records

    data, _ = calculation_input(service, owner, research_id, run_id, name)
    with open_table_records(name, data=data) as (columns, records):
        # dict(zip(...)) silently keeps the last value under a repeated header.
        # Only fields used for this projection must resolve to a unique column.
        fields = [language_key_column or glottocode_column]
        if not language_key_column and "macroarea" in columns:
            fields.append("macroarea")
        if not glottolog_only and "latitude" in columns and "longitude" in columns:
            fields.extend(("latitude", "longitude"))
        for field in fields:
            if columns.count(field) != 1:
                raise InvalidInputError(f"原表中需要一列且仅一列 {field!r}，请核对列名。")

        wanted = None if row_indices is None else set(row_indices)

        source_rows = {}
        table_coordinates = []
        catalog_coordinates = []
        areas, catalogs, releases = {}, {}, {}

        def catalog_record(key):
            database, _, identifier = key.partition(":")
            if database not in {"wals", "grambank"} or not identifier:
                return None
            if database not in catalogs:
                fields = ["language_id", "name", "macroarea", "glottocode", "latitude", "longitude"]
                with open_database(database, root=service.config.research_data_root) as reader:
                    catalogs[database] = {
                        row["language_id"]: row for row in reader.languages(columns=fields)
                    }
                    releases[database] = reader.metadata["source"]["snapshot_commit"]
            return catalogs[database].get(identifier)

        def members():
            for index, values in records:
                if wanted is not None:
                    if index not in wanted:
                        continue
                    wanted.remove(index)
                row = dict(zip(columns, values, strict=False))
                code = row.get(glottocode_column, "").strip()
                label = row.get("language") or row.get("name")
                language = code
                entry = None
                area = row.get("macroarea", "").strip()
                if language_key_column:
                    key = row.get(language_key_column, "").strip()
                    entry = catalog_record(key)
                    # Keep distinct source languages even when they share one Glottocode.
                    language = key if entry else ""
                    code = (entry or {}).get("glottocode") or None
                    label = label or (entry or {}).get("name")
                    area = (entry or {}).get("macroarea")
                if area:
                    areas[index] = area
                if language:
                    source_rows.setdefault(language, []).append(index)
                if glottolog_only:
                    yield index, language, code, label, None, None, None, None
                    continue
                # Only a complete, valid pair locates a row at its own coordinates.
                try:
                    lat, lon = float(row["latitude"]), float(row["longitude"])
                    valid = isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180
                except (KeyError, TypeError, ValueError):
                    valid = False
                if valid and language:
                    table_coordinates.append(index)
                if (
                    not valid
                    and entry
                    and entry["latitude"] is not None
                    and entry["longitude"] is not None
                ):
                    lat, lon = float(entry["latitude"]), float(entry["longitude"])
                    valid = isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180
                    if valid:
                        catalog_coordinates.append(index)
                yield (
                    index,
                    language,
                    code,
                    label,
                    None,
                    None,
                    lat if valid else None,
                    lon if valid else None,
                )

            if wanted:
                raise InvalidInputError("Selected rows do not belong to this saved table")

        sample = project_members(service.config.research_data_root, members())
        sample.source_rows_by_language = source_rows
        sample.table_coordinate_rows = table_coordinates
        sample.macroarea_by_row = areas
        sample.language_sources = releases
        sample.catalog_coordinate_rows = catalog_coordinates
        return sample
