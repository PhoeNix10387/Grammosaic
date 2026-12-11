"""Follow changes in a comparison scenario back to owned, frozen model inputs."""

import hashlib
import json
from collections import defaultdict
from typing import Literal

from sqlalchemy import select

from grammosaic.app.storage import (
    CodeRunRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
)
from grammosaic.errors import AssetChangedError, NotFoundError
from grammosaic.modeling.methods import additive_service
from grammosaic.platform.contracts import Model
from grammosaic.research.analyses import owner_of


class PairChange(Model):
    society_key: str
    before_language_key: str | None
    after_language_key: str | None


class PairImpact(PairChange):
    prior_use: Literal[
        "included", "candidate_only", "wide_only", "language_only", "no_pair_evidence"
    ]
    after_status: Literal["removed", "requires_new_preparation"]
    wide_record_ids: list[str]
    exclusion_reasons: list[str]
    original_weight: float | None = None


class ResultLink(Model):
    result_id: str
    run_id: str
    content_result_id: str
    status: Literal["uses_original_input", "unreadable_archive"]


class InputImpact(Model):
    analysis_id: str | None
    relationship_plan_id: str
    input_job_id: str
    input_id: str | None
    preparation_id: str | None
    status: Literal[
        "includes_changed_pair", "pair_seen_outside_fit", "no_pair_evidence", "unreadable_archive"
    ]
    pair_changes: list[PairImpact]
    results: list[ResultLink]


class PairingImpacts(Model):
    baseline_matching_id: str
    changed_pair_count: int
    checked_input_count: int
    different_matching_count: int
    included_input_count: int
    input_count: int
    offset: int
    next_offset: int | None
    inputs: list[InputImpact]


def _changes(rows):
    return [
        change
        for row in rows
        if (
            change := PairChange.model_validate({key: row[key] for key in PairChange.model_fields})
        ).before_language_key
        != change.after_language_key
    ]


def _snapshot(service, owner, research_id):
    """Get complete published bindings, including archived plan revisions."""
    from grammosaic.app.relationships.published import published_result_matches

    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        jobs = list(
            session.scalars(
                select(RelationshipJobRow)
                .where(RelationshipJobRow.research_id == research_id)
                .order_by(RelationshipJobRow.id)
            )
        )
        plans = {
            plan.id
            for plan in session.scalars(
                select(RelationshipPlanRow).where(RelationshipPlanRow.research_id == research_id)
            )
        }
        results = defaultdict(list)
        for run in jobs:
            handle = run.payload.get("result_handle")
            if run.plan_id not in plans or run.kind != "run" or not handle:
                continue
            result = session.get(RelationshipResultRow, handle)
            if result is None or not published_result_matches(session, run, result):
                continue
            key = (run.plan_id, result.payload["input_job_id"], result.payload["input_id"])
            results[key].append((run.id, run.binding, result.id, result.payload))

        return [
            (
                owner_of(record, "relationship_plan_ids", job.plan_id),
                job.id,
                job.plan_id,
                job.payload,
                job.binding,
                results[(job.plan_id, job.id, job.payload.get("input_id"))],
            )
            for job in jobs
            if job.plan_id in plans and job.kind == "input" and job.status == "ready"
        ]


ARCHIVE_ERRORS = (OSError, ValueError, TypeError, KeyError, AssetChangedError)


def _membership(directory, meta, pairs):
    """Read the two preceding denominators only for changes missing from the fitted input."""
    matching_rows = defaultdict(dict)
    if not pairs or not meta.get("sample_formation"):
        return matching_rows
    for stage in ("candidates", "wide_rows"):
        count = next(s["count"] for s in meta["sample_formation"]["stages"] if s["stage"] == stage)
        if not count:
            continue
        page = additive_service.read_sample_membership(
            directory, expected_input_id=meta["input_id"], stage=stage, offset=0, limit=count
        )
        for row in page.rows:
            key = (row.language_object_key, row.society_object_key)
            if key in pairs:
                matching_rows[key].setdefault(stage, []).append(row)
    return matching_rows


def _pair_impacts(directory, meta, changes):
    included = {
        (row["language_object_key"], row["society_object_key"]): row
        for row in meta["sample_members"]
    }
    language_only = not any(society is not None for _, society in included)
    before_pairs = {
        (change.before_language_key, change.society_key)
        for change in changes
        if change.before_language_key is not None
    }
    preceding = (
        _membership(directory, meta, before_pairs - included.keys()) if not language_only else {}
    )
    impacts = []
    for change in changes:
        key = (change.before_language_key, change.society_key)
        fitted, rows, reasons = included.get(key), [], []
        if fitted is not None:
            prior_use, rows = "included", fitted["wide_record_ids"]
        elif key in preceding:
            stages = preceding[key]
            prior_use = "candidate_only" if "candidates" in stages else "wide_only"
            members = stages.get("candidates") or stages["wide_rows"]
            rows = list(
                dict.fromkeys(identity for row in members for identity in row.wide_record_ids)
            )
            reasons = sorted(
                {
                    f"{item.variable_id}:{item.reason}" if item.variable_id else item.reason
                    for row in members
                    for item in row.exclusions
                }
            )
        else:
            prior_use = "language_only" if language_only else "no_pair_evidence"
        impacts.append(
            PairImpact(
                **change.model_dump(),
                prior_use=prior_use,
                after_status="removed"
                if change.after_language_key is None
                else "requires_new_preparation",
                wide_record_ids=rows,
                exclusion_reasons=reasons,
                original_weight=fitted["weight"] if fitted is not None else None,
            )
        )
    return impacts


def _result_links(relationships, input_id, input_directory, published):
    links = []
    for run_id, binding, result_id, payload in published:
        content_result_id = payload["content_result_id"]
        status = "unreadable_archive"
        try:
            if relationships._path(binding["input_directory"]) != input_directory:
                raise ValueError("Published result references a different frozen input directory")
            additive_service.read_result_probability_binding(
                relationships._path(binding["directory"]),
                expected_input_id=input_id,
                expected_result_id=content_result_id,
            )
            status = "uses_original_input"
        except ARCHIVE_ERRORS:
            pass
        links.append(
            ResultLink(
                result_id=result_id,
                run_id=run_id,
                content_result_id=content_result_id,
                status=status,
            )
        )
    return links


def trace_impacts(
    service, owner, research_id, baseline_matching_id, changes, *, offset=0, limit=20
):
    """Report observed prior membership. A new endpoint requires preparing a new input."""
    changes = _changes(changes)
    if not baseline_matching_id or offset < 0 or limit < 1:
        raise ValueError("A frozen matching identity and valid impact page are required")
    owned = _snapshot(service, owner, research_id)
    inputs, different_matching = [], 0
    for analysis_id, job_id, plan_id, payload, binding, published in owned if changes else ():
        relationships = service.relationships
        input_id = payload.get("input_id")
        plan = binding.get("plan", {})
        identity = dict(
            analysis_id=analysis_id,
            relationship_plan_id=plan_id,
            input_job_id=job_id,
            input_id=input_id,
            preparation_id=plan.get("preparation", {}).get("source_preparation_id"),
        )
        try:
            directory = relationships._path(binding["directory"])
            meta = additive_service.read_input(
                directory, expected_input_id=input_id, for_comparison_scores=True
            )
            relationships.check_input_binding(meta, plan)
            if meta["bindings"]["matching_id"] != baseline_matching_id:
                different_matching += 1
                continue
            impacts = _pair_impacts(directory, meta, changes)
        except ARCHIVE_ERRORS:
            inputs.append(
                InputImpact(**identity, status="unreadable_archive", pair_changes=[], results=[])
            )
            continue
        if any(pair.prior_use == "included" for pair in impacts):
            status = "includes_changed_pair"
        elif any(pair.prior_use in {"candidate_only", "wide_only"} for pair in impacts):
            status = "pair_seen_outside_fit"
        else:
            status = "no_pair_evidence"
        inputs.append(
            InputImpact(
                **identity,
                status=status,
                pair_changes=impacts,
                results=_result_links(relationships, input_id, directory, published),
            )
        )
    # Place proved dependencies first, then retained evidence outside the fitted denominator.
    priority = (
        "includes_changed_pair",
        "pair_seen_outside_fit",
        "no_pair_evidence",
        "unreadable_archive",
    )
    inputs.sort(key=lambda item: priority.index(item.status))
    return PairingImpacts(
        baseline_matching_id=baseline_matching_id,
        changed_pair_count=len(changes),
        checked_input_count=len(owned) if changes else 0,
        different_matching_count=different_matching,
        included_input_count=sum(item.status == "includes_changed_pair" for item in inputs),
        input_count=len(inputs),
        offset=offset,
        next_offset=offset + limit if offset + limit < len(inputs) else None,
        inputs=inputs[offset : offset + limit],
    )


class CodeMountImpact(Model):
    name: str
    sha256: str
    source: Literal["baseline_sample", "scenario"]
    reference: str
    status: Literal["changed_pairs_mounted", "scenario_mounted", "unreadable_archive"]
    pair_changes: list[PairChange]


class CodeImpact(Model):
    analysis_id: str | None
    run_id: str
    mounts: list[CodeMountImpact]


class PairingCodeImpacts(Model):
    run_count: int
    offset: int
    next_offset: int | None
    runs: list[CodeImpact]


def _code_mount(service, run_id, item, changes, matching_id, sample_ref, scenario_ref):
    from grammosaic.research.code import _root, _safe_file

    provenance = item.get("provenance") or {}
    matching = provenance.get("matching") or {}
    if matching.get("matching_id") != matching_id:
        return None
    if item.get("kind") == "common_sample":
        reference = provenance.get("sample_ref")
        if not reference or reference.removesuffix("/exact_glottocode") != sample_ref:
            return None
        source = "baseline_sample"
    elif (
        item.get("kind") == "pairing_scenario"
        and scenario_ref
        and provenance.get("scenario_ref") == scenario_ref
        and provenance.get("sample_ref") == sample_ref
    ):
        reference, source = scenario_ref, "scenario"
    else:
        return None
    name, checksum = item["name"], item["sha256"]
    mounted_pairs = []
    try:
        data = _safe_file(_root(service, run_id) / "files", name).read_bytes()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("Saved mounted file checksum differs")
        value = json.loads(data)
        if source == "scenario":
            overview = value.get("overview", value)
            if (
                overview["scenario_ref"] != reference
                or overview["sample_ref"] != sample_ref
                or overview["matching"]["matching_id"] != matching_id
            ):
                raise ValueError("Saved scenario file reference differs")
            status = "scenario_mounted"
        else:
            if value["sample_ref"] != reference or value["matching"]["matching_id"] != matching_id:
                raise ValueError("Saved common sample file reference differs")
            keys = {(member["language_key"], member["society_key"]) for member in value["members"]}
            mounted_pairs = [
                change
                for change in changes
                if change.before_language_key is not None
                and (change.before_language_key, change.society_key) in keys
            ]
            if not mounted_pairs:
                return None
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
    )


def trace_code_impacts(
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
    changes = _changes(changes)
    if not baseline_matching_id or not sample_ref or offset < 0 or limit < 1:
        raise ValueError(
            "Frozen matching and sample identities and a valid impact page are required"
        )
    with service.database.session() as session:
        record = service.owned(session, owner, research_id)
        candidates = [
            (owner_of(record, "code_run_ids", run_id), run_id, files)
            for run_id, files in session.execute(
                select(CodeRunRow.id, CodeRunRow.payload["resolved_files"])
                .where(
                    CodeRunRow.research_id == research_id,
                    CodeRunRow.payload["status"].as_string() == "succeeded",
                )
                .order_by(CodeRunRow.id)
            )
        ]
    mounts_by_run = []
    for analysis_id, run_id, files in candidates:
        mounts = [
            impact
            for item in files or ()
            if (
                impact := _code_mount(
                    service, run_id, item, changes, baseline_matching_id, sample_ref, scenario_ref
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
