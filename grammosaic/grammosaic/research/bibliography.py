"""Work identity, acquired copies and exact readings in a single research shelf."""

import hashlib
import re
from urllib.parse import unquote, urlsplit

from grammosaic.errors import ConflictError
from grammosaic.research.objects import BibliographicFields, LiteratureMaterial, LiteratureReading

_FIELDS = tuple(BibliographicFields.model_fields)


def _identity(kind, *parts):
    return kind + ":" + hashlib.sha256("\0".join(parts).encode()).hexdigest()


def doi(value):
    """Only recognize an explicit DOI or resolver address, never prose mentioning a DOI."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.match(r"^https?://(?:dx\.)?doi\.org/", value, re.I):
        value = unquote(urlsplit(value).path[1:])
    value = re.sub(r"^doi:\s*", "", value, flags=re.I).lower()
    return value if re.fullmatch(r"10\.\d{4,9}/\S+", value) else None


def web_source(url, title):
    """A URL identifies an acquired source. A fragment can select a place inside it."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    try:
        address = urlsplit(url)
        if (
            address.scheme not in {"https", "http"}
            or not address.hostname
            or address.username is not None
            or address.password is not None
        ):
            return None
        _ = address.port  # Validate malformed ports before publishing a link.
    except ValueError:
        return None
    return {
        "kind": "web",
        "authors": [],
        "source_id": _identity("web", url.partition("#")[0]),
        "title": title or url,
        "url": url,
        **({"doi": doi(url)} if doi(url) else {}),
    }


def selection_key(reference):
    """Equivalent wrappers of one reading must not identify two works."""
    root, _, path = reference.partition("#")
    if path in {
        "",
        "/data",
        "/data/value",
        "/data/value/text",
        "/data/value/passage",
        "/data/value/passage/text",
        "/data/value/content/snippet",
        "/data/value/content/summary",
    }:
        return root
    path = re.sub(
        r"^(/data/(?:value/)?items/\d+)(?:/text|/context(?:/hit(?:/text)?)?)$", r"\1", path
    )
    path = re.sub(r"^(/data/value/units/\d+)/text$", r"\1", path)
    return root + "#" + path


def upload_position(source, location):
    """The immutable block is the same via PDF search and direct reading, even across tasks."""
    if not source or not location or not location.get("passage_id"):
        return None
    if source.get("upload_id") and source.get("sha256"):
        return _identity("upload", source["upload_id"], source["sha256"]), location["passage_id"]
    if source.get("origin") == "upload" and source.get("source_id"):
        return source["source_id"], location["passage_id"]
    return None


def _same_reading(reading, key, position):
    ref = reading.get("source_ref")
    return (ref and selection_key(ref) == key) or (
        position and upload_position(reading, reading.get("location")) == position
    )


def selected_work(works, ref, *, source=None, location=None):
    if not ref:
        return None
    key = selection_key(ref)
    position = upload_position(source, location)
    for work in works:
        for reading in work.get("readings", []):
            if _same_reading(reading, key, position):
                return work, reading
    return None


def source_fields(source):
    return {
        k: source[k]
        for k in _FIELDS
        if source.get(k) not in (None, [], "") and not isinstance(source[k], dict)
    }


def chapter_fields(chapter, year=None):
    fields = source_fields(chapter)
    if isinstance(fields.get("authors"), str):
        fields["authors"] = [fields["authors"]]
    if not fields.get("year") and year:
        fields["year"] = year
    return fields


def acquired_material(selection, *, release=None):
    """Build a single reading from its owner-checked receipt. No copies of the text."""
    ref, value = selection.object_ref, selection.value
    source = value["source"]
    reading = value.get("reading") or {}
    scope = reading.get("scope", "catalogue")
    location = reading.get("location") or {}
    origin = source.get("kind") if source.get("kind") in {"web", "upload"} else "library"
    url = source.get("url")
    fields = source_fields(source)
    library_id = None
    chapter = source.get("chapter")
    if origin == "web":
        address = web_source(url, source.get("title"))
        if not address:
            raise ConflictError("网页来源地址无效。")
        source_id = address["source_id"]
        fields.update(source_fields(address))
        # A PDF or a selected passage may belong to a collection. Until identified,
        # retain the selected reading separately, not the whole file as an article.
        separate = (
            urlsplit(url).path.lower().endswith(".pdf") or "#" in url or "#/" in selection_key(ref)
        )
        key = _identity("work", selection_key(ref) if separate else source_id)
    elif origin == "upload":
        source_id = _identity("upload", source["upload_id"], source["sha256"])
        position = upload_position(source, location)
        key = (
            _identity("reading", *position)
            if position
            else _identity("reading", selection_key(ref))
        )
    else:
        library_id = source["work_id"]
        source_id = _identity("library", release or "", source.get("document_id") or library_id)
        key = library_id
        if isinstance(chapter, dict) and (chapter.get("id") or chapter.get("url")):
            key = _identity("chapter", source_id, str(chapter.get("id") or chapter["url"]))
            fields = chapter_fields(chapter, source.get("year"))
            url = chapter.get("url") or url
    item = LiteratureReading(
        source_id=source_id,
        source_ref=ref,
        origin=origin,
        scope=scope,
        received=fields,
        url=url,
        release=release if origin == "library" else None,
        document_id=source.get("document_id"),
        upload_id=source.get("upload_id"),
        library_work_id=library_id,
        location=location,
    )
    return LiteratureMaterial(
        work_id=key,
        origin=origin,
        source_ref=ref,
        url=url,
        title=fields.get("title") or source["title"],
        authors=fields.get("authors", []),
        year=fields.get("year"),
        doi=fields.get("doi"),
        venue=fields.get("venue"),
        document_id=item.document_id,
        release=item.release,
        file_sha256=source.get("sha256") or source.get("file_sha256"),
        reading_scope=scope,
        readable=bool(item.document_id and item.release),
        readings=[item],
    ).model_dump(mode="json")


def catalogue_material(item):
    reading = LiteratureReading(
        source_id=_identity("library", item["release"], item.get("document_id") or item["work_id"]),
        origin="library",
        release=item["release"],
        document_id=item.get("document_id"),
        library_work_id=item["work_id"],
        received=source_fields(item),
        scope="catalogue",
    )
    return LiteratureMaterial(**item, readings=[reading]).model_dump(mode="json")


def _known_doi(item):
    # An automatic upload match identifies the file, not an individual contribution.
    if item.get("origin") == "upload" and not any(
        "doi" in rev["fields"] for rev in item.get("revisions", [])
    ):
        return None
    return doi(item.get("doi"))


def _correction(request):
    patch = request.metadata.model_dump(exclude_unset=True) if request.metadata else {}
    if any(k in patch and not patch[k] for k in ("title", "authors")):
        raise ConflictError("题名和作者不能留空。")
    if patch.get("doi"):
        patch["doi"] = doi(patch["doi"])
        if not patch["doi"]:
            raise ConflictError("请使用该作品的 DOI 或 doi.org 地址。")
    return patch


def _associate(works, materials, request, patch):
    primary = materials[0]
    selected = []
    for item in materials:
        current = item["readings"][0]
        selected.append(
            selected_work(
                works, item.get("source_ref"), source=current, location=current.get("location")
            )
        )
    by_id = {w["work_id"]: w for w in works}
    target = None
    if request.same_work_as:
        match = selected_work(works, request.same_work_as)
        target = match[0] if match else by_id.get(request.same_work_as)
        if not target:
            raise ConflictError("要关联的作品不在本研究的文献架上。")
    declared = patch.get("doi") if "doi" in patch else _known_doi(primary)
    if not target and patch.get("doi"):
        target = next((w for w in works if _known_doi(w) == declared), None)
    if not target:
        target = next((hit[0] for hit in selected if hit), None) or by_id.get(primary["work_id"])
    if not target and declared:
        target = next((w for w in works if _known_doi(w) == declared), None)
    candidates = [hit[0] if hit else item for item, hit in zip(materials, selected, strict=True)]
    identities = {code for w in [*candidates, target] if w and (code := _known_doi(w))}
    if len(identities) > 1 and "doi" not in patch:
        raise ConflictError("两份来源的 DOI 不同，请核对作品或给出更正依据。")
    entry = dict(target or primary)
    # Only explicitly selected standalone readings may be brought into a work.
    # Never reassign the other contributions of a collection or a multi-source work.
    for hit in selected:
        if not hit or hit[0] is target or hit[0]["work_id"] not in by_id:
            continue
        previous = hit[0]
        if len(previous["readings"]) != 1:
            raise ConflictError("该位置已属于包含多处阅读的另一作品，请先核对两项作品的归属。")
        by_id.pop(previous["work_id"])
        entry["revisions"] = [*entry.get("revisions", []), *previous.get("revisions", [])]
    return entry, by_id, selected


def _merge_locations(entry, materials, selected, request):
    readings = list(entry["readings"])
    positions = {}
    locators = [request.locator, *(other.locator for other in request.other_readings)]
    for material, locator, selected_reading in zip(materials, locators, selected, strict=True):
        item = selected_reading[1] if selected_reading else material["readings"][0]
        ref = item.get("source_ref")
        position = upload_position(item, item.get("location"))
        index = next(
            (
                i
                for i, existing in enumerate(readings)
                if (
                    _same_reading(existing, selection_key(ref), position)
                    if ref and existing.get("source_ref")
                    else ref == existing.get("source_ref")
                    and item["source_id"] == existing["source_id"]
                )
            ),
            None,
        )
        if index is None:
            index = len(readings)
            readings.append(item)
        if locator:
            if not ref:
                raise ConflictError("请先选择阅读位置，再标记页码或表格。")
            updated = {
                **(readings[index].get("locator") or locator.model_dump()),
                **locator.model_dump(exclude_unset=True),
            }
            if readings[index].get("locator") != updated:
                readings[index] = {**readings[index], "locator": updated}
                positions[ref] = updated
    return readings, positions


def retain(works, materials, request, basis):
    """Atomic work attribution. Source observations and previous revisions remain immutable."""
    patch = _correction(request)
    entry, by_id, selected = _associate(works, materials, request, patch)
    readings, positions = _merge_locations(entry, materials, selected, request)
    revised_fields = {field for rev in entry.get("revisions", []) for field in rev["fields"]}
    # Inferred file-level metadata describes the collection. Do not silently
    # carry it over to a newly identified contribution.
    if (
        entry["origin"] == "upload"
        and "title" not in revised_fields
        and patch.get("title")
        and patch["title"] != entry["title"]
    ):
        for key in ("year", "doi", "venue", "authors"):
            if key not in revised_fields:
                patch.setdefault(key, [] if key == "authors" else None)
    changes = {k: v for k, v in patch.items() if entry.get(k) != v}
    if patch.get("doi") and not _known_doi(entry):
        changes["doi"] = patch["doi"]
    revised = changes or positions or len(readings) > len(entry.get("readings", []))
    if revised and (patch or positions or request.same_work_as or request.other_readings):
        refs = list(
            dict.fromkeys([m["source_ref"] for m in materials if m.get("source_ref")] + basis)
        )
        if not refs and request.same_work_as and not patch and entry.get("source_ref"):
            refs = [entry["source_ref"]]
        if not refs:
            raise ConflictError("修订书目需要本研究保存的来源，请提供阅读位置或依据。")
        entry["revisions"] = [
            *entry.get("revisions", []),
            {
                "fields": changes,
                "reason": request.reason,
                "basis_refs": refs,
                "positions": positions,
            },
        ]
    entry.update(changes, readings=readings)
    entry = LiteratureMaterial.model_validate(entry).model_dump(mode="json")
    by_id[entry["work_id"]] = entry
    return list(by_id.values()), entry


def attribution(works, ref, *, source=None, location=None):
    """Project only the work and selected position. Acquisition scope stays with the receipt."""
    match = selected_work(works, ref, source=source, location=location)
    if not match:
        return None
    work, reading = match
    locator = {k: v for k, v in (reading.get("locator") or {}).items() if v}
    fields = source_fields(work)
    if not _known_doi(work):
        fields.pop("doi", None)
    return {
        "work_id": work["work_id"],
        **({"source_id": reading["source_id"]} if reading.get("source_id") else {}),
        **fields,
        **({"locator": locator} if locator else {}),
    }


def withdraw_readings(works, retired):
    """Detach manual selections of withdrawn receipts after undoing tracked assistant writes."""

    def removed(ref):
        return ref and ref.partition("#")[0] in retired

    survivors = []
    for work in works:
        readings = [r for r in work["readings"] if not removed(r.get("source_ref"))]
        if not readings:
            continue
        revisions = [r for r in work["revisions"] if not any(map(removed, r["basis_refs"]))]
        if readings == work["readings"] and revisions == work["revisions"]:
            survivors.append(work)
            continue
        primary = readings[0]
        fields = dict(primary["received"])
        locations = {}
        for revision in revisions:
            fields.update(revision["fields"])
            locations.update(revision["positions"])
        restored = {
            **work,
            **{k: fields.get(k) for k in _FIELDS},
            "authors": fields.get("authors", []),
            **{
                k: primary.get(k) for k in ("origin", "source_ref", "url", "release", "document_id")
            },
            "reading_scope": primary["scope"],
            "revisions": revisions,
            "readings": [{**r, "locator": locations.get(r.get("source_ref"))} for r in readings],
        }
        if removed(work.get("source_ref")):
            restored.update(file_sha256=None, readable=bool(primary.get("document_id")))
        survivors.append(LiteratureMaterial.model_validate(restored).model_dump(mode="json"))
    return survivors


def work_summary(work):
    """The shelf carries details. A model turn only needs the selected positions and pointers."""
    if not work.get("readings"):
        return work
    summary = {
        k: v for k, v in work.items() if k not in {"readings", "revisions"} and v is not None
    }
    summary["readings"] = [
        {
            key: value
            for key, value in reading.items()
            if key
            in {
                "source_id",
                "source_ref",
                "origin",
                "scope",
                "location",
                "locator",
                "library_work_id",
            }
            and value
        }
        for reading in work["readings"]
    ]
    for item in summary["readings"]:
        if item.get("locator"):
            item["locator"] = {k: v for k, v in item["locator"].items() if v}
    summary["details"] = {
        "tool": "workspace.activity.source",
        "arguments": {"kind": "literature", "id": work["work_id"]},
    }
    return summary
