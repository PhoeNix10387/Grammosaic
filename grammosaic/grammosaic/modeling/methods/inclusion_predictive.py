"""Full inclusion predictive calculation and saved A/U facts; never prepares or fits."""

import json
from pathlib import Path

from research_methods import execution as storage
from research_methods.models.binary import inclusion_predictive as scientific_predictive
from research_methods.models.binary import predictive as scientific_relationship_predictive
from research_methods.models.binary.execution import RUNNER as BINARY_RUNNER
from research_methods.models.binary.inclusion_predictive import (
    summarize_inclusion_predictive as summarize_inclusion_values,
)

from grammosaic.data.samples.foundation_context import open_analysis_context
from grammosaic.data.samples.language_area import language_area_options, read_language_areas
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.frozen import FrozenFiles

from .inclusion_predictive_types import VERSION, InclusionPredictiveReview
from .inclusion_types import InclusionLocation, InclusionPredictiveCheck
from .relationship_types import LocatedFact

RUNNER = BINARY_RUNNER.with_name("inclusion_predictive.R")


def summarize_inclusion_predictive(
    input_view,
    rows,
    areas,
    area_options,
    probabilities,
    *,
    kind,
    result_id,
    seed,
    sampling,
    provenance,
):
    numerical = summarize_inclusion_values(
        input_view.y_codes,
        rows,
        areas,
        area_options,
        probabilities,
        kind=kind,
        result_id=result_id,
        seed=seed,
    )
    return InclusionPredictiveReview(
        kind=kind,
        input=input_view,
        result_id=result_id,
        draw_count=numerical["draw_count"],
        seed=numerical["seed"],
        groups=numerical["groups"],
        members=numerical["members"],
        area_catalog_id=input_view.catalog_context_id,
        area_options=area_options,
        sampling=sampling,
        provenance=provenance,
        probability_histogram=numerical["probability_histogram"],
        extreme_probability_share=numerical["extreme_probability_share"],
        geographic_clustering=numerical["geographic_clustering"],
        source=InclusionLocation(
            input_id=input_view.input_id,
            result_id=result_id,
            artifact="predictive",
            kind=kind,
            pointer="/",
        ),
        limitations=[
            "所选源有效Y语言、原Y值、目录位置及配对保持固定；每语言模拟一个新的纳入状态。",
            "模拟状态来自所选统计模型，不实际重新配对，也不证明原确定性联立是一项随机抽样设计。",
            "完整先验／联合后验包含固定项、BM、SPDE及超参数；不独立抽取各语言的边际概率。",
            "预测带描述模拟数据统计量，不是组平均概率的参数区间；尾部比例不是校准p值。",
            "后验检查为同一语言总体的样本内检查，不证明选择可忽略、因果识别或区间覆盖。",
            "Moran I 使用五个最近语言位置及行标准化权重，受总体纳入率影响；常数状态另计不可计算。",
            "采用坐标、Area及谱系补充的不确定性未传播；本检查不修改关系模型或自动加权。",
        ],
        facts=[
            LocatedFact(
                key="predictive_total_included",
                label="模拟总纳入数与实际总纳入数",
                value=numerical["groups"][0]["included_count"],
                pointer="/groups/0/included_count",
            ),
            LocatedFact(
                key="predictive_geographic_clustering",
                label="纳入状态的地理聚集",
                value=numerical["geographic_clustering"],
                pointer="/geographic_clustering",
            ),
        ],
    )


def _open_review(directory, *, expected_input_id, expected_result_id):
    directory = Path(directory)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if (
        manifest["version"] != VERSION
        or manifest["id"] != key(VERSION, manifest["files"])
        or not {"request.json", "review.json"} <= manifest["files"].keys()
        or any(Path(name).name != name for name in manifest["files"])
    ):
        raise ValueError("Invalid inclusion predictive artifact")
    guard = FrozenFiles(
        {directory / name: sha for name, sha in manifest["files"].items()},
        extra=[manifest_path, directory / "state.json"],
    )
    state = json.loads((directory / "state.json").read_text())
    request = json.loads((directory / "request.json").read_text())
    review = InclusionPredictiveReview.model_validate_json((directory / "review.json").read_text())
    if (
        state["status"] != "complete"
        or review.input.input_id != expected_input_id
        or review.result_id != expected_result_id
        or state["input_id"] != expected_input_id
        or state["result_id"] != expected_result_id
        or any(
            request[field] != value
            for field, value in (
                ("kind", review.kind),
                ("input_id", expected_input_id),
                ("result_id", expected_result_id),
                ("draws", review.draw_count),
                ("seed", review.seed),
                ("relationship_input_id", review.input.relationship_input_id),
            )
        )
    ):
        raise ValueError("Predictive check differs from its completed original request/binding")
    guard.check()
    return review, manifest, guard


def read_inclusion_predictive(directory, *, expected_input_id, expected_result_id=None):
    return _open_review(
        directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
    )[0]


def read_inclusion_predictive_location(
    directory, location, *, expected_input_id, expected_result_id=None
):
    location = InclusionLocation.model_validate(location)
    review, _, guard = _open_review(
        directory, expected_input_id=expected_input_id, expected_result_id=expected_result_id
    )
    if (
        location.artifact != "predictive"
        or location.input_id != expected_input_id
        or location.result_id != expected_result_id
        or location.kind != review.kind
    ):
        raise ValueError("Predictive location belongs to another check")
    value = review.model_dump(mode="json")
    if location.pointer != "/":
        for part in location.pointer[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not part.isdecimal():
                    raise ValueError("Invalid predictive source index")
                value = value[int(part)]
            else:
                value = value[part]
    guard.check()
    return value


def read_predictive_checks(reader):
    """Discover only attached checks, without running anything or loading raw draw matrices."""
    references = []
    for kind, parent, result_id in (
        ("prior", reader.input_directory, None),
        ("posterior", reader.result_directory, reader.result_id),
    ):
        directory = parent / "predictive" / kind
        if not directory.exists():
            references.append(InclusionPredictiveCheck(kind=kind, status="not_performed"))
            continue
        state = json.loads((directory / "state.json").read_text())
        request = json.loads((directory / "request.json").read_text())
        if (
            request["input_id"] != reader.input_id
            or request["result_id"] != result_id
            or request["kind"] != kind
            or request["relationship_input_id"] != reader.meta["original_input_id"]
        ):
            raise ValueError("Attached predictive check belongs to another research input/result")
        status = {
            "queued": "running",
            "starting": "running",
            "running": "running",
            "complete": "complete",
            "failed": "failed",
            "stopped": "stopped",
        }[state["status"]]
        check_id = source = None
        if status == "complete":
            value, manifest, guard = _open_review(
                directory, expected_input_id=reader.input_id, expected_result_id=result_id
            )
            if value.input != reader.input_view():
                raise ValueError("Attached check changed the original input facts")
            reader.guards.append(guard)
            check_id, source = manifest["id"], value.source
        references.append(
            InclusionPredictiveCheck(
                kind=kind,
                status=status,
                check_id=check_id,
                draw_count=request["draws"],
                seed=request["seed"],
                source=source,
                reason=state.get("reason"),
            )
        )
    return references


def calculate_inclusion_predictive(
    input_directory,
    *,
    kind,
    expected_input_id,
    expected_relationship_input_id,
    result_directory=None,
    expected_result_id=None,
    catalog=None,
    draws=300,
    seed=20261014,
    stop_requested=lambda: False,
    on_process_started=None,
):
    """Attach prior checks to the input and posterior checks to their original saved fit."""
    from .inclusion_service import _open_files, _read_csv, open_inclusion, read_inclusion_input_view
    from .inclusion_types import INPUT_VERSION

    if kind not in {"prior", "posterior"} or type(draws) is not int or not 1 <= draws <= 2000:
        raise ValueError("Prior/posterior phase and 1–2000 joint draws required")
    if type(seed) is not int or not 1 <= seed < 2**31:
        raise ValueError("A positive R-compatible seed required")
    if (kind == "posterior") != (result_directory is not None and expected_result_id is not None):
        raise ValueError("Posterior checks require the original result directory and identity")
    if kind == "prior" and (result_directory is not None or expected_result_id is not None):
        raise ValueError("Prior checks do not bind a fitted result")
    if stop_requested():
        raise InterruptedError("Inclusion predictive check stopped before reading")
    inp = Path(input_directory)
    if kind == "posterior":
        reader = open_inclusion(
            inp,
            result_directory,
            expected_input_id=expected_input_id,
            expected_result_id=expected_result_id,
            expected_relationship_input_id=expected_relationship_input_id,
            catalog=catalog,
        )
        input_view, meta, rows = reader.input_view(), reader.meta, reader.input_rows
        catalog, areas, guards = reader.catalog, reader.areas, reader.guards
    else:
        input_view = read_inclusion_input_view(
            inp,
            expected_input_id=expected_input_id,
            expected_relationship_input_id=expected_relationship_input_id,
        )
        _, guard = _open_files(inp, INPUT_VERSION, expected_input_id)
        meta, rows = json.loads((inp / "input.json").read_text()), _read_csv(inp / "data.csv")
        guards = [guard]
        catalog = (
            open_analysis_context(
                Path(meta["source_paths"]["catalog"]), expected_id=input_view.catalog_context_id
            )
            if catalog is None
            else catalog
        )
        if catalog.id != input_view.catalog_context_id:
            raise ValueError("Predictive catalog differs from the original inclusion input")
        areas = read_language_areas(catalog, [r["language_object_key"] for r in rows])
    parent = inp if kind == "prior" else Path(result_directory)
    output = parent / "predictive" / kind
    intent = dict(
        kind=kind,
        input_id=expected_input_id,
        result_id=expected_result_id,
        relationship_input_id=expected_relationship_input_id,
        draws=draws,
        seed=seed,
    )
    if output.exists():
        request = json.loads((output / "request.json").read_text())
        state = json.loads((output / "state.json").read_text())
        if any(request[field] != value for field, value in intent.items()):
            raise ValueError("Saved predictive check uses different draws/seed or input/result")
        if state["status"] == "complete":
            return read_inclusion_predictive(
                output, expected_input_id=expected_input_id, expected_result_id=expected_result_id
            )
        if state["status"] not in {"failed", "stopped"}:
            raise ValueError("Inclusion predictive calculation is already active")
    resource_guard = FrozenFiles(
        {Path(meta["numerical_resource_path"]): meta["numerical_resource_sha256"]}
    )
    guards.append(resource_guard)
    if not output.exists():
        storage.new_directory(output)
    request = dict(
        **intent,
        result_directory=str(Path(result_directory).resolve()) if result_directory else None,
        code={
            path.name: storage.digest(path)
            for path in (
                RUNNER,
                RUNNER.with_name("inclusion_model.R"),
                RUNNER.parents[3] / "dependence/components.R",
                RUNNER.with_name("predictive_joint.R"),
                Path(__file__),
                Path(__file__).with_name("inclusion_predictive_types.py"),
                Path(scientific_predictive.__file__),
                Path(scientific_relationship_predictive.__file__),
            )
        },
    )
    storage.save(output / "request.json", request)
    state = dict(status="queued", input_id=expected_input_id, result_id=expected_result_id)
    storage.save(output / "state.json", state)
    try:
        storage.run_r(
            kind,
            inp,
            output,
            runner=RUNNER,
            state=state,
            stop_requested=stop_requested,
            on_process_started=on_process_started,
        )
        raw_path = output / "probability-draws.json"
        raw = json.loads(raw_path.read_text())
        if (
            raw["version"] != "language-inclusion-joint-draws-v1"
            or any(
                raw[field] != value
                for field, value in (
                    ("phase", kind),
                    ("input_id", expected_input_id),
                    ("result_id", expected_result_id),
                    ("seed", seed),
                    ("draws", draws),
                )
            )
            or raw["language_keys"] != [r["language_object_key"] for r in rows]
            or not raw["complete_joint"]
            or set(raw["component_coverage"]) != {"fixed", "phylogeny", "spatial"}
            or len(raw["probabilities"]) != draws
            or raw["actual_priors"] != dict(fixed=meta["priors"], dependence=meta["parameters"])
            or raw["numerical_resources"]["point_role"] != "language_adopted_point"
        ):
            raise ValueError("Joint inclusion draws differ from the original model/request")
        value = summarize_inclusion_predictive(
            input_view,
            rows,
            areas,
            language_area_options(catalog),
            raw["probabilities"],
            kind=kind,
            result_id=expected_result_id,
            seed=seed,
            sampling=raw["sampling"],
            provenance=dict(
                actual_priors=raw["actual_priors"],
                numerical_resources=raw["numerical_resources"],
                runtime=raw["runtime"],
                seconds=raw["seconds"],
                code=request["code"],
                outcome_rng="numpy.default_rng.PCG64",
                conditioning="original_Y_values_and_full_effective_Y_catalogue_fixed",
            ),
        )
        for guard in guards:
            guard.check()
        catalog.check()
        if stop_requested():
            raise InterruptedError("Inclusion predictive check stopped before saving")
        storage.save(output / "review.json", value.model_dump(mode="json"))
        # Retain plot distributions and member summaries, not a duplicate large matrix.
        raw_path.unlink()
        storage.seal(output, VERSION)
        if stop_requested():
            raise InterruptedError("Inclusion predictive check stopped before commit")
        state.update(status="complete")
        storage.save(output / "state.json", state)
        completed = read_inclusion_predictive(
            output, expected_input_id=expected_input_id, expected_result_id=expected_result_id
        )
        if stop_requested():
            raise InterruptedError("Inclusion predictive check stopped during result read")
        return completed
    except BaseException as error:
        state.update(
            status="stopped"
            if isinstance(error, (InterruptedError, KeyboardInterrupt))
            else "failed",
            reason=str(error),
        )
        storage.save(output / "state.json", state)
        raise
