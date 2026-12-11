"""Thin, read-only application projections of the research-data 0.2 readers."""

from functools import cached_property
from pathlib import Path

from research_data.source_catalog import MEASUREMENT_SOURCES as VARIABLE_DATABASES
from research_data.source_catalog import PUBLIC_SOURCES as DATABASES

from grammosaic.data.sources.frozen import FrozenAssetChangedError, identity, signature
from grammosaic.errors import NotFoundError


def source_version(reader):
    source = reader.metadata["source"]
    return source.get("snapshot_commit") or source.get("provenance", {}).get("version")


def split_identity(identity):
    database, separator, variable_id = identity.partition(":")
    if not separator or database not in VARIABLE_DATABASES or not variable_id:
        raise NotFoundError
    return database, variable_id


def parameter_bibliography(database, variable):
    """Resolve a public measurement's own page from its database-native identifier."""
    providers = {
        "grambank": ("Grambank", "https://grambank.clld.org/parameters"),
        "dplace": ("D-PLACE", "https://d-place.org/parameters"),
        "wals": ("WALS", "https://wals.info/feature"),
    }
    identifier = variable.get("variable_id")
    if not identifier or database not in providers:
        return None
    from urllib.parse import quote

    label, site = providers[database]
    title = f"{label} {identifier}"
    if variable.get("name"):
        title += f" · {variable['name']}"
    return {"title": title, "url": f"{site}/{quote(identifier, safe='')}"}


class FoundationData:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()

    @cached_property
    def _release(self):
        from research_data.linking import (
            open_geographic_areas,
            open_language_references,
            open_language_society,
        )

        files, versions = {}, {}
        for database in DATABASES:
            with self.open(database) as reader:
                files[reader.path] = signature(reader.path)
                versions[database] = {
                    "source": source_version(reader),
                    "format": reader.metadata.get("format"),
                    "prepared_file": list(files[reader.path][2:4]),
                }
        for name, opener in (
            ("areas", open_geographic_areas),
            ("references", open_language_references),
            ("matching", open_language_society),
        ):
            with opener(root=self.root) as reader:
                files[reader.path] = signature(reader.path)
                versions[name] = {
                    "format": reader.metadata.get("format"),
                    "prepared_file": list(files[reader.path][2:4]),
                }
        # Local prepared-release identity; source/object identity is carried separately.
        return identity(versions), files

    @property
    def id(self):
        return self._release[0]

    def check(self):
        try:
            changed = any(signature(path) != stamp for path, stamp in self._release[1].items())
        except OSError as error:
            raise FrozenAssetChangedError("Prepared foundation file is unavailable") from error
        if changed:
            raise FrozenAssetChangedError("Prepared foundation changed; reopen the source reader")

    @cached_property
    def connections(self):
        from grammosaic.data.sources.connections import FoundationConnections

        return FoundationConnections(self.root)

    def open(self, database):
        # Import readers only when the data foundation is used.
        from research_data.access import open_database

        return open_database(database, root=self.root)

    def definition(self, identity):
        from grammosaic.data.measurements.foundation import FoundationMeasurementSource

        database, variable_id = split_identity(identity)
        with self.open(database) as reader:
            try:
                return FoundationMeasurementSource(reader).definition(
                    variable_id, measurement_id=identity
                )
            except KeyError as error:
                raise NotFoundError from error

    def open_discovery(self, database):
        from research_data.discovery import DiscoveryReader

        return DiscoveryReader(database, root=self.root)

    def source_details(self, identity, *, document_id=None, section_id=None, include_codes=False):
        if document_id is not None and section_id is not None:
            raise ValueError("Select either a document or a section")
        database, variable_id = split_identity(identity)
        with self.open_discovery(database) as discovery:
            reader = discovery.source
            try:
                variable = next(
                    reader.table("variables", filters={"variable_id": variable_id}), None
                )
                if variable is None:
                    raise NotFoundError
                links = discovery.links(variable_id=variable_id)
                source = {"database": database, "version": source_version(reader)}
                selected = {
                    "source": source,
                    "variable": {"variable_id": variable_id, "name": variable.get("name")},
                }
                if (
                    database == "wals"
                    and (document_id or section_id)
                    and variable.get("chapter_id")
                ):
                    chapter = next(
                        reader.table("chapters", filters={"chapter_id": variable["chapter_id"]}), {}
                    )
                    if chapter.get("citation"):
                        selected["bibliography"] = {
                            "citation": chapter["citation"],
                            "url": f"https://wals.info/chapter/{chapter['chapter_id']}",
                        }
                if (document_id or section_id) and database in {"grambank", "dplace"}:
                    selected["bibliography"] = parameter_bibliography(database, variable)
                    if database == "dplace" and variable.get("dataset_id"):
                        dataset = next(reader.table(
                            "datasets", filters={"contribution_id": variable["dataset_id"]}
                        ), {})
                        if dataset.get("citation"):
                            selected["bibliography"]["citation"] = dataset["citation"]
                if document_id is not None:
                    if document_id not in {link["document_id"] for link in links}:
                        raise NotFoundError
                    return {
                        **selected,
                        "document": discovery.document(document_id),
                        "sections": discovery.sections(
                            variable_id=variable_id, document_id=document_id
                        ),
                        "links": [link for link in links if link["document_id"] == document_id],
                    }
                if section_id is not None:
                    if section_id not in {link["section_id"] for link in links}:
                        raise NotFoundError
                    return {
                        **selected,
                        "section": discovery.section(section_id),
                        "links": [link for link in links if link["section_id"] == section_id],
                    }
                details = reader.describe(variable_id)
                result = {
                    "source": source,
                    "variable": {
                        key: value
                        for key, value in variable.items()
                        if key not in {"description", "comment", "source_comment", "changes"}
                    },
                    "dataset": details.get("dataset"),
                    "society_collections": details.get("society_collections", []),
                    "documents": discovery.documents(variable_id=variable_id),
                    "sections": discovery.sections(variable_id=variable_id),
                    "links": links,
                }
                if include_codes:
                    result["codes"] = details.get("codes", [])
                return result
            except KeyError as error:
                raise NotFoundError from error
