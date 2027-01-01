"""Frozen work identities and comparison of evidence for nominated predictors."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from research_data.observation_context import SOURCES, snapshot_bibliography, snapshot_observation
from research_literature.reading.citations import cited_works

from grammosaic.data.sources.foundation import source_version
from grammosaic.errors import ConflictError, NotFoundError


def provenance_read(row):
    """Issue a pinned read only for the actual native row, never for a derived value."""
    location = row.get("source_location") or row.get("location") or {}
    source = location.get("source") or {}
    if (
        location.get("table") == "observations"
        and source.get("source") in SOURCES
        and source.get("version")
        and location.get("ordinal")
        and row.get("observation_id")
    ):
        return {
            "tool": "data.connections",
            "arguments": {
                "kind": "observation",
                "source": source["source"],
                "version": source["version"],
                "ordinal": location["ordinal"],
                "observation_id": row["observation_id"],
            },
        }


def observation_detail(service, foundation, query):
    """Keep the observation, code, compiler, example and cited work at their own positions."""
    from .publication import publication_link

    with foundation.open(query.source) as reader:
        version = source_version(reader)
    if query.version and query.version != version:
        raise ConflictError("这条观察来自另一版数据库，不能用当前版本替代。")
    detail = snapshot_observation(
        foundation.root, query.source, version, query.observation_id, ordinal=query.ordinal
    )
    if detail is None:
        raise NotFoundError("未找到编号、版本和原表位置均相符的观察。")
    row = detail["observation"]
    source = {"source": query.source, "version": version}
    detail["source_location"] = {
        "source": source, "table": "observations", "ordinal": row["_source_row"]
    }
    detail["works"] = cited_bibliography(foundation.root, [(source, detail.get("source_works"))])
    if detail.get("chapter"):
        publication = publication_link(service, query.source, version, row["variable_id"])
        if publication:
            detail["chapter_read"] = {
                "tool": "literature.read",
                "arguments": {
                    "document_id": publication.document_id,
                    "identity": publication.unit_id,
                },
            }
    return {"kind": "observation", **detail}


def cited_bibliography(root, citations):
    """Resolve only keys cited by the selected rows in the same database edition."""
    works = defaultdict(set)
    for source, keys in citations:
        if keys:
            works[source["source"], source["version"]].update(keys)
    references = []
    for (source, version), keys in sorted(works.items()):
        path = snapshot_bibliography(root, source, version)
        for key, title in cited_works(path, sorted(keys)).items():
            work = dict(source=source, version=version, key=key, **title)
            if query := (title.get("doi") or title.get("title") or "").strip():
                work["catalogue_read"] = {
                    "tool": "literature.catalogue",
                    "arguments": {"query": query, "include_study": True},
                }
            references.append(work)
    return references


@dataclass(frozen=True)
class WorkTrace:
    keys: frozenset[tuple[str, str, str]]
    missing: bool

    @property
    def status(self):
        if not self.keys:
            return "undocumented"
        return "partial" if self.missing else "documented"

    def names(self):
        # A bibliography key only has meaning within its own snapshot.
        return sorted(
            json.dumps(k, ensure_ascii=False, separators=(",", ":")) if k[0] else k[2]
            for k in self.keys
        )

    def validation_links(self):
        # Purging by publication needs all required endpoints. Unknown does
        # not mean a new publication unconnected to anything in training.
        return [] if self.missing else self.names()


def work_trace(records):
    keys = set()
    missing = False
    for record in records:
        if record is None:
            missing = True
            continue
        if parents := record.get("inputs"):
            parent_trace = work_trace(parents)
            keys.update(parent_trace.keys)
            missing |= parent_trace.missing
            if not record.get("source_works") and not record.get("reported_scope"):
                continue
        source = record.get("source") or {}
        namespace = source.get("source", "")
        version = source.get("version") or "unspecified"
        native = record.get("source_works") or ()
        keys.update((namespace, version, work) for work in native)
        reported = ((record.get("reported_scope") or {}).get("work_id") or {}).get("value")
        if reported is not None and str(reported).strip():
            keys.add(("reported", version, str(reported)))
        elif not native:
            missing = True
    return WorkTrace(frozenset(keys), missing or not keys)


def _years(records):
    """Use years attached to the value. Publication years do not enter this check."""
    values = [(r.get("observation_time") or {}).get("year") for r in records]
    if not values or None in values:
        return None
    return set(values)


def timing(target, other):
    left, right = _years(target), _years(other)
    if not left or not right:
        return "undocumented"
    if len(left) > 1 or len(right) > 1:
        return "multiple_years"
    return "same_year" if left == right else "different_years"


def provenance_review(target, endpoints):
    """Keep directions of inference open for a reader of the actual source notes."""
    other = [r for e in endpoints if e["status"] == "usable" for r in e["records"]]
    a, b = work_trace(target), work_trace(other)
    if a.keys & b.keys:
        relation = "shared"
    elif a.missing or b.missing:
        relation = "undocumented"
    elif not {(s, v) for s, v, _ in a.keys}.intersection((s, v) for s, v, _ in b.keys):
        relation = "separate_catalogues"
    else:
        relation = "no_shared_key"
    return dict(works=relation, years=timing(target, other))


def coverage_review(entries):
    readings = [entry["evidence"] for entry in entries if entry["status"] == "usable"]
    return {
        field: dict(sorted(Counter(r[field] for r in readings).items()))
        for field in ("works", "years")
    }
