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
    actual_pairs: int | None = None
    query: ResearchExplorationQuery | None


class CoverageFigure(Model):
    rows: list[PairedCoverageRow]
    recommended_ref: str | None = None
    caption: str


def coverage_figure(choice, lookup, research_id):
    rows = []
    equivalent = {}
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
        facts = value.get("descriptive") or {}
        matching = facts.get("matching") or {}
        if facts.get("basis") != "language_equal_paired" or not matching.get(
            "society_collection_id"
        ):
            raise ValueError(
                "The language–society coverage figure requires paired counts with an identified society collection."
            )
        ids = facts["sample_column_ids"]
        columns = {v["column_id"]: v for v in value["variables"] if v.get("column_id")}
        copies = []
        for id_ in ids:
            column = columns.get(id_)
            if (
                column
                and column.get("adoption")
                and column.get("source_measurement")
                and column.get("scope")
            ):
                copies.append(
                    Material(
                        id=id_,
                        measurement=column["source_measurement"],
                        name=column["column_name"],
                        scope=column["scope"],
                        adoption=column["adoption"],
                        included_codes=column.get("included_codes"),
                    )
                )
        query = None
        if ids and len(copies) == len(ids):
            query = ResearchExplorationQuery(
                variables=ids,
                input_materials=copies,
                society_collection_id=matching["society_collection_id"],
                matching_language_source=matching.get("language_source"),
            )
        row = PairedCoverageRow(
            result_ref=ref,
            collection=matching["society_collection_id"],
            measurement_ids=facts["sample_variables"],
            languages=facts["language_count"],
            societies=facts["society_count"],
            contributions=facts["contribution_count"],
            actual_pairs=(facts.get("pair_coverage") or {}).get("pairs"),
            query=query,
        )
        # Pagination or switching the focal measurement does not create a new common sample.
        key = (
            (
                value.get("read_assets_id"),
                row.collection,
                matching.get("matching_id"),
                tuple(sorted(item.model_dump_json(exclude={"name"}) for item in copies)),
                row.languages,
                row.societies,
                row.contributions,
            )
            if query
            else ref
        )
        if key not in equivalent:
            equivalent[key] = ref
            rows.append(row)
        if ref == choice.recommended_ref:
            recommended = equivalent[key]
    if choice.recommended_ref and not recommended:
        raise ValueError("Recommend one of the displayed coverage receipts, or use null.")
    return CoverageFigure(rows=rows, recommended_ref=recommended, caption=choice.caption)
