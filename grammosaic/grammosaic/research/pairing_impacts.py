"""Trace a saved pairing change to matching mounted bytes and declared calculation inputs."""

import hashlib
import json
from typing import Literal

from sqlalchemy import select

from grammosaic.errors import AssetChangedError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.analyses import owner_of
from grammosaic.research.evidence_parts import SampleReading
from grammosaic.research.pairing_dependencies import mounted_weights, review_rows
from grammosaic.storage.workspace import CodeRunRow


class PairChange(Model):
    society_key: str
    before_language_key: str | None
    after_language_key: str | None


def _changes(rows):
    return [
        change
        for row in rows
        if (
            change := PairChange.model_validate({key: row[key] for key in PairChange.model_fields})
        ).before_language_key
        != change.after_language_key
    ]


ARCHIVE_ERRORS = (OSError, ValueError, TypeError, KeyError, AssetChangedError)


class WeightChange(Model):
    language_key: str
    society_key: str
    before: float
    after: float


class CodeMountImpact(Model):
    name: str
    sha256: str
    source: Literal["baseline_sample", "scenario"]
    reference: str
    status: Literal[
        "changed_pairs_mounted",
        "changed_weights_mounted",
        "changed_links_mounted",
        "scenario_mounted",
        "unreadable_archive",
    ]
    pair_changes: list[PairChange]
    reweighted: list[WeightChange]
    declared_outputs: list[str]


class CodeImpact(Model):
    analysis_id: str | None
    run_id: str
    mounts: list[CodeMountImpact]


class PairingCodeImpacts(Model):
    run_count: int
    offset: int
    next_offset: int | None
    runs: list[CodeImpact]


def _present_changes(value, kind, changes):
    """Return only link identities actually exposed by a projection."""
    if kind == "prediction_frame":
        from grammosaic.data.observation_units import SOCIETY

        if value.get("unit") == SOCIETY:
            # A missing auxiliary does not imply that the link was missing.
            links = {
                (language, row["object_key"])
                for row in value["rows"]
                for language in row["linked_languages"] or (None,)
            }
        else:
            links = {
                (row["language"], row["society"])
                for row in value["rows"]
                if row.get("society") is not None
            }
    elif "rows" in value:
        links = {(row["language_key"], row["society_key"]) for row in value["rows"]}
    else:
        links = {(row["language_key"], row["society_key"]) for row in value["members"]}
        links.update(
            (r["language_key"], r["society_key"]) for r in value.get("removed_members", ())
        )
    return [
        change for change in changes if (change.before_language_key, change.society_key) in links
    ]


def _changed_weights(value, members, exact):
    """Compare the bytes of this mount to the same allocation on the revised peers."""
    reading = SampleReading.model_validate(
        value.get("sample_reading") or {"weighting": value["weighting"]}
    )
    for name in ("members", "removed_members"):
        if not value.get(name):
            continue
        after = mounted_weights(members, reading, exact and name == "members")
        for member in value[name]:
            language, society = member["language_key"], member["society_key"]
            weight = after.get((language, society))
            if weight is not None and member["weight"] != weight:
                yield WeightChange(
                    language_key=language,
                    society_key=society,
                    before=member["weight"],
                    after=weight,
                )


def _code_mount(
    service,
    research_id,
    run_id,
    item,
    changes,
    matching_id,
    sample_ref,
    scenario_ref,
    peers,
    declared,
):
    from grammosaic.research.code import _root, _safe_file

    provenance = item.get("provenance") or {}
    matching = provenance.get("matching") or {}
    kind = item.get("kind")
    if kind not in {"common_sample", "phylogeny", "prediction_frame", "pairing_scenario"}:
        return None
    frozen = provenance.get("sample_ref")
    if not frozen or frozen.removesuffix("/exact_glottocode") != sample_ref:
        return None
    audit = "audit" in (provenance.get("sample_reading") or {})
    # The other projections seal the same immutable sample reference without
    # copying the matching inventory into each file.
    paired = kind == "pairing_scenario" or (kind == "common_sample" and not audit)
    if (paired or matching) and matching.get("matching_id") != matching_id:
        return None
    trial = provenance.get("scenario_ref")
    if trial:
        if trial != scenario_ref:
            return None
        reference, source = trial, "scenario"
    elif kind == "pairing_scenario":
        return None
    else:
        reference, source = frozen, "baseline_sample"
    name, checksum = item["name"], item["sha256"]
    mounted_pairs = []
    reweighted = []
    try:
        data = _safe_file(_root(service, research_id, run_id) / "files", name).read_bytes()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("Saved mounted file checksum differs")
        value = json.loads(data)
        overview = value.get("overview", value)
        if (
            overview["sample_ref"] != frozen
            or overview.get("scenario_ref") != trial
            or (paired and overview["matching"]["matching_id"] != matching_id)
        ):
            raise ValueError("Saved file and frozen sample or scenario binding differ")
        if source == "scenario":
            status = "scenario_mounted"
        else:
            mounted_pairs = _present_changes(value, kind, changes)
            if value.get("weighting") in {"equal_language", "equal_language_within_group"}:
                reweighted = list(_changed_weights(value, peers, frozen != sample_ref))
            if not mounted_pairs and not reweighted:
                return None
            if not mounted_pairs:
                status = "changed_weights_mounted"
            elif audit or kind == "prediction_frame":
                status = "changed_links_mounted"
            else:
                status = "changed_pairs_mounted"
    except (*ARCHIVE_ERRORS, NotFoundError):
        status = "unreadable_archive"
    return CodeMountImpact(
        name=name,
        sha256=checksum,
        source=source,
        reference=reference,
        status=status,
        pair_changes=mounted_pairs,
        reweighted=reweighted,
        declared_outputs=sorted({use["output"] for use in declared if use["name"] == name}),
    )


def trace_impacts(
    service,
    owner,
    research_id,
    baseline_matching_id,
    changes,
    *,
    sample_ref,
    scenario_ref,
    offset=0,
    limit=20,
):
    """Identify mounted bytes for succeeded runs; membership cannot prove script consumption."""
    from grammosaic.research.code_basis import declarations

    changes = _changes(changes)
    if not baseline_matching_id or not sample_ref or offset < 0 or limit < 1:
        raise ValueError(
            "Frozen matching and sample identities and a valid impact page are required"
        )
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        peers = [
            row
            for row in review_rows(session, research_id, scenario_ref, "review_members")
            if row["in_scenario"]
        ]
        candidates = [
            (
                owner_of(record, "code_run_ids", run.id),
                run.id,
                run.resolved_files,
                declarations(run),
            )
            for run in session.execute(
                select(
                    CodeRunRow.id,
                    CodeRunRow.payload["status"].as_string().label("status"),
                    CodeRunRow.payload["resolved_files"].label("resolved_files"),
                    CodeRunRow.payload["artifacts"].label("artifacts"),
                    CodeRunRow.payload["science_choices"].label("science_choices"),
                    CodeRunRow.payload["assessment"]["unit"].as_string().label("assessment"),
                )
                .where(
                    CodeRunRow.research_id == research_id,
                    CodeRunRow.payload["status"].as_string() == "succeeded",
                )
                .order_by(CodeRunRow.id)
            ).mappings()
        ]
    mounts_by_run = []
    for analysis_id, run_id, files, declared in candidates:
        mounts = [
            impact
            for item in files or ()
            if (
                impact := _code_mount(
                    service,
                    research_id,
                    run_id,
                    item,
                    changes,
                    baseline_matching_id,
                    sample_ref,
                    scenario_ref,
                    peers,
                    declared,
                )
            )
            is not None
        ]
        if mounts:
            mounts_by_run.append(CodeImpact(analysis_id=analysis_id, run_id=run_id, mounts=mounts))
    return PairingCodeImpacts(
        run_count=len(mounts_by_run),
        offset=offset,
        next_offset=offset + limit if offset + limit < len(mounts_by_run) else None,
        runs=mounts_by_run[offset : offset + limit],
    )
