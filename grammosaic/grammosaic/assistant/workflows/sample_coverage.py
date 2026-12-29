"""A published joint-coverage figure reads counts and adopted columns from saved evidence."""

from pydantic import Field

from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Material, ResearchExplorationQuery


class CoverageChoice(Model):
    result_refs: list[str] = Field(
        min_length=1, description="Relevant saved exploration.read receipts, in reading order."
    )
    recommended_ref: str | None = None
    caption: str = Field(
        min_length=1,
        description="Explain the proposed comparison and what part of the research question it leaves open, in the user's language.",
    )


class PairedCoverageRow(Model):
    result_ref: str
    collection: str
    measurement_ids: list[str]
    languages: int
    societies: int
    contributions: int
    actual_pairs: int
    member_list_title: str | None = None
    query: ResearchExplorationQuery


class CoverageFigure(Model):
    rows: list[PairedCoverageRow]
    recommended_ref: str | None = None
    caption: str


def coverage_figure(choice, lookup, research_id):
    by_sample = {}
    recommended = None
    for ref in dict.fromkeys(choice.result_refs):
        receipt = lookup(ref) or {}
        if (
            receipt.get("research_id") != research_id
            or receipt.get("tool") != "exploration.read"
            or receipt.get("status") != "ok"
        ):
            raise ValueError(
                "Choose a successful joint exploration.read receipt from this research."
            )
        value = receipt["data"]["value"]
        facts = value["descriptive"]
        if facts["basis"] != "language_equal_paired" or not facts.get("sample_ref"):
            raise ValueError("Choose a frozen joint language–society sample for this figure.")

        # The sample already identifies the members, column versions and pairing decisions.
        # Another page of a read can be recommended without duplicating the row.
        sample = facts["sample_ref"]
        if sample not in by_sample:
            by_sample[sample] = _coverage_row(ref, value)
        if ref == choice.recommended_ref:
            recommended = by_sample[sample].result_ref
    if choice.recommended_ref and not recommended:
        raise ValueError("Recommend one of the displayed coverage receipts, or use null.")
    return CoverageFigure(
        rows=list(by_sample.values()), recommended_ref=recommended, caption=choice.caption
    )


def _coverage_row(ref, value):
    facts = value["descriptive"]
    ids = facts["sample_column_ids"]
    columns = {v["column_id"]: v for v in value["variables"]}
    copies = [
        Material(
            id=key,
            measurement=columns[key]["source_measurement"],
            name=columns[key]["column_name"],
            scope=columns[key]["scope"],
            adoption=columns[key]["adoption"],
            included_codes=columns[key].get("included_codes"),
        )
        for key in ids
    ]
    matching = facts["matching"]
    roster = value.get("member_list") or {}
    # Preserve an implicit collection or matching source as implicit. Turning it
    # into an explicit choice changes the identity of the reopened sample.
    query = ResearchExplorationQuery(
        variables=ids,
        input_materials=copies,
        society_collection_id=value["query"].get("society_collection_id"),
        matching_language_source=value["query"].get("matching_language_source"),
        pairing_from=matching.get("reused_from"),
        member_list_ref=roster.get("ref"),
    )
    return PairedCoverageRow(
        result_ref=ref,
        collection=matching["society_collection_id"],
        measurement_ids=facts["sample_variables"],
        languages=facts["language_count"],
        societies=facts["society_count"],
        contributions=facts["contribution_count"],
        actual_pairs=facts["pair_coverage"]["pairs"],
        member_list_title=roster.get("title"),
        query=query,
    )
