"""Portable, version-bound measurement relationships for independent publication readers."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from research_data.discovery import DiscoveryReader, fingerprint


def wals_publication(root: Path, *, discovery_path=None) -> dict:
    """Export source identities, not bodies or data rows. Only needed at library build time."""
    with DiscoveryReader("wals", root=root, discovery_path=discovery_path) as reader:
        if reader.metadata.get("map_assignment") != "explicit-heading-or-caption-v2":
            raise ValueError(
                "Prepare the current WALS discovery supplement before publication"
            )
        if not reader.metadata.get("source_version"):
            raise ValueError(
                "Publication mappings require an identified source edition"
            )
        chapters = {}
        sources = set()
        for doc in reader.documents():
            loc = doc["source_locator"]
            if (loc["table"], loc["key"]) != ("chapter_texts", "chapter_id"):
                continue
            chapter_id = loc["value"]
            raw = (reader.path.parent / loc["source_path"]).resolve()
            if not raw.is_relative_to((reader.path.parents[1] / "original").resolve()):
                raise ValueError("WALS chapter leaves the source snapshot")
            if chapter_id in chapters:
                raise ValueError("Repeated chapter in the source")
            sources.add(raw.parents[1])
            chapters[chapter_id] = {
                "chapter_id": chapter_id,
                "document_id": doc["document_id"],
                "title": doc["title"],
                "source_path": "docs/" + raw.name,
                "sha256": fingerprint(raw),
                "measurements": [],
                "sections": [],
            }
        if len(sources) != 1:
            raise ValueError("Expected one WALS CLDF snapshot")
        cldf = next(iter(sources))
        for var in reader.measurements():
            chapters[var["chapter_id"]]["measurements"].append(
                {k: var[k] for k in ("variable_id", "measurement_id", "name")}
            )
        with (cldf / "parameters.csv").open(encoding="utf-8-sig", newline="") as stream:
            parameters = [
                (v["ID"], v["Name"], v["Chapter_ID"]) for v in csv.DictReader(stream)
            ]
        mapped = [
            (v["variable_id"], v["name"], ch["chapter_id"])
            for ch in chapters.values()
            for v in ch["measurements"]
        ]
        if sorted(parameters) != sorted(mapped):
            raise ValueError(
                "Prepared measurements and original map assignments differ"
            )
        by_document = {ch["document_id"]: ch for ch in chapters.values()}
        links = {}
        for row in reader.links():
            links.setdefault(row["section_id"], []).append(row)
        for section in reader.sections():
            doc_id = section["document_id"]
            if doc_id not in by_document:
                continue
            chapter = by_document[doc_id]
            related = links.get(section["section_id"], [])
            if related:
                scope = related[0]["scope"]
                basis = related[0]["scope_basis"]["kind"]
                variables = (
                    [r["variable_id"] for r in related] if scope != "chapter" else []
                )
            elif chapter["measurements"]:
                variables, scope, basis = [], "other", "out_of_scope"
            else:
                variables, scope, basis = [], "chapter", "chapter_membership"
            chapter["sections"].append(
                {k: section[k] for k in ("section_id", "heading_path", "content_role")}
                | {"scope": scope, "variable_ids": variables, "basis": basis}
            )
        return {
            "source": reader.database,
            "version": reader.metadata["source_version"],
            "data_sha256": reader.metadata["source_sha256"],
            "inputs": {
                f: fingerprint(cldf / f)
                for f in ("parameters.csv", "chapters.csv", "codes.csv", "values.csv")
            },
            "chapters": list(chapters.values()),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = wals_publication(args.root)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(payload, output, ensure_ascii=False, indent=2)
