"""Selections made in the article, independent of the archive of available materials."""

from sqlalchemy import JSON, func, select

from grammosaic.research.report_content import located_parts, part_field
from grammosaic.storage.workspace import ReportRow

_PRODUCT_KINDS = ("artifact", "visualization")


def selected_products(document):
    """Keep every occurrence. Deduplicate bytes or destinations only at their point of use."""
    for _, part in located_parts(document):
        if part_field(part, "kind") in _PRODUCT_KINDS:
            yield part


def _citation_fields(value):
    for field in ("basis", "scope_basis"):
        yield field
        yield func.json_extract(value, "$." + field)
    for field in (
        "evidence_refs", "source_refs", "result_refs", "comparison_refs", "judgment_uses",
    ):
        yield field
        yield func.json(func.coalesce(func.json_extract(value, "$." + field), "[]"))


def report_blocks(*, products_only=False):
    """Rebuild just the addresses for located_parts, without paragraph text or table cells."""
    blocks = func.json_each(ReportRow.payload, "$.materials.narrative.blocks").table_valued("value")
    value = blocks.c.value
    keys = ("kind", "id", "run_id", "name", "visualization_id")
    if products_only:
        keys += ("reading", "object_keys", "caption")
    fields = [
        item
        for key in keys
        for item in (key, func.json_extract(value, "$." + key))
    ]
    if not products_only:
        claims = func.json_each(value, "$.claims").table_valued("value")
        claim = func.json_object(
            "id", func.json_extract(claims.c.value, "$.id"), *_citation_fields(claims.c.value)
        )
        sentences = (
            select(func.json_group_array(claim)).select_from(claims).correlate(blocks)
            .scalar_subquery()
        )
        fields.extend((*_citation_fields(value), "claims", func.json(sentences)))
    query = (
        select(func.json_group_array(func.json_object(*fields), type_=JSON))
        .select_from(blocks)
        .correlate(ReportRow)
    )
    if products_only:
        query = query.where(func.json_extract(value, "$.kind").in_(_PRODUCT_KINDS))
    return query.scalar_subquery().label("blocks")
