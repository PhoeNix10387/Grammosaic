"""Assistant-facing audit of saved society decisions and their alternatives."""

import json
import zlib
from collections import Counter
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import select

from grammosaic.app.storage import SampleFormationPage
from grammosaic.errors import ConflictError, InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.common_samples import materialize
from grammosaic.research.observation_scope import pairing_scope
from grammosaic.research.pairing_evidence import read_pairing_evidence


class PairingReview(Model):
    view: Literal[
        "quality",
        "evidence",
        "alternatives",
        "overview",
        "members",
        "changes",
        "differences",
        "reweighted",
        "groups",
        "impacts",
    ] = "quality"
    sample_ref: str | None = Field(
        default=None, description="Original paired sample for quality, evidence or alternatives."
    )
    scenario_ref: str | None = Field(
        default=None, description="Saved comparison for all other views."
    )
    selected_scenario: str | None = Field(
        default=None, description="One specific saved option in alternatives."
    )
    search: str | None = Field(
        default=None,
        min_length=1,
        description="Filter quality by a language or society name or original key.",
    )
    quality_group: str | None = Field(default=None, description="Page a named group from quality.")
    society_key: str | None = Field(
        default=None, description="Society from the sample, for evidence."
    )
    language_keys: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Specific languages to inspect, including unselected alternatives.",
    )
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def selection(self):
        on_sample = self.view in {"quality", "evidence", "alternatives"}
        if on_sample != bool(self.sample_ref) or on_sample == bool(self.scenario_ref):
            raise ValueError(
                "Use sample_ref for quality/evidence/alternatives, scenario_ref otherwise."
            )
        if self.selected_scenario and self.view != "alternatives":
            raise ValueError("Select a saved scenario only within alternatives.")
        if self.view == "evidence" and not self.society_key:
            raise ValueError("Select a society_key from the quality reading.")
        if self.view != "evidence" and (self.society_key or self.language_keys):
            raise ValueError("Candidate selection belongs to the evidence view.")
        if (self.quality_group or self.search) and self.view != "quality":
            raise ValueError("Use quality_group to page a group in the quality view.")
        return self


def _societies(service, study, sample_ref):
    with service.database.session() as session:
        pages = session.scalars(
            select(SampleFormationPage.rows)
            .where(
                SampleFormationPage.research_id == study,
                SampleFormationPage.sample_ref == sample_ref,
                SampleFormationPage.stage == "pairing_societies",
            )
            .order_by(SampleFormationPage.start)
        )
        for page in pages:
            yield from json.loads(zlib.decompress(page))


def _sample_review(service, owner, study, query):
    sample = materialize(service, owner, study, query.sample_ref, include_members=False)
    match = sample["matching"]
    if not match or sample["match_filter"] or not sample.get("formation"):
        raise InvalidInputError("选择保留形成过程的完整语言与社会配对样本。")
    if query.view == "evidence":
        # Only identities belonging to this frozen population can select a source reading.
        chosen = next(
            (
                r
                for r in _societies(service, study, query.sample_ref)
                if r["society_key"] == query.society_key
            ),
            None,
        )
        if chosen is None:
            raise InvalidInputError("该社会不在所选样本的候选总体中。")
        assets = service.exploration_assets()
        if assets.id != sample["read_assets_id"]:
            raise ConflictError("当前来源版本与这份样本不同。冻结的配对仍可在质量概览中查阅。")
        try:
            evidence = read_pairing_evidence(
                assets.root,
                match["matching_id"],
                query.society_key,
                language_object_ids=query.language_keys,
                offset=query.offset,
                limit=query.limit,
            )
            assets.check()
        except (KeyError, ValueError) as error:
            raise InvalidInputError(str(error)) from error
        return {
            "view": "evidence",
            "sample_ref": query.sample_ref,
            "sample_member": chosen,
            "measurement_evidence": pairing_scope(service, study, assets.root, sample, chosen),
            "offset": query.offset,
            **evidence,
        }

    counts, usable_counts, examples, page = Counter(), Counter(), {}, []
    term = (query.search or "").casefold().strip()
    usable = matched = total = 0
    for row in _societies(service, study, query.sample_ref):
        decision = row["fixed_match"] or {}
        group = decision.get("qualification") or decision.get("state") or "no_fixed_decision"
        counts[group] += 1
        matched += row["actual_correspondence"] is True
        if row["common_usable"] is True:
            usable += 1
            usable_counts[group] += 1
        if group not in examples or (
            row["common_usable"] is True and examples[group]["common_usable"] is not True
        ):
            examples[group] = row
        if term and not any(
            term in str(row.get(field) or "").casefold()
            for field in ("society_name", "language_name", "language_key", "society_key")
        ):
            continue
        if query.quality_group is None or query.quality_group == group:
            if query.offset <= total < query.offset + query.limit:
                page.append(row)
            total += 1
    expected = next(
        s["society_count"] for s in sample["formation"]["stages"] if s["stage"] == "candidate_pairs"
    )
    if expected != sum(counts.values()):
        raise ConflictError("此样本缺少完整的配对质量索引，请重新读取材料覆盖。")
    return {
        "view": "quality",
        "sample_ref": query.sample_ref,
        "matching": match,
        "society_count": expected,
        "matched_societies": matched,
        "usable_societies": usable,
        "groups": [
            {
                "group": group,
                "society_count": n,
                "jointly_usable_societies": usable_counts[group],
                "example": examples[group],
            }
            for group, n in sorted(counts.items())
        ],
        "offset": query.offset,
        "total": total,
        "rows": page,
        "next_offset": query.offset + len(page) if query.offset + len(page) < total else None,
    }


def _difference(row):
    """Small, readable projection. Original endpoints stay in the changes page."""

    def name(which):
        original = row.get(which + "_language_name")
        member = row[which].get("member") or {}
        return original or member.get("language_name") or row[which + "_language_key"]

    evidence = row["evidence"] or {}
    society = evidence.get("society") or {}
    candidate = next(iter(evidence.get("candidates", [])), {})
    return dict(
        society=row.get("society_name") or society.get("name") or row["society_key"],
        before=name("before"),
        after=name("after"),
        before_included=row["before_included"],
        before_values=(row["before"].get("member") or {}).get("values", {}),
        after_values=(row["after"].get("member") or {}).get("values", {}),
        society_region=(society.get("area_assignment") or {}).get("area"),
        language_region=(candidate.get("language", {}).get("area_assignment") or {}).get("area"),
        after_included=row["after_included"],
        basis=row["basis"],
        relationship=(row["candidate"] or {}).get("relationship"),
        distance_km=(candidate.get("geography") or {}).get("distance_km"),
        society_year=(society.get("time") or {}).get("value"),
        language_year=(candidate.get("language", {}).get("time") or {}).get("value"),
    )


def read_pairing(service, owner, study, query):
    from grammosaic.research.pairing_scenarios import PairingScenarioRead, read_scenario

    if query.view == "alternatives":
        from grammosaic.research.pairing_authority import alternatives

        return alternatives(service, owner, study, query)
    if query.sample_ref:
        return _sample_review(service, owner, study, query)
    if query.view != "impacts":
        result = read_scenario(
            service,
            owner,
            study,
            PairingScenarioRead(
                scenario_ref=query.scenario_ref,
                view="changes" if query.view == "differences" else query.view,
                offset=query.offset,
                limit=query.limit,
            ),
        )
        if query.view == "differences":
            result["view"] = "differences"
            result["items"] = [_difference(row) for row in result["items"]]
        if query.view == "overview":
            from grammosaic.research.pairing_authority import dispositions

            result = {**result, "decisions": dispositions(service, owner, study, result)}
        return result
    from grammosaic.research.pairing_impacts import trace_impacts

    overview, changes = scenario_data(service, owner, study, query.scenario_ref, "changes")
    args = (service, owner, study, overview["matching"]["matching_id"], changes)
    _, weights = scenario_data(service, owner, study, query.scenario_ref, "reweighted")
    result = trace_impacts(
        *args,
        sample_ref=overview["sample_ref"],
        scenario_ref=query.scenario_ref,
        reweighted=weights,
        offset=query.offset,
        limit=query.limit,
    )
    return {
        "view": query.view,
        "scenario_ref": query.scenario_ref,
        **result.model_dump(mode="json"),
    }


def scenario_data(service, owner, study, ref, view):
    """Materialize the selected frozen collection for internal computations only."""
    from grammosaic.research.pairing_scenarios import PairingScenarioRead, read_scenario

    def read(view, offset=0):
        return read_scenario(
            service,
            owner,
            study,
            PairingScenarioRead(scenario_ref=ref, view=view, offset=offset, limit=100),
        )

    overview = read("overview")
    offset, rows = 0, []
    while offset is not None:
        page = read(view, offset)
        rows.extend(page["items"])
        offset = page["next_offset"]
    return overview, rows
