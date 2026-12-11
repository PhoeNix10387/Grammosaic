"""v3 complete-sample freezing, guarded INLA execution and source-linked saved reading.

All execution authorization and account/research ownership stay in the host. These
functions never prepare a new cross-source package, mutate a catalog or refit on reads.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import JsonValue
from research_methods import execution as storage
from research_methods.models.binary import execution as binary_execution
from research_methods.models.binary.execution import backend_definition
from research_methods.models.binary.posterior import PosteriorBinding, read_shared_posterior
from scipy.io import mmread

from grammosaic.data.measurements.models import (
    ExecutionInput,
    Interpretation,
    MeasurementDefinition,
)
from grammosaic.data.measurements.store import content_reference
from grammosaic.data.samples.frozen_groups import within_groups
from grammosaic.data.samples.frozen_review import FrozenPreparationReader
from grammosaic.data.samples.frozen_review_types import ReviewModel
from grammosaic.data.samples.measurement_metadata import numeric_measurement
from grammosaic.modeling.methods import additive_contracts as c
from grammosaic.modeling.methods import relationship_runtime as source_binding
from grammosaic.modeling.methods.additive_support import (
    CORE_FILES,
    collect_support,
    resolved_terms,
)
from grammosaic.modeling.methods.additive_support import review_support as review_support
from grammosaic.modeling.methods.relationship_types import (
    LIMITS,
    ArtifactLocation,
    ContributionSources,
    _category,
    _source,
)

from .loo import (
    LOOAvailability,
    LOOSummary,
    SavedLOO,
    read_loo,
    validate_loo_sample,
)
from .loo import calculate_loo as calculate_loo
from .sample_formation import (
    MEMBERSHIP_FILE,
    SampleFormationSummary,
    build_membership,
    read_membership_page,
    write_membership,
)

parse_specification = c.parse_specification
RUNNER = binary_execution.RUNNER
CODE_FILES = tuple(
    dict.fromkeys(
        (
            "grammosaic/modeling/methods/relationship_runtime.py",
            "research_methods/dependence/phylogeny.py",
            "research_methods/dependence/components.R",
            "research_methods/execution.py",
            "research_methods/models/binary/execution.py",
            "grammosaic/data/samples/phylogeny.py",
            *CORE_FILES,
            "grammosaic/modeling/methods/additive_service.py",
            "research_methods/models/binary/r/additive_runner.R",
            "research_methods/models/binary/r/language_projection.R",
            "research_methods/models/binary/r/family_heterogeneity.R",
            "research_methods/models/binary/family_decomposition.py",
            "research_methods/models/binary/r/loo.R",
            "research_methods/models/binary/posterior.py",
            "research_methods/posterior.py",
            "research_methods/models/binary/decomposition_results.py",
            "research_methods/models/binary/probability_types.py",
            "research_methods/models/binary/probabilities.py",
            "research_methods/models/binary/r/predictive_joint.R",
        )
    )
)
INPUT_FILES = {
    "input.json",
    "codebooks.json",
    "contributions.json",
    "candidate-rows.json",
    "data.csv",
    "design.mtx",
    "prior_kernel_precision.mtx",
    "constraints.mtx",
    "phylogeny_basis.mtx",
    "phylogeny.json",
    "prepared.rds",
    "prepared-summary.json",
    "mesh.json",
    "spatial_projection.mtx",
    "design-audit.json",
    "full-tree-leaf-families.json",
}


def required_input_files(specification):
    spec = c.parse_specification(specification)
    files = INPUT_FILES - {
        "phylogeny_basis.mtx",
        "phylogeny.json",
        "full-tree-leaf-families.json",
        "mesh.json",
        "spatial_projection.mtx",
    }
    if spec.parameters.phylogeny is not None:
        files |= {"phylogeny_basis.mtx", "phylogeny.json", "full-tree-leaf-families.json"}
    if spec.parameters.spatial is not None:
        files |= {"mesh.json", "spatial_projection.mtx"}
    return files


RESULT_FILES = {
    "result.json",
    "authorization.json",
    "input-summary.json",
    "input-manifest.json",
    "input-contributions.json",
    "fit.rds",
    "weights-audit.json",
    "model-audit.json",
    "progress.json",
}
_INPUT_CODEBOOK_FILES = {"input.json", "codebooks.json"}
_INPUT_SUMMARY_FILES = _INPUT_CODEBOOK_FILES | {"contributions.json"}
_RESULT_SUMMARY_FILES = RESULT_FILES - {"fit.rds", "progress.json"}


def _freeze_files(output, reader, facts, bm, families):
    """Write reviewed domain facts; this alone cannot seal a ready numerical input."""
    spec, preview = facts["specification"], facts["preview"]
    selected = [spec.y_id, *[t.variable_id for t in spec.terms]]
    formation, members = build_membership(
        reader,
        selected,
        facts["wide_dispositions"],
        facts["rows"],
        needs_social=facts["needs_social"],
    )
    derived_products = {
        variable_id: dict(
            **product.model_dump(mode="json", exclude={"definition", "observations"}),
            source=dict(
                source_preparation_id=reader.source.id,
                artifact="preparation",
                pointer="/derived_products/" + variable_id.replace("~", "~0").replace("/", "~1"),
                catalog_context_id=None,
            ),
        )
        for variable_id, product in getattr(reader.source, "derived_products", {}).items()
        if variable_id in selected
    }
    metadata = dict(
        version=c.INPUT_VERSION,
        contract=c.CONTRACT,
        specification=spec.model_dump(mode="json"),
        derived_products=derived_products,
        variable_sources={
            v.description.id: dict(
                database=v.source_reference.database,
                source_version=v.source_reference.source_version,
            )
            for v in reader.source.variables
            if v.description.id in selected
        },
        measurement_readings={
            v.description.id: dict(
                measurement_ref=content_reference(v.description).model_dump(mode="json"),
                interpretations=[value.model_dump(mode="json") for value in v.interpretations],
                interpretation_refs=[
                    content_reference(value).model_dump(mode="json") for value in v.interpretations
                ],
            )
            for v in reader.source.variables
            if v.description.id in selected
        },
        execution_input=reader.source.execution_input.model_dump(mode="json"),
        model_scope=spec.scope.model_dump(mode="json"),
        sample_formation=formation.model_dump(mode="json"),
        sample_members=[
            {
                key: row[key]
                for key in (
                    "language_object_key",
                    "society_object_key",
                    "weight",
                    "wide_record_ids",
                )
            }
            for row in facts["rows"]
        ],
        bindings=facts["bindings"],
        counts=facts["counts"].model_dump(mode="json"),
        terms=[t.model_dump(mode="json") for t in facts["terms"]],
        design=preview.design,
        planned_contrasts=preview.planned_contrasts,
        y_inventory=facts["y_inventory"],
        backend=backend_definition(spec, facts["terms"], preview.design),
        preparation_code={name: storage.digest(source_binding.code_path(name)) for name in CODE_FILES},
        source_paths=dict(
            preparation=str(getattr(reader, "directory", "")),
            catalog=str(getattr(reader.catalog, "directory", "")),
        ),
        classification_content_id=reader.catalog.id,
        numerics=dict(threads="8:1", strategy="auto", integration="auto"),
        weight_policy="one_per_original_language_then_equal_within_final_societies",
        likelihood="language_Bernoulli_logit_mean_linear_predictor",
    )
    storage.save(
        output / "candidate-rows.json",
        [row.model_dump(mode="json") for row in facts["candidate_rows"]],
    )
    write_membership(output / MEMBERSHIP_FILE, members)
    storage.save(
        output / "codebooks.json",
        [
            v.description.model_dump(mode="json")
            for v in reader.source.variables
            if v.description.id in selected
        ],
    )
    return binary_execution.freeze_files(
        output,
        specification=spec,
        terms=facts["terms"],
        design=preview.design,
        contributions=facts["rows"],
        metadata=metadata,
        bm=bm,
        families=families,
    )


def prepare_saved(
    source_directory,
    catalog_path,
    specification,
    output_directory,
    *,
    resources,
    stop_requested=lambda: False,
    on_process_started=None,
    common_sample=None,
    fixed_observations=None,
) -> c.InputView:
    if stop_requested():
        raise InterruptedError("Relationship preparation stopped before source read")
    spec = parse_specification(specification)
    reader = FrozenPreparationReader.open(
        source_directory,
        catalog_path,
        expected_preparation_id=spec.source_preparation_id,
    )
    support = common_sample
    if fixed_observations is not None:
        sample, member_index = fixed_observations
        support = sample["members"][member_index]
    facts = collect_support(
        reader,
        spec,
        allow_alternate_response=fixed_observations is not None,
        common_pairs=None
        if support is None
        else {
            (row["language_object_key"], row["society_object_key"])
            for row in support["contributions"]
        },
    )
    if fixed_observations is not None:
        from .model_comparison import verify_fixed_observation_member

        verify_fixed_observation_member(sample, member_index, spec, facts["rows"])
    bm, families = None, None
    if spec.parameters.phylogeny is not None:
        bm, families = source_binding.build_phylogeny(reader.catalog, facts["rows"])
    if stop_requested():
        raise InterruptedError("Relationship preparation stopped before numerical files")
    reader.check()
    output = storage.new_directory(output_directory)
    state = dict(status="queued", stage="prepare", started_at=datetime.now(UTC).isoformat())
    storage.save(output / "state.json", state)
    try:
        metadata = _freeze_files(output, reader, facts, bm, families)
        if common_sample is not None:
            metadata["comparison_sample"] = common_sample
            from .model_comparison import effective_sample

            effective_sample(metadata, facts["rows"])
        if fixed_observations is not None:
            metadata["fixed_observation_sample_id"] = sample["id"]
        metadata["source_json_sha256"] = storage.digest(Path(source_directory) / "preparation.json")
        metadata["source_paths"]["preparation"] = str(Path(source_directory).resolve())
        metadata["source_paths"]["catalog"] = str(Path(catalog_path).resolve())
        storage.save(output / "input.json", metadata)
        storage.run_r(
            "prepare",
            output,
            output,
            runner=RUNNER,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        reader.check()
        if stop_requested():
            raise InterruptedError("Relationship preparation stopped before sealing")
        manifest = storage.seal(output, c.INPUT_VERSION)
        _validate_input(
            output, dict(input_id=manifest["id"], **metadata), manifest, facts["preview"]
        )
        if stop_requested():
            raise InterruptedError("Relationship preparation stopped before commit")
        state.update(status="complete", input_id=manifest["id"])
        storage.save(output / "state.json", state)
        return read_input_view(output, expected_input_id=manifest["id"])
    except BaseException as error:
        _failed_state(output, state, error)
        raise


def _failed_state(output, state, error):
    state.update(
        status="stopped"
        if isinstance(error, (InterruptedError, KeyboardInterrupt, SystemExit))
        else "failed",
        error=str(error),
    )
    storage.save(output / "state.json", state)


def _matrix(path):
    value = mmread(path, spmatrix=False)
    return value.toarray() if hasattr(value, "toarray") else np.asarray(value)


def _validate_input(directory, meta, manifest, preview):
    """Check newly prepared backend files against the already constructed common facts."""
    if not set(manifest["files"]) >= required_input_files(meta["specification"]):
        raise ValueError("Frozen v3 input is missing required artifacts")
    if meta["version"] != c.INPUT_VERSION or meta["contract"] != c.CONTRACT:
        raise ValueError("Frozen v3 method/input identity differs")
    spec = c.frozen_specification(meta["specification"])
    if preview.status != "candidate" or (
        preview.design["additional_nullity"] and spec.family_decomposition is None
    ):
        raise ValueError("Frozen input common support/design is blocked")
    resolved = resolved_terms(preview)
    terms = [term.model_dump(mode="json") for term in resolved]
    if (
        meta["design"] != preview.design
        or meta["terms"] != terms
        or meta["planned_contrasts"] != preview.planned_contrasts
    ):
        raise ValueError("Frozen design, priors, scales or contrasts differ from common facts")
    if meta["backend"] != backend_definition(spec, resolved, preview.design):
        raise ValueError("Frozen backend parameter mapping differs")
    rows = json.loads((directory / "contributions.json").read_text())
    for row, expected in zip(rows, preview.contributions, strict=True):
        if any(row.get(name) != value for name, value in expected.items()):
            raise ValueError("Frozen contribution differs from the common sample")
        c.Contribution.model_validate(row)
        if row["society_collection_id"] != spec.society_collection_id or not within_groups(
            spec.scope, row["family_root"], row["society_area_label"], row["language_glottocode"]
        ):
            raise ValueError("Frozen contribution differs from the actual collection/scope")
    counts = c.Eligibility.model_validate(meta["counts"])
    n = Counter(row["language_object_key"] for row in rows)
    if (
        counts.languages != len(n)
        or counts.contributions != len(rows)
        or any(
            row["n_societies"]
            != (n[row["language_object_key"]] if row["society_object_key"] is not None else 0)
            or not math.isclose(row["weight"], 1 / n[row["language_object_key"]], abs_tol=1e-12)
            for row in rows
        )
    ):
        raise ValueError("Frozen original-language weights differ")
    matrices = {
        "design.mtx": np.asarray(preview.design["matrix"]),
        "prior_kernel_precision.mtx": np.diag(preview.design["prior_precision_diagonal"]),
        "constraints.mtx": np.asarray(preview.design["constraints"]).reshape(
            (-1, len(preview.design["columns"]))
        ),
    }
    for name, expected in matrices.items():
        actual = _matrix(directory / name)
        if actual.shape != expected.shape or not np.allclose(actual, expected, rtol=0, atol=1e-12):
            raise ValueError("Frozen backend matrix differs: " + name)
    audit = json.loads((directory / "design-audit.json").read_text())
    if (
        audit.get("verified") is not True
        or audit.get("free_global_intercept") is not True
        or audit.get("backend") != meta["backend"]
        or audit.get("constraints") != preview.design["constraints"]
        or audit.get("design_sha256") != manifest["files"]["design.mtx"]
        or audit.get("precision_sha256") != manifest["files"]["prior_kernel_precision.mtx"]
        or audit.get("constraints_sha256") != manifest["files"]["constraints.mtx"]
    ):
        raise ValueError("Frozen v3 backend design/prior audit differs")
    return spec


def read_input(directory, *, expected_input_id, for_comparison_scores=False):
    return _read_input(
        directory, expected_input_id,
        consumed=_INPUT_SUMMARY_FILES if for_comparison_scores else None,
    )


def _read_input(directory, expected_input_id, *, consumed):
    if not expected_input_id:
        raise ValueError("Expected v3 input identity required")
    directory = Path(directory)
    if consumed is not None:
        manifest = storage.verify_consumed_files(
            directory, c.INPUT_VERSION, expected_input_id, consumed,
        )
    else:
        manifest = storage.verify(directory, c.INPUT_VERSION, expected_input_id)
    meta = dict(input_id=manifest["id"], **json.loads((directory / "input.json").read_text()))
    if not set(manifest["files"]) >= required_input_files(meta["specification"]):
        raise ValueError("Frozen v3 input is missing required artifacts")
    if meta["version"] != c.INPUT_VERSION or meta["contract"] != c.CONTRACT:
        raise ValueError("Frozen v3 method/input identity differs")
    c.frozen_specification(meta["specification"])
    execution = ExecutionInput.model_validate(meta["execution_input"])
    definitions = [
        MeasurementDefinition.model_validate(value)
        for value in json.loads((directory / "codebooks.json").read_text())
    ]
    identities = [value.id for value in definitions]
    selected = {
        meta["specification"]["y_id"],
        *[term["variable_id"] for term in meta["specification"]["terms"]],
    }
    if len(set(identities)) != len(identities) or set(identities) != selected:
        raise ValueError("Frozen measurement definitions differ from the model selection")
    adoptions = {item.measurement.id: item for item in execution.materials}
    for definition in definitions:
        reading = meta["measurement_readings"][definition.id]
        reference = content_reference(definition)
        interpretations = [
            Interpretation.model_validate(value) for value in reading["interpretations"]
        ]
        references = [content_reference(value) for value in interpretations]
        if (
            reading["measurement_ref"] != reference.model_dump(mode="json")
            or any(value.measurement != reference for value in interpretations)
            or reading["interpretation_refs"]
            != [value.model_dump(mode="json") for value in references]
        ):
            raise ValueError("Frozen measurement reading disagrees with its exact definition")
        adoption = adoptions.get(definition.id)
        if (
            adoption is None
            or adoption.measurement != reference
            or adoption.interpretations != references
        ):
            raise ValueError(
                "Frozen model measurement differs from the actual preparation adoption"
            )
    if meta["model_scope"] != meta["specification"]["scope"]:
        raise ValueError("Frozen model scope differs from its specification")
    if ("sample_formation" in meta) != (MEMBERSHIP_FILE in manifest["files"]):
        raise ValueError("Frozen sample formation differs from its membership binding")
    if consumed is None or "contributions.json" in consumed:
        contributions = json.loads((directory / "contributions.json").read_text())
        if meta["sample_members"] != [
            {
                key: row[key]
                for key in ("language_object_key", "society_object_key", "weight", "wide_record_ids")
            }
            for row in contributions
        ]:
            raise ValueError("Frozen sample membership differs from its numerical contributions")
    state = json.loads((directory / "state.json").read_text())
    if state.get("status") != "complete" or state.get("input_id") != manifest["id"]:
        raise ValueError("Frozen v3 input has not been committed")
    return meta


def _input_view(meta, cards):
    spec = c.frozen_specification(meta["specification"])

    def identity(card):
        definition = MeasurementDefinition.model_validate(card)
        return dict(
            name=definition.name,
            **meta["variable_sources"][definition.id],
            source_declared_type=definition.value_domain.declared_scale,
            native_unit=definition.value_domain.unit,
        )

    y = next(card for card in cards if card["id"] == spec.y_id)
    event, complement = [
        next(code for code in meta["y_inventory"] if spec.y_codes.get(code["code_id"]) == value)
        for value in (1, 0)
    ]
    return c.InputView(
        input_id=meta["input_id"],
        specification=spec,
        bindings=meta["bindings"],
        outcome=dict(
            variable_id=spec.y_id,
            **{k: identity(y)[k] for k in ("name", "database", "source_version")},
            event=_category(meta, cards, spec.y_id, event),
            complement=_category(meta, cards, spec.y_id, complement),
        ),
        measurements=[
            dict(
                variable_id=card["id"],
                **identity(card),
                source=_source(meta, "codebooks", f"/{i}"),
            )
            for i, card in enumerate(cards)
        ],
        terms=meta["terms"],
        sample=meta["counts"],
        sample_formation=meta.get("sample_formation"),
        design={k: meta["design"][k] for k in c.DesignReview.model_fields if k in meta["design"]},
        planned_contrasts=meta["planned_contrasts"],
        phylogeny="normalized_global_root_bm" if spec.parameters.phylogeny else None,
        geography="society_adopted_point_spherical_spde" if spec.parameters.spatial else None,
        backend_design_verified=True,
        execution_code_matches=all(
            source_binding.code_path(name).is_file()
            and storage.digest(source_binding.code_path(name)) == expected
            for name, expected in meta["preparation_code"].items()
        ),
        limitations=[dict(code=code, message=message) for code, message in LIMITS],
    )


def read_input_view(directory, *, expected_input_id, for_summary=False) -> c.InputView:
    meta = read_input(
        directory, expected_input_id=expected_input_id, for_comparison_scores=for_summary
    )
    return _input_view(meta, json.loads((Path(directory) / "codebooks.json").read_text()))


def read_sample_membership(directory, *, expected_input_id, stage, offset, limit):
    directory = Path(directory)
    meta = _read_input(directory, expected_input_id, consumed=_INPUT_CODEBOOK_FILES)
    if "sample_formation" not in meta:
        return None
    storage.verify_consumed_files(
        directory, c.INPUT_VERSION, expected_input_id, {MEMBERSHIP_FILE}
    )
    summary = SampleFormationSummary.model_validate(meta["sample_formation"])
    return read_membership_page(
        directory / MEMBERSHIP_FILE,
        input_id=expected_input_id,
        summary=summary,
        stage=stage,
        offset=offset,
        limit=limit,
    )


class SavedContrast(ReviewModel):
    definition: c.ContrastDefinition
    log_odds: c.Posterior
    odds_ratio: c.Posterior


class SpatialPosterior(ReviewModel):
    sigma: c.Posterior
    range_km: c.Posterior


class SavedResult(ReviewModel):
    version: Literal["wide-relationship-result-v3"]
    contract: Literal["wide-additive-binary-relationship-v3"]
    input_id: str
    specification: c.Specification
    counts: c.Eligibility
    bindings: c.Bindings
    parameters: dict[str, c.Posterior]
    contrasts: list[SavedContrast]
    phylogeny_sigma: c.Posterior | None
    spatial: SpatialPosterior | None
    diagnostics: c.NumericalState
    runtime: dict[str, JsonValue]
    interpretation: str
    loo: SavedLOO | None = None
    joint_posterior: PosteriorBinding | None = None
    family_heterogeneity: c.FamilyResult | None = None


def _validate_result(value, meta):
    parsed = SavedResult.model_validate(
        {**value, "specification": c.frozen_specification(value["specification"])}
    )
    if (
        parsed.input_id != meta["input_id"]
        or parsed.specification != c.frozen_specification(meta["specification"])
        or parsed.counts != c.Eligibility.model_validate(meta["counts"])
        or parsed.bindings.model_dump(mode="json") != meta["bindings"]
        or set(parsed.parameters) != set(meta["design"]["columns"])
        or [contrast.definition.model_dump(mode="json") for contrast in parsed.contrasts]
        != meta["planned_contrasts"]
    ):
        raise ValueError("Saved v3 result differs from its frozen specification/support")
    if (parsed.phylogeny_sigma is not None) != (
        parsed.specification.parameters.phylogeny is not None
    ) or (parsed.spatial is not None) != (parsed.specification.parameters.spatial is not None):
        raise ValueError("Saved dependence differs from enabled components")
    family = parsed.family_heterogeneity
    config = parsed.specification.family_heterogeneity
    if (family is not None) != (config is not None):
        raise ValueError("Saved family summaries missing or unexpected")
    if family is not None and (
        (family.intercept_sigma is not None) != (config.intercept_prior is not None)
        or (family.coefficient_sigma is not None) != (config.coefficient is not None)
        or family.focal_variable_id
        != (config.coefficient.focal_variable_id if config.coefficient else None)
        or (config.coefficient is None and (family.kind is not None or family.codes))
    ):
        raise ValueError("Saved family summaries differ from enabled components")
    if parsed.loo is not None and parsed.loo.observations != parsed.counts.languages:
        raise ValueError("LOO observation count differs from original language sample")
    for contrast in parsed.contrasts:
        c.ContrastPosterior(
            definition=contrast.definition,
            log_odds=contrast.log_odds,
            odds_ratio=contrast.odds_ratio,
            interval={},
            source=_source(meta, "result", "/contrasts", result_id="checked"),
        )
    if any(
        p.q025 <= 0
        for p in ([parsed.phylogeny_sigma] if parsed.phylogeny_sigma else [])
        + ([parsed.spatial.sigma, parsed.spatial.range_km] if parsed.spatial else [])
    ):
        raise ValueError("Dependence scales must be positive")
    return parsed


def fit_saved(
    input_directory,
    output_directory,
    *,
    expected_input_id,
    authorization_note=None,
    stop_requested=lambda: False,
    on_process_started=None,
) -> c.ResultView:
    if not expected_input_id:
        raise ValueError("Selected frozen v3 input identity required")
    if stop_requested():
        raise InterruptedError("Relationship execution stopped before input read")
    source = Path(input_directory)
    meta = read_input(source, expected_input_id=expected_input_id)
    # The host supplies the run intent; record actual execution provenance.
    execution_code = {name: storage.digest(source_binding.code_path(name)) for name in CODE_FILES}
    runner_sha256 = storage.digest(RUNNER)
    execution_code["research_methods/models/binary/r/additive_runner.R"] = runner_sha256
    start = time.monotonic()
    computed = binary_execution.fit_input(
        source,
        output_directory,
        expected_input_id=expected_input_id,
        authorization=dict(
            note=authorization_note or "Analysis requested by the calling host.",
            execution_code=execution_code,
            runner_sha256=runner_sha256,
            runner_path=str(RUNNER),
        ),
        run_r=storage.run_r,
        runner=RUNNER,
        stop_requested=stop_requested,
        on_process_started=on_process_started,
        seal=False,
    )
    output = Path(output_directory)
    state = computed["state"]
    try:
        parsed = _validate_result(computed["result"], meta)
        rows = json.loads((output / "input-contributions.json").read_text())
        validate_loo_sample(parsed.loo, rows)
        material = read_shared_posterior(
            output,
            input_id=expected_input_id,
            binding=parsed.joint_posterior,
            contributions=rows,
            specification=meta["specification"],
        )
        if parsed.loo is not None and (
            parsed.loo.draws != material["draws"] or parsed.loo.seed != material["sampling_seed"]
        ):
            raise ValueError("LOO differs from shared posterior sampling")
        _check_execution_audits(output, meta)
        if stop_requested():
            raise InterruptedError("Relationship execution stopped before sealing")
        manifest = storage.seal(output, c.RESULT_VERSION)
        if stop_requested():
            raise InterruptedError("Relationship execution stopped before commit")
        state.update(
            status="complete", result_id=manifest["id"], elapsed_seconds=time.monotonic() - start
        )
        storage.save(output / "state.json", state)
        return read_result_view(
            source, output, expected_input_id=expected_input_id, expected_result_id=manifest["id"]
        )
    except BaseException as error:
        state["elapsed_seconds"] = time.monotonic() - start
        _failed_state(output, state, error)
        raise


def _check_execution_audits(directory, meta):
    weights = json.loads((directory / "weights-audit.json").read_text())
    input_manifest = json.loads((directory / "input-manifest.json").read_text())
    if (
        storage.digest(directory / "input-contributions.json")
        != input_manifest["files"]["contributions.json"]
    ):
        raise ValueError("Saved original contribution bytes differ from the input")
    c.frozen_specification(meta["specification"])
    intended = [1.0] * meta["counts"]["languages"]
    actual = weights.get("response_weights", [])
    if (
        weights.get("verified") is not True
        or len(actual) != len(intended)
        or not math.isclose(math.fsum(actual), meta["counts"]["weight_sum"], abs_tol=1e-10)
        or not np.allclose(actual, intended, rtol=0, atol=1e-12)
    ):
        raise ValueError("Saved actual backend weights audit differs")
    audit = json.loads((directory / "model-audit.json").read_text())
    if audit.get("verified") is not True or audit.get("backend") != meta["backend"]:
        raise ValueError("Saved actual backend model/prior audit differs")


def read_result(directory, *, expected_input_id, expected_result_id, for_comparison_scores=False):
    result, _ = _read_result(
        directory, expected_input_id, expected_result_id,
        consumed=_RESULT_SUMMARY_FILES if for_comparison_scores else None,
    )
    return result


def read_result_probability_binding(directory, *, expected_input_id, expected_result_id):
    """Read fitted source bindings for a saved probability summary, independently of LOO."""
    return _read_result(
        directory, expected_input_id, expected_result_id,
        consumed=_RESULT_SUMMARY_FILES, include_loo=False,
    )


def _read_result(directory, expected_input_id, expected_result_id, *, consumed, include_loo=True):
    directory = Path(directory)
    if consumed is not None:
        # read_loo independently checks the joint posterior when it uses it.
        manifest = storage.verify_consumed_files(
            directory,
            c.RESULT_VERSION,
            expected_result_id,
            consumed,
        )
    else:
        manifest = storage.verify(directory, c.RESULT_VERSION, expected_result_id)
    if not set(manifest["files"]) >= RESULT_FILES:
        raise ValueError("Saved v3 result is missing required artifacts")
    meta = json.loads((directory / "input-summary.json").read_text())
    original = {name: value for name, value in meta.items() if name != "input_id"}
    encoded = (
        json.dumps(original, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n"
    ).encode()
    input_manifest = json.loads((directory / "input-manifest.json").read_text())
    authorization = json.loads((directory / "authorization.json").read_text())
    state = json.loads((directory / "state.json").read_text())
    execution_code = authorization.get("execution_code")
    if (
        not isinstance(execution_code, dict)
        or authorization.get("execution_contract") != c.CONTRACT
    ):
        raise ValueError("Saved execution provenance differs from the research method")
    execution_runner = execution_code.get("research_methods/models/binary/r/additive_runner.R")
    if (
        meta["input_id"] != expected_input_id
        or meta["contract"] != c.CONTRACT
        or input_manifest["version"] != c.INPUT_VERSION
        or input_manifest["id"] != expected_input_id
        or input_manifest["id"] != key_manifest(input_manifest)
        or authorization.get("authorized") is not True
        or authorization.get("input_id") != expected_input_id
        or authorization.get("input_json_sha256") != hashlib.sha256(encoded).hexdigest()
        or authorization.get("input_json_sha256") != input_manifest["files"].get("input.json")
        or authorization.get("prepared_rds_sha256") != input_manifest["files"].get("prepared.rds")
        or authorization.get("runner_sha256") != execution_runner
        or state.get("status") != "complete"
        or state.get("input_id") != expected_input_id
        or state.get("result_id") != manifest["id"]
    ):
        raise ValueError("Saved v3 result authorization/input identity differs")
    _check_execution_audits(directory, meta)
    result = _validate_result(json.loads((directory / "result.json").read_text()), meta)
    validate_loo_sample(
        result.loo, json.loads((directory / "input-contributions.json").read_text())
    )
    if result.joint_posterior is not None and (
        manifest["files"].get(result.joint_posterior.file) != result.joint_posterior.sha256
    ):
        raise ValueError("Joint posterior binding differs from sealed result")
    if include_loo:
        sidecar = read_loo(
            directory,
            expected_input_id=expected_input_id,
            expected_result_id=expected_result_id,
            binding=result.joint_posterior,
        )
        if sidecar is not None:
            if result.loo is not None:
                raise ValueError("Result contains both embedded and sidecar LOO")
            result = result.model_copy(update={"loo": sidecar})
    return result, manifest


def key_manifest(manifest):
    from grammosaic.data.samples.readable_utils import key

    return key(manifest["version"], manifest["files"])


def read_result_view(
    input_directory, result_directory, *, expected_input_id, expected_result_id, for_summary=False
) -> c.ResultView:
    view = read_input_view(
        input_directory, expected_input_id=expected_input_id, for_summary=for_summary
    )
    value = read_result(
        result_directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id,
        for_comparison_scores=for_summary,
    )
    return result_view(
        view, value, input_directory, result_directory,
        expected_result_id=expected_result_id, for_summary=for_summary,
    )


def _check_result_input(view: c.InputView, value: SavedResult):
    if bool(value.family_heterogeneity) != bool(view.specification.family_heterogeneity):
        raise ValueError("Saved family summaries missing or unexpected")
    if (
        value.input_id != view.input_id
        or value.specification != view.specification
        or value.counts != view.sample
        or value.bindings != view.bindings
    ):
        raise ValueError("Saved v3 result and original input facts differ")


def read_result_input(
    input_directory, result_directory, *, expected_input_id, expected_result_id
) -> c.InputView:
    """Verify the original input and fitted result without composing the result view."""
    view = read_input_view(input_directory, expected_input_id=expected_input_id)
    value = read_result(
        result_directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
    )
    _check_result_input(view, value)
    return view


def result_view(
    view: c.InputView, value: SavedResult, input_directory, result_directory, *,
    expected_result_id, for_summary=False,
) -> c.ResultView:
    """Project validated saved input/result objects and their optional sidecar products."""
    _check_result_input(view, value)
    expected_input_id = view.input_id

    def source(pointer):
        return ArtifactLocation(
            input_id=expected_input_id,
            result_id=expected_result_id,
            artifact="result",
            pointer=pointer,
        )

    interval = dict(kind="bayesian_posterior")
    contrasts = [
        c.ContrastPosterior(
            definition=contrast.definition,
            log_odds=contrast.log_odds,
            odds_ratio=contrast.odds_ratio,
            interval=interval,
            source=source(f"/contrasts/{i}"),
        )
        for i, contrast in enumerate(value.contrasts)
    ]
    parameters = []
    for parameter, posterior in value.parameters.items():
        variable_id, code_id, role = None, None, "global_intercept"
        for term in view.terms:
            if isinstance(term, c.ContinuousTermView) and parameter == term.parameter:
                variable_id, role = term.variable_id, "continuous_slope"
            elif isinstance(term, c.IndexTermView):
                for item in term.index_variable_mapping:
                    if parameter == item.parameter:
                        variable_id, code_id, role = (
                            term.variable_id,
                            item.code_id,
                            "centered_category",
                        )
        estimand = "overall"
        if view.specification.family_decomposition:
            focal = view.specification.family_decomposition.focal_variable_id
            original = parameter.replace("beta_between:", "beta:").replace("u_between:", "u:")
            for term in view.terms:
                if term.variable_id != focal:
                    continue
                mapping = (
                    {term.parameter: None}
                    if isinstance(term, c.ContinuousTermView)
                    else {m.parameter: m.code_id for m in term.index_variable_mapping}
                )
                if original in mapping:
                    variable_id, code_id = focal, mapping[original]
                    role = (
                        "continuous_slope"
                        if isinstance(term, c.ContinuousTermView)
                        else "centered_category"
                    )
                    estimand = "within_family" if original == parameter else "between_family"
        escaped = parameter.replace("~", "~0").replace("/", "~1")
        parameters.append(
            c.ParameterPosterior(
                parameter=parameter,
                variable_id=variable_id,
                code_id=code_id,
                role=role,
                estimand=estimand,
                posterior=posterior,
                source=source("/parameters/" + escaped),
            )
        )
    dep = dict(
        phylogeny_sd=None
        if value.phylogeny_sigma is None
        else dict(
            posterior=value.phylogeny_sigma.model_dump(),
            unit="log_odds",
            meaning="固定 EDGE 原全局根、原枝长、逐叶单位方差 BM 的后验标准差。",
            interval=interval,
            source=source("/phylogeny_sigma"),
        ),
        spatial_sd=None
        if value.spatial is None
        else dict(
            posterior=value.spatial.sigma.model_dump(),
            unit="log_odds",
            meaning="社会采用点球面 SPDE 的名义后验标准差。",
            interval=interval,
            source=source("/spatial/sigma"),
        ),
        spatial_nominal_range=None
        if value.spatial is None
        else dict(
            posterior=value.spatial.range_km.model_dump(),
            unit="km",
            meaning="名义 SPDE 范围；不是测得的语言接触距离。",
            interval=interval,
            source=source("/spatial/range_km"),
        ),
    )
    facts = [
        dict(
            key="original_languages",
            label="原语言记录",
            value=view.sample.languages,
            pointer="/input/sample/languages",
        ),
        dict(
            key="contributions",
            label="最终社会贡献",
            value=view.sample.contributions,
            pointer="/input/sample/contributions",
        ),
        dict(
            key="language_weight_sum",
            label="语言总权重",
            value=view.sample.weight_sum,
            pointer="/input/sample/weight_sum",
        ),
    ]
    for index, contrast in enumerate(contrasts):
        facts.append(
            dict(
                key=f"contrast_{index}",
                label="控制其他项后的变量内对比 OR",
                value=contrast.odds_ratio.model_dump(mode="json"),
                pointer=f"/contrasts/{index}/odds_ratio",
            )
        )
    loo_view = (
        LOOAvailability()
        if value.loo is None
        else LOOAvailability(
            status="complete",
            result=LOOSummary(**value.loo.model_dump(exclude={"pointwise"}), source=source("/loo")),
        )
    )
    if value.loo is not None:
        facts.append(
            dict(
                key="loo",
                label="PSIS-LOO 语言级近似预测表现",
                value=loo_view.model_dump(mode="json"),
                pointer="/loo",
            )
        )
    ess = c.ESSAvailability(targets=view.planned_contrasts)
    if (
        view.specification.family_heterogeneity is not None
        or view.specification.family_decomposition is not None
    ):
        ess.reason = "新增语系层级先验的对比级 ESS 尚未定义；不套用原共同系数模型的 ESS。"
    ess_directory = Path(result_directory) / "ess"
    if (ess_directory / "state.json").is_file() and json.loads(
        (ess_directory / "state.json").read_text()
    ).get("status") == "complete":
        from .local_ess_service import read_local_ess, validate_local_ess_targets

        ess = read_local_ess(
            ess_directory,
            expected_input_id=expected_input_id,
            expected_result_id=expected_result_id,
        )
        validate_local_ess_targets(ess, view, parameters)
        for index, estimate in enumerate(ess.estimates):
            if estimate.ess is not None:
                facts.append(
                    dict(
                        key=f"contrast_{index}_ess",
                        label="近似 ESS",
                        value=estimate.ess,
                        pointer=f"/ess/estimates/{index}/ess",
                    )
                )
    from .predictive_service import read_predictive_status

    diagnostics = value.diagnostics.model_copy(
        update=dict(
            prior_predictive=read_predictive_status(
                Path(input_directory) / "predictive" / "prior",
                kind="prior",
                expected_input_id=expected_input_id,
            ),
            posterior_predictive=read_predictive_status(
                Path(result_directory) / "predictive" / "posterior",
                kind="posterior",
                expected_input_id=expected_input_id,
                expected_result_id=expected_result_id,
            ),
        )
    )
    from .category_probabilities import read_category_probabilities

    probabilities = read_category_probabilities(
        input_directory,
        result_directory,
        expected_input_id=expected_input_id,
        expected_result_id=expected_result_id,
        for_summary=for_summary,
    )
    if probabilities.result is not None:
        for kind, items, label in (
            ("categories", probabilities.result.categories, "样本参照类别概率"),
            ("differences", probabilities.result.differences, "样本参照类别概率差"),
        ):
            for index, item in enumerate(items):
                facts.append(
                    dict(
                        key=f"category_probability_{kind}_{index}",
                        label=label,
                        value=item.posterior.model_dump(mode="json"),
                        pointer=f"/category_probabilities/result/{kind}/{index}/posterior",
                    )
                )
        for index, item in enumerate(probabilities.result.continuous):
            facts.append(
                dict(
                    key=f"continuous_probability_{index}",
                    label="样本参照连续概率曲线及Q25→Q75概率差",
                    value=item.model_dump(mode="json"),
                    pointer=f"/category_probabilities/result/continuous/{index}",
                )
            )
    decomposition = None
    if view.specification.family_decomposition:
        from research_methods.models.binary.decomposition_results import derive_decomposition
        from research_methods.models.binary.posterior import read_shared_posterior

        contributions = json.loads(
            (Path(result_directory) / "input-contributions.json").read_text()
        )
        joint = read_shared_posterior(
            result_directory,
            input_id=expected_input_id,
            binding=value.joint_posterior,
            contributions=contributions,
            specification=view.specification.model_dump(mode="json"),
        )
        focal = view.specification.family_decomposition.focal_variable_id
        decomposition = derive_decomposition(
            view.design.family_decomposition,
            next(t.model_dump(mode="json") for t in view.terms if t.variable_id == focal),
            joint,
            input_id=expected_input_id,
            design_columns=view.design.columns,
        )
        decomposition = c.DecompositionResult.model_validate(decomposition.model_dump())
        family = view.specification.family_heterogeneity
        decomposition.conditioning += (
            " Within-family coefficient is the population mean; selected-family deviations "
            "are read separately."
            if family is not None and family.coefficient is not None
            else " Within-family coefficient is shared across families."
        )
        for index, contrast in enumerate(decomposition.contrasts):
            facts.append(
                dict(
                    key=f"decomposition_{contrast.estimand}_{contrast.contrast_id}",
                    label=f"{contrast.estimand}: {contrast.contrast_id}",
                    value=contrast.model_dump(mode="json"),
                    pointer=f"/family_decomposition/contrasts/{index}",
                )
            )
    from .result_semantics import result_quantity_semantics

    category_semantics = (
        probabilities.result.provenance.get("quantity_semantics") if probabilities.result else None
    )
    return c.ResultView(
        quantity_semantics=result_quantity_semantics(category_semantics),
        family_decomposition=decomposition,
        result_id=expected_result_id,
        input=view,
        contrasts=contrasts,
        parameters=parameters,
        dependence=dep,
        family_heterogeneity=value.family_heterogeneity,
        diagnostics=diagnostics,
        ess=ess,
        category_probabilities=probabilities,
        loo=loo_view,
        facts=facts,
    )


def read_fit_measurements(directory, *, expected_input_id):
    """Read the fitted codebook and its adopted meanings together, verifying the input once."""
    meta = _read_input(directory, expected_input_id, consumed=_INPUT_CODEBOOK_FILES)
    definitions = json.loads((Path(directory) / "codebooks.json").read_text())
    return {
        entry["id"]: {
            "variable": entry,
            "interpretations": meta["measurement_readings"][entry["id"]]["interpretations"],
        }
        for entry in definitions
    }


def read_measurement(directory, variable_id, *, expected_input_id):
    meta = _read_input(directory, expected_input_id, consumed=_INPUT_CODEBOOK_FILES)
    cards = json.loads((Path(directory) / "codebooks.json").read_text())
    for index, card in enumerate(cards):
        if card["id"] == variable_id:
            return dict(
                input_id=expected_input_id,
                variable=_public_definition(card),
                **meta["measurement_readings"][variable_id],
                adoption=next(
                    value
                    for value in meta["execution_input"]["materials"]
                    if value["measurement"]["id"] == variable_id
                ),
                preparation_binding=meta["bindings"],
                numeric=numeric_measurement(
                    MeasurementDefinition.model_validate(card),
                    [
                        Interpretation.model_validate(value)
                        for value in meta["measurement_readings"][variable_id]["interpretations"]
                    ],
                ),
                source=ArtifactLocation(
                    input_id=expected_input_id, artifact="codebooks", pointer=f"/{index}"
                ).model_dump(mode="json"),
                derivation=meta["derived_products"].get(variable_id),
            )
    raise ValueError("Variable absent from frozen v3 input")


def _public_definition(value):
    return MeasurementDefinition.model_validate(value).model_dump(mode="json")


def read_contribution_page(
    directory, *, expected_input_id, scope=None, offset=0, limit=20
) -> c.ContributionPage:
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Nonnegative offset and limit 1..200 required")
    meta = read_input(directory, expected_input_id=expected_input_id)
    scope = (
        c.Scope(family_roots=None, society_areas=None)
        if scope is None
        else c.Scope.model_validate(scope)
    )
    rows = json.loads((Path(directory) / "contributions.json").read_text())
    for dimension, column in (
        ("family_roots", "family_root"),
        ("society_areas", "society_area_label"),
        ("excluded_family_roots", "family_root"),
        ("excluded_society_areas", "society_area_label"),
    ):
        if getattr(scope, dimension) is not None and set(getattr(scope, dimension)) - {
            row[column] for row in rows
        }:
            raise ValueError("Unknown group in frozen model contributions")
    selected = [
        (i, row)
        for i, row in enumerate(rows)
        if within_groups(
            scope, row["family_root"], row["society_area_label"], row["language_glottocode"]
        )
    ]
    public = [
        dict(row, source=_source(meta, "contributions", f"/{index}").model_dump(mode="json"))
        for index, row in selected[offset : offset + limit]
    ]
    return c.ContributionPage(
        input_id=expected_input_id,
        offset=offset,
        limit=limit,
        total=len(selected),
        scope=scope,
        coverage=_contribution_coverage([row for _, row in selected]),
        rows=public,
    )


def _contribution_coverage(rows):
    """Count the actual frozen view population before pagination, retaining its weights."""

    def counts(members):
        return dict(
            languages=len({row["language_object_key"] for row in members}),
            societies=len(
                {
                    row["society_object_key"]
                    for row in members
                    if row["society_object_key"] is not None
                }
            ),
            contributions=len(members),
            weight_sum=math.fsum(row["weight"] for row in members),
        )

    def groups(column):
        members = {}
        for row in rows:
            members.setdefault(row[column], []).append(row)
        result = []
        for key in sorted(members, key=lambda key: (key is None, key or "")):
            group = dict(key=key, **counts(members[key]))
            if column == "family_root":
                names = {
                    row["language_classification"].get("language_classification_root_name")
                    for row in members[key]
                    if key is not None
                    and row["language_classification"].get("language_classification_root_code")
                    == key
                } - {None, ""}
                group["label"] = next(iter(names)) if len(names) == 1 else None
            result.append(group)
        return result

    return c.ContributionCoverage(
        totals=counts(rows),
        by_family=groups("family_root"),
        by_society_area=groups("society_area_label"),
    )


def read_location(input_directory, location, *, result_directory=None):
    location = ArtifactLocation.model_validate(location)
    meta = read_input(input_directory, expected_input_id=location.input_id)
    if location.artifact == "input":
        fields = (
            "version",
            "contract",
            "specification",
            "derived_products",
            "variable_sources",
            "measurement_readings",
            "execution_input",
            "model_scope",
            "sample_members",
            "bindings",
            "counts",
            "terms",
            "design",
            "planned_contrasts",
            "y_inventory",
            "backend",
            "weight_policy",
            "likelihood",
        )
        value = {name: meta[name] for name in fields}
        if "sample_formation" in meta:
            value["sample_formation"] = meta["sample_formation"]
    elif location.artifact == "ess":
        if result_directory is None:
            raise ValueError("Original owned result handle required for ESS")
        from .local_ess_service import read_local_ess

        value = read_local_ess(
            Path(result_directory) / "ess",
            expected_input_id=location.input_id,
            expected_result_id=location.result_id,
        ).model_dump(mode="json")
    elif location.artifact == "result":
        if result_directory is None:
            raise ValueError("Original owned result handle required")
        if location.pointer.startswith("/family_decomposition/"):
            value = read_result_view(
                input_directory,
                result_directory,
                expected_input_id=location.input_id,
                expected_result_id=location.result_id,
            ).model_dump(mode="json")
        else:
            value = read_result(
                result_directory,
                expected_input_id=location.input_id,
                expected_result_id=location.result_id,
            ).model_dump(mode="json")
        if location.pointer.startswith("/category_probabilities/"):
            from .category_probabilities import read_category_probabilities

            value["category_probabilities"] = read_category_probabilities(
                input_directory,
                result_directory,
                expected_input_id=location.input_id,
                expected_result_id=location.result_id,
            ).model_dump(mode="json")
    else:
        value = json.loads((Path(input_directory) / (location.artifact + ".json")).read_text())
        if location.artifact == "codebooks":
            value = [_public_definition(card) for card in value]
    try:
        for part in location.pointer[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not part.isdigit() or str(int(part)) != part:
                    raise ValueError("Invalid evidence array index")
                value = value[int(part)]
            else:
                value = value[part]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Frozen v3 public location does not exist") from error
    return dict(location=location.model_dump(mode="json"), value=value)


def read_contribution_sources(
    directory, reader, *, expected_input_id, contribution_index
) -> ContributionSources:
    if type(contribution_index) is not int or contribution_index < 0:
        raise ValueError("Invalid original contribution index")
    reader._require_binding()
    meta = read_input(directory, expected_input_id=expected_input_id)
    spec = c.frozen_specification(meta["specification"])
    expected = dict(
        source_preparation_id=reader.source.id,
        population_id=reader.source.population.id,
        matching_id=reader.source.matching.id if reader.source.matching is not None else None,
        catalog_context_id=reader.catalog.id,
        tree_sha256=reader.catalog.header.get("bindings", {}).get("tree_identity")
        if spec.parameters.phylogeny is not None
        else None,
    )
    if meta["bindings"] != expected:
        raise ValueError("Saved v3 contribution and original preparation bindings differ")
    location = ArtifactLocation(
        input_id=expected_input_id, artifact="contributions", pointer=f"/{contribution_index}"
    )
    rows = json.loads((Path(directory) / "contributions.json").read_text())
    if contribution_index >= len(rows):
        raise ValueError("Frozen v3 public location does not exist")
    row = rows[contribution_index]
    sources = []
    for cell in row["original_cells"].values():
        original = reader.read_location(cell["observation"])
        if original != cell["value"]:
            raise ValueError("Saved v3 contribution differs from original measurement")
        sources.append(cell["observation"])
    for loc in row["wide_locations"]:
        original = reader.read_location(loc)
        if original["language_id"] != row["original_language_id"] or (
            row["society_object_key"] is not None
            and original["society_id"] != row["original_society_id"]
        ):
            raise ValueError("Saved v3 contribution differs from original expansion")
        sources.append(loc)
    sources.extend(row["catalog_sources"])
    for loc in row["catalog_sources"]:
        reader.read_location(loc)
    reader.check()
    return ContributionSources(
        input_id=expected_input_id, contribution=location, original_sources=sources
    )
