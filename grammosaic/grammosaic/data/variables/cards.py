"""Source-bound enrichment of measurement cards; never invent missing definitions."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

import yaml

CARD_VERSION = 2

# Source descriptions identify these as record identities/labels, not measurement scales.
AUTOTYP_IDENTITY_FIELDS = {
    "MarkerID",
    "PredicateClassID",
    "SelectorID",
    "MorphemeClassID",
    "NPStructureID",
    "PredicateClassLabel",
    "ConstructionLabel",
    "OriginalName",
}


class CardEnrichment:
    def __init__(self, source: str, upstream: Path):
        self.source = source
        self.upstream = upstream
        self.groupings = {}
        self.files = {}
        self.overview = defaultdict(list)
        self.specs = {}
        self.availability = {}
        if source == "grambank":
            for path in sorted((upstream / "docs/feature_groupings").glob("*.csv")):
                with path.open(newline="", encoding="utf-8") as stream:
                    rows = list(csv.DictReader(stream))
                by_id = defaultdict(list)
                for row in rows:
                    by_id[row["Feature_ID"]].append(row)
                self.groupings[path.relative_to(upstream).as_posix()] = by_id
        elif source == "autotyp":
            with (upstream / "variables_overview.csv").open(newline="", encoding="utf-8") as stream:
                for row in csv.DictReader(stream):
                    self.overview[row["dataset"]].append(row)

    def file(self, path: str) -> dict:
        if path in self.files:
            return self.files[path]
        target = self.upstream / path
        self.files[path] = {
            "path": path,
            "exists": target.is_file(),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None,
        }
        return self.files[path]

    def enrich(self, original: dict) -> dict:
        card = copy.deepcopy(original)
        card["card_version"] = CARD_VERSION
        card["source_snapshot"] = self.upstream.parent.name
        parameter = card["parameter"]
        description = parameter.get("Description", parameter.get("description"))
        warnings = []
        card["field_role"] = "candidate_measurement"
        evidence = []
        if self.source in {"wals", "grambank", "dplace"}:
            evidence.append(self.file("cldf/" + card["source_table"]))
            evidence.append(self.file("cldf/codes.csv"))
            for path in sorted((self.upstream / "cldf").glob("*metadata.json")):
                evidence.append(self.file(path.relative_to(self.upstream).as_posix()))
        if self.source == "wals":
            path = card["context"].get("chapter_path")
            if path:
                evidence.append(self.file(path))
            if not card["context"].get("chapter_text"):
                warnings.append("chapter_text_missing")
            # WALS deliberately supplies definitions in chapters, not Parameter.Description.
            definition_status = "chapter" if card["context"].get("chapter_text") else "missing"
        else:
            definition_status = "present" if description and description.strip() else "missing"
            if description and "<pending>" in description.lower():
                definition_status = "pending"
        if definition_status in {"missing", "pending"}:
            warnings.append("source_definition_" + definition_status)
        if self.source == "grambank":
            groups = []
            for path, rows in self.groupings.items():
                if parameter["ID"] in rows:
                    groups.append({"path": path, "rows": rows[parameter["ID"]]})
                    evidence.append(self.file(path))
            card["context"]["feature_groupings"] = groups
            wiki_path = f"raw/grambank.wiki/{parameter['ID']}.md"
            wiki = self.file(wiki_path)
            evidence.append(wiki)
            if wiki["exists"]:
                text = (self.upstream / wiki_path).read_text()
                differs = text.strip() != (description or "").replace("\r\n", "\n").strip()
                card["context"]["wiki"] = {
                    "path": wiki_path,
                    "text": text,
                    "differs_from_cldf": differs,
                }
                if differs:
                    warnings.append("wiki_differs_from_cldf")
            else:
                warnings.append("wiki_missing")
        if self.source == "dplace":
            evidence.append(self.file("cldf/contributions.csv"))
        if self.source == "autotyp":
            table = card["source_table"]
            evidence.extend(
                [self.file(f"metadata/{table}.yaml"), self.file("variables_overview.csv")]
            )
            name = parameter["ID"]
            rows = [
                r
                for r in self.overview[table.rsplit("/", 1)[-1]]
                if r["variable"] == name or r["variable"].startswith(name + "$")
            ]
            # Exact table basename + field path, never fuzzy name matching. Module is retained
            # as source metadata; summaries have an empty module in the published overview.
            card["overview"] = rows
            if not rows:
                warnings.append("overview_entry_missing")
            if (
                parameter.get("data") == "comment"
                or "not a variable" in (description or "").lower()
            ):
                card["field_role"] = "supporting_field"
                warnings.append("not_a_measurement")
            elif name in AUTOTYP_IDENTITY_FIELDS:
                card["field_role"] = "record_identity"
                warnings.append("identifier_requires_resolution")
            elif parameter.get("data") == "table":
                card["field_role"] = "nested_record"
                warnings.append("requires_nested_unit_choice")
            card["field_paths"] = list(field_paths(parameter))
            record_path = self.upstream / f"data/json/{table}.json"
            if table not in self.availability and record_path.is_file():
                records = json.loads(record_path.read_text())
                present, nonnull = defaultdict(int), defaultdict(int)
                for record in records:
                    for field, value in record.items():
                        present[field] += 1
                        nonnull[field] += value is not None
                self.availability[table] = (len(records), present, nonnull)
            if table in self.availability:
                total, present, nonnull = self.availability[table]
                card["source_field_coverage"] = {
                    "unit": "source table row; not independent languages or usable model cases",
                    "source_rows": total,
                    "field_present": present[name],
                    "nonnull": nonnull[name],
                }
                if not nonnull[name]:
                    warnings.append("no_nonnull_source_values")
            if table not in self.specs:
                self.specs[table] = yaml.safe_load(
                    (self.upstream / f"metadata/{table}.yaml").read_text()
                )
            variants = []
            for row in rows:
                base = row.get("variant_of")
                if not base:
                    continue
                parent = row["variable"].rsplit("$", 1)[0] if "$" in row["variable"] else ""
                base_path = f"{parent}${base}" if parent and "$" not in base else base
                field = self.specs[table]
                for part in base_path.split("$"):
                    field = (field or {}).get("fields", {}).get(part)
                variants.append(
                    {"field_path": row["variable"], "base_path": base_path, "metadata": field}
                )
                if field is None:
                    warnings.append("variant_base_unresolved")
            card["variant_bases"] = variants
            scripts = sorted(
                set(
                    re.findall(
                        r"aggregation-scripts/[\w/.-]+\.R", str(parameter) + str(card["context"])
                    )
                )
            )
            evidence.extend(self.file(p) for p in scripts)
            if any(not item["exists"] for item in evidence):
                warnings.append("referenced_file_missing")
        card["documentation"] = {
            "definition_status": definition_status,
            "warnings": warnings,
            "source_files": evidence,
        }
        return card


def field_paths(parameter: dict, prefix: str = ""):
    """Explicit nested paths let a caller locate evidence without flattening observations."""
    for name, field in parameter.get("fields", {}).items():
        path = f"{prefix}${name}" if prefix else f"{parameter['ID']}${name}"
        yield path
        yield from field_paths(field or {}, path)
