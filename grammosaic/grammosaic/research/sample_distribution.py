"""Project members of one saved artifact onto language geography and classification."""

import csv
import json
from math import isfinite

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


class SampleDistribution(Model):
    records: int
    unidentified_records: int
    source_rows_by_language: dict[str, list[int]] | None = None
    points: list[DistributionPoint]
    topology: ExplorationClassificationTopology


def project_members(data_root, members):
    from research_data.access import open_database

    fields = ["glottocode", "name", "level", "ancestors", "latitude", "longitude"]
    with open_database("glottolog", root=data_root) as reader:
        nodes = {item["glottocode"]: item for item in reader.nodes(columns=fields)}
        release = reader.metadata["source"]["snapshot_commit"]
    languages, points = {}, {}
    records = unidentified = 0
    for language, code, name, site, site_name, lat, lon in members:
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
            points[key] = DistributionPoint(
                key=key,
                language_id=language,
                name=site_name or label,
                latitude=lat,
                longitude=lon,
                society=bool(site),
            )
    return SampleDistribution(
        records=records,
        unidentified_records=unidentified,
        points=list(points.values()),
        topology=ExplorationClassificationTopology(
            read_assets_id=release,
            glottolog_source=dict(snapshot=release, version=None),
            glottolog_table_content_id=None,
            **classification_closure(nodes, languages),
        ),
    )


def table_distribution(service, owner, research_id, run_id, name, row_indices=None, *, glottocode_column="glottocode"):
    from grammosaic.research.code import read_artifact

    path, _ = read_artifact(service, owner, research_id, run_id, name)
    if path.suffix.lower() != ".csv":
        raise InvalidInputError("Choose a saved CSV with a language Glottocode column")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if glottocode_column not in (rows.fieldnames or []):
            raise InvalidInputError(f"Glottocode column {glottocode_column!r} is missing. Available columns: {rows.fieldnames}")

        wanted = None if row_indices is None else set(row_indices)

        source_rows = {}

        def members():
            for index, row in enumerate(rows):
                if wanted is not None:
                    if index not in wanted:
                        continue
                    wanted.remove(index)
                code = (row[glottocode_column] or "").strip()
                if code:
                    source_rows.setdefault(code, []).append(index)
                # Only a complete, valid pair locates a row at its own coordinates.
                try:
                    lat, lon = float(row["latitude"]), float(row["longitude"])
                    valid = isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180
                except (KeyError, TypeError, ValueError):
                    valid = False
                yield (
                    code,
                    code,
                    row.get("language") or row.get("name"),
                    None,
                    None,
                    lat if valid else None,
                    lon if valid else None,
                )

            if wanted:
                raise InvalidInputError("Selected rows do not belong to this saved table")

        sample = project_members(service.config.research_data_root, members())
        sample.source_rows_by_language = source_rows
        return sample


def input_distribution(directory, expected_input_id, root):
    from grammosaic.modeling.methods.additive_service import read_input

    read_input(directory, expected_input_id=expected_input_id)
    rows = json.loads((directory / "contributions.json").read_text())

    def members():
        for row in rows:
            society = row["society_object_key"]
            point = (row["society_point"] if society else row["language_native_point"]) or {}
            yield (
                row["language_object_key"],
                row["language_glottocode"],
                row["language_name"],
                society,
                row["society_name"],
                point.get("latitude", row["latitude"]),
                point.get("longitude", row["longitude"]),
            )

    return project_members(root, members())
