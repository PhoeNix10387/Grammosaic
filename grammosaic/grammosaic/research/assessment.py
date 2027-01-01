"""Score a frozen procedure. Only anonymous fold-specific files reach its sandboxes."""

import csv
import hashlib
import io
import json
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from research_methods.blind_prediction import fold_audit, release, score_cases, summarize
from research_methods.holdouts import split_records
from research_methods.recovery import RecoveryFrame, recovery_summary

from grammosaic.errors import NotFoundError

from . import code
from .assessment_views import write_assessment
from .code_workspace import write_script
from .sample_views import _json


def _frame(root, run, frame=None):
    (source,) = run.resolved_files
    if frame is None:
        frame = code._safe_file(root / "files", source.name).read_bytes()
    if hashlib.sha256(frame).hexdigest() != source.sha256:
        raise ValueError("The validation frame has changed")
    if source.kind == "prediction_frame":
        fixed = source.provenance
        scheme = run.assessment
        if (
            scheme.unit != "unit_id"
            or scheme.target != "target"
            or set(scheme.available[0]) - set(fixed["predictor_columns"])
        ):
            raise ValueError(
                "Use unit_id, target and the bound auxiliary columns in a prediction_frame."
            )
    if source.format in ("csv", "tsv"):
        with io.TextIOWrapper(io.BytesIO(frame), encoding="utf-8-sig", newline="") as f:
            data = csv.DictReader(f, delimiter="," if source.format == "csv" else "\t")
            if not data.fieldnames or len(set(data.fieldnames)) != len(data.fieldnames):
                raise ValueError("Supply one distinct name for each validation field")
            records = list(data)
            if any(None in r or None in r.values() for r in records):
                raise ValueError("Each validation record must have the same columns")
    elif source.format == "json":
        value = json.loads(frame)
        records = value.get("rows") if isinstance(value, dict) else value
    else:
        raise ValueError("Use a CSV, JSON records, or a prediction_frame input for assessment")
    if (
        not isinstance(records, list)
        or not records
        or not all(isinstance(r, dict) for r in records)
    ):
        raise ValueError("Provide a nonempty list of original records")
    try:
        return run.assessment.prepare(records)
    except KeyError as error:
        raise ValueError(
            f"No original field {error}. Check the selected validation input."
        ) from error


def _anonymized(root, run, request, invoke, *, model=None):
    """Hold out the original root, previews, source keys, shared work files and other folds."""
    phase = request["phase"]
    with TemporaryDirectory(prefix="assessment-", dir=root) as d:
        folder = Path(d)
        work = folder / "work"
        out = work / "outputs"
        out.mkdir(parents=True)
        files = folder / "files"
        files.mkdir()
        if model is not None:
            (files / "model").write_bytes(model)
        _json(folder / "input.json", request)
        _json(
            folder / "files.json",
            [] if model is None else [{"name": "model", "path": "/work/files/model"}],
        )
        (folder / "script").write_bytes((root / "script").read_bytes())
        if run.workspace_snapshot:
            scripts = folder / "scripts"
            scripts.mkdir()
            for name in run.workspace_snapshot.files:
                source = code._safe_file(root / "scripts", name)
                write_script(scripts, name, source.read_bytes())
            (work / "scripts").mkdir()
        for name in ["input.json", "files.json", "script"]:
            (work / name).touch()
        (work / "files").mkdir()
        argv, _ = code._sandbox(
            folder,
            run.language,
            run.timeout_seconds,
            run.workspace_snapshot.entry if run.workspace_snapshot else None,
        )
        rc = invoke(argv)
        if rc != 0:
            raise ValueError(f"{phase} worker exited with status {rc}. Inspect stderr.")

        def read(name):
            from grammosaic.research.code_environment import ARTIFACT_LIMIT_BYTES

            try:
                if out.is_symlink():
                    raise ValueError("Write a regular result file in outputs.")
                target = code._safe_file(out, name)
                if target.stat().st_size > ARTIFACT_LIMIT_BYTES:
                    raise ValueError(
                        f"{phase} output {name} exceeds {ARTIFACT_LIMIT_BYTES // 1024**2} MiB."
                    )
                return target.read_bytes()
            except NotFoundError as error:
                raise ValueError(f"The {phase} script must write outputs/{name}") from error

        raw = read("training.json" if phase == "fit" else "predictions.json")
        record = json.loads(raw)
        if not isinstance(record, dict):
            raise ValueError("The worker must return a JSON object")
        json.dumps(record, allow_nan=False)
        return record, read("model") if phase == "fit" else None


def _fold(root, run, records, partition, seed, invoke, *, order_key):
    study = run.assessment
    training, inputs = release(study, records, partition, seed=seed, order_key=order_key)
    metadata = dict(
        seed=seed,
        train=training,
        purged=partition.purged,
        no_training_peer=partition.no_training_peer,
        shared=partition.shared,
        train_similarity=fold_audit(study, records, partition),
    )
    responses = {}
    order = partition.test
    failure = None
    if not training:
        failure = "no training labels"
    else:
        try:
            record, state = _anonymized(root, run, inputs, invoke)
            keys = record.get("selected")
            if not isinstance(keys, list) or any(not isinstance(k, str) for k in keys):
                raise ValueError("training.json must identify selected fields as a list")
            metadata.update(
                selected=keys,
                decisions=record.get("decisions"),
                state_sha256=hashlib.sha256(state).hexdigest(),
            )
            order, forecast = release(
                study, records, partition, seed=seed, selected=keys, order_key=order_key
            )
            metadata["test_input_sha256"] = hashlib.sha256(
                json.dumps(forecast, sort_keys=True).encode()
            ).hexdigest()
            responses, _ = _anonymized(root, run, forecast, invoke, model=state)
        except (ValueError, TypeError, OverflowError) as error:
            failure = str(error)
    metadata["test"] = order
    try:
        cases = score_cases(study, records, partition, order, responses, failure=failure)
    except (ValueError, TypeError, OverflowError) as error:
        failure = str(error)
        cases = score_cases(study, records, partition, order, {}, failure=failure)
    return dict(**metadata, failure=failure, summary=summarize(study, cases)), cases


def _progress(root, marker, data):
    # Unlike training inputs, the live view is replaced after every fold.
    path = root / "work" / marker
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data))
        tmp.replace(path)
    except OSError:
        pass  # An optional display update cannot invalidate a fold.


def _partition_frame(records, source, design):
    """Use the common links for splitting only, never as actual observations."""
    if source.kind != "prediction_frame" or not source.provenance.get("isolate_with"):
        return records
    fields = set(design.purge_links).intersection({"linked_languages", "source_works"})
    if not fields:
        return records
    return [row | {k: row["holdout_links"][k] for k in fields} for row in records]


def evaluate(root, run, invoke, *, order_seed, frame=None):
    """One original program and model inventory. Never feed any held-out score into another fit."""
    scheme = run.assessment
    records = _frame(root, run, frame)
    targets = [RecoveryFrame(scheme, records, t) for t in scheme.recovery]
    plans = []
    started = time.monotonic()
    for position, design in enumerate(scheme.designs, 1):
        if len(scheme.designs) > 1:
            _progress(root, ".calculation-progress.json", {"stage": "prepare"})
            _progress(root, ".current-case.json", [position, len(scheme.designs)])
        split = split_records(
            _partition_frame(records, run.resolved_files[0], design),
            unit=scheme.unit,
            target=scheme.target,
            design=design,
            audit=scheme.audit,
            seed=scheme.seed,
        )
        restoration = [[] for t in targets]
        folds = []
        cases = []
        for i, part in enumerate(split.partitions):
            _progress(
                root,
                ".calculation-progress.json",
                {
                    "stage": "validate",
                    "completed": i,
                    "total": len(split.partitions),
                },
            )
            # Derive fold order from host state, independently of model randomness.
            order_key = hashlib.sha256(f"{order_seed}/{position}/{i}".encode()).digest()
            report, predicted = _fold(
                root, run, records, part, scheme.seed + i, invoke, order_key=order_key
            )
            folds.append(report)
            for row in predicted:
                row["fold"] = i
                row["shared"] = [k for k, v in part.shared.items() if row["position"] in v]
            for target, runs in zip(targets, restoration, strict=True):
                runs.append(target.evaluate(predicted))
            cases.extend(predicted)
        summary = summarize(scheme, cases)
        if folds:
            _progress(
                root,
                ".calculation-progress.json",
                dict(
                    stage="validate",
                    completed=len(folds),
                    total=len(folds),
                    elapsed_ms={"validate": round((time.monotonic() - started) * 1000)},
                ),
            )
        shared = Counter(k for c in cases for k in c["shared"])
        summary.update(
            units=len(records),
            folds=len(folds),
            failed_folds=sum(bool(f["failure"]) for f in folds),
            not_tested=len(split.ineligible),
            audit={k: shared[k] for k in scheme.audit},
        )
        plans.append(
            dict(
                name=design.name,
                design=design.model_dump(),
                folds=folds,
                cases=cases,
                not_tested=split.ineligible,
                summary=summary,
                recovery=[
                    dict(original=target.truth, summary=recovery_summary(runs), trials=runs)
                    for target, runs in zip(targets, restoration, strict=True)
                ],
            )
        )
    write_assessment(root / "work" / "outputs", run, records, plans)
    attempted = [f for plan in plans for f in plan["folds"] if f["train"]]
    if attempted and all(f["failure"] for f in attempted):
        raise ValueError(
            f"All attempted assessment folds failed. First failure: {attempted[0]['failure']}"
        )
