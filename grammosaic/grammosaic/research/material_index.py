"""On-demand directory of saved tables. Membership and evidence stay in their source pages."""

from typing import Literal

from pydantic import Field
from sqlalchemy import JSON, func, select, true

from grammosaic.app.storage import CommonSampleRow, MemberListRow
from grammosaic.data.exploration.types import SampleMatchingBinding
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import Material


class SavedColumn(Model):
    id: str
    measurement_id: str
    name: str
    unit: str
    # A plain coverage calculation can be inspected even without a registered adoption.
    material: Material | None = None


class SavedSample(Model):
    sample_ref: str
    member_list_ref: str | None = Field(default=None, exclude_if=lambda v: v is None)
    member_list_title: str | None = Field(default=None, exclude_if=lambda v: v is None)
    columns: list[SavedColumn]
    unit: Literal["original_language", "original_society", "language_society_pair"]
    count: int
    language_count: int
    society_count: int
    exact_count: int | None = None
    exact_language_count: int | None = None
    matching: SampleMatchingBinding | None
    counterfactual: bool = False


class TableDirectory(Model):
    samples: list[SavedSample] = Field(default_factory=list)


def _summaries(session, record):
    from grammosaic.research.member_lists import list_title

    lists = {
        ref: list_title(summary["title"], summary["edition"])
        for ref, summary in session.execute(
            select(MemberListRow.ref, MemberListRow.summary).where(
                MemberListRow.research_id == record.id
            )
        )
    }
    # Pick the projection in SQL. Counts never require member pages or full category dictionaries.
    col = func.json_each(CommonSampleRow.basis, "$.columns").table_valued("key", "value")
    stmt = (
        select(
            CommonSampleRow.ref,
            CommonSampleRow.basis["counts"],
            CommonSampleRow.basis["matching"],
            CommonSampleRow.basis["selection"]["member_list_ref"].as_string(),
            CommonSampleRow.basis["unit"].as_string(),
            CommonSampleRow.basis["counterfactual"]["reason"].as_string().is_not(None),
            col.c.key,
            func.json_remove(col.c.value, "$.categories", "$.interpretations", type_=JSON),
        )
        .select_from(CommonSampleRow)
        .join(col, true())
        .where(CommonSampleRow.research_id == record.id)
        .order_by(CommonSampleRow.ref)
    )
    registered = {
        m["id"]: m for m in record.payload.get("materials", []) if not m.get("reference_only")
    }
    found = {}
    for ref, counts, matching, roster, unit, trial, key, item in session.execute(stmt):
        if ref not in found:
            exact = counts.get("exact_glottocode") or {}
            found[ref] = SavedSample(
                sample_ref=ref,
                member_list_ref=roster,
                member_list_title=lists.get(roster),
                columns=[],
                matching=matching,
                unit=unit,
                counterfactual=trial,
                exact_count=exact.get("count"),
                exact_language_count=exact.get("language_count"),
                **counts["all"],
            )
        entry = found[ref]
        saved = registered.get(key)
        adoption = item.get("adoption")
        name = saved["name"] if saved else item["name"]
        material = None
        if saved and adoption and item["scope"] is not None:
            # A working copy may temporarily narrow a saved adoption. Carry its actual scope.
            material = Material.model_validate(
                {
                    **saved,
                    "name": name,
                    "adoption": adoption,
                    "scope": item["scope"],
                    "included_codes": item.get("included_codes"),
                }
            )
        entry.columns.append(
            SavedColumn(
                id=key,
                name=name,
                measurement_id=item["measurement_id"],
                unit=item["unit"],
                material=material,
            )
        )
    return sorted(found.values(), key=lambda s: (tuple(c.name for c in s.columns), -s.count))


def table_directory(service, owner, study):
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        return TableDirectory(samples=_summaries(session, record))
