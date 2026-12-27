"""Compare actual original-record support without recalculating either sample."""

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


def support_counts(left, right):
    """Same membership accounting for keyed codings and native sample sites."""
    shared = left.keys() & right.keys()
    return SampleComparisonCounts(
        left=len(left),
        right=len(right),
        shared=len(shared),
        left_only=len(left) - len(shared),
        right_only=len(right) - len(shared),
        shared_weight_changes=sum(left[k] != right[k] for k in shared),
    )


class SampleComparison(Model):
    read_assets_id: str | None
    basis: Literal["language_equal", "society_equal", "language_equal_paired"]
    left: SampleSupport
    right: SampleSupport
    counts: SampleComparisonCounts
    shared: list[SampleMemberComparison]
    left_only: list[SampleMemberComparison]
    right_only: list[SampleMemberComparison]


def _language_sources(sample):
    """The live reader supplies object origins. Saved sites have source-qualified keys."""
    if "object_sources" in sample:
        return sample["object_sources"]
    return {
        key: key.partition(":")[0]
        for site in sample["sample_sites"]
        for key in site["object_keys"]
        if ":" in key
    }


def compare_samples(left, right) -> SampleComparison:
    """Compare two sample reads by original keys or exact frozen language–society pairs."""
    basis = left["basis"]
    if basis != right["basis"]:
        raise InvalidInputError("Sample comparison requires the same counting basis")
    left_assets, right_assets = left.get("read_assets_id"), right.get("read_assets_id")
    paired = basis == "language_equal_paired"
    language_only = basis == "language_equal"
    left_origins = _language_sources(left) if language_only else {}
    right_origins = _language_sources(right) if language_only else {}
    common_sources = set(left_origins.values()) & set(right_origins.values())

    def identities(site, origins, side, binding):
        if paired:
            yield (
                binding["language_source"],
                binding["society_collection_id"],
                site["language_key"] or "",
                site["society_key"] or "",
            )
            return
        objects = sorted(set(site["object_keys"]))
        if not language_only:
            yield tuple(objects)
            return
        projected = tuple((origins[k], k) for k in objects if origins.get(k) in common_sources)
        if not projected:
            # Unrelated local IDs can have the same spelling. Keep each side's own count.
            yield (side, *objects)
            return
        if site["common_usable"] is True and len({s for s, _ in projected}) < len(projected):
            raise InvalidInputError("A member projects to several objects in the same source.")
        if len(common_sources) == 1:
            # A rejected join can explain losses of several same-code originals. It
            # cannot contribute those objects as multiple members.
            for source, key in projected:
                yield ("shared", source, key)
        else:
            yield ("shared", *projected)

    def indexed(sample, origins, side):
        if paired and not sample["matching"]:
            raise InvalidInputError("A fixed-pair comparison requires each matching source.")
        candidates = {}
        for site in sample["sample_sites"]:
            for key in identities(site, origins, side, sample["matching"]):
                if key in candidates:
                    raise InvalidInputError("Sample candidate identities must be unique")
                candidates[key] = site
        members = {key for key, site in candidates.items() if site["common_usable"] is True}
        by_society = {
            (sample["matching"]["society_collection_id"], site["society_key"]): site
            for site in candidates.values()
            if paired and site["society_key"] is not None
        }
        return candidates, members, by_society

    left_sites, left_members, left_societies = indexed(left, left_origins, "left")
    right_sites, right_members, right_societies = indexed(right, right_origins, "right")

    def reasons(key, sites, societies):
        if key in sites:
            return sites[key]["reasons"]
        if paired:
            source, collection, language, society = key
            counterpart = societies.get((collection, society))
            if counterpart is not None:
                reason = "different_fixed_pair" if counterpart["language_key"] else "no_fixed_pair"
                return {"__sample__": reason, **counterpart["reasons"]}
            language_site = sites.get((source, collection, language, ""))
            if language_site is not None:
                return language_site["reasons"]
        return {"__sample__": "outside_candidate_population"}

    def compare_member(key):
        left_site, right_site = left_sites.get(key), right_sites.get(key)
        site = left_site if key in left_members else right_site
        objects = set(site["object_keys"])
        language = site["language_key"]
        if language_only and key in left_members and key in right_members:
            objects.update(right_site["object_keys"])
            if len(common_sources) == 1:
                language = key[-1]
                if left_site["language_key"] != language and right_site["language_key"] == language:
                    site = right_site
        left_weight = left_site["weight"] if key in left_members else None
        right_weight = right_site["weight"] if key in right_members else None
        return SampleMemberComparison(
            identity=SampleMemberIdentity(
                language_key=language,
                society_key=site["society_key"],
                object_keys=[language, site["society_key"]] if paired else sorted(objects),
            ),
            label=site.get("name"),
            left_weight=left_weight,
            right_weight=right_weight,
            weight_difference=(
                right_weight - left_weight
                if left_weight is not None and right_weight is not None
                else None
            ),
            left_reasons=reasons(key, left_sites, left_societies),
            right_reasons=reasons(key, right_sites, right_societies),
        )

    def support(sample):
        return SampleSupport(
            read_assets_id=sample.get("read_assets_id"),
            sample_variables=sample["sample_variables"],
            sample_column_ids=sample.get("sample_column_ids", sample["sample_variables"]),
            columns=sample.get("columns", []),
            matching=sample["matching"],
            counts=sample["counts"],
        )

    shared = [compare_member(key) for key in sorted(left_members & right_members)]
    left_only = [compare_member(key) for key in sorted(left_members - right_members)]
    right_only = [compare_member(key) for key in sorted(right_members - left_members)]
    return SampleComparison(
        read_assets_id=left_assets if left_assets == right_assets else None,
        basis=basis,
        left=support(left),
        right=support(right),
        counts=support_counts(
            {k: left_sites[k]["weight"] for k in left_members},
            {k: right_sites[k]["weight"] for k in right_members},
        ),
        shared=shared,
        left_only=left_only,
        right_only=right_only,
    )
