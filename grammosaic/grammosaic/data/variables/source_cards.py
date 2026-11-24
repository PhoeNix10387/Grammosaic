"""Build variable information from source-local tables, metadata and retained documents."""

from __future__ import annotations

import json
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

from grammosaic.data.variables.cards import CardEnrichment
from grammosaic.data.variables.structured import _column


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, text):
        self.parts.append(text)


def html_text(path: Path) -> str:
    parser = Text()
    parser.feed(path.read_text())
    return " ".join(" ".join(parser.parts).split())


class SourceVariableBuilder:
    """Source metadata frames are inputs; the prepared cards table is never read.

    One builder serves a batch. Definition/code tables and documentation metadata are reused;
    observation tables are not loaded to construct a CLDF variable description.
    """

    def __init__(self, source: str, upstream: Path, db):
        if source not in {"wals", "grambank", "dplace", "autotyp"}:
            raise ValueError(f"Unsupported variable source: {source}")
        if not upstream.is_dir():
            raise FileNotFoundError(upstream)
        self.source = source
        self.upstream = upstream
        self.db = db
        self.tables = {
            name: json.loads(schema) for name, schema in db.execute("SELECT * FROM tables")
        }
        self.enrichment = CardEnrichment(source, upstream)
        self.parameters = {}
        self.codes = defaultdict(list)
        self.chapters = {}
        self.areas = {}
        self.contributions = {}
        if source == "autotyp":
            for table, schema in self.tables.items():
                if table in {"metadata", "variable_overview", "Register"} or table.startswith(
                    "Definitions/"
                ):
                    continue
                for field, metadata in (schema.get("metadata") or {}).get("fields", {}).items():
                    if field not in {"LID", "Glottocode", "Language"}:
                        self.parameters[f"autotyp:{table}:{field}"] = (
                            table,
                            {"ID": field, **(metadata or {})},
                        )
        else:
            self.parameter_table = self._role("ParameterTable")
            parameter_key = _column(self.tables[self.parameter_table], "id")["name"]
            for row in self.rows(self.parameter_table):
                identifier = f"{source}:{row[parameter_key]}"
                if identifier in self.parameters:
                    raise ValueError(f"Repeated source variable identifier: {identifier}")
                self.parameters[identifier] = (self.parameter_table, row)
            code_table = self._role("CodeTable")
            code_reference = _column(self.tables[code_table], "parameterReference")["name"]
            for row in self.rows(code_table):
                self.codes[row[code_reference]].append(row)
            if source == "wals":
                self.chapters = {row["ID"]: row for row in self.rows("chapters.csv")}
                self.areas = {row["ID"]: row for row in self.rows("areas.csv")}
            elif source == "dplace":
                self.contributions = {
                    row["ID"]: row for row in self.rows(self._role("ContributionTable"))
                }

    def _role(self, role: str) -> str:
        tables = [
            table
            for table, schema in self.tables.items()
            if str(schema.get("dc:conformsTo", "")).endswith("#" + role)
        ]
        if len(tables) != 1:
            raise ValueError(f"Expected one source {role}")
        return tables[0]

    def rows(self, table: str):
        if table not in self.tables:
            raise KeyError(table)
        for (payload,) in self.db.execute(
            "SELECT payload FROM records WHERE table_name=? ORDER BY ordinal", (table,)
        ):
            yield json.loads(payload)

    def identifiers(self) -> list[str]:
        return list(self.parameters)

    def card_input(self, identifier: str) -> dict:
        """Collect and enrich original source material, shared with source preparation."""
        table, parameter = self.parameters[identifier]
        if self.source == "autotyp":
            metadata = self.tables[table]["metadata"]
            original = {
                "id": identifier,
                "database": self.source,
                "source_table": table,
                "parameter": parameter,
                "context": {key: value for key, value in metadata.items() if key != "fields"},
                "unit_of_record": "source table record; inspect nested/repeated observations",
            }
        else:
            context = {}
            if self.source == "wals":
                chapter = self.chapters.get(parameter.get("Chapter_ID"), {})
                path = self.upstream / "cldf/docs" / f"chapter_{chapter.get('Number')}.html"
                context = {
                    "chapter": chapter,
                    "area": self.areas.get(chapter.get("Area_ID")),
                    "chapter_text": html_text(path) if path.exists() else None,
                    "chapter_path": str(path.relative_to(self.upstream)) if path.exists() else None,
                }
            elif self.source == "dplace":
                context = {"contribution": self.contributions.get(parameter.get("Contribution_ID"))}
            original = {
                "id": identifier,
                "database": self.source,
                "source_table": table,
                "parameter": parameter,
                "codes": self.codes[parameter["ID"]],
                "unit_of_record": "society observation"
                if self.source == "dplace"
                else "language observation",
                "context": context,
            }
        return self.enrichment.enrich(original)
