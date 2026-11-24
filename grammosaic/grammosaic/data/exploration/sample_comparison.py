"""Compare actual original-record support without recalculating either sample."""

from math import fsum
from typing import Literal

from pydantic import Field

from grammosaic.data.exploration.types import ExplorationVariable, SampleMatchingBinding
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model


class SampleCounts(Model):
    candidate_units: int | None
    common_units: int
    language_count: int
    society_count: int
    contribution_count: int
    total_weight: float


class SampleSupport(Model):
    read_assets_id: str | None
    model_input_id: str | None
    sample_variables: list[str]
    sample_column_ids: list[str] = Field(default_factory=list)
    columns: list[ExplorationVariable] = Field(default_factory=list)
    matching: SampleMatchingBinding | None
    counts: SampleCounts


class SampleMemberIdentity(Model):
    language_key: str | None
    society_key: str | None
    object_keys: list[str]


class SampleMemberComparison(Model):
    identity: SampleMemberIdentity
    label: str | None = None
    left_weight: float | None
    right_weight: float | None
    weight_difference: float | None
    left_reasons: dict[str, str]
    right_reasons: dict[str, str]


class SampleComparisonCounts(Model):
    left: int
    right: int
    shared: int
    left_only: int
    right_only: int
    shared_weight_changes: int


class SampleComparison(Model):
    read_assets_id: str | None
    basis: Literal["language_equal", "society_equal", "language_equal_paired"]
    left: SampleSupport
    right: SampleSupport
    counts: SampleComparisonCounts
    shared: list[SampleMemberComparison]
    left_only: list[SampleMemberComparison]
    right_only: list[SampleMemberComparison]


def compare_samples(left, right) -> SampleComparison:
    """Compare two sample reads by original keys or exact frozen language–society pairs."""
    basis = left["basis"]
    if basis != right["basis"]:
        raise InvalidInputError("Sample comparison requires the same counting basis")
    left_assets, right_assets = left.get("read_assets_id"), right.get("read_assets_id")
    paired = basis == "language_equal_paired"

    def identity(site):
        if paired:
            return site["language_key"] or "", site["society_key"] or ""
        return tuple(sorted(site["object_keys"]))

    def indexed(sample):
        candidates = {identity(site): site for site in sample["sample_sites"]}
        if len(candidates) != len(sample["sample_sites"]):
            raise InvalidInputError("Sample candidate identities must be unique")
        members = {key for key, site in candidates.items() if site["common_usable"] is True}
        by_society = {
            site["society_key"]: site
            for site in candidates.values()
            if paired and site["society_key"] is not None
        }
        return candidates, members, by_society

    left_sites, left_members, left_societies = indexed(left)
    right_sites, right_members, right_societies = indexed(right)

    def reasons(key, sites, societies, absent):
        if key in sites:
            return sites[key]["reasons"]
        if paired:
            language, society = key
            counterpart = societies.get(society)
            if counterpart is not None:
                reason = "different_fixed_pair" if counterpart["language_key"] else "no_fixed_pair"
                return {"__sample__": reason, **counterpart["reasons"]}
            language_site = sites.get((language, ""))
            if language_site is not None:
                return language_site["reasons"]
        return {"__sample__": absent}

    def compare_member(key):
        left_site, right_site = left_sites.get(key), right_sites.get(key)
        site = left_site if key in left_members else right_site
        left_weight = left_site["weight"] if key in left_members else None
        right_weight = right_site["weight"] if key in right_members else None
        return SampleMemberComparison(
            identity=SampleMemberIdentity(
                language_key=site["language_key"],
                society_key=site["society_key"],
                object_keys=[value for value in key if value],
            ),
            label=site.get("name"),
            left_weight=left_weight,
            right_weight=right_weight,
            weight_difference=(
                right_weight - left_weight
                if left_weight is not None and right_weight is not None
                else None
            ),
            left_reasons=reasons(key, left_sites, left_societies, left_absent),
            right_reasons=reasons(key, right_sites, right_societies, right_absent),
        )

    def support(sample):
        return SampleSupport(
            read_assets_id=sample.get("read_assets_id"),
            model_input_id=sample.get("model_input_id"),
            sample_variables=sample["sample_variables"],
            sample_column_ids=sample.get("sample_column_ids", sample["sample_variables"]),
            columns=sample.get("columns", []),
            matching=sample["matching"],
            counts=sample["counts"],
        )

    left_absent, right_absent = (
        "not_in_frozen_model_sample" if s.get("model_input_id") else "outside_candidate_population"
        for s in (left, right)
    )
    shared = [compare_member(key) for key in sorted(left_members & right_members)]
    left_only = [compare_member(key) for key in sorted(left_members - right_members)]
    right_only = [compare_member(key) for key in sorted(right_members - left_members)]
    return SampleComparison(
        read_assets_id=left_assets if left_assets == right_assets else None,
        basis=basis,
        left=support(left),
        right=support(right),
        counts=SampleComparisonCounts(
            left=len(left_members),
            right=len(right_members),
            shared=len(shared),
            left_only=len(left_only),
            right_only=len(right_only),
            shared_weight_changes=sum(item.weight_difference != 0 for item in shared),
        ),
        shared=shared,
        left_only=left_only,
        right_only=right_only,
    )


def sample_from_model_input(model_input):
    """Use the sealed input's actual contributions from a code file of kind model_input."""
    meta = model_input["input"]
    rows = model_input["artifacts"]["contributions.json"]["value"]
    specification, bindings = meta["specification"], meta["bindings"]
    society_keys = {row["society_object_key"] for row in rows}
    society_backed = bool(society_keys - {None})
    if society_backed and None in society_keys:
        raise InvalidInputError("A sealed input must have one contribution unit")
    matching = None
    if bindings["matching_id"] is not None:
        matching = SampleMatchingBinding(
            language_source=specification["y_id"].partition(":")[0],
            society_collection_id=specification["society_collection_id"],
            population_id=bindings["population_id"],
            matching_id=bindings["matching_id"],
            selection="frozen",
        ).model_dump(mode="json")
    sites = [
        dict(
            language_key=row["language_object_key"],
            society_key=row["society_object_key"],
            object_keys=[
                key
                for key in (row["language_object_key"], row["society_object_key"])
                if key is not None
            ],
            common_usable=True,
            weight=row["weight"],
            reasons={},
        )
        for row in rows
    ]
    return dict(
        model_input_id=meta["input_id"],
        basis="language_equal_paired" if society_backed else "language_equal",
        sample_variables=[
            specification["y_id"],
            *(term["variable_id"] for term in specification["terms"]),
        ],
        matching=matching,
        sample_sites=sites,
        counts=dict(
            candidate_units=None,
            common_units=len(rows),
            language_count=len({row["language_object_key"] for row in rows}),
            society_count=len(society_keys - {None}),
            contribution_count=len(rows),
            total_weight=fsum(row["weight"] for row in rows),
        ),
    )
