"""Read original scope and citations at a frozen observation, independently of adoption."""

from collections import Counter

from grammosaic.errors import InvalidInputError

from .common_samples import CommonSampleRead, _formation_rows, formation_rows
from .source_review import cited_bibliography


def records_for_object(service, study, sample, column, object_key):
    """The source stage is ordered by object key, then original ordinal, at freeze time."""
    if column not in sample["columns"]:
        raise InvalidInputError("Choose a column of this sample.")
    count = next(
        stage["count"]
        for stage in sample["formation"]["stages"]
        if stage["stage"] == "source_records" and stage["column_id"] == column
    )
    from .common_samples import _FORMATION_PAGE_SIZE as size

    # Find the first page whose last key reaches the object. Duplicates can span pages.
    def fetch(page):
        return _formation_rows(
            service,
            study,
            CommonSampleRead(
                sample_ref=sample["sample_ref"],
                view="formation",
                stage="source_records",
                column_id=column,
                offset=page * size,
                limit=size,
            ),
            sample["formation"],
        )

    lo, pages = 0, (count + size - 1) // size
    hi, current = pages, None
    while lo < hi:
        mid = (lo + hi) // 2
        page = fetch(mid)
        if page[-1]["object_key"] < object_key:
            lo = mid + 1
        else:
            hi, current = mid, page
    while lo < pages:
        for row in current:
            if row["object_key"] > object_key:
                return
            if row["object_key"] == object_key:
                yield row
        lo += 1
        if lo < pages:
            current = fetch(lo)


def scope_evidence(root, sample, records):
    """Read bibliographic metadata separately from the value, its time, and any passage."""
    citations = []
    observed = []
    for column, record in records:
        info = sample["columns"][column]
        item = {
            k: record[k]
            for k in (
                "object_key",
                "source_groups",
                "observation_id",
                "raw_code",
                "value",
                "kind",
                "status",
                "location",
                "source",
                "observation_time",
                "source_notes",
                "source_works",
                "source_citations",
                "reported_scope",
                "uploaded_file",
                "execution_ref",
                "inputs",
                "exclusions",
            )
            if record.get(k) is not None and record.get(k) != []
        }
        observed.append(dict(column_id=column, measurement_id=info["measurement_id"], **item))
        for reading in (record, *record.get("inputs", [])):
            if reading.get("source_works"):
                citations.append((reading["source"], reading["source_works"]))
    return {"observations": observed, "works": cited_bibliography(root, citations)}


def _matching_notes(service, study, sample, query, columns):
    """Search all original records, including unpaired ones. A text hit implies no dependency."""
    terms = tuple(term.strip().casefold() for term in query.note_terms)
    items = []
    count = 0
    scanned = with_notes = 0
    by_field = Counter()
    stop = query.offset + query.limit
    for column in columns:
        if column not in sample["columns"]:
            raise InvalidInputError("Choose a column of this sample.")
        records = (
            records_for_object(service, study, sample, column, query.object_key)
            if query.object_key
            else formation_rows(service, study, sample, "source_records", column)
        )
        # Frozen records are grouped by object. The direct read is indexed within
        # that object and includes rows without notes, even when this search does not.
        previous, index = None, -1
        for record in records:
            scanned += 1
            key = record["object_key"]
            index = index + 1 if key == previous else 0
            previous = key
            notes = {
                k: v
                for k, v in (record.get("source_notes") or {}).items()
                if k in ("comment", "admin_comment", "source_comment", "sub_case")
                and str(v).strip()
            }
            if not notes:
                continue
            with_notes += 1
            by_field.update(notes.keys())
            if terms and not any(
                term in str(value).casefold() for term in terms for value in notes.values()
            ):
                continue
            if query.offset <= count < stop:
                items.append(
                    dict(
                        column_id=column,
                        measurement_id=sample["columns"][column]["measurement_id"],
                        object_key=record["object_key"],
                        observation_id=record.get("observation_id"),
                        status=record.get("status"),
                        raw_code=record.get("raw_code"),
                        value=record.get("value"),
                        notes=notes,
                        original_read=dict(
                            tool="exploration.sample",
                            arguments=dict(
                                sample_ref=sample["sample_ref"],
                                view="observations",
                                object_key=record["object_key"],
                                column_id=column,
                                offset=index,
                                limit=1,
                            ),
                        ),
                    )
                )
            count += 1
    return dict(
        scope="source_records_before_joint_selection",
        note_terms=query.note_terms,
        records_scanned=scanned,
        records_with_notes=with_notes,
        records_by_note_field=dict(by_field),
        total=count,
        offset=query.offset,
        next_offset=stop if stop < count else None,
        matches=items,
    )


def original_scope(service, study, sample, query):
    if not sample.get("formation") or sample.get("match_filter"):
        raise InvalidInputError("Choose a full frozen sample to look up its original observations.")
    columns = [query.column_id] if query.column_id else sorted(sample["columns"])
    if query.note_terms is not None:
        return _matching_notes(service, study, sample, query, columns)
    records = [
        (column, record)
        for column in columns
        for record in records_for_object(service, study, sample, column, query.object_key)
    ]
    stop = query.offset + query.limit
    return {
        "object_key": query.object_key,
        "total": len(records),
        "offset": query.offset,
        "next_offset": stop if stop < len(records) else None,
        **scope_evidence(service.exploration_assets().root, sample, records[query.offset : stop]),
    }


def pairing_scope(service, study, root, sample, chosen):
    # Read just the matching candidate's page, including observations on a second language axis.
    offset = chosen["candidate_index"]
    query = CommonSampleRead(
        sample_ref=sample["sample_ref"],
        view="formation",
        stage="candidate_pairs",
        offset=offset,
        limit=1,
    )
    (candidate,) = _formation_rows(service, study, query, sample["formation"])
    if candidate["society_key"] != chosen["society_key"]:
        raise InvalidInputError("Candidate and society do not identify the same observation.")
    records = [
        (column, r)
        for column, material in candidate["materials"].items()
        for r in material["records"]
    ]
    materials = {}
    for column, material in candidate["materials"].items():
        exclusions = [e["reason"] for e in candidate["exclusions"] if e["column_id"] == column]
        materials[column] = {
            "object_keys": material["object_keys"],
            "status": exclusions[0] if exclusions else "usable",
            "exclusions": exclusions,
        }
    return {
        "materials": materials,
        "candidate_read": {
            "tool": "exploration.sample",
            "arguments": query.model_dump(exclude_unset=True),
        },
        "exclusions": candidate["exclusions"],
        **scope_evidence(root, sample, records),
    }
