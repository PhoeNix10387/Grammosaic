"""Join factual source descriptions to original issued variable cards."""

from typing import Literal

from pydantic import Field

from grammosaic.app.research.contracts import Model
from grammosaic.assistant.variables.discovery import definition
from grammosaic.assistant.variables.search import candidate_identity
from grammosaic.assistant.workflows.contracts import Candidate, CandidateGroup, QueryBranch


class CandidateDescription(Model):
    applicability: str | None = Field(default=None, min_length=1, description=(
        "If assessed, say which distinction this measurement supports for this question "
        "and where it falls short. Leave unset when only reporting a search hit."
    ))
    measurement_id: str = Field(min_length=1)
    source_summary: str = Field(
        min_length=1,
        description="Brief factual restatement of the issued definition/codes, not suitability "
        "advice. With an unread search hit describe only visible metadata; do not infer sample "
        "coverage, missing-value handling, equivalence or research usefulness. "
        "Preserve tied, mixed and unknown categories; never infer a single dominant "
        "value just from the variable title. Keep this to the measured fact; original codes "
        "are already supplied in the source definition. If quoting numeric bands, "
        "keep exact labels "
        "without assuming equal widths. Absent code numbers are not missing observations.",
    )
    correspondence: Literal["direct", "adjacent"] = Field(
        default="direct",
        description="Choose AFTER stating the source fact. Compare it to this group's full "
        "requested property/object: another marking domain, secondary instead of main "
        "activity, or a different property is adjacent. A source only mentioning the same "
        "object does not directly measure the requested property. This is retrieval "
        "correspondence, not suitability or adoption.",
    )


class CandidateReview(Model):
    concept: str = Field(
        min_length=1,
        description="One of the constructs explicitly requested by the user. "
        "Create a separate group for each; adjacency is relative to this group's concept.",
    )
    candidates: list[CandidateDescription] = Field(
        default_factory=list,
        description="Default cards measuring the named construct itself. Do not mix in a "
        "different construct, component, historical change or general contextual feature.",
    )
    adjacent_candidates: list[CandidateDescription] = Field(
        default_factory=list,
        description="Separate, optional nearby constructs from issued search hits. Leave their "
        "definitions unexpanded unless requested; describe only visible source metadata. "
        "Another construct explicitly requested by the user needs its own direct group, "
        "not this list. This is correspondence, not suitability or researcher selection.",
    )


def issued_candidates(results, *, measurement_references=None):
    """Prefer complete reads; search-only cards retain their actual unread status."""
    issued = {}
    for result in results.values():
        if result.get("status") != "ok" or result["tool"] not in {
            "variables.keyword",
            "variables.semantic",
            "variables.read",
        }:
            continue
        read = result["tool"] == "variables.read"
        items = result["data"]["items"]
        for index, item in enumerate(items):
            identity = item["measurement"]["id"]
            if measurement_references is not None and item[
                "measurement"
            ] != measurement_references.get(identity):
                continue
            if not candidate_identity(identity):
                continue
            query = result.get("input", {}).get("query")
            if identity in issued:
                query = query or issued[identity][3]
                if issued[identity][2]:
                    continue
            pointer = f"/data/items/{index}"
            issued[identity] = (
                item,
                result["result_ref"] + "#" + pointer,
                read,
                query,
            )
    return issued


def read_definition_sources(results):
    """Locate actually read defining sections without copying or rewriting source text."""
    references = {}
    for result in results.values():
        if result.get("status") != "ok" or result.get("tool") != "variables.source":
            continue
        for index, item in enumerate(result["data"]["items"]):
            details = item["source_details"]
            section = details.get("section")
            document = details.get("document")
            body = section or document
            if not body or not body.get("text", "").strip():
                continue
            linked = {link["section_id"] for link in details.get("links", [])}
            sections = [section] if section else details.get("sections", [])
            if not any(
                part["section_id"] in linked
                and part.get("content_role") in {"definition", "coding"}
                for part in sections
            ):
                continue
            measurement = item["measurement"]
            key = (measurement["id"], measurement["sha256"])
            pointer = "section" if section else "document"
            ref = f"{result['result_ref']}#/data/items/{index}/source_details/{pointer}"
            if ref not in references.setdefault(key, []):
                references[key].append(ref)
    return references


def review_groups(reviews, results, *, measurement_references=None):
    issued = issued_candidates(results, measurement_references=measurement_references)
    source_reads = read_definition_sources(results)
    groups = []
    concepts = set()
    for index, review in enumerate(reviews):
        if review.concept in concepts:
            raise ValueError("Duplicate candidate concept")
        concepts.add(review.concept)
        seen, candidates, adjacent, queries = set(), [], [], []
        for description in [*review.candidates, *review.adjacent_candidates]:
            identity = description.measurement_id
            if identity not in issued or identity in seen:
                raise ValueError("Candidate must be a unique issued measurement from the discovery catalogue")
            seen.add(identity)
            item, ref, read, query = issued[identity]
            card = item.get("card", {}) if not read else {}
            source_definition = item["definition"] if read else None
            name = (
                source_definition["name"]
                if read
                else card.get("name") or card.get("parameter", {}).get("Name") or identity
            )
            description_text = (
                (source_definition.get("definition") or "") if read else definition(card)
            )
            source_refs = source_reads.get(
                (item["measurement"]["id"], item["measurement"]["sha256"]), []
            )
            destination = (
                candidates
                if description in review.candidates and description.correspondence == "direct"
                else adjacent
            )
            destination.append(
                Candidate(
                    measurement=item["measurement"],
                    name=name,
                    database=identity.partition(":")[0],
                    unit=source_definition["observation_unit"]
                    if read
                    else (
                        card.get("observation_unit")
                        or card.get("object_kind")
                        or card.get("unit_of_record")
                        or "Source unit not specified"
                    ),
                    definition=description_text,
                    card=card,
                    measurement_definition=source_definition,
                    measurement_ref=item.get("measurement_ref"),
                    interpretations=item.get("interpretations", []),
                    interpretation_refs=item.get("interpretation_refs", []),
                    source_summary=description.source_summary,
                    match_note=(f"Requested concept: {review.concept}; source field: {name}."),
                    data_gaps=([] if read else ["Full definition unread"])
                    + (
                        []
                        if not read or description_text.strip() or source_refs
                        else ["Source definition not provided"]
                    ),
                    evidence_refs=[ref, *source_refs],
                    definition_status=(
                        "source_text" if source_refs else "unread" if not read
                        else "definition" if description_text.strip() else "codes_only"
                    ),
                    applicability=description.applicability,
                    read_status="read" if read else "unread",
                    matched_queries=[query] if query else [],
                )
            )
            if query and query not in queries:
                queries.append(query)
        gaps = []
        for candidate in candidates:
            if not candidate.data_gaps:
                continue
            domain = candidate.measurement_definition.value_domain if candidate.measurement_definition else None
            # An inspected codebook or declared measurement unit can describe the
            # source without a separate prose definition. Keep the provenance
            # note on the candidate; it is not an unfinished discovery operation.
            if domain and (domain.unit or domain.categories and all(
                category.label or category.description for category in domain.categories
            )):
                continue
            gaps.extend(f"{gap}: {candidate.measurement.id}" for gap in candidate.data_gaps)
        groups.append(
            CandidateGroup(
                branch=QueryBranch(
                    id=f"review-{index + 1}",
                    concept=review.concept,
                    rationale="Factual source inventory; no assessment or selection",
                    queries=queries or [review.concept],
                ),
                candidates=candidates,
                adjacent_candidates=adjacent,
                status="partial" if gaps else ("available" if candidates or adjacent else "no_matches"),
                gaps=gaps,
            )
        )
    return groups
