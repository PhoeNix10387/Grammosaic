"""Work identity, acquired copies and exact readings in a single research shelf."""

import re
from urllib.parse import urlsplit

from research_literature.catalog.bibliography import doi

from grammosaic.errors import ConflictError
from grammosaic.research.objects import BibliographicFields, LiteratureMaterial, LiteratureReading
from grammosaic.research.source_locations import source_identity, web_source

_FIELDS = tuple(BibliographicFields.model_fields)
_LIBRARY_DETAILS = (
    "file_sha256",
    "reading_id",
    "doi_conflict",
    "file_available",
    "readable",
    "keyword_searchable",
    "semantic_searchable",
)


def selection_key(reference):
    """Equivalent wrappers of one reading must not identify two works."""
    root, _, path = reference.partition("#")
    if path in {
        "",
        "/data",
        "/data/value",
        "/data/value/text",
        "/data/value/source_text",
        "/data/value/passage",
        "/data/value/passage/text",
        "/data/value/content/snippet",
        "/data/value/content/summary",
    } or re.fullmatch(r"/data/value/content(?:/hit)?(?:/(?:source_)?text)?", path):
        return root
    path = re.sub(
        r"^(/data/(?:value/)?items/\d+)(?:/context)?(?:/hit)?(?:/(?:source_)?text)?$",
        r"\1",
        path,
    )
    path = re.sub(
        r"(/(?:units|adjacent_blocks|related_units|chunks)/\d+)/(?:source_)?text$",
        r"\1",
        path,
    )
    return root + "#" + path


def upload_position(source, location):
    """The immutable block is the same via PDF search and direct reading, even across tasks."""
    if not source or not location or not location.get("passage_id"):
        return None
    if source.get("upload_id") and source.get("sha256"):
        return (
            source_identity("upload", source["upload_id"], source["sha256"]),
            location["passage_id"],
        )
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
    fields = {
        k: source[k]
        for k in _FIELDS
        if source.get(k) not in (None, [], "") and not isinstance(source[k], dict)
    }
    if source.get("readings") and _doi_conflict(source):
        fields["doi_conflict"] = True
    return fields


def chapter_fields(chapter, year=None):
    fields = source_fields(chapter)
    if isinstance(fields.get("authors"), str):
        fields["authors"] = [fields["authors"]]
    if not fields.get("year") and year:
        fields["year"] = year
    return fields


def _library_receipt(source, fields, key):
    # Keep the work selected at acquisition even if the shelf later links it to another copy.
    return {
        **fields,
        "work_id": key,
        **{k: source[k] for k in _LIBRARY_DETAILS if source.get(k) is not None},
    }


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
        key = source_identity("work", selection_key(ref) if separate else source_id)
    elif origin == "upload":
        source_id = source_identity("upload", source["upload_id"], source["sha256"])
        position = upload_position(source, location)
        key = (
            source_identity("reading", *position)
            if position
            else source_identity("reading", selection_key(ref))
        )
    else:
        library_id = source["work_id"]
        source_id = source_identity(
            "library", release or "", source.get("document_id") or library_id
        )
        key = source.get("canonical_work_id") or library_id
        if isinstance(chapter, dict) and (chapter.get("id") or chapter.get("url")):
            # A reading manifest survives index replacement. Without it, keep releases separate.
            key = source_identity(
                "chapter",
                key,
                source.get("document_id") or "",
                source.get("file_sha256") or source.get("sha256") or "",
                source.get("reading_id") or source_id,
                str(chapter.get("id") or chapter["url"]),
            )
            fields = chapter_fields(chapter, source.get("year"))
            url = chapter.get("url") or url
        fields = _library_receipt(source, fields, key)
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
        pages=fields.get("pages"),
        document_id=item.document_id,
        release=item.release,
        file_sha256=source.get("sha256") or source.get("file_sha256"),
        reading_scope=scope,
        readable=bool(item.document_id and item.release),
        readings=[item],
    ).model_dump(mode="json")


def catalogue_material(item):
    key = item.get("canonical_work_id") or item["work_id"]
    reading = LiteratureReading(
        source_id=source_identity(
            "library", item["release"], item.get("document_id") or item["work_id"]
        ),
        origin="library",
        release=item["release"],
        document_id=item.get("document_id"),
        library_work_id=item["work_id"],
        received=_library_receipt(item, source_fields(item), key),
        scope="catalogue",
    )
    material = {k: v for k, v in item.items() if k in LiteratureMaterial.model_fields}
    material.update(work_id=key, readings=[reading])
    return LiteratureMaterial.model_validate(material).model_dump(mode="json")


def _doi_conflict(item):
    if not item.get("doi") or any("doi" in rev["fields"] for rev in item.get("revisions", [])):
        return False
    return bool(item.get("doi_conflict")) or any(
        r.get("received", {}).get("doi_conflict")
        and doi(r["received"].get("doi")) == doi(item["doi"])
        for r in item.get("readings", [])
    )


def known_doi(item):
    """Use an explicit correction over a disputed claim or an upload's container DOI."""
    if _doi_conflict(item) or (
        (item.get("origin") or item.get("kind")) == "upload"
        and not any("doi" in rev["fields"] for rev in item.get("revisions", []))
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


def _saved_reading(works, item):
    current = item["readings"][0]
    if ref := item.get("source_ref"):
        return selected_work(works, ref, source=current, location=current.get("location"))
    # Catalogue entries have a versioned source identity in place of a task receipt.
    for work in works:
        for reading in work["readings"]:
            if (
                not reading.get("source_ref")
                and reading["source_id"] == current["source_id"]
                and reading["library_work_id"] == current["library_work_id"]
            ):
                return work, reading
    return None


def _doi_match(works, materials, declared):
    matches = [work for work in works if known_doi(work) == declared]
    if len(matches) != 1:
        return None
    target = matches[0]
    # A web copy may already be linked to a catalogue work. Do not let it join
    # independent works (including chapters of one volume) through a shared DOI.
    if any(r["origin"] == "library" for r in target["readings"]) and any(
        item["origin"] == "library" for item in materials
    ):
        return None
    return target


def _associate(works, materials, request, patch):
    primary = materials[0]
    selected = [_saved_reading(works, item) for item in materials]
    by_id = {w["work_id"]: w for w in works}
    # A retained work may have been explicitly linked to another copy. Its later
    # readings keep that association and any corrected DOI on the shelf.
    acquired = {
        r["received"]["work_id"]: work
        for work in works
        for r in work["readings"]
        if r["received"].get("work_id")
    }
    target = None
    if request.same_work_as:
        match = selected_work(works, request.same_work_as)
        target = match[0] if match else by_id.get(request.same_work_as)
        if not target:
            raise ConflictError("要关联的作品不在本研究的文献架上。")
    if not target:
        target = next((hit[0] for hit in selected if hit), None) or by_id.get(primary["work_id"])
    if not target:
        target = acquired.get(primary["work_id"])
    declared = patch.get("doi") if "doi" in patch else known_doi(primary)
    if not target and declared:
        target = _doi_match(works, materials, declared)
    candidates = [
        hit[0] if hit else acquired.get(item["work_id"], item)
        for item, hit in zip(materials, selected, strict=True)
    ]
    identities = {code for w in [*candidates, target] if w and (code := known_doi(w))}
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
    if patch.get("doi") and not known_doi({**entry, "readings": readings}):
        changes["doi"] = patch["doi"]
    revised = changes or positions or len(readings) > len(entry.get("readings", []))
    if revised and (patch or positions or request.same_work_as or request.other_readings):
        refs = list(
            dict.fromkeys([m["source_ref"] for m in materials if m.get("source_ref")] + basis)
        )
        if not refs and request.same_work_as and not patch:
            # Two catalogue versions can be explicitly associated without a task.
            refs = [entry["source_ref"]] if entry.get("source_ref") else []
        elif not refs:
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
    if not known_doi(work):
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
            restored.update(
                file_sha256=fields.get("file_sha256"),
                readable=fields.get("readable", bool(primary.get("document_id"))),
            )
        survivors.append(LiteratureMaterial.model_validate(restored).model_dump(mode="json"))
    return survivors


def work_summary(work):
    """The shelf carries details. A model turn only needs the selected positions and pointers."""
    if not work.get("readings"):
        return work
    summary = {
        k: v for k, v in work.items() if k not in {"readings", "revisions"} and v is not None
    }
    if _doi_conflict(work):
        summary["doi_conflict"] = True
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
