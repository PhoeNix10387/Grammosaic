"""Stage WALS as one native book using the common parse and prose chunk formats.

This offline importer never opens a catalogue or changes an installed release. Chapter
ordinals occupy the parser's legacy page_idx field; they are not physical page numbers.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString, Tag

# BeautifulSoup is also installed with the research-data HTML preparation stack.
from markdown_it import MarkdownIt
from pycldf.sources import Sources

from research_literature.preparation.chunk_assets import write_shard
from research_literature.preparation.chunking import source_units
from research_literature.preparation.parse_assets import sha256
from research_literature.preparation.prose_blocks import POLICY, prose_blocks
from research_literature.reading.text import digest
from research_literature.releases import document_path

TITLE = "The World Atlas of Language Structures Online"
WORK_ID = "wals-online-2013"
DOCUMENT_ID = "wals-online-2013-native"
DROP = {"script", "style", "iframe", "object", "embed", "form", "input", "button", "link", "meta"}
ATOMIC = {"table": "table", "figure": "image", "pre": "code", "ul": "list", "ol": "list"}
ATTRS = {"href", "src", "alt", "title", "id", "name", "colspan", "rowspan", "class"}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sanitized(source):
    """Retain native inline markup and embedded images, excluding executable content."""
    source = re.sub(r"<\?xml[^>]*\?>", "", source)
    soup = BeautifulSoup(source, "html.parser")
    for node in list(soup.find_all(True)):
        if node.name in DROP:
            node.decompose()
            continue
        if node.attrs is None:
            continue
        for key in list(node.attrs):
            if key not in ATTRS:
                del node[key]
        for key in ("href", "src"):
            value = node.get(key, "")
            scheme = urlparse(value).scheme.lower()
            allowed_data = key == "src" and re.match(
                r"^data:image/(?:png|jpeg|gif|webp);base64,", value, re.I
            )
            if scheme not in {"", "http", "https"} and not allowed_data:
                del node[key]
    return soup


def plain(node):
    # Preserve inline whitespace without inserting spaces inside IPA examples or words.
    value = node.get_text() if isinstance(node, Tag) else str(node)
    return re.sub(r"[\t\r\n ]+", " ", value).strip()


def native_blocks(container):
    """Walk every source node once; tables/examples/figures remain indivisible objects."""
    for child in container.children:
        if isinstance(child, NavigableString):
            if text := plain(child):
                yield "text", text, None, html.escape(text)
        elif isinstance(child, Tag):
            if re.fullmatch(r"h[1-6]", child.name):
                yield "paragraph_title", plain(child), int(child.name[1:]) + 1, str(child)
            elif child.name in ATOMIC:
                # Captions, table cells and examples are retained in native HTML and text.
                text = child.get_text("\n", strip=True)
                if not text and child.find("img"):
                    text = child.find("img").get("alt") or "[Figure]"
                yield ATOMIC[child.name], text, None, str(child)
            elif child.name == "img":
                yield "image", child.get("alt") or "[Image]", None, str(child)
            elif child.name in {"p", "blockquote", "dl"}:
                yield "text", plain(child), None, str(child)
            elif child.name != "br":
                yield from native_blocks(child)


def expand_values(source, codes, counts):
    def replace(match):
        parameter = match[1]
        rows = codes.get(parameter)
        if not rows:
            raise ValueError(f"Missing value-table definitions: {parameter}")
        body = "".join(
            "<tr><td>"
            + html.escape(row["Name"])
            + "</td><td>"
            + str(counts[row["ID"]])
            + "</td></tr>"
            for row in rows
        )
        return "<thead><tr><th>Value</th><th>Languages</th></tr></thead><tbody>" + body + "</tbody>"

    return re.sub(r"__values_([A-Za-z0-9]+)__", replace, source)


def build_book(cldf, output, *, expected_chapters=152, publication=None):
    cldf, output = Path(cldf).resolve(), Path(output).absolute()
    if output.exists():
        raise FileExistsError("Use a new isolated output directory")
    chapters = read_csv(cldf / "chapters.csv")
    if len(chapters) != expected_chapters:
        raise ValueError(
            f"Expected {expected_chapters} complete contributions, found {len(chapters)}"
        )
    source_metadata = json.loads((cldf / "StructureDataset-metadata.json").read_text())
    license_url = source_metadata["dc:license"]
    if license_url != "https://creativecommons.org/licenses/by/4.0/":
        raise ValueError("Review the changed WALS source license before importing")
    sources = Sources.from_file(cldf / "sources.bib")
    codes = {}
    for row in read_csv(cldf / "codes.csv"):
        codes.setdefault(row["Parameter_ID"], []).append(row)
    counts = Counter(row["Code_ID"] for row in read_csv(cldf / "values.csv"))
    pages, chapter_records, articles = [], [], []
    broken_fragments = []
    inputs = {
        name: sha256(cldf / name)
        for name in (
            "chapters.csv",
            "codes.csv",
            "values.csv",
            "sources.bib",
            "StructureDataset-metadata.json",
        )
    }
    for ordinal, chapter in enumerate(chapters):
        chapter_id = chapter["ID"]
        source = cldf / "docs" / f"chapter_{chapter_id}.html"
        if not source.exists():
            source = source.with_suffix(".md")
        raw = source.read_text(encoding="utf-8")
        inputs[str(source.relative_to(cldf))] = sha256(source)
        if source.suffix == ".md":
            raw = MarkdownIt().render(raw)
        soup = sanitized(expand_values(raw, codes, counts))
        container = soup.body or soup
        targets = {
            node[attr]
            for node in container.find_all(True)
            for attr in ("name", "id")
            if node.get(attr)
        }
        for node in container.find_all(True):
            for attribute in ("id", "name"):
                if node.get(attribute):
                    node[attribute] = f"chapter-{chapter_id}-{node[attribute]}"
            href = node.get("href", "")
            if href.startswith("#"):
                if href[1:] not in targets:
                    broken_fragments.append({"chapter_id": chapter_id, "href": href})
                node["href"] = f"#chapter-{chapter_id}-{href[1:]}"
            elif "sources.bib?ref#cldf:" in href:
                node["href"] = "https://wals.info/refdb/record/" + href.split("#cldf:", 1)[1]
        location = {
            "kind": "chapter",
            "chapter_id": chapter_id,
            "chapter_title": chapter["Name"],
            "chapter_ordinal": ordinal + 1,
            "source_url": f"https://wals.info/chapter/{chapter['Number']}",
            "source_anchor": f"chapter-{chapter_id}",
            "authors": chapter["Contributor"],
            "citation": chapter["Citation"],
        }
        blocks = [
            {
                "index": 0,
                "type": "paragraph_title",
                "level": 2,
                "content": chapter["Name"],
                "location": location,
            }
        ]
        for kind, text, level, native_html in native_blocks(container):
            block = {
                "index": len(blocks),
                "type": kind,
                "content": text,
                "source_html": native_html,
                "location": location,
            }
            if level:
                block["level"] = level
            blocks.append(block)
        # Reference keys in chapter metadata supply the full original bibliography.
        refs = []
        existing_text = re.sub(r"\s+", " ", container.get_text(" ", strip=True))
        for key in chapter.get("Source", "").split():
            if key not in sources:
                raise ValueError(f"Missing chapter bibliography entry {key}")
            citation = str(sources[key])
            if re.sub(r"\s+", " ", citation) in existing_text:
                continue
            blocks.append(
                {
                    "index": len(blocks),
                    "type": "ref_text",
                    "content": citation,
                    "reference_id": key,
                    "bibtex": sources[key].bibtex(),
                    "location": location,
                }
            )
            refs.append("<p>" + html.escape(citation) + "</p>")
        pages.append({"page_idx": ordinal, "location": location, "blocks": blocks})
        chapter_records.append(
            {
                **location,
                "page_idx": ordinal,
                "source_file": str(source.relative_to(cldf)),
                "source_sha256": inputs[str(source.relative_to(cldf))],
            }
        )
        articles.append(
            '<article id="chapter-'
            + html.escape(chapter_id)
            + '"><h2>'
            + html.escape(chapter["Name"])
            + "</h2><p>"
            + html.escape(chapter["Citation"])
            + "</p>"
            + container.decode_contents()
            + ("<h3>References</h3>" + "".join(refs) if refs else "")
            + "</article>"
        )
    source_fingerprint = digest(inputs)
    toc = (
        '<nav aria-label="Contents"><h2>Contents</h2><ol>'
        + "".join(
            '<li><a href="#'
            + html.escape(chapter["source_anchor"])
            + '">'
            + html.escape(chapter["chapter_title"])
            + "</a></li>"
            for chapter in chapter_records
        )
        + "</ol></nav>"
    )
    book = (
        '<!doctype html><html><head><meta charset="utf-8"><title>'
        + TITLE
        + "</title></head><body><h1>"
        + TITLE
        + "</h1><p>"
        + "Dryer, Matthew S. &amp; Haspelmath, Martin (eds.). 2013. "
        + "Leipzig: Max Planck Institute for Evolutionary Anthropology. "
        + '<a href="'
        + html.escape(license_url)
        + '">CC BY 4.0</a></p>'
        + toc
        + "".join(articles)
        + "</body></html>"
    )
    output.mkdir(parents=True)
    source_path = output / "book.html"
    source_path.write_text(book, encoding="utf-8")
    file_sha = sha256(source_path)
    source_rel = document_path(file_sha, ".html").as_posix()
    (output / source_rel).parent.mkdir(parents=True)
    source_path.rename(output / source_rel)
    parsed_rel = f"parsed/documents/{file_sha}/native"
    parsed_path = output / parsed_rel / "document.json"
    parsed = {
        "schema_version": 1,
        "source_format": "html",
        "location_kind": "chapter",
        "title": TITLE,
        "chapters": chapter_records,
        "pages": pages,
    }
    write_json(parsed_path, parsed)
    parse_sha = sha256(parsed_path)
    record = {
        "document_id": DOCUMENT_ID,
        "work_id": WORK_ID,
        "file_sha256": file_sha,
        "sha256": file_sha,
        "source_path": source_rel,
        "source_pdf": source_rel,
        "source_format": "html",
        "location_kind": "chapter",
        "preferred": "native",
        "tier": "native",
        "pages": len(pages),
        "chapters": chapter_records,
        "versions": {"native": parsed_rel},
        "limitations": [
            "Native HTML book: legacy page fields identify chapter ordinals, not printed pages."
        ],
        "files": {
            str(parsed_path.relative_to(output)): {
                "sha256": parse_sha,
                "bytes": parsed_path.stat().st_size,
            }
        },
    }
    record["source_provenance"] = {"dataset": "wals", "inputs": dict(inputs)}
    if (cldf / "parameters.csv").is_file():
        record["source_provenance"]["inputs"]["parameters.csv"] = sha256(cldf / "parameters.csv")
    units, structure = source_units(parsed, record, parse_sha, [])
    for unit in units:
        location = unit["raw"]["location"]
        path = unit["section_path"]
        chapter_title = location["chapter_title"]
        unit["section_path"] = [TITLE, chapter_title] + [p for p in path if p != chapter_title]
        unit["location"] = location
        unit["chapter"] = {
            "id": location["chapter_id"],
            "title": location["chapter_title"],
            "authors": location["authors"],
            "citation": location["citation"],
            "url": location["source_url"],
            "page_idx": unit["page"] - 1,
            "anchor": location["source_anchor"],
        }
        unit["section_evidence"] = "native_html_heading"
    blocks = prose_blocks(units)
    by_id = {unit["id"]: unit for unit in units}
    for block in blocks:
        first_unit = by_id[block["spans"][0]["unit_id"]]
        block["location"] = first_unit["location"]
        block["chapter"] = first_unit["chapter"]
    plan_id = digest(["wals-native-book-v1", source_fingerprint, parse_sha, POLICY])
    shard_rel = f"documents/{file_sha}/chunks.sqlite"
    shard_path = output / "chunks" / shard_rel
    shard_path.parent.mkdir(parents=True)
    stats = write_shard(
        shard_path,
        {"asset": record, "title": TITLE, "plan_id": plan_id, "structure": structure},
        units,
        blocks,
    )
    chunk_record = {
        "document_id": DOCUMENT_ID,
        "work_id": WORK_ID,
        "plan_id": plan_id,
        "file_sha256": file_sha,
        "parse_sha256": parse_sha,
        "preferred": "native",
        "policy": POLICY,
        "sqlite_sha256": sha256(shard_path),
        "counts": stats,
        "relative_path": shard_rel,
    }
    write_json(
        output / "chunks/manifest.json",
        {
            "status": "complete_not_selected",
            "policy": POLICY,
            "plan_id": plan_id,
            "documents": [chunk_record],
            "boundary": "One native complete book; no installed assets changed.",
        },
    )
    write_json(
        output / "parsed/manifest.json",
        {"schema_version": 1, "documents": [record], "pending_document_ids": []},
    )
    for kind in ("parsed", "chunks"):
        manifest_rel = f"{kind}/manifest.json"
        write_json(
            output / kind / "current.json",
            {
                "manifest": manifest_rel,
                "sha256": sha256(output / manifest_rel),
                "plan_id": plan_id,
                "release": kind,
            },
        )
    result = {
        "schema_version": 1,
        "work": {
            "work_id": WORK_ID,
            "title": TITLE,
            "authors": ["Dryer, Matthew S.", "Haspelmath, Martin"],
            "editors": ["Dryer, Matthew S.", "Haspelmath, Martin"],
            "year": 2013,
            "type": "book",
            "url": "https://wals.info",
            "language": "en",
            "publisher": "Max Planck Institute for Evolutionary Anthropology",
            "place": "Leipzig",
            "license": "CC-BY-4.0",
            "license_url": license_url,
        },
        "document": record,
        "chunk": chunk_record,
        "classification": {
            "priority": "P1",
            "categories": ["linguistic-concepts", "data-resources"],
            "standard_version": "0.4.1",
            "reason": "Complete reference book on cross-linguistic structural diversity.",
            "basis": "Native WALS title, editorial metadata and complete chapters.",
        },
        "parsed_manifest": "parsed/manifest.json",
        "chunks_manifest": "chunks/manifest.json",
        "source_inputs": inputs,
        "source_fingerprint": source_fingerprint,
        "broken_fragments": broken_fragments,
        "counts": {"chapters": len(pages), "broken_fragments": len(broken_fragments), **stats},
    }
    if publication is not None:
        if publication.get("source") != "wals" or not publication.get("inputs"):
            raise ValueError("Expected a versioned WALS publication")
        if any(
            record["source_provenance"]["inputs"].get(k) != v
            for k, v in publication["inputs"].items()
        ):
            raise ValueError("Data and publication snapshots differ")
        if "parameters.csv" in inputs or "parameters.csv" in publication["inputs"]:
            expected = sorted(
                (r["ID"], r["Name"], r["Chapter_ID"]) for r in read_csv(cldf / "parameters.csv")
            )
            actual = sorted(
                (v["variable_id"], v["name"], c["chapter_id"])
                for c in publication["chapters"]
                for v in c["measurements"]
            )
            if expected != actual:
                raise ValueError("Publication assignments differ from parameters")
        result["publication"] = publication
    write_json(output / "import.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cldf", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--relations",
        type=Path,
        required=True,
        help="Versioned export from research_data.publication",
    )
    args = parser.parse_args()
    result = build_book(args.cldf, args.output, publication=json.loads(args.relations.read_bytes()))
    print(json.dumps({"output": str(args.output), "counts": result["counts"]}))


if __name__ == "__main__":
    main()
