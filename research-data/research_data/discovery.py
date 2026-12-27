"""Read-only source projections for measurement discovery.

Supplementary stores contain locators, section offsets and explicit relations only.
Source definitions, codes and document bodies always come from the prepared store.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from .access import open_database
from .source_catalog import MEASUREMENT_SOURCES

VERSION = 2


def signature(path):
    st = Path(path).stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def fingerprint(path):
    return _fingerprint(str(Path(path).resolve()), signature(path))


@lru_cache(maxsize=16)
def _fingerprint(path, stat_signature):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def logical_id(source, kind, *parts):
    return ":".join([source, kind, *(quote(str(p), safe="") for p in parts)])


class DiscoveryReader:
    """Open an explicitly prepared discovery supplement without writing either store."""

    def __init__(self, database, *, root=None, path=None, discovery_path=None):
        if database not in MEASUREMENT_SOURCES:
            raise ValueError(f"No measurement discovery adapter for {database!r}")
        self.database = database
        self.source = open_database(database, root=root, path=path)
        self.data = self.source
        self.path = self.source.path
        try:
            supplement = Path(
                discovery_path or self.source.path.with_name("discovery.sqlite")
            ).resolve()
            self.connection = sqlite3.connect(
                supplement.as_uri() + "?mode=ro", uri=True
            )
            self.connection.row_factory = sqlite3.Row
            self._signatures = (signature(self.source.path), signature(supplement))
            self.discovery_path = supplement
            self.metadata = {
                r["key"]: json.loads(r["value"])
                for r in self.connection.execute("SELECT * FROM metadata")
            }
            if (
                self.metadata.get("version") != VERSION
                or self.metadata.get("database") != database
                or self.metadata.get("source_sha256") != fingerprint(self.source.path)
            ):
                raise ValueError(
                    "Discovery supplement is stale; explicitly run discovery prepare to rebuild it"
                )
        except Exception:
            if hasattr(self, "connection"):
                self.connection.close()
            self.source.close()
            raise

    def close(self):
        self.connection.close()
        self.source.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _check(self):
        if self._signatures != (
            signature(self.source.path),
            signature(self.discovery_path),
        ):
            raise ValueError(
                "Discovery source or supplement changed while reader was open; reopen it"
            )

    def _variable(self, variable_id):
        self._check()
        row = next(
            self.source.table("variables", filters={"variable_id": variable_id}), None
        )
        if row is None:
            raise KeyError(f"Unknown {self.database} variable: {variable_id}")
        return row

    def _measurement(self, row):
        return {
            **row,
            "source": self.database,
            "source_locator": {
                "table": "variables",
                "key": "variable_id",
                "value": row["variable_id"],
            },
            "measurement_id": logical_id(self.database, "variable", row["variable_id"]),
            "object_kind": "society" if self.database == "dplace" else "language",
        }

    def measurements(self, query=None, dataset_id=None):
        self._check()
        if dataset_id is not None:
            if self.database != "dplace":
                raise ValueError("Discovery dataset_id is supported only for D-PLACE")
            self.source._selection([dataset_id], "datasets", "contribution_id")
        rows = self.source.table("variables")
        return [
            self._measurement(row)
            for row in rows
            if (dataset_id is None or row.get("dataset_id") == dataset_id)
            and (
                not query
                or query.casefold()
                in " ".join(str(v or "") for v in row.values()).casefold()
            )
        ]

    def measurement(self, variable_id):
        row = self._measurement(self._variable(variable_id))
        row["codes"] = list(
            self.source.table("codes", filters={"variable_id": variable_id})
        )
        if row.get("dataset_id") and "datasets" in self.source._tables:
            row["dataset"] = next(
                self.source.table(
                    "datasets", filters={"contribution_id": row["dataset_id"]}
                ),
                None,
            )
        return row

    def _rows(self, table, variable_id=None, document_id=None):
        self._check()
        if variable_id is not None:
            self._variable(variable_id)
        clauses, values = [], []
        if variable_id is not None:
            if table == "links":
                clauses.append("variable_id=?")
            elif table == "sections":
                clauses.append(
                    "section_id IN (SELECT section_id FROM links WHERE variable_id=?)"
                )
            else:
                clauses.append(
                    "document_id IN (SELECT document_id FROM links WHERE variable_id=?)"
                )
            values.append(variable_id)
        if document_id is not None:
            self._document_metadata(document_id)
            clauses.append("document_id=?")
            values.append(document_id)
        sql = (
            f"SELECT * FROM {table}"
            + (" WHERE " + " AND ".join(clauses) if clauses else "")
            + " ORDER BY rowid"
        )
        result = [dict(row) for row in self.connection.execute(sql, values)]
        for row in result:
            for key in (
                "heading_path",
                "source_locator",
                "source_version",
                "role_basis",
                "scope_basis",
            ):
                if key in row:
                    row[key] = json.loads(row[key])
        return result

    def documents(self, variable_id=None):
        return self._rows("documents", variable_id)

    def _document_metadata(self, document_id):
        self._check()
        row = self.connection.execute(
            "SELECT * FROM documents WHERE document_id=?", (document_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown document: {document_id}")
        result = dict(row)
        result["source_locator"] = json.loads(result["source_locator"])
        result["source_version"] = json.loads(result["source_version"])
        return result

    def document(self, document_id):
        row = self._document_metadata(document_id)
        loc = row["source_locator"]
        source = next(
            self.source.table(loc["table"], filters={loc["key"]: loc["value"]})
        )
        return {**row, "text": source[loc["field"]]}

    def sections(self, variable_id=None, document_id=None):
        return self._rows("sections", variable_id, document_id)

    def section(self, section_id):
        self._check()
        found = self.connection.execute(
            "SELECT * FROM sections WHERE section_id=?", (section_id,)
        ).fetchone()
        row = dict(found) if found else None
        if row is None:
            raise KeyError(f"Unknown section: {section_id}")
        row["heading_path"] = json.loads(row["heading_path"])
        row["role_basis"] = json.loads(row["role_basis"])
        text = self.document(row["document_id"])["text"]
        return {**row, "text": text[row["start_offset"] : row["end_offset"]]}

    def links(self, variable_id=None):
        return self._rows("links", variable_id)

    def records(
        self, kind, variable_id=None, document_id=None, query=None, dataset_id=None
    ):
        """Iterate complete export records; only documents and sections include bodies."""
        if kind not in ("measurements", "codes", "documents", "sections", "links"):
            raise ValueError(f"Unknown discovery record kind: {kind}")
        if variable_id is not None:
            self._variable(variable_id)
        selected = self.measurements(query=query, dataset_id=dataset_id)
        ids = {r["variable_id"] for r in selected}
        if variable_id is not None:
            ids &= {variable_id}
        filtered = (
            variable_id is not None or query is not None or dataset_id is not None
        )
        if document_id is not None:
            self._document_metadata(document_id)
            ids &= {
                r["variable_id"]
                for r in self.links()
                if r["document_id"] == document_id
            }
        if kind == "measurements":
            yield from (r for r in selected if r["variable_id"] in ids)
        elif kind == "codes":
            for row in self.source.table("codes"):
                if row["variable_id"] in ids:
                    yield {
                        **row,
                        "source": self.database,
                        "source_locator": {
                            "table": "codes",
                            "key": "code_id",
                            "value": row.get("code_id"),
                        },
                        "measurement_id": logical_id(
                            self.database, "variable", row["variable_id"]
                        ),
                    }
        else:
            selected_links = [r for r in self.links() if r["variable_id"] in ids]
            allowed = {r["document_id"] for r in selected_links}
            allowed_sections = {r["section_id"] for r in selected_links}
            rows = (
                self.links()
                if kind == "links"
                else self._rows(kind, document_id=document_id)
            )
            bodies = {}
            for row in rows:
                if filtered and (
                    row["document_id"] not in allowed
                    or (
                        kind == "sections" and row["section_id"] not in allowed_sections
                    )
                ):
                    continue
                if kind == "links" and (
                    row["variable_id"] not in ids
                    or (document_id is not None and row["document_id"] != document_id)
                ):
                    continue
                if kind == "sections":
                    doc_id = row["document_id"]
                    if doc_id not in bodies:
                        bodies[doc_id] = self.document(doc_id)["text"]
                    yield {
                        **row,
                        "text": bodies[doc_id][row["start_offset"] : row["end_offset"]],
                    }
                else:
                    yield (
                        self.document(row["document_id"])
                        if kind == "documents"
                        else row
                    )
