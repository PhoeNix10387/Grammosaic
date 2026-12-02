"""Optional joint predictive checks on saved inputs; never prepares or fits."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

import numpy as np
from research_methods import execution as storage
from research_methods.models.binary.execution import RUNNER as BINARY_RUNNER
from research_methods.models.binary.posterior import (
    posterior_probability_draws,
    read_shared_posterior,
)
from research_methods.models.binary.predictive import (
    shared_language_replications,
    summarize_predictive_review,
)
from research_methods.models.binary.predictive_types import (
    LANGUAGE_BERNOULLI_REPLICATION_LAW,
    PredictiveReview,
)

from grammosaic.modeling.methods import relationship_runtime as source_binding

from .additive_contracts import frozen_specification
from .additive_service import read_input, read_result
from .relationship_types import PredictiveStatus

RUNNER = BINARY_RUNNER.with_name("predictive_draws.R")


def read_predictive_status(
    directory, *, kind, expected_input_id, expected_result_id=None
) -> PredictiveStatus:
    """Read attached execution state only; never read draws or re-enter result views."""
    state, _ = _read_predictive_execution(
        directory,
        kind=kind,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    return _status(state)


def _status(state) -> PredictiveStatus:
    if state is None:
        return "not_performed"
    return "running" if state["status"] == "starting" else state["status"]


def _read_predictive_execution(directory, *, kind, expected_input_id, expected_result_id=None):
    if kind not in {"prior", "posterior"} or (kind == "posterior") != (
        expected_result_id is not None
    ):
        raise ValueError("Predictive kind requires its original input/result binding")
    directory = Path(directory)
    state_path = directory / "state.json"
    request_path = directory / "request.json"
    has_state = state_path.is_file()
    if not has_state and not request_path.is_file():
        return None, None
    request = json.loads(request_path.read_text())
    if (
        not isinstance(request, dict)
        or not {"expected_input_id", "expected_result_id", "kind", "result_directory"}
        <= request.keys()
        or request.get("expected_input_id") != expected_input_id
        or request.get("expected_result_id") != expected_result_id
        or request.get("kind") != kind
    ):
        raise ValueError("Predictive check input/result binding differs or is incomplete")
    if not has_state:
        return None, request
    state = json.loads(state_path.read_text())
    if (
        not isinstance(state, dict)
        or not {"input_id", "result_id", "status"} <= state.keys()
        or state["input_id"] != expected_input_id
        or state["result_id"] != expected_result_id
    ):
        raise ValueError("Predictive check input/result binding differs or is incomplete")
    # The saved path is execution provenance. Callers verify the original
    # result identity separately, so relocated artifacts remain readable.
    if state["status"] not in {"starting", "running", "complete", "failed", "stopped"}:
        raise ValueError("Invalid predictive execution status")
    return state, request


def interrupt_predictive_check(directory, *, reason, **binding):
    """Recover an owned check whose worker has been terminated."""
    state, _ = _read_predictive_execution(directory, **binding)
    if state is not None and state["status"] in {"starting", "running"}:
        storage.save(
            Path(directory) / "state.json", {**state, "status": "stopped", "reason": reason}
        )
    return state is not None and state["status"] == "complete"


def calculate_predictive_review(
    input_directory,
    output_directory,
    *,
    kind,
    expected_input_id,
    result_directory=None,
    expected_result_id=None,
    draws=None,
    seed=20261013,
    stop_requested=lambda: False,
    on_process_started=None,
    overview_projection=None,
) -> PredictiveReview:
    """Host owns execution intent and ownership; stop registration uses existing guard."""
    if kind not in {"prior", "posterior"}:
        raise ValueError("Expected prior or posterior check")
    if kind == "posterior" and draws is not None:
        raise ValueError("Posterior checks use all saved joint draws; do not specify draws")
    if kind == "prior":
        draws = 300 if draws is None else draws
        if type(draws) is not int or not 1 <= draws <= 2000:
            raise ValueError("Expected 1–2000 joint draws")
    if type(seed) is not int or not 1 <= seed < 2**31:
        raise ValueError("Expected a positive R-compatible seed")
    input_directory = Path(input_directory)
    meta = read_input(input_directory, expected_input_id=expected_input_id)
    observation_model = frozen_specification(meta["specification"]).observation_model
    law = LANGUAGE_BERNOULLI_REPLICATION_LAW
    rows = json.loads((input_directory / "contributions.json").read_text())
    if kind == "posterior":
        if result_directory is None or not expected_result_id:
            raise ValueError("Posterior check requires its original fitted result")
        fitted_result = read_result(
            result_directory,
            expected_input_id=expected_input_id,
            expected_result_id=expected_result_id,
        )
        if stop_requested():
            raise InterruptedError("Predictive check stopped before posterior material reads")
        material = read_shared_posterior(
            result_directory,
            input_id=expected_input_id,
            binding=fitted_result.joint_posterior,
            contributions=rows,
            specification=meta["specification"],
        )
        draws = material["draws"]
    elif result_directory is not None or expected_result_id is not None:
        raise ValueError("Prior check does not bind a fitted result")
    output_directory = Path(output_directory)
    if output_directory.resolve() in {
        input_directory.resolve(),
        *([Path(result_directory).resolve()] if result_directory else []),
    }:
        raise ValueError("Predictive output must not overwrite its input or fitted result")
    request = dict(
        kind=kind,
        expected_input_id=expected_input_id,
        result_directory=str(Path(result_directory).resolve()) if result_directory else None,
        expected_result_id=expected_result_id,
        draws=draws,
        seed=seed,
        replication_law=law,
        replication_version="v1",
    )
    if output_directory.exists():
        request_path = output_directory / "request.json"
        state_path = output_directory / "state.json"
        if request_path.exists():
            if json.loads(request_path.read_text()) != request:
                raise ValueError("Predictive output belongs to a different request")
            if state_path.exists():
                status = json.loads(state_path.read_text())["status"]
                if status == "complete":
                    return read_predictive_review(
                        output_directory,
                        expected_input_id=expected_input_id,
                        expected_result_id=expected_result_id,
                    )
                if status not in {"failed", "stopped"}:
                    raise ValueError("Predictive calculation is already active")
        elif any(path.name != "request.json.tmp" for path in output_directory.iterdir()):
            raise ValueError("Predictive output is missing its original request")
    if stop_requested():
        raise InterruptedError("Predictive check stopped before numerical reads")
    output_directory.mkdir(parents=True, exist_ok=True)
    storage.save(output_directory / "request.json", request)
    state = dict(status="starting", input_id=expected_input_id, result_id=expected_result_id)
    storage.save(output_directory / "state.json", state)
    try:
        if kind == "posterior":
            raw = posterior_probability_draws(
                material,
                contributions=rows,
                seed=seed,
                result_id=expected_result_id,
                binding=fitted_result.joint_posterior,
            )
            from research_methods import posterior as shared_draws
            from research_methods.models.binary import posterior, predictive

            raw["sampling"]["consumer_code"] = {
                "research_methods/posterior.py": storage.digest(Path(shared_draws.__file__)),
                "research_methods/predictive.py": storage.digest(
                    source_binding.code_path("research_methods/predictive.py")
                ),
                "grammosaic/modeling/methods/predictive_service.py": storage.digest(Path(__file__)),
                "research_methods/models/binary/posterior.py": storage.digest(
                    Path(posterior.__file__)
                ),
                "research_methods/models/binary/predictive.py": storage.digest(
                    Path(predictive.__file__)
                ),
            }
            raw["actual_priors"] = dict(
                fixed=meta["backend"]["fixed"],
                category_blocks=meta["backend"]["category_blocks"],
                dependency=meta["specification"]["parameters"],
                family=meta["specification"].get("family_heterogeneity"),
            )
            storage.save(output_directory / "probability-draws.json", raw)
        else:
            storage.run_r(
                kind,
                input_directory,
                output_directory,
                runner=RUNNER,
                stop_requested=stop_requested,
                state=state,
                on_process_started=on_process_started,
            )
            raw = json.loads((output_directory / "probability-draws.json").read_text())
        if (
            raw["input_id"] != expected_input_id
            or raw["result_id"] != expected_result_id
            or raw["phase"] != kind
            or raw["seed"] != seed
            or raw["observation_model"] != observation_model
            or raw["draws"] != draws
            or not raw["complete_joint"]
            or set(raw["component_coverage"])
            != (
                {"fixed"}
                | ({"phylogeny"} if meta["specification"]["parameters"]["phylogeny"] else set())
                | ({"spatial"} if meta["specification"]["parameters"]["spatial"] else set())
                | ({"family"} if meta["specification"].get("family_heterogeneity") else set())
            )
        ):
            raise ValueError("Joint draws differ from requested model/bindings")
        replications = shared_language_replications(rows, raw["probabilities"], seed=seed)
        nominal = {
            term["variable_id"]: [row["values"][term["variable_id"]] for row in rows]
            for term in meta["terms"]
            if term["kind"] in {"nominal", "ordinal"}
        }
        review = summarize_predictive_review(
            kind=kind,
            input_id=expected_input_id,
            result_id=expected_result_id,
            contributions=rows,
            probability_draws=raw["probabilities"],
            replication_law=law,
            replication_version="v1",
            components=("fixed",)
            + (("phylogeny",) if meta["specification"]["parameters"]["phylogeny"] else ())
            + (("space",) if meta["specification"]["parameters"]["spatial"] else ())
            + (("family",) if meta["specification"].get("family_heterogeneity") else ()),
            seed=seed,
            draw_count=draws,
            replicated_language_y=replications,
            nominal_terms=nominal,
            **_summary_inputs(input_directory, meta, rows),
            stop_requested=stop_requested,
            provenance={
                "sampling": raw["sampling"],
                "actual_priors": raw["actual_priors"],
                "conditioning": raw["conditioning"],
                "runtime": raw["runtime"],
                "bindings": meta["bindings"],
                "interpretation": "关系模型的语言 Bernoulli 生成机制；不等于区间已校准。",
            },
        )
        if stop_requested():
            raise InterruptedError("Predictive check stopped before saving")
        storage.save(output_directory / "review.json", review.model_dump(mode="json"))
        if overview_projection is not None:
            _review_overview(
                output_directory, [kind, expected_input_id, expected_result_id], request, overview_projection
            )
        state.update(status="complete")
        storage.save(output_directory / "state.json", state)
        return review
    except BaseException as error:
        state.update(
            status="stopped"
            if isinstance(error, (InterruptedError, KeyboardInterrupt))
            else "failed",
            reason=str(error),
        )
        storage.save(output_directory / "state.json", state)
        raise


def _review_overview(directory, expected, request, projection):
    """Pin the exact published inode. Legacy reviews build the sidecar on first access."""

    directory = Path(directory)
    source = directory / "review.json"
    cache = directory / "assistant-overview-v1.json"
    stat = source.stat()
    binding = [*expected, request["draws"], request["seed"], request["replication_law"],
               request["replication_version"]]
    signature = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
    if cache.exists():
        saved = json.loads(cache.read_bytes())
        if saved["signature"] == signature and saved["binding"] == binding:
            return saved["overview"]
    # Link before reading: replacement of review.json cannot mix two editions.
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        copy = Path(staging) / "review"
        os.link(source, copy)
        stat = copy.stat()
        signature = [stat.st_ino, stat.st_size, stat.st_mtime_ns]
        raw = copy.read_bytes()
        review = PredictiveReview.model_validate_json(raw)
        if [review.kind, review.input_id, review.result_id, review.draw_count, review.seed,
            review.replication_law, review.replication_version] != binding:
            raise ValueError("Predictive overview differs from its saved request")
        edition = hashlib.sha256(raw).hexdigest()
        pinned = directory / ("review-" + edition + ".json")
        try:
            os.link(copy, pinned)
        except FileExistsError:
            if pinned.stat().st_ino != stat.st_ino and storage.digest(pinned) != edition:
                raise ValueError("Predictive review edition changed")
    value = projection(
        {"value": review.model_dump(mode="json"), "kind": review.kind}, "@PPC"
    )
    value["edition"] = edition
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as stream:
        try:
            json.dump({"signature": signature, "binding": binding, "overview": value}, stream)
            stream.close()
            os.replace(stream.name, cache)
        finally:
            Path(stream.name).unlink(missing_ok=True)
    return value


def read_predictive_overview(
    directory, *, projection, kind, expected_input_id, expected_result_id=None
):
    state, request = _read_predictive_execution(
        directory, kind=kind, expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    status = _status(state)
    if status != "complete":
        return status, None
    return status, _review_overview(
        directory, [kind, expected_input_id, expected_result_id], request, projection
    )


def read_predictive_edition(directory, edition, kind, input_id, result_id):
    if not re.fullmatch(r"[0-9a-f]{64}", edition):
        raise ValueError("Invalid predictive edition")
    raw = (Path(directory) / ("review-" + edition + ".json")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != edition:
        raise ValueError("Predictive edition changed")
    value = json.loads(raw)
    if (value["kind"], value["input_id"], value["result_id"]) != (kind, input_id, result_id):
        raise ValueError("Predictive edition binding differs")
    return value


def read_predictive_review(directory, *, expected_input_id, expected_result_id=None):
    """Read only the check attached to the supplied original input/result."""
    _, value = read_saved_predictive(
        directory,
        kind="prior" if expected_result_id is None else "posterior",
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    if value is None:
        raise ValueError("Predictive check is incomplete")
    return value


def read_saved_predictive(
    directory, *, kind, expected_input_id, expected_result_id=None
) -> tuple[PredictiveStatus, PredictiveReview | None]:
    """Read execution status and, when committed, its original predictive values."""
    state, request = _read_predictive_execution(
        directory,
        kind=kind,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
    )
    status = _status(state)
    if status != "complete":
        return status, None
    value = PredictiveReview.model_validate_json((Path(directory) / "review.json").read_bytes())
    if (
        value.kind != request["kind"]
        or value.input_id != request["expected_input_id"]
        or value.result_id != request["expected_result_id"]
        or value.draw_count != request["draws"]
        or value.seed != request["seed"]
        or value.replication_law != request["replication_law"]
        or value.replication_version != request["replication_version"]
    ):
        raise ValueError("Predictive summary differs from its saved calculation request")
    return status, value


def _summary_inputs(input_directory, meta, rows):
    """Only the original frozen input files may define new checks."""
    from grammosaic.data.measurements.models import MeasurementDefinition

    definitions = [
        MeasurementDefinition.model_validate(value)
        for value in json.loads((Path(input_directory) / "codebooks.json").read_text())
    ]
    units = {value.id: value.value_domain.unit for value in definitions}
    labels = {
        value.id: {str(category.code): category.label for category in value.value_domain.categories}
        for value in definitions
    }
    continuous = {
        term["variable_id"]: dict(
            values=[row["values"][term["variable_id"]] for row in rows],
            transform=term.get("transform", "identity"),
            unit=units.get(term["variable_id"]),
        )
        for term in meta["terms"]
        if term["kind"] == "continuous"
    }
    path = Path(input_directory) / "phylogeny_basis.mtx"
    basis = None
    if path.is_file():
        from scipy.io import mmread

        basis = mmread(path, spmatrix=True).tocsr()
    return dict(continuous_terms=continuous, phylogeny_basis=basis, nominal_labels=labels)


def derive_saved_predictive_summaries(
    input_directory,
    directory,
    *,
    expected_input_id,
    expected_result_id=None,
    stop_requested=lambda: False,
) -> PredictiveReview:
    """Explicitly save new summaries from existing shared Y; no draws are regenerated."""
    from research_methods.models.binary.predictive_summaries import derive_checks

    directory = Path(directory)
    review = read_predictive_review(
        directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
    )
    meta = read_input(input_directory, expected_input_id=expected_input_id)
    rows = json.loads((Path(input_directory) / "contributions.json").read_text())
    if rows != list(review.contributions):
        raise ValueError("Saved predictive contributions differ from original frozen input")
    if review.replicated_language_y is None:
        raise ValueError("Saved predictive review has no replicated language responses")
    if stop_requested():
        raise InterruptedError("Predictive summary derivation stopped")
    checks = derive_checks(
        review, **_summary_inputs(input_directory, meta, rows), stop_requested=stop_requested
    )
    provenance = dict(review.provenance)
    provenance["check_summaries"] = dict(
        status="computed",
        source="saved_replicated_language_y",
        version="fixed-design-v1",
        input_id=review.input_id,
        result_id=review.result_id,
        draw_count=review.draw_count,
    )
    from research_methods.models.binary.predictive import predictive_distribution

    groups = tuple(
        group.model_copy(
            update={
                "event_fraction": predictive_distribution(
                    np.asarray(group.event_fraction.draws), group.event_fraction.observed
                )
            }
        )
        for group in review.groups
    )
    updated = review.model_copy(
        update={"checks": checks, "groups": groups, "provenance": provenance}
    )
    if stop_requested():
        raise InterruptedError("Predictive summary derivation stopped before saving")
    storage.save(directory / "review.json", updated.model_dump(mode="json"))
    return updated
