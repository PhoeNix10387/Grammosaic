"""Basic measurement definitions and complete source representations."""

import re

SCHEMA = "structured-measurement-discovery-v4"
REPRESENTATION_POLICY = "basic-definition-v1"


def read_ref(kind, identifier, source):
    return {
        "tool": "data_describe",
        "arguments": {"kind": kind, "identifier": identifier, "database": source},
    }


def fields(record, names):
    return "\n".join(
        (
            f"{label}: {record[key]}"
            for key, label in names
            if record.get(key) not in (None, "", [], {})
        )
    )


def section_channel(section):
    """Source content roles are independent of measurement applicability."""
    return {
        "definition": "definition",
        "coding": "codes",
        "example": "example",
        "metadata": "metadata",
        "references": "background",
        "explanation": "section",
        "comment": "background",
    }.get(section.get("content_role"), "section")


def _measurement_card(m):
    source = m.get("source", m.get("database"))
    identity = f"{source}:{m['variable_id']}"
    mid = m["measurement_id"]
    card = {
        k: m[k]
        for k in (
            "name",
            "variable_id",
            "object_kind",
            "unit",
            "source_type",
            "dataset_id",
            "category",
            "sha256",
        )
        if k in m
    }
    card.update(
        id=identity,
        database=source,
        measurement_id=mid,
        read=read_ref("measurement", m["variable_id"], source),
    )
    return card


def _source_representations(catalog):
    measurements = list(catalog.discovery_records("measurements"))
    relations = {}
    direct = set()
    for link in catalog.discovery_records("links"):
        relations.setdefault(link["section_id"], []).append(link)
        if link["relation"] == "direct_description":
            direct.add(link["measurement_id"])
    cards, entries, links, contexts = ({}, [], [], {})
    for m in measurements:
        mid = m["measurement_id"]
        card = _measurement_card(m)
        cards[mid] = card
        semantic = dict(m)
        for key in ("dataset", "chapter", "topic"):
            record = m.get(key)
            if isinstance(record, dict):
                semantic[key + "_name"] = record.get("name") or record.get("title")
        contexts[mid] = fields(
            semantic,
            (
                ("name", "Measurement"),
                ("object_kind", "Object"),
                ("unit", "Unit"),
                ("source_type", "Source type"),
            ),
        )
        names = [
            ("name", "Measurement"),
            ("variable_id", "Variable identifier"),
            ("source", "Database"),
            ("object_kind", "Object"),
            ("unit", "Unit"),
            ("source_type", "Source type"),
        ]
        metadata = fields(semantic, names)
        if metadata:
            eid = mid + ":metadata"
            entries.append(
                {
                    "id": eid,
                    "channel": "metadata",
                    "content_role": "metadata",
                    "text": metadata,
                    "read": card["read"],
                }
            )
            links.append((eid, mid, "metadata"))
        organization = fields(
            semantic,
            (
                ("category", "Topic"),
                ("dataset_name", "Dataset"),
                ("chapter_name", "Chapter"),
                ("topic_name", "Topic"),
            ),
        )
        if organization:
            eid = mid + ":organization"
            entries.append(
                {
                    "id": eid,
                    "channel": "metadata",
                    "content_role": "metadata",
                    "text": organization,
                    "read": card["read"],
                }
            )
            links.append((eid, mid, "metadata"))
        description = (m.get("description") or "").strip()
        if mid not in direct and description and (description != (m.get("name") or "").strip()):
            eid = mid + ":definition"
            entries.append(
                {
                    "id": eid,
                    "channel": "definition",
                    "content_role": "definition",
                    "text": description,
                    "context": contexts[mid],
                    "read": card["read"],
                    "source_locator": m.get("source_locator", {}),
                }
            )
            links.append((eid, mid, "definition"))
    codebooks = {}
    for code in catalog.discovery_records("codes"):
        mid = code["measurement_id"]
        if mid in cards:
            codebooks.setdefault(mid, []).append(code)
    for mid, codes in codebooks.items():
        blocks = [
            fields(
                code,
                (
                    ("code", "Code"),
                    ("value", "Code"),
                    ("code_id", "Code identifier"),
                    ("name", "Label"),
                    ("label", "Label"),
                    ("description", "Meaning"),
                ),
            )
            for code in codes
        ]
        eid = mid + ":codes"
        text = "\n\n".join(blocks)
        entries.append(
            {
                "id": eid,
                "channel": "codes",
                "content_role": "coding",
                "text": text,
                "context": contexts[mid],
                "read": cards[mid]["read"],
                "code_locators": [c.get("source_locator", {}) for c in codes],
            }
        )
        links.append((eid, mid, "codes"))
    for section in catalog.discovery_records("sections"):
        eid = section["section_id"]
        attached = [r for r in relations.get(eid, []) if r["measurement_id"] in cards]
        if not attached:
            continue
        source = cards[attached[0]["measurement_id"]]["database"]
        is_direct = any(r["relation"] == "direct_description" for r in attached)
        entries.append(
            {
                "id": eid,
                "channel": section_channel(section),
                "text": section["text"],
                "heading_path": section.get("heading_path", []),
                "content_role": section.get("content_role", "explanation"),
                "role_basis": section.get("role_basis", {}),
                "source_locator": section.get("source_locator", {}),
                "link_scopes": {r["measurement_id"]: r.get("scope", "chapter") for r in attached},
                "link_scope_bases": {
                    r["measurement_id"]: r.get("scope_basis", {}) for r in attached
                },
                "read": read_ref("section", eid, source),
                "source_start": section.get("start_offset", 0),
                "context": contexts[attached[0]["measurement_id"]]
                if is_direct and len(attached) == 1
                else "Section: " + " / ".join(section.get("heading_path", [])),
            }
        )
        links.extend((eid, r["measurement_id"], r["relation"]) for r in attached)
    return (cards, entries, links)


def clean(text):
    """Remove link targets, preserving their source labels and all prose."""
    text = re.sub(r"\[([^\]]+)\]\((?:[^()]|\([^()]*\))*\)", r"\1", text)
    text = re.sub(r"<(https?://[^>]+)>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip()


def codes_text(codes):
    lines = []
    for code in codes:
        meanings = list(
            dict.fromkeys(
                clean(str(code[k])) for k in ("name", "description", "label") if code.get(k)
            )
        )
        value = code.get("number", code.get("value", code.get("code", "")))
        line = (str(value) + ": " if value != "" else "") + "; ".join(meanings)
        if line and line not in lines:
            lines.append(line)
    return "\n".join(lines)


def _case_counting_definition(section):
    return section["section_id"].startswith("wals:section:chapter_texts:49:text:") and any(
        re.fullmatch(r"(?:2\.\s*)?Theoretical issues", h, re.I)
        for h in section.get("heading_path", [])
    )


def _wals_sections(measurement, sections):
    eligible = []
    for section in sections:
        heading = " / ".join(section.get("heading_path", []))
        foreign = re.findall(r"\b(?:Map\s+)?(\d+[A-Z])\s*:", heading)
        # Chapter 49's "Theoretical issues" section defines case counting;
        # retain this source-specific definition despite its background heading.
        case_definition = _case_counting_definition(section)
        excluded = re.search(
            r"geograph|theoret|discussion|explanat|examples?|acknowledg|references?|evolution|"
            r"world color survey|table of contents",
            heading,
            re.I,
        )
        if foreign and measurement["variable_id"] not in foreign:
            continue
        if (
            excluded
            and section.get("content_role") not in ("definition", "coding")
            and not case_definition
        ):
            continue
        eligible.append(section)
    first = next((s for s in eligible if s.get("content_role") != "metadata"), None)
    return [
        s
        for s in eligible
        if (
            s.get("content_role") in ("definition", "coding")
            or re.search(
                r"introduction|defin|values|concept", " / ".join(s.get("heading_path", [])), re.I
            )
            or _case_counting_definition(s)
            or s is first
        )
    ]


def source_representations(catalog):
    """Complete source sections, codes and metadata for optional lexical followup."""
    _, entries, links = _source_representations(catalog)
    return entries, links


def representations(catalog):
    """One extractive basic definition per measurement; selected prose is never cut."""
    # Cache each source stream once: a production catalog opens prepared readers.
    records = {
        kind: list(catalog.discovery_records(kind))
        for kind in ("measurements", "sections", "links", "codes")
    }

    cards = {m["measurement_id"]: _measurement_card(m) for m in records["measurements"]}
    sections_by_id = {s["section_id"]: s for s in records["sections"]}
    attached, codes = {}, {}
    for link in records["links"]:
        section = sections_by_id.get(link["section_id"])
        if section is not None:
            bucket = attached.setdefault(link["measurement_id"], [])
            if section not in bucket:
                bucket.append(section)
    for code in records["codes"]:
        codes.setdefault(code["measurement_id"], []).append(code)
    entries, links = [], []
    for m in records["measurements"]:
        mid = m["measurement_id"]
        source = cards[mid]["database"]
        sections = attached.get(mid, [])
        selected, body = [], []
        bibliography = False
        if source == "grambank":
            selected = [
                s
                for s in sections
                if any(h.strip().casefold() == "summary" for h in s.get("heading_path", []))
            ]
            body = [clean(s["text"]) for s in selected]
        elif source == "wals":
            selected = _wals_sections(m, sections)
            body = [
                clean(
                    re.sub(
                        r"Source data expansion:[^\n]*\n(?:\s*\n)*((?:\|[^\n]*\n)+)", "", s["text"]
                    )
                )
                for s in selected
            ]
        else:
            description = (m.get("description") or "").strip()
            bibliography = bool(re.match(r"^[A-Z][^\n]*?\(\d{4}[a-z]?\)\.", description))
            if description and not bibliography and description != m["name"]:
                body = [clean(description)]
        body = [t for t in body if t and re.sub(r"^#+[^\n]*", "", t).strip()]
        parts = [m["name"]]
        if m.get("unit"):
            parts.append("Unit: " + str(m["unit"]))
        parts.extend(body)
        meanings = codes_text(codes.get(mid, m.get("codes", []))) if source != "grambank" else ""
        if meanings:
            parts.append("Code meanings:\n" + meanings)
        eid = mid + ":basic-definition"
        entries.append(
            {
                "id": eid,
                "channel": "definition",
                "content_role": "definition",
                "text": "\n\n".join(dict.fromkeys(parts)),
                "context": "Measurement: " + m["name"],
                "read": cards[mid]["read"],
                "source_locator": m.get("source_locator", {}),
                "provenance": {
                    "selected_sections": [s["section_id"] for s in selected],
                    "bibliography_description_omitted": bibliography,
                    "definition_available": bool(body),
                },
            }
        )
        links.append((eid, mid, "direct_description"))
    return cards, entries, links
