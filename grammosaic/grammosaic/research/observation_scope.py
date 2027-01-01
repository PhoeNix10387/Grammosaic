"""Read original scope and citations at a frozen observation, independently of adoption."""

from collections import Counter
from math import fsum

from grammosaic.errors import InvalidInputError

from .common_samples import (
    CommonSampleRead,
    _formation_rows,
    formation_rows,
    member_source_positions,
)
from .source_review import cited_bibliography, provenance_read, work_trace


def records_for_object(service, study, sample, column, object_key, *, roster=False):
    """Both source rows and enumerated objects are sorted by the original key."""
    if column not in sample["columns"]:
        raise InvalidInputError("Choose a column of this sample.")
    stage_name = "enumerated_population" if roster else "source_records"
    count = next(
        stage["count"]
        for stage in sample["formation"]["stages"]
        if stage["stage"] == stage_name and stage["column_id"] == column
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
                stage=stage_name,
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
                "label",
                "glottocode",
                "family_name",
                "family_root",
                "source_groups",
                "observation_id",
                "raw_code",
                "raw_value",
                "value",
                "kind",
                "status",
                "physical_state",
                "semantic",
                "support",
                "semantic_reason",
                "known_information",
                "unresolved_information",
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
        if action := provenance_read(record):
            item["provenance_read"] = action
        if item.get("inputs"):
            item["inputs"] = [
                {**entry, "provenance_read": action}
                if (action := provenance_read(entry)) else entry
                for entry in item["inputs"]
            ]
        observed.append(dict(column_id=column, measurement_id=info["measurement_id"], **item))
        for reading in (record, *record.get("inputs", [])):
            if reading.get("source_works"):
                citations.append((reading["source"], reading["source_works"]))
    return {"observations": observed, "works": cited_bibliography(root, citations)}


def _notes(record):
    return {
        k: v
        for k, v in (record.get("source_notes") or {}).items()
        if k in ("comment", "admin_comment", "source_comment", "sub_case")
        and v is not None
        and str(v).strip()
    }


def _selected(service, sample, query, records, scanned):
    """Count distinct records across the selection. Resolve titles only for this page."""
    fields = Counter()
    works = Counter()
    missing = 0
    for _, record in records:
        fields.update(_notes(record).keys())
        trace = work_trace([record])
        works.update(trace.keys)
        missing += trace.missing
    stop = query.offset + query.limit
    evidence = scope_evidence(
        service.exploration_assets().root, sample, records[query.offset : stop]
    )
    for work in evidence["works"]:
        work["observations_in_selection"] = works[work["source"], work["version"], work["key"]]
    return dict(
        records_scanned=scanned,
        records_by_note_field=dict(fields),
        records_with_incomplete_sources=missing,
        work_keys=len(works),
        shared_work_keys=sum(n > 1 for n in works.values()),
        total=len(records),
        offset=query.offset,
        next_offset=stop if stop < len(records) else None,
        **evidence,
    )


def cell_observations(service, owner, study, sample, query, members):
    """Resolve the two frozen axes of the numerator, retaining repeated member counts."""
    axes = sample["sample_reading"]["axes"]
    positions = {}
    for member in members:
        for axis in axes:
            index = member.get("source_positions", {}).get(axis)
            if index is None:
                raise InvalidInputError(
                    "Cannot identify a unique original observation for this cell."
                )
            identity = member["object_keys"][axis], member["observation_ids"][axis]
            if positions.setdefault((axis, index), identity) != identity:
                raise InvalidInputError(
                    "Conflicting observation identities at one source position."
                )
    rows = member_source_positions(service, owner, study, sample["sample_ref"], positions)
    records = []
    commented = set()
    for position, identity in positions.items():
        row = rows.get(position)
        if not row or (row["object_key"], row.get("observation_id")) != identity:
            raise InvalidInputError("A frozen observation does not match its member.")
        records.append((position[0], row))
        if "comment" in _notes(row):
            commented.add(position)
    return dict(
        scope="selected_cell",
        members=len(members),
        members_with_comment=sum(
            any((axis, m["source_positions"][axis]) in commented for axis in axes) for m in members
        ),
        **_selected(service, sample, query, records, len(records)),
    )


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
            notes = _notes(record)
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


def _object_path(service, study, sample, column, key, members):
    """Separate an absent endpoint from an enumerated object with no record."""
    row = next(records_for_object(service, study, sample, column, key, roster=True), None)
    if row is None:
        return {"column_id": column, "in_roster": False}
    indices = row["member_indices"]
    contributions = [
        {
            "member_index": index,
            "language_key": members[index]["language_key"],
            "society_key": members[index]["society_key"],
            "weight": members[index]["weight"],
        }
        for index in indices
    ]
    path = dict(
        column_id=column,
        in_roster=True,
        records=len(row["records"]),
        eligible=not row["exclusions"],
        column_exclusions=[c["reason"] for c in row["exclusions"]],
        contributions=contributions,
        total_weight=fsum(item["weight"] for item in contributions),
    )
    if sites := row.get("candidate_indices"):
        path["candidates_read"] = dict(
            tool="exploration.diagnose",
            arguments=dict(
                sample_ref=sample["sample_ref"], view="members", audit={"site_indices": sites}
            ),
        )
    return path


def original_scope(service, study, sample, query, *, members=None):
    if not sample.get("formation") or sample.get("match_filter"):
        raise InvalidInputError("Choose a full frozen sample to look up its original observations.")
    columns = [query.column_id] if query.column_id else sorted(sample["columns"])
    if query.observation_ids:
        column = query.column_id
        if column not in sample["columns"]:
            raise InvalidInputError("Choose a column of this sample.")
        wanted = set(query.observation_ids)
        found = {}
        scanned = 0
        for row in formation_rows(service, study, sample, "source_records", column):
            scanned += 1
            key = row.get("observation_id")
            if key in wanted:
                if key in found:
                    raise InvalidInputError("Ambiguous observation ID in this column.")
                found[key] = row
        if wanted != found.keys():
            raise InvalidInputError("Some observation IDs do not belong to this column.")
        records = [(column, found[key]) for key in query.observation_ids]
        return dict(
            scope="source_records_before_joint_selection",
            **_selected(service, sample, query, records, scanned),
        )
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
        **(
            {"object_paths": [
                _object_path(service, study, sample, col, query.object_key, members)
                for col in columns
            ]}
            if members is not None else {}
        ),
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
