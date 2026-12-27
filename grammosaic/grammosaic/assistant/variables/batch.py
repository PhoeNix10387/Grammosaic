"""Source recall and publication host functions for the native assistant loop."""

from typing import Literal

from pydantic import Field

from grammosaic.app.research.contracts import Model
from grammosaic.assistant.schema import strict_schema
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.assistant.variables.discovery import publish_candidate_group
from grammosaic.assistant.variables.review import (
    CandidateDescription,
    CandidateReview,
    review_groups,
)
from grammosaic.assistant.variables.search import candidate_identity
from grammosaic.assistant.workflows.contracts import (
    CandidateGroup,
    Delivery,
    DeliveryItem,
    QueryBranch,
    SearchPlan,
)
from grammosaic.research.task_history import PENDING_SCREENING_GAP


class SearchQuery(Model):
    concept: str = Field(min_length=1, description="Complete requested property and its scope.")
    natural_language: str = Field(
        min_length=1,
        description=(
            "One coherent natural-language query for the complete concept; "
            "hypothetical measurement wording must not add qualifiers. "
            "Do not concatenate synonym queries."
        ),
    )
    keywords: str = Field(min_length=1, description="Source terminology for lexical retrieval.")


class CandidatePick(Model):
    candidate: int = Field(
        ge=1, description="Host-issued candidate number; never a copied source ID."
    )
    correspondence: Literal["direct", "adjacent"]
    applicability: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "Optional judgment for this concept. State what can be distinguished and the relevant limitation. "
            "Leave unset if suitability was not evaluated. Does not adopt the measurement."
        ),
    )


class CandidatePicks(Model):
    group: int = Field(ge=1)
    candidates: list[CandidatePick]


class Screening(Model):
    batch: str = Field(min_length=1, description="Host-issued retrieval batch identifier.")
    text: str = Field(
        min_length=1,
        description="Respond to the researcher's current request using the reviewed candidates; "
        "leave full source definitions and codes in the original cards.",
    )
    groups: list[CandidatePicks]


def persist(tools, ctx, emit, kind, data):
    if emit(kind, data) is False:
        raise ToolFailure("cancelled", "Task stopped; late discovery output discarded")


def checked_read(tools, ctx, name, arguments, *, partial=False):
    result = tools.source_read(ctx, name, arguments)
    if result.status not in {"ok", "no_matches"} and (
        not partial or result.error.code in {"cancelled", "stale_version", "internal_error"}
    ):
        raise ToolFailure(result.error.code, result.error.user_message)
    return result


def retrieval_ranking(response, limit):
    """Preserve the retrieval service's final order and actionable source matches."""
    ranked, seen = [], set()
    if response.status not in {"ok", "no_matches"}:
        return ranked
    for rank, item in enumerate((response.data or {}).get("items", []), 1):
        identity = item["measurement"]["id"]
        if not candidate_identity(identity) or identity in seen:
            continue
        seen.add(identity)
        ranked.append(
            {
                "id": identity,
                "ranks": {"retrieval": rank},
                "matches": item.get("matches", []),
                **({"ranking": item["ranking"]} if item.get("ranking") else {}),
            }
        )
        if len(ranked) == limit:
            break
    return ranked


def source_description(identity, items, correspondence="direct", applicability=None):
    item = items[identity]
    definition = item.get("definition") or item.get("card", {})
    return CandidateDescription(
        measurement_id=identity,
        correspondence=correspondence,
        applicability=applicability,
        source_summary=definition.get("definition") or definition.get("name") or identity,
    )


def pending_candidates(tools, ctx, emit, state, items):
    branches, paths, plan = state["branches"], state["paths"], state["plan"]
    # Preserve actual completed reading if screening is stopped or its response is rejected.
    pending = []
    for group, concept in enumerate(branches, 1):
        group_ids = dict.fromkeys(
            hit["id"] for path in paths if path["group"] == group for hit in path["ranking"]
        )
        pending.append(
            CandidateReview(
                concept=concept,
                candidates=[source_description(identity, items) for identity in group_ids],
            )
        )
    snapshots = review_groups(pending, state["results"])
    for snapshot in snapshots:
        snapshot.branch = branches[snapshot.branch.concept]
        snapshot.status = "partial"
        snapshot.gaps.extend(state["gaps"][snapshot.branch.concept])
        snapshot.gaps.append(PENDING_SCREENING_GAP)
        for candidate in snapshot.candidates:
            candidate.data_gaps.append("Screening pending; not yet a pushed candidate")
        publish_candidate_group(tools, ctx, emit, snapshot)
    return {
        "search_plan": plan.model_dump(),
        "candidate_groups": [snapshot.model_dump() for snapshot in snapshots],
        "text": "Candidate screening not completed; these are recalled source cards.",
        "delivery": Delivery(
            status="partial",
            items=[
                DeliveryItem(
                    id=snapshot.branch.id,
                    description=snapshot.branch.concept,
                    state="missing",
                    evidence_refs=[
                        ref for candidate in snapshot.candidates for ref in candidate.evidence_refs
                    ],
                )
                for snapshot in snapshots
            ],
        ).model_dump(),
    }


def recall_candidates(tools, ctx, question, queries, emit, *, limit=10, for_delivery=True):
    """Recall original cards and show summaries for native candidate triage."""
    tools.check(ctx)
    if not queries:
        raise ValueError("Variable discovery requires a query batch")
    unique = {}
    for value in queries:
        query = SearchQuery.model_validate(value)
        query = query.model_copy(
            update={
                key: getattr(query, key).strip()
                for key in ("concept", "natural_language", "keywords")
            }
        )
        if not all((query.concept, query.natural_language, query.keywords)):
            raise ValueError("Discovery query fields must contain non-whitespace text")
        previous = unique.get(query.concept)
        if previous is not None and previous != query:
            raise ValueError(
                f"Conflicting queries for concept {query.concept!r}; submit one coherent "
                "natural-language query and separate keywords per concept, then use another "
                "search invocation for supplementary formulations"
            )
        unique[query.concept] = query
    queries = list(unique.values())
    if not hasattr(ctx, "_discovery_batches"):
        ctx._discovery_batches = {}
    batch = f"discovery-{len(ctx._discovery_batches) + 1}"
    branches, paths, cache = {}, [], {}
    for query in queries:
        if query.concept not in branches:
            branches[query.concept] = QueryBranch(
                id=f"{batch}-search-{len(branches) + 1}",
                concept=query.concept,
                rationale="Queries for researcher review; no variable adoption or design",
                queries=[query.natural_language, query.keywords],
            )
        branch = branches[query.concept]
        branch.queries = list(
            dict.fromkeys([*branch.queries, query.natural_language, query.keywords])
        )
    plan = SearchPlan(branches=list(branches.values()))
    if for_delivery:
        persist(tools, ctx, emit, "search_plan", plan.model_dump())
    for query in queries:
        args = {
            "query": query.natural_language,
            "keywords": query.keywords,
            "rerank_query": query.concept,
            "limit": limit,
            "rerank": True,
        }
        # Concept belongs in the key: shared query text can require different reranking.
        key = ("variables.semantic", query.natural_language, query.keywords, query.concept)
        availability = getattr(tools, "known_unavailable", None)
        skip_reason = (availability(ctx) or {}).get("variables.semantic") if callable(availability) else None
        lexical_only = getattr(getattr(tools, "retrieval", None), "lexical_only", False) is True
        if not lexical_only and not skip_reason and key not in cache:
            cache[key] = checked_read(tools, ctx, "variables.semantic", args, partial=True)
        response = None if lexical_only else cache.get(key)
        lanes = [response] if response is not None else []
        errors = []
        if response is None or response.status not in {"ok", "no_matches"}:
            if response is None:
                if not lexical_only:
                    errors.append(
                        {
                            "tool": "variables.semantic",
                            "code": "service_unavailable",
                            "message": skip_reason,
                        }
                    )
            elif response.error.code != "service_unavailable":
                raise ToolFailure(response.error.code, response.error.user_message)
            # A planned keyword search is complete on its own. Preserve an unexpected outage.
            fallback_key = ("variables.keyword", query.keywords)
            if fallback_key not in cache:
                cache[fallback_key] = checked_read(
                    tools,
                    ctx,
                    "variables.keyword",
                    {"query": query.keywords, "limit": limit},
                    partial=True,
                )
            response = cache[fallback_key]
            lanes.append(response)
        paths.append(
            {
                "group": list(branches).index(query.concept) + 1,
                "natural_language": query.natural_language,
                "keywords": query.keywords,
                "retrieval_method": response.tool,
                "ranking": retrieval_ranking(response, limit),
                "source_refs": [lane.result_ref for lane in lanes],
                "errors": errors
                + [{"tool": lane.tool, **lane.error.model_dump()} for lane in lanes if lane.error],
            }
        )
        if for_delivery:
            persist(tools, ctx, emit, "search_branch", paths[-1])

    identities = list(dict.fromkeys(hit["id"] for path in paths for hit in path["ranking"]))
    state = {
        "plan": plan,
        "branches": branches,
        "paths": paths,
        "items": {},
        "numbers": {},
        "results": {},
        "gaps": {
            concept: list(
                dict.fromkeys(
                    error["tool"] + ": " + error["message"]
                    for path in paths
                    if path["group"] == number
                    for error in path["errors"]
                )
            )
            for number, concept in enumerate(branches, 1)
        },
    }
    ctx._discovery_batches[batch] = state
    if not identities:
        groups = []
        for branch in branches.values():
            gaps = state["gaps"][branch.concept]
            group = CandidateGroup(
                branch=branch, candidates=[], status="partial" if gaps else "no_matches", gaps=gaps
            )
            if for_delivery:
                publish_candidate_group(tools, ctx, emit, group)
            groups.append(group)
        result = {
            "search_plan": plan.model_dump(),
            "candidate_groups": [group.model_dump() for group in groups],
            "text": "No candidates returned; see retrieval gaps for incomplete search paths."
            if any(state["gaps"].values())
            else "No candidates were returned for the requested concepts.",
            "delivery": {
                "status": "partial" if any(state["gaps"].values()) else "complete",
                "items": [],
            },
        }

        if for_delivery:
            state["published"] = result
        return {"batch": batch, "retrieval_question": question, "candidates": [], **result}

    # Search evidence remains unread until the agent explicitly checks a selected definition.
    state["results"] = {
        result.result_ref: result.model_dump() for result in cache.values() if result.status == "ok"
    }
    items = {
        item["measurement"]["id"]: item
        for result in cache.values()
        if result.status == "ok"
        for item in result.data["items"]
        if item["measurement"]["id"] in identities
    }
    if for_delivery:
        state["pending"] = pending_candidates(tools, ctx, emit, state, items)
    numbers = {identity: index + 1 for index, identity in enumerate(identities)}
    candidates = [
        {
            "candidate": numbers[identity],
            "measurement": items[identity]["measurement"],
            "card": items[identity]["card"],
            "definition_read": {"tool": "variables.read", "arguments": {"ids": [identity]}},
        }
        for identity in identities
    ]
    # Ranking explanations and excerpts remain in immutable source evidence. Keep
    # ordering and failures here, with exact readers rather than repeating every
    # match beside the candidate card.
    screening_paths = retrieval_feedback_paths(paths, numbers)

    state.update(items=items, numbers=numbers)
    return {
        "batch": batch,
        "retrieval_question": question,
        "groups": [{"group": i, "concept": concept} for i, concept in enumerate(branches, 1)],
        "retrieval_paths": screening_paths,
        "candidates": candidates,
        "review_guidance": {
            "skill": "materials",
            "part": "discovery",
            "purpose": "Use summaries to shortlist candidates. Follow definition_read with "
            "variables.read for selected measurement IDs, to check "
            "original definitions, codes and context before classifying or adopting a candidate.",
        },
    }


def retrieval_feedback_paths(paths, numbers):
    """Project retrieval decisions while preserving full provenance on demand."""
    return [
        {
            "group": path["group"],
            "natural_language": path["natural_language"],
            "keywords": path["keywords"],
            "errors": path["errors"],
            "retrieval_method": path["retrieval_method"],
            "ranking": [
                {"candidate": numbers[hit["id"]], "ranks": hit["ranks"]} for hit in path["ranking"]
            ],
            "evidence_reads": [
                {"tool": "evidence.result", "arguments": {"result_ref": ref}}
                for ref in path["source_refs"]
            ],
        }
        for path in paths
    ]


def screening_schema():
    """Native function arguments; exact group and handle validation stays with publication."""
    return strict_schema(Screening.model_json_schema())


def publish_screening(tools, ctx, screening, emit):
    """Publish factual source cards classified by the native loop."""
    tools.check(ctx)
    selection = Screening.model_validate(screening)
    batches = getattr(ctx, "_discovery_batches", {})
    if selection.batch not in batches:
        raise ValueError("Screening refers to an unknown retrieval batch")
    state = batches[selection.batch]
    plan, branches, paths, items, numbers = (
        state[key] for key in ("plan", "branches", "paths", "items", "numbers")
    )
    # Only actual explicit reads can support a published direct correspondence.
    read_items = {}
    for result in ctx.results.values():
        if result.get("status") == "ok" and result.get("tool") in {
            "variables.read",
            "variables.source",
        }:
            # Preserve original item positions and evidence pointers; mismatched reads
            # are excluded from this batch rather than relabelled under an older hash.
            matching = [
                item
                for item in result["data"]["items"]
                if item["measurement"]["id"] in items
                and item["measurement"] == items[item["measurement"]["id"]]["measurement"]
            ]
            if matching:
                state["results"][result["result_ref"]] = result
            if result["tool"] == "variables.read":
                for item in matching:
                    read_items[item["measurement"]["id"]] = item
    items = {**items, **read_items}
    selections = {group.group: group for group in selection.groups}
    if len(selection.groups) != len(branches) or set(selections) != set(
        range(1, len(branches) + 1)
    ):
        raise ValueError("Screening must return each issued group exactly once")
    identities_by_number = {number: identity for identity, number in numbers.items()}
    reviews = []
    for number, concept in enumerate(branches, 1):
        seen, descriptions = set(), []
        for pick in selections[number].candidates:
            if pick.candidate not in identities_by_number or pick.candidate in seen:
                raise ValueError("Screening selected an unknown or duplicate candidate")
            seen.add(pick.candidate)
            identity = identities_by_number[pick.candidate]
            if pick.correspondence == "direct" and identity not in read_items:
                raise ValueError(
                    "Read the selected measurement with variables.read "
                    "before publishing a direct match"
                )
            descriptions.append(
                source_description(identity, items, pick.correspondence, pick.applicability)
            )
        reviews.append(CandidateReview(concept=concept, candidates=descriptions))
    groups = review_groups(
        reviews,
        state["results"],
        measurement_references={identity: item["measurement"] for identity, item in items.items()},
    )
    if "pending" not in state and "published" not in state:
        persist(tools, ctx, emit, "search_plan", plan.model_dump())
        for path in paths:
            persist(tools, ctx, emit, "search_branch", path)
    for group in groups:
        group.branch = branches[group.branch.concept]
        group.gaps.extend(state["gaps"][group.branch.concept])
        if state["gaps"][group.branch.concept]:
            group.status = "partial"
        for candidate in [*group.candidates, *group.adjacent_candidates]:
            candidate.matched_queries = list(
                dict.fromkeys(
                    text
                    for path in paths
                    if any(hit["id"] == candidate.measurement.id for hit in path["ranking"])
                    for text in (path["natural_language"], path["keywords"])
                )
            )
        publish_candidate_group(tools, ctx, emit, group)
    tools.check(ctx)
    delivery = Delivery(
        status="partial" if any(group.gaps for group in groups) else "complete",
        items=[
            DeliveryItem(
                id=group.branch.id,
                description=group.branch.concept,
                state="missing" if group.gaps else "fulfilled",
                evidence_refs=[
                    ref
                    for c in [*group.candidates, *group.adjacent_candidates]
                    for ref in c.evidence_refs
                ],
            )
            for group in groups
        ],
    )
    result = {
        "search_plan": plan.model_dump(),
        "candidate_groups": [group.model_dump() for group in groups],
        "delivery": delivery.model_dump(),
        "text": selection.text,
    }

    state["published"] = result
    # The UI and final delivery retain full cards; feedback points to original evidence.
    return {
        "batch": selection.batch,
        "status": "published",
        "delivery": result["delivery"],
        "text": selection.text,
        "candidate_groups": [
            {
                "branch": group["branch"],
                "status": group["status"],
                "gaps": group["gaps"],
                **{
                    lane: [
                        {
                            key: card[key]
                            for key in (
                                "measurement",
                                "name",
                                "definition_status",
                                "applicability",
                                "evidence_refs",
                            )
                        }
                        for card in group[lane]
                    ]
                    for lane in ("candidates", "adjacent_candidates")
                },
            }
            for group in result["candidate_groups"]
        ],
    }
