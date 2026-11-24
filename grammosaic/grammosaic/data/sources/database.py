"""Read one prepared public database. Search cards never imply analytical eligibility."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from grammosaic.data.variables.structured import VariableCard


class SourceDatabase:
    def __init__(self, directory: Path):
        self.path = directory / "records.sqlite"

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            yield db
        finally:
            db.close()

    def description(self) -> dict:
        with self.connect() as db:
            return json.loads(
                db.execute("SELECT value FROM metadata WHERE key='preparation'").fetchone()[0]
            )

    def tables(self) -> dict:
        with self.connect() as db:
            return {name: json.loads(schema) for name, schema in db.execute("SELECT * FROM tables")}

    def records(self, table: str, *, source_id: str | None = None):
        """Yield all source records; repeated IDs remain separate records."""
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM tables WHERE name=?", (table,)).fetchone():
                raise KeyError(table)
            if source_id is None:
                rows = db.execute(
                    "SELECT payload FROM records WHERE table_name=? ORDER BY ordinal", (table,)
                )
            else:
                rows = db.execute(
                    "SELECT payload FROM records INDEXED BY records_source WHERE table_name=? "
                    "AND source_id=? ORDER BY ordinal",
                    (table, source_id),
                )
            for row in rows:
                yield json.loads(row[0])

    def read_rows(self, table: str, *, ordinal: int | None = None, source_id: str | None = None):
        """Yield original row locators and payloads in prepared table order.

        Ordinals are one-based and meaningful only within this prepared source
        version and table. ``description()`` exposes its preparation metadata;
        callers must bind that identity before reusing saved locators. ID and
        ordinal selectors intersect; an absent match yields no rows. Use the
        ordinal to locate records whose original ID is missing or repeated.
        """
        if not isinstance(table, str) or not table:
            raise ValueError("Source table must be a nonempty string")
        if ordinal is not None and (type(ordinal) is not int or ordinal < 1):
            raise ValueError("Source row ordinal must be a positive integer")
        if source_id is not None and not isinstance(source_id, str):
            raise ValueError("Source row ID must be a string")
        with self.connect() as db:
            if not db.execute("SELECT 1 FROM tables WHERE name=?", (table,)).fetchone():
                raise KeyError(table)
            clauses = ["table_name=?"]
            parameters = [table]
            if ordinal is not None:
                clauses.append("ordinal=?")
                parameters.append(ordinal)
            if source_id is not None:
                clauses.append("source_id=?")
                parameters.append(source_id)
            rows = db.execute(
                "SELECT ordinal,source_id,payload FROM records WHERE "
                + " AND ".join(clauses)
                + " ORDER BY ordinal",
                parameters,
            )
            for row_ordinal, row_id, encoded in rows:
                payload = json.loads(encoded)
                if type(row_ordinal) is not int or row_ordinal < 1:
                    raise ValueError("Invalid prepared source row ordinal")
                if row_id is not None and not isinstance(row_id, str):
                    raise ValueError("Invalid prepared source row ID")
                if not isinstance(payload, dict):
                    raise ValueError("Prepared source row payload must be an object")
                yield {"ordinal": row_ordinal, "source_id": row_id, "payload": payload}

    def card(self, identifier: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM cards WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            return json.loads(row[0])

    def variable(
        self, identifier: str, *, snapshot: Path | None = None, read_assets=None
    ) -> VariableCard:
        """Build variable information from source tables and documents, not saved cards."""
        return self.variables([identifier], snapshot=snapshot, read_assets=read_assets)[0]

    def variables(
        self, identifiers: list[str], *, snapshot: Path | None = None, read_assets=None
    ) -> list[VariableCard]:
        """Reuse one read connection and source builder for the selected variables."""
        from grammosaic.data.variables.source_cards import SourceVariableBuilder
        from grammosaic.data.variables.structured import describe_variable

        if not identifiers:
            return []
        if read_assets is not None:
            source = self.description()["database"]
            root = Path(read_assets.manifest["data_root"])
            expected = root / "databases/prepared" / source / "records.sqlite"
            if self.path.resolve() != expected.resolve():
                raise ValueError("Variable read assets belong to a different source database")
            if snapshot is not None:
                report = read_assets.metadata("reports")[source]
                retained = root / "public" / source / Path(report["source"]).name
                if snapshot.resolve() != retained.resolve():
                    raise ValueError("Variable read assets belong to a different snapshot")
            if any(
                not identifier.startswith(source + ":") for identifier in identifiers
            ):
                raise ValueError("Variable identity disagrees with its source database")
            return read_assets.variables(identifiers)
        with self.connect() as db:
            row = db.execute("SELECT value FROM metadata WHERE key='preparation'").fetchone()
            preparation = json.loads(row[0])
            source = preparation["database"]
            if any(not identifier.startswith(source + ":") for identifier in identifiers):
                raise ValueError("Variable identity disagrees with its source database")
            if snapshot is None:
                location = preparation.get("source_location")
                if location:
                    if location["relative_to"] != "prepared_directory":
                        raise ValueError("Unsupported source snapshot location base")
                    snapshot = (self.path.parent / location["path"]).resolve()
                else:
                    snapshot = Path(preparation["source"])
                if not snapshot.is_absolute():
                    source_root = self.path.resolve().parent.parent
                    retained = source_root / "raw" / snapshot.name
                    if retained.is_dir():
                        snapshot = retained
                    else:
                        data_root = self.path.parent.parents[2]
                        snapshot = data_root / "public" / source / snapshot.name
            builder = SourceVariableBuilder(source, snapshot / "upstream", db)
            return [
                describe_variable(builder.card_input(identifier), builder.tables, preparation)
                for identifier in identifiers
            ]

    def cards(self):
        with self.connect() as db:
            for (payload,) in db.execute("SELECT payload FROM cards ORDER BY id"):
                yield json.loads(payload)
